"""Agenda, pausa manual e status estruturado da conexão SIAA.

Compartilhado pelo keepalive (que grava status e eventos e obedece à agenda) e
pela session-api (que grava agenda/pausa e lê status/eventos). Tudo vive no
diretório dos cookies (``session_store.COOKIES_DIR``, volume ``cookies``).

Arquivos:
    conexao_agenda.json   — agenda (gravada pela API, sob trava, com ``versao``)
    conexao_pausa.json    — pausa manual (idem)
    conexao_status.json   — status estruturado (gravado só pelo keepalive)
    conexao_eventos.jsonl — eventos sanitizados (anexados só pelo keepalive)

Nada aqui faz requisição ao SIAA nem guarda cookie, ViewState ou token: só
estados, classes, motivos de lista fixa, horários e números.
Contrato: ``docs/CONTRATO-CONEXAO-SIAA.md``.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

from src import session_store

FUSO_NOME = "America/Sao_Paulo"
try:  # a imagem slim pode não ter a base de fusos; o Brasil não tem horário de verão desde 2019
    from zoneinfo import ZoneInfo

    FUSO = ZoneInfo(FUSO_NOME)
except Exception:  # pragma: no cover - depende do ambiente
    FUSO = timezone(timedelta(hours=-3), FUSO_NOME)

INTERVALO_MIN_S = 60
INTERVALO_MAX_S = 1800
# Intervalo aleatório (minutos), ver docs/CONTRATO-INTERVALO-DIAGNOSTICO.md.
INTERVALO_MODOS = ("fixo", "aleatorio")
ALEATORIO_MIN_MIN = 1
ALEATORIO_MAX_MIN = 30
# ``desatualizada``: folga depois da próxima execução agendada e idade máxima do ``visto_em``.
# Folga >= VISTO_MAX_S: um ciclo lento em andamento não vira ``desatualizada``.
FOLGA_AGENDADA_S = 300
# O visto_em não é regravado durante um ciclo; um ciclo lento (timeouts do SIAA nos
# dois módulos) pode passar de 2 min. 300 s fica acima desse pior caso.
VISTO_MAX_S = 300
INTERVALO_PADRAO_S = 300
MOTIVO_MAX = 200
EVENTOS_MAX_LINHAS = 3000
HISTORICO_LIMITE_PADRAO = 50
HISTORICO_LIMITE_MAX = 200

# Texto fixo: chamadas ao SIAA que NÃO obedecem à agenda nem à pausa manual.
FORA_DA_AGENDA = [
    "publicacao_sonda_sincrona",
    "teste_manual_session_api",
    "consulta_manual_painel",
    "jobs_do_painel",
]

ESTADOS_MODULO = (
    "valida", "expirada", "indisponivel", "inconclusiva", "fora_da_agenda",
    "pausa_manual", "pausa_indisponibilidade", "desatualizada", "sem_dados",
    # Só módulos manuais (inscricoes): sem sessão cadastrada / sessão expirada,
    # que só volta com cURL novo colado no painel (a renovação automática não cobre).
    "nao_configurada", "atualizacao_manual",
)
_CLASSE_PARA_ESTADO = {
    "disponivel": "valida",
    "sessao_expirada": "expirada",
    "indisponivel_siaa": "indisponivel",
    "inconclusivo": "inconclusiva",
    "visao_expirada": "inconclusiva",
    "http_403": "inconclusiva",
    "falha": "inconclusiva",
}
CLASSES_EVENTO = set(_CLASSE_PARA_ESTADO) | {"fora_da_agenda", "pausa_manual", "adiado"}
ORIGENS = ("agendada", "reabertura", "inicio")
MODOS_USADOS = ("get", "jsf", "get_fallback")
_MOTIVO_RE = re.compile(r"^[a-z0-9_]{1,40}$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_CAMPOS_EVENTO = ("em", "modulo", "classe", "motivo", "etapa", "modo", "status_http", "duracao_ms", "origem",
                  "ping_destino", "ping_jsessionid", "ping_afinidade",
                  "get_destino", "get_jsessionid", "get_afinidade", "diag_falha",
                  "ping_marca", "ping_familia", "ping_caminho", "ping_vs_formato",
                  "get_marca", "get_familia", "get_caminho",
                  "queda_sinal", "retorno", "queda_s",
                  "ping_sc_familias", "ping_sc_js_path", "ping_sc_js_validade", "ping_sc_js_flags",
                  "ping_location_forma", "ping_no_store",
                  "get_sc_familias", "get_sc_js_path", "get_sc_js_validade", "get_sc_js_flags",
                  "get_location_forma", "get_no_store")
# Fase 0 (17/12/2026): nas respostas 3xx, as famílias dos cookies emitidos e, do JSESSIONID, a classe
# do Path, sessão/persistente/removido e Secure/HttpOnly; a forma do Location e Cache-Control no-store.
# Só enums e booleanos.
# X1/X2 (classificacao_quedas, 16/12/2026): onde e qual evidência de autenticação, classe do caminho do
# destino, formato do ViewState; na abertura de uma falha, o sinal; no retorno, se foi a MESMA sessão
# (temporariamente indisponível), outra publicação, intervenção externa ou indeterminado. Só enums e um
# inteiro de segundos.
# Diagnóstico passivo (16/12/2026, investigação das expirações do Acadêmico): só classes fixas, nunca
# URL, query, valor de cookie, identificador ou corpo. Separado por resposta: ``ping_*`` (POST JSF) e
# ``get_*`` (GET inicial ou de confirmação). ``*_destino``: para onde o SIAA mandou (3xx ou <redirect>
# JSF). ``*_jsessionid`` / ``*_afinidade``: JSESSIONID / INGRESSCOOKIE da resposta comparado em memória
# com o enviado. Alterado não prova sessão nova nem troca de servidor.
DESTINOS = ("entra", "apm", "siaa_login", "siaa_outro", "outro")
ESTADOS_COOKIE = ("nao_recebido", "reemitido_igual", "alterado", "indeterminado")

_THREAD_LOCK = threading.RLock()


class ConflitoVersao(Exception):
    def __init__(self, atual: int) -> None:
        super().__init__("versao")
        self.atual = atual


class EntradaInvalida(Exception):
    """Mensagem no formato ``<campo>: <motivo>`` (vai direto no 400)."""


# ---------------------------------------------------------------------------
# Tempo
# ---------------------------------------------------------------------------

def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None, *, ms: bool = False) -> str | None:
    if dt is None:
        return None
    dt = dt.astimezone(timezone.utc)
    if ms:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(valor) -> datetime | None:
    """ISO 8601 com fuso -> datetime UTC. Sem fuso ou inválido -> None."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    texto = valor.strip()
    if texto.endswith("Z") or texto.endswith("z"):
        texto = texto[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Arquivos, trava e gravação atômica
# ---------------------------------------------------------------------------

def _dir() -> Path:
    return session_store.COOKIES_DIR


def agenda_path() -> Path:
    return _dir() / "conexao_agenda.json"


def pausa_path() -> Path:
    return _dir() / "conexao_pausa.json"


def status_path() -> Path:
    return _dir() / "conexao_status.json"


def eventos_path() -> Path:
    return _dir() / "conexao_eventos.jsonl"


@contextmanager
def _conexao_lock():
    """Trava entre processos (API e keepalive) e entre threads do mesmo processo."""
    with _THREAD_LOCK:
        path = _dir() / ".conexao.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            try:
                fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
                os.write(fd, b"\0")
                os.close(fd)
            except FileExistsError:
                pass
        handle = open(path, "r+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if sys.platform == "win32":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def gravar_json_atomico(path: Path, dados) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        os.write(fd, json.dumps(dados, ensure_ascii=True, sort_keys=True).encode("utf-8"))
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp, path)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _ler_json(path: Path):
    """(dados, ilegivel). Arquivo ausente -> (None, False)."""
    if not path.is_file():
        return None, False
    try:
        return json.loads(path.read_text(encoding="utf-8")), False
    except (OSError, ValueError):
        return None, True


# ---------------------------------------------------------------------------
# Validação
# ---------------------------------------------------------------------------

def _inteiro(valor) -> bool:
    return type(valor) is int


def _hhmm(valor) -> tuple[int, int] | None:
    if not isinstance(valor, str):
        return None
    m = _HHMM_RE.match(valor)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _validar_campos_agenda(dados: dict, *, exigir_versao: bool) -> dict:
    """Normaliza a agenda ou levanta EntradaInvalida("<campo>: <motivo>")."""
    if not isinstance(dados, dict):
        raise EntradaInvalida("corpo: deve ser um objeto JSON")
    ativa = dados.get("ativa")
    if type(ativa) is not bool:
        raise EntradaInvalida("ativa: deve ser booleano")
    dias = dados.get("dias", [])
    if not isinstance(dias, list) or not all(_inteiro(d) for d in dias):
        raise EntradaInvalida("dias: deve ser lista de inteiros 0..6")
    if any(d < 0 or d > 6 for d in dias):
        raise EntradaInvalida("dias: valores devem estar em 0..6")
    if len(set(dias)) != len(dias):
        raise EntradaInvalida("dias: valores repetidos")
    inicio = dados.get("inicio")
    fim = dados.get("fim")
    for nome, valor in (("inicio", inicio), ("fim", fim)):
        if valor is not None and _hhmm(valor) is None:
            raise EntradaInvalida(f"{nome}: formato HH:MM entre 00:00 e 23:59")
    if ativa:
        if not dias:
            raise EntradaInvalida("dias: agenda ativa exige ao menos um dia")
        if inicio is None:
            raise EntradaInvalida("inicio: obrigatorio com agenda ativa")
        if fim is None:
            raise EntradaInvalida("fim: obrigatorio com agenda ativa")
        if inicio == fim:
            raise EntradaInvalida("fim: deve ser diferente de inicio")
    intervalo = dados.get("intervalo_s")
    if intervalo is not None and (
        not _inteiro(intervalo) or not INTERVALO_MIN_S <= intervalo <= INTERVALO_MAX_S
    ):
        raise EntradaInvalida(f"intervalo_s: null ou inteiro {INTERVALO_MIN_S}..{INTERVALO_MAX_S}")
    modo = dados.get("intervalo_modo")
    if modo is None:
        modo = "fixo"  # ausente (arquivo/painel antigo) = comportamento atual
    if modo not in INTERVALO_MODOS:
        raise EntradaInvalida("intervalo_modo: fixo ou aleatorio")
    limites = {}
    for nome in ("intervalo_min_min", "intervalo_max_min"):
        valor = dados.get(nome)
        if valor is not None and (
            not _inteiro(valor) or not ALEATORIO_MIN_MIN <= valor <= ALEATORIO_MAX_MIN
        ):
            raise EntradaInvalida(f"{nome}: null ou inteiro {ALEATORIO_MIN_MIN}..{ALEATORIO_MAX_MIN}")
        limites[nome] = valor
    if modo == "aleatorio":
        for nome in ("intervalo_min_min", "intervalo_max_min"):
            if limites[nome] is None:
                raise EntradaInvalida(f"{nome}: obrigatorio com intervalo aleatorio")
    if (
        limites["intervalo_min_min"] is not None
        and limites["intervalo_max_min"] is not None
        and limites["intervalo_min_min"] > limites["intervalo_max_min"]
    ):
        raise EntradaInvalida("intervalo_max_min: deve ser maior ou igual ao minimo")
    versao = dados.get("versao")
    if exigir_versao and (not _inteiro(versao) or versao < 0):
        raise EntradaInvalida("versao: inteiro obrigatorio")
    return {
        "ativa": ativa,
        "dias": sorted(dias),
        "inicio": inicio,
        "fim": fim,
        "intervalo_s": intervalo,
        "intervalo_modo": modo,
        "intervalo_min_min": limites["intervalo_min_min"],
        "intervalo_max_min": limites["intervalo_max_min"],
    }


# ---------------------------------------------------------------------------
# Agenda
# ---------------------------------------------------------------------------

def agenda_padrao() -> dict:
    return {
        "ativa": False,
        "dias": [],
        "inicio": None,
        "fim": None,
        "fuso": FUSO_NOME,
        "intervalo_s": None,
        "intervalo_modo": "fixo",
        "intervalo_min_min": None,
        "intervalo_max_min": None,
        "versao": 0,
        "atualizada_em": None,
    }


def _agenda_do_arquivo(dados) -> dict | None:
    try:
        base = _validar_campos_agenda(dados, exigir_versao=False)
    except EntradaInvalida:
        return None
    versao = dados.get("versao")
    if not _inteiro(versao) or versao < 0:
        return None
    atualizada = dados.get("atualizada_em")
    if atualizada is not None and parse_iso(atualizada) is None:
        return None
    agenda = agenda_padrao()
    agenda.update(base)
    agenda["versao"] = versao
    agenda["atualizada_em"] = atualizada
    return agenda


def _ler_agenda_unlocked() -> tuple[dict, bool]:
    dados, ilegivel = _ler_json(agenda_path())
    if dados is None:
        return agenda_padrao(), ilegivel
    agenda = _agenda_do_arquivo(dados)
    if agenda is None:
        return agenda_padrao(), True
    return agenda, False


def ler_agenda() -> tuple[dict, bool]:
    """(agenda, ilegivel). Ausente = padrão (inativa). Ilegível = padrão + flag."""
    with _conexao_lock():
        return _ler_agenda_unlocked()


def salvar_agenda(corpo, agora: datetime | None = None) -> dict:
    """Valida e grava sob trava. Levanta EntradaInvalida ou ConflitoVersao.

    Com o arquivo ilegível não há versão confiável: qualquer ``versao`` é
    aceita e o arquivo é reparado com ``versao`` enviada + 1.
    """
    base = _validar_campos_agenda(corpo, exigir_versao=True)
    agora = agora or agora_utc()
    with _conexao_lock():
        atual, ilegivel = _ler_agenda_unlocked()
        if not ilegivel and corpo["versao"] != atual["versao"]:
            raise ConflitoVersao(atual["versao"])
        nova = agenda_padrao()
        nova.update(base)
        nova["versao"] = (corpo["versao"] if ilegivel else atual["versao"]) + 1
        nova["atualizada_em"] = iso(agora)
        gravar_json_atomico(agenda_path(), nova)
        return nova


def _janelas(agenda: dict, agora: datetime, dias_frente: int = 8) -> list[tuple[datetime, datetime]]:
    """Janelas [início, fim) em UTC que podem cobrir de ontem até ``dias_frente`` dias.

    O dia da semana que vale é o do INÍCIO: seg 22:00–06:00 cobre seg 22:00
    até ter 06:00 (e dom 22:00–06:00 vai até seg 06:00).
    """
    hi, mi = _hhmm(agenda["inicio"])
    hf, mf = _hhmm(agenda["fim"])
    atravessa = (hf, mf) < (hi, mi)
    hoje = agora.astimezone(FUSO).date()
    janelas = []
    for d in range(-1, dias_frente + 1):
        dia: date = hoje + timedelta(days=d)
        if dia.weekday() not in agenda["dias"]:
            continue
        ini = datetime.combine(dia, dtime(hi, mi), tzinfo=FUSO).astimezone(timezone.utc)
        dia_fim = dia + timedelta(days=1) if atravessa else dia
        fim = datetime.combine(dia_fim, dtime(hf, mf), tzinfo=FUSO).astimezone(timezone.utc)
        janelas.append((ini, fim))
    return janelas


def janela_aberta(agenda: dict, agora: datetime) -> bool:
    if not agenda.get("ativa"):
        return True
    agora = agora.astimezone(timezone.utc)
    return any(ini <= agora < fim for ini, fim in _janelas(agenda, agora, 0))


def proxima_mudanca(agenda: dict, agora: datetime) -> datetime | None:
    """Próxima abertura ou fechamento (UTC), procurando até 8 dias. Inativa -> None."""
    if not agenda.get("ativa"):
        return None
    agora = agora.astimezone(timezone.utc)
    limite = agora + timedelta(days=8)
    janelas = _janelas(agenda, agora, 8)
    for ini, fim in janelas:
        if ini <= agora < fim:
            # Janelas nunca se encostam (inicio != fim), então o fim é a mudança.
            return fim if fim <= limite else None
    futuras = [ini for ini, _ in janelas if agora < ini <= limite]
    return min(futuras) if futuras else None


CAMPOS_AGENDA = (
    "ativa", "dias", "inicio", "fim", "fuso", "intervalo_s",
    "intervalo_modo", "intervalo_min_min", "intervalo_max_min", "versao", "atualizada_em",
)


def limites_intervalo(agenda: dict, intervalo_comando: int | None = None) -> dict:
    """Modo e limites (segundos) do intervalo em vigor.

    Fixo: ``agenda.intervalo_s`` ou o do comando (min = max = fixo).
    Aleatório: ``[min*60, max*60]``. ``fixo_s`` sempre é o fixo (para exibição).
    """
    fixo = agenda.get("intervalo_s") or intervalo_comando or INTERVALO_PADRAO_S
    fixo = int(fixo)
    if agenda.get("intervalo_modo") == "aleatorio" and agenda.get("intervalo_min_min") and agenda.get("intervalo_max_min"):
        return {
            "modo": "aleatorio",
            "fixo_s": fixo,
            "min_s": int(agenda["intervalo_min_min"]) * 60,
            "max_s": int(agenda["intervalo_max_min"]) * 60,
        }
    return {"modo": "fixo", "fixo_s": fixo, "min_s": fixo, "max_s": fixo}


def agenda_publica(agenda: dict, ilegivel: bool, agora: datetime | None = None, *, calculos: bool = True) -> dict:
    corpo = {k: agenda[k] for k in CAMPOS_AGENDA}
    corpo["dias"] = list(corpo["dias"])
    if ilegivel:
        corpo["ilegivel"] = True
    if calculos:
        agora = agora or agora_utc()
        corpo["aberta_agora"] = janela_aberta(agenda, agora)
        corpo["proxima_mudanca"] = iso(proxima_mudanca(agenda, agora))
    return corpo


# ---------------------------------------------------------------------------
# Pausa manual
# ---------------------------------------------------------------------------

def pausa_padrao() -> dict:
    return {"ativa": False, "desde": None, "motivo": None, "versao": 0}


def _limpar_motivo(valor) -> str | None:
    if valor is None:
        return None
    texto = "".join(ch for ch in str(valor) if ch.isprintable()).strip()
    return texto[:MOTIVO_MAX] or None


def _ler_pausa_unlocked() -> tuple[dict, bool]:
    dados, ilegivel = _ler_json(pausa_path())
    if dados is None:
        return pausa_padrao(), ilegivel
    ok = (
        isinstance(dados, dict)
        and type(dados.get("ativa")) is bool
        and _inteiro(dados.get("versao")) and dados["versao"] >= 0
        and (dados.get("desde") is None or parse_iso(dados.get("desde")) is not None)
        and (dados.get("motivo") is None or isinstance(dados.get("motivo"), str))
    )
    if not ok:
        return pausa_padrao(), True
    return {
        "ativa": dados["ativa"],
        "desde": dados.get("desde"),
        "motivo": _limpar_motivo(dados.get("motivo")),
        "versao": dados["versao"],
    }, False


def ler_pausa() -> tuple[dict, bool]:
    """(pausa, ilegivel). Ausente ou ilegível = sem pausa (o keepalive não para)."""
    with _conexao_lock():
        return _ler_pausa_unlocked()


def salvar_pausa(corpo, agora: datetime | None = None) -> dict:
    if not isinstance(corpo, dict):
        raise EntradaInvalida("corpo: deve ser um objeto JSON")
    ativa = corpo.get("ativa")
    if type(ativa) is not bool:
        raise EntradaInvalida("ativa: deve ser booleano")
    motivo = corpo.get("motivo")
    if motivo is not None and (not isinstance(motivo, str) or len(motivo) > MOTIVO_MAX):
        raise EntradaInvalida(f"motivo: texto de ate {MOTIVO_MAX} caracteres")
    versao = corpo.get("versao")
    if not _inteiro(versao) or versao < 0:
        raise EntradaInvalida("versao: inteiro obrigatorio")
    agora = agora or agora_utc()
    with _conexao_lock():
        atual, ilegivel = _ler_pausa_unlocked()
        if not ilegivel and versao != atual["versao"]:
            raise ConflitoVersao(atual["versao"])
        nova = {
            "ativa": ativa,
            "desde": (atual["desde"] if atual["ativa"] and atual["desde"] else iso(agora)) if ativa else None,
            "motivo": _limpar_motivo(motivo) if ativa else None,
            "versao": (versao if ilegivel else atual["versao"]) + 1,
        }
        gravar_json_atomico(pausa_path(), nova)
        return nova


def pausa_publica(pausa: dict, ilegivel: bool) -> dict:
    corpo = {k: pausa[k] for k in ("ativa", "desde", "motivo", "versao")}
    if ilegivel:
        corpo["ilegivel"] = True
    return corpo


# ---------------------------------------------------------------------------
# Status estruturado (gravado pelo keepalive)
# ---------------------------------------------------------------------------

def modulo_vazio() -> dict:
    return {
        "ultima_confirmacao": None,
        "ultima_verificacao": None,
        "proxima_execucao": None,
        "modo_usado": None,
        "precisa_renovacao": False,
        "ultimo_resultado": None,
    }


def ler_status() -> dict | None:
    dados, _ilegivel = _ler_json(status_path())
    return dados if isinstance(dados, dict) else None


def gravar_status(status: dict) -> None:
    gravar_json_atomico(status_path(), status)


def sanitizar_motivo(valor, padrao: str = "outro") -> str:
    texto = str(valor or "").strip().lower()
    return texto if _MOTIVO_RE.match(texto) else padrao


def evento(**campos) -> dict:
    """Só os campos do contrato, com tipos e listas fixas."""
    ev = {k: campos.get(k) for k in _CAMPOS_EVENTO}
    if ev["classe"] not in CLASSES_EVENTO:
        ev["classe"] = "falha"
    if ev["modulo"] not in session_store.TODOS_MODULOS:
        raise ValueError("modulo invalido")
    ev["motivo"] = sanitizar_motivo(ev["motivo"]) if ev["motivo"] is not None else None
    ev["etapa"] = sanitizar_motivo(ev["etapa"]) if ev["etapa"] is not None else None
    if ev["modo"] not in MODOS_USADOS:
        ev["modo"] = None
    if ev["origem"] not in ORIGENS:
        ev["origem"] = None
    for chave in ("status_http", "duracao_ms"):
        if not _inteiro(ev[chave]):
            ev[chave] = None
    for etapa in ("ping", "get"):
        if ev[f"{etapa}_destino"] not in DESTINOS:
            ev[f"{etapa}_destino"] = None
        for chave in ("jsessionid", "afinidade"):
            if ev[f"{etapa}_{chave}"] not in ESTADOS_COOKIE:
                ev[f"{etapa}_{chave}"] = None
    if ev["diag_falha"] is not True:
        ev["diag_falha"] = None
    try:
        from src import classificacao_quedas as cq

        listas = {"marca": cq.MARCAS, "familia": cq.FAMILIAS, "caminho": cq.CAMINHOS,
                  "vs_formato": cq.VS_FORMATOS, "queda_sinal": cq.QUEDA_SINAIS, "retorno": cq.RETORNOS,
                  "sc_familias": cq.SC_FAMILIAS, "sc_js_path": cq.SC_JS_PATHS,
                  "sc_js_validade": cq.SC_JS_VALIDADES, "sc_js_flags": cq.SC_JS_FLAGS,
                  "location_forma": cq.LOCATION_FORMAS}
    except Exception:  # noqa: BLE001 - diagnóstico indisponível: campos novos nulos, evento igual
        listas = {}
    for etapa in ("ping", "get"):
        for chave in ("marca", "familia", "caminho"):
            if ev[f"{etapa}_{chave}"] not in listas.get(chave, ()):
                ev[f"{etapa}_{chave}"] = None
    if ev["ping_vs_formato"] not in listas.get("vs_formato", ()):
        ev["ping_vs_formato"] = None
    if ev["queda_sinal"] not in listas.get("queda_sinal", ()):
        ev["queda_sinal"] = None
    if ev["retorno"] not in listas.get("retorno", ()):
        ev["retorno"] = None
    if not _inteiro(ev["queda_s"]):
        ev["queda_s"] = None
    for etapa in ("ping", "get"):
        fams = ev[f"{etapa}_sc_familias"]
        permitidas = listas.get("sc_familias", ())
        if not (isinstance(fams, list) and all(f in permitidas for f in fams)):
            ev[f"{etapa}_sc_familias"] = None
        else:
            ev[f"{etapa}_sc_familias"] = sorted(set(fams))
        for chave in ("sc_js_path", "sc_js_validade", "sc_js_flags", "location_forma"):
            if ev[f"{etapa}_{chave}"] not in listas.get(chave, ()):
                ev[f"{etapa}_{chave}"] = None
        if not isinstance(ev[f"{etapa}_no_store"], bool):
            ev[f"{etapa}_no_store"] = None
    return ev


def anexar_eventos(eventos: list[dict], *, cortar: bool = False) -> None:
    """Anexa linhas JSON; com ``cortar`` mantém só as últimas EVENTOS_MAX_LINHAS."""
    if not eventos and not cortar:
        return
    path = eventos_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for ev in eventos:
            fh.write(json.dumps(evento(**ev), ensure_ascii=True, sort_keys=True) + "\n")
    if cortar:
        linhas = path.read_text(encoding="utf-8").splitlines()
        if len(linhas) > EVENTOS_MAX_LINHAS:
            fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            try:
                os.write(fd, ("\n".join(linhas[-EVENTOS_MAX_LINHAS:]) + "\n").encode("utf-8"))
                os.fsync(fd)
                os.close(fd)
                os.replace(tmp, path)
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise


def ler_eventos() -> list[dict]:
    path = eventos_path()
    if not path.is_file():
        return []
    try:
        linhas = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    itens = []
    for linha in linhas:
        try:
            bruto = json.loads(linha)
            ev = evento(**bruto) if isinstance(bruto, dict) else None
        except (ValueError, TypeError):
            continue
        if ev is None or parse_iso(ev["em"]) is None:
            continue
        itens.append(ev)
    return itens


def historico(*, modulo: str | None, limite: int, antes: datetime | None) -> dict:
    """Mais recentes primeiro. Empates no horário de corte entram todos na página."""
    itens = []
    for ev in ler_eventos():
        if modulo and ev["modulo"] != modulo:
            continue
        em = parse_iso(ev["em"])
        if antes is not None and em >= antes:
            continue
        itens.append((em, ev))
    itens.reverse()  # arquivo em ordem cronológica
    itens.sort(key=lambda par: par[0], reverse=True)  # estável
    pagina = itens[:limite]
    proximo = None
    if len(itens) > limite:
        corte = pagina[-1][0]
        while len(pagina) < len(itens) and itens[len(pagina)][0] == corte:
            pagina.append(itens[len(pagina)])
        if len(pagina) < len(itens):
            proximo = iso(corte, ms=True)
    return {"itens": [ev for _, ev in pagina], "proximo_antes": proximo}


# ---------------------------------------------------------------------------
# Estado calculado para GET /conexao/status
# ---------------------------------------------------------------------------

def _estado_modulo(
    dados: dict,
    *,
    agora: datetime,
    pausa_ativa: bool,
    fora: bool,
    worker: dict,
    worker_estado: str | None,
    ativo_desde: datetime | None,
    agendada: datetime | None,
    adiado_pausa: datetime | None = None,
    espera_max_s: int,
    disponibilidade: str,
) -> str:
    """Estado do módulo. ``desatualizada`` = o worker deveria ter verificado e não verificou.

    - ``visto_em`` mais velho que ``VISTO_MAX_S`` (o worker grava a cada tick ≤10 s): worker parado;
    - próxima execução agendada vencida há mais de ``FOLGA_AGENDADA_S`` sem verificação posterior;
    - nenhuma verificação desde a referência (última verificação ou início da janela) por mais que a
      maior espera possível (``espera_max_s``) + folga: cobre ciclos que só adiaram.
    Espera legítima até a próxima execução (até 30 min no aleatório) nunca vira ``desatualizada``.
    """
    if pausa_ativa:
        return "pausa_manual"
    if fora:
        return "fora_da_agenda"
    ultimo = dados.get("ultimo_resultado") or None
    visto = parse_iso(worker.get("visto_em"))
    if visto is None:
        if ultimo:
            return "desatualizada"  # há resultado, mas o worker nunca deu sinal neste status
    else:
        if (agora - visto).total_seconds() > VISTO_MAX_S:
            return "desatualizada"
        # Só cobra verificação se o worker já se viu ativo e não está em pausa de
        # disponibilidade (que adia as sondas por desenho, até 45 min).
        if worker_estado == "ativo" and disponibilidade != "pausa":
            ultima = parse_iso(dados.get("ultima_verificacao"))
            if (
                agendada is not None
                and (agora - agendada).total_seconds() > FOLGA_AGENDADA_S
                and (ultima is None or ultima < agendada)
            ):
                return "desatualizada"
            # Ciclo adiado por pausa de disponibilidade conta como ciclo no prazo.
            refs = [r for r in (ultima, ativo_desde, adiado_pausa) if r]
            if refs and (agora - max(refs)).total_seconds() > espera_max_s + FOLGA_AGENDADA_S:
                return "desatualizada"
    if disponibilidade == "pausa":
        return "pausa_indisponibilidade"
    if not ultimo:
        return "sem_dados"
    return _CLASSE_PARA_ESTADO.get(ultimo.get("classe"), "inconclusiva")


def _segundos_ok(valor) -> int | None:
    return valor if _inteiro(valor) and 0 < valor <= 24 * 3600 else None


def agendamento_do_status(salvo: dict | None) -> dict | None:
    """``worker.agendamento`` do status interno, validado (ou None)."""
    if not isinstance(salvo, dict):
        return None
    worker = salvo.get("worker") if isinstance(salvo.get("worker"), dict) else {}
    ag = worker.get("agendamento")
    if not isinstance(ag, dict):
        return None
    proxima = parse_iso(ag.get("proxima_execucao"))
    base = parse_iso(ag.get("base"))
    sorteado = _segundos_ok(ag.get("intervalo_sorteado_s"))
    if proxima is None or base is None or sorteado is None or ag.get("modo") not in INTERVALO_MODOS:
        return None
    versao = ag.get("config_versao")
    return {
        "proxima_execucao": proxima,
        "intervalo_sorteado_s": sorteado,
        "modo": ag["modo"],
        "base": base,
        "config_versao": versao if _inteiro(versao) else None,
    }


def espera_maxima_s(worker: dict, agenda: dict) -> int:
    """Maior intervalo possível do modo em vigor (fixo: o fixo; aleatório: o máximo).

    Só vale a configuração do modo em vigor na agenda: ao trocar de aleatório para
    fixo, o intervalo sorteado no modo anterior não alarga a espera (nem a janela de
    evidência fresca da renovação).
    """
    modo = agenda.get("intervalo_modo") or "fixo"
    if modo == "aleatorio":
        return limites_intervalo(agenda)["max_s"]
    candidatos = [agenda.get("intervalo_s")]
    if (worker.get("intervalo_modo") or "fixo") == "fixo":
        candidatos += [worker.get("intervalo_s"), worker.get("intervalo_sorteado_s")]
    validos = [c for c in candidatos if _inteiro(c) and c > 0]
    if validos:
        return max(validos)
    return INTERVALO_PADRAO_S


def status_publico(agora: datetime | None = None) -> dict:
    agora = (agora or agora_utc()).astimezone(timezone.utc)
    agenda, agenda_ilegivel = ler_agenda()
    pausa, pausa_ilegivel = ler_pausa()
    salvo = ler_status() or {}
    worker_salvo = salvo.get("worker") if isinstance(salvo.get("worker"), dict) else {}
    agendamento = agendamento_do_status(salvo)
    worker = {
        "visto_em": worker_salvo.get("visto_em") if parse_iso(worker_salvo.get("visto_em")) else None,
        "iniciado_em": worker_salvo.get("iniciado_em") if parse_iso(worker_salvo.get("iniciado_em")) else None,
        "modo": worker_salvo.get("modo") if worker_salvo.get("modo") in ("get", "jsf") else None,
        "intervalo_s": worker_salvo.get("intervalo_s") if _inteiro(worker_salvo.get("intervalo_s")) else None,
        "intervalo_modo": worker_salvo.get("intervalo_modo")
        if worker_salvo.get("intervalo_modo") in INTERVALO_MODOS else None,
        "intervalo_min_s": _segundos_ok(worker_salvo.get("intervalo_min_s")),
        "intervalo_max_s": _segundos_ok(worker_salvo.get("intervalo_max_s")),
        "intervalo_sorteado_s": agendamento["intervalo_sorteado_s"] if agendamento else None,
        "proxima_execucao": None,
    }
    espera_max = espera_maxima_s(worker, agenda)
    try:
        disp = session_store.disponibilidade_publica(int(agora.timestamp() * 1000))
        disponibilidade = {"estado": disp.get("estado") or "disponivel", "motivo": disp.get("motivo") or ""}
    except Exception:
        disponibilidade = {"estado": "desconhecido", "motivo": "estado_invalido"}

    aberta = janela_aberta(agenda, agora)
    fora = bool(agenda.get("ativa")) and not aberta
    worker_estado = salvo.get("estado_worker") if isinstance(salvo.get("estado_worker"), str) else None
    ativo_desde = parse_iso(salvo.get("ativo_desde"))
    modulos_salvos = salvo.get("modulos") if isinstance(salvo.get("modulos"), dict) else {}
    # A próxima execução é a agendada de fato; null se fechado, pausado ou sem agendamento.
    sem_agenda = pausa["ativa"] or fora or disponibilidade["estado"] == "pausa" or worker_estado != "ativo"
    agendada = None if sem_agenda or agendamento is None else agendamento["proxima_execucao"]
    worker["proxima_execucao"] = iso(agendada)
    if agendamento is not None and agendamento.get("modo") == (agenda.get("intervalo_modo") or "fixo"):
        espera_max = max(espera_max, agendamento["intervalo_sorteado_s"])

    modulos = {}
    for modulo in session_store.TODOS_MODULOS:
        manual = session_store.modulo_manual(modulo)
        if manual and not session_store.modulo_configurado(modulo):
            # Sem sessão cadastrada: não há o que sondar nem mostrar.
            modulos[modulo] = {"estado": "nao_configurada", **modulo_vazio()}
            continue
        dados = modulos_salvos.get(modulo) if isinstance(modulos_salvos.get(modulo), dict) else {}
        corpo = modulo_vazio()
        for chave in ("ultima_confirmacao", "ultima_verificacao", "proxima_execucao"):
            corpo[chave] = dados.get(chave) if parse_iso(dados.get(chave)) else None
        corpo["modo_usado"] = dados.get("modo_usado") if dados.get("modo_usado") in MODOS_USADOS else None
        corpo["precisa_renovacao"] = dados.get("precisa_renovacao") is True
        ultimo = dados.get("ultimo_resultado")
        if isinstance(ultimo, dict) and ultimo.get("modulo", modulo) == modulo:
            try:
                ev = evento(**{**ultimo, "modulo": modulo})
                ev.pop("modulo", None)
                corpo["ultimo_resultado"] = ev
            except (ValueError, TypeError):
                corpo["ultimo_resultado"] = None
        if agendamento is not None or pausa["ativa"] or fora or disponibilidade["estado"] == "pausa":
            # Com agendamento persistido, o módulo mostra a mesma agendada (ou null).
            corpo["proxima_execucao"] = iso(agendada)
        disp_modulo = disponibilidade["estado"]
        if manual and disp_modulo == "pausa" and disponibilidade.get("motivo") != "indisponivel_siaa":
            disp_modulo = "disponivel"  # pausa por cookie de acadêmico/financeiro não segura o manual
        referencia = ativo_desde
        gravado = None
        if manual:
            # Recém-cadastrado: a cobrança de verificação conta a partir da gravação,
            # não do início da janela (senão aparece "desatualizada" até o próximo ciclo).
            gravado = session_store.configurado_em(modulo)
            if gravado is not None and (referencia is None or gravado > referencia):
                referencia = gravado
        corpo["estado"] = _estado_modulo(
            corpo,
            agora=agora,
            pausa_ativa=pausa["ativa"],
            fora=fora,
            worker=worker,
            worker_estado=worker_estado,
            ativo_desde=referencia,
            agendada=agendada,
            espera_max_s=espera_max,
            adiado_pausa=parse_iso(salvo.get("ultimo_adiado_pausa")),
            disponibilidade=disp_modulo,
        )
        estado = corpo.pop("estado")
        renovavel = manual and session_store.modulo_renovavel(modulo)
        if manual:
            if not renovavel:
                corpo["precisa_renovacao"] = False
            ultima_v = parse_iso(corpo.get("ultima_verificacao"))
            if (
                gravado is not None
                and (ultima_v is None or gravado > ultima_v + timedelta(seconds=2))
                and estado in ("valida", "expirada", "indisponivel", "inconclusiva")
            ):
                # Sessão gravada depois da última verificação: o resultado era da sessão anterior.
                estado = "sem_dados"
            if estado == "expirada" and not renovavel:
                estado = "atualizacao_manual"
        modulos[modulo] = {"estado": estado, **corpo}

    return {
        "gerado_em": iso(agora),
        "worker": worker,
        "agenda": agenda_publica(agenda, agenda_ilegivel, agora),
        "pausa_manual": pausa_publica(pausa, pausa_ilegivel),
        "disponibilidade": disponibilidade,
        "modulos": modulos,
        "fora_da_agenda": list(FORA_DA_AGENDA),
    }
