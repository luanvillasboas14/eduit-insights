"""Renovação automática das sessões SIAA: decisão, estado e execuções (session-api).

A session-api decide e guarda o estado; o executor Linux só **puxa** trabalho
(``POST /renovacao/executor/sondar``) e informa progresso e resultado. Nada
aqui faz requisição ao SIAA nem aciona o executor: a única entrada de
evidência é o status estruturado que o keepalive já grava
(``conexao_status.json``), e a disponibilidade de ``/availability``.

Arquivos (diretório dos cookies, volume ``cookies``):
    renovacao_estado.json      — config, episódio, execução atual/última (atômico, sob ``.renovacao.lock``)
    renovacao_execucoes.jsonl  — uma linha por mudança de estado de execução (sanitizada, limitada)

Sem thread: prazos (lease, heartbeat, prazo total, pendente esquecida) são
avaliados em toda leitura e sondagem, sob a trava. Estado ilegível falha
FECHADO: nenhuma atribuição, nenhuma escrita além do reparo explícito.

Contrato: ``docs/CONTRATO-RENOVACAO-SIAA.md`` (seção "Ajustes").
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import conexao, renovacao_abertura, session_store

# ---------------------------------------------------------------------------
# Constantes do contrato
# ---------------------------------------------------------------------------

LEASE_S = 90                 # atribuida sem nenhum progresso
HEARTBEAT_MAX_S = 120        # em_execucao sem heartbeat
PRAZO_S = 480                # prazo da prova (devolvido ao executor)
FOLGA_PRAZO_S = 120          # inicio + 480 + 120 -> interrompida
# Prazos C (desligados por padrão; linux/executor/PRAZOS-C.md no executor). Com a opção ligada,
# cada execução NOVA grava ``_prazo_s`` = 660 e o devolve em ``prazo_s``; a expiração usa o prazo
# gravado na execução (desligar a opção não encurta uma execução em andamento). Execução sem o
# campo (opção desligada ou gravada pela versão anterior) segue PRAZO_S.
PRAZOS_C_ENV = "SIAA_RENOVACAO_PRAZOS_C"
PRAZO_C_S = 660
# Extensão F (desligada por padrão; EXTENSAO-VM.md no executor). Com a opção ligada, cada execução
# NOVA grava ``_extensao_max_s`` = 240 e ``_extensao_s`` = 0 e devolve ``extensao_max_s`` no renovar.
# O executor informa no ``progresso`` o total ABSOLUTO comprovado (``extensao_s``); a API guarda
# max(anterior, min(novo, teto)), nunca soma: repetição, atraso ou perda não duplicam nada. Depois de
# ``autenticado`` nenhum aumento é aceito. A expiração soma o total confirmado. Sem a oferta na
# execução, ``extensao_s`` no progresso continua 400 (campo nao permitido), como antes.
EXTENSAO_VM_ENV = "SIAA_RENOVACAO_EXTENSAO_VM"
EXTENSAO_MAX_S = 240
PENDENTE_MAX_S = 600         # manual pendente que nenhum executor pegou -> cancelada
FRESCOR_FOLGA_S = 60         # evidência fresca: agora - em <= 2*maior_intervalo + 60
FUTURO_MAX_S = 60            # evidência com em > agora + 60 s é recusada (relógio)
CANCELADAS_MAX = 3           # canceladas automáticas por episódio antes de bloquear
ESPERA_APOS_CANCELADA_S = 300
EXIBIR_CONCLUIDA_S = 1800    # estado "concluida" no status por 30 min após o fim
EXECUCOES_MAX_LINHAS = 2000
PEDIDOS_MAX = 100
EXECUCOES_LIMITE_PADRAO = 20
EXECUCOES_LIMITE_MAX = 100
INTERVALO_PADRAO_S = 300

CONFIRMACAO = "substituir_sessoes"
# Módulos da renovação: acadêmico e financeiro; Inscrições só com SIAA_RENOVACAO_INSCRICOES=1
# (``modulos_ativos()``, lido a cada chamada). O estado gravado é validado contra todos os módulos
# possíveis, para continuar legível quando a configuração muda (execução antiga com dois módulos
# ou episódio com Inscrições depois de desligar).
MODULOS_POSSIVEIS = tuple(session_store.MODULOS_AUTOMATICOS) + tuple(session_store.MODULOS_MANUAIS)


def modulos_ativos() -> tuple:
    return session_store.modulos_renovacao()


def __getattr__(nome):  # compatibilidade: ``renovacao.MODULOS`` de quem importa o módulo
    if nome == "MODULOS":
        return modulos_ativos()
    raise AttributeError(nome)

ESTADOS_ATIVOS = ("pendente", "atribuida", "em_execucao")
ESTADOS_FINAIS = ("concluida", "falhou", "incerta", "cancelada", "interrompida")
ESTADOS_EXECUCAO = ESTADOS_ATIVOS + ESTADOS_FINAIS
ESTADOS_BLOQUEIAM = ("falhou", "incerta", "interrompida")
ESTADOS_CONCLUIR = ("concluida", "falhou", "incerta", "cancelada")
TIPOS = ("automatica", "manual")

ETAPAS = (
    "preparacao", "navegador", "login_local", "login_remoto", "credenciais_enviadas",
    "autenticado", "coleta_academico", "coleta_financeiro", "coleta_inscricoes", "publicacao", "finalizando",
)
# Classes de login mais finas (executor novo). Aceitas sempre (contrato); só a política de
# repetição, quando ativada, as usa para decidir uma nova tentativa.
ERROS_LOGIN_NOVOS = (
    "tela_desconhecida", "desafio_expirado", "transacao_invalida", "credencial_rejeitada",
    "conta_bloqueada", "codigo_rejeitado", "solicitacao_negada",
)
ERROS_EXECUTOR = (
    "prova_ja_ativa", "preparacao_recusada", "disponibilidade_bloqueia", "navegador_falhou",
    "canvas_indisponivel", "login_falhou", "mfa_herdado_ou_ambiguo", "conta_divergente", "autenticacao_recusada",
    "politica_inesperada", "coleta_falhou", "publicacao_incerta", "prazo_excedido",
    "saida_inesperada", "desconhecido",
) + ERROS_LOGIN_NOVOS
# Atribuídos só pela própria API (ver "Ajustes" do contrato).
ERROS_API = ("nao_atribuida", "lease_expirado", "sem_heartbeat", "reinicio_executor", "pausa_manual")
ERROS = ERROS_EXECUTOR + ERROS_API
ERROS_INTERVENCAO = ("mfa_herdado_ou_ambiguo", "conta_divergente", "autenticacao_recusada", "politica_inesperada",
                     "credencial_rejeitada", "conta_bloqueada", "codigo_rejeitado", "solicitacao_negada")
ERROS_LOGIN = ("login_falhou", "tela_desconhecida", "desafio_expirado", "transacao_invalida") + ERROS_INTERVENCAO
MOTIVOS_INTERROMPIDA = ("reinicio_executor", "prazo_excedido")

LOGIN = ("ok", "falhou", "nao_executado")
COLETA = ("ok", "falhou", "nao_executada")
PUBLICACAO = ("ok", "incerto", "divergente", "incompativel", "nao_publicada", "nao_executada")
PUBLICACAO_INCERTA = ("incerto", "divergente", "incompativel")
VINCULOS = ("publicacao", "sonda_da_publicacao", "substituida", "indeterminado")
CAMPOS_MODULO = ("coleta", "http", "publicacao", "vinculo", "sessao_validada")

RESULTADOS = ("completo", "parcial", "falha", "cancelada")
SITUACOES = ("nao_solicitado", "ok", "falhou", "incerto", "pendente", "nao_executado")
# Por que um módulo solicitado não foi executado (situacao=nao_executado).
MOTIVOS_NAO_EXECUTADO = ("falha_anterior", "falha_antes_da_coleta")

ESTADOS_STATUS = ("desativada", "aguardando_agenda", "monitorando", "em_execucao", "concluida", "bloqueada", "falhou")
PROXIMAS_ACOES = ("nenhuma", "aguardar", "revisar_e_liberar", "intervencao_humana", "renovacao_manual")
BLOQUEIO_MOTIVOS = ("falha_login", "falha_execucao", "resultado_incerto", "execucao_interrompida",
                    "cancelamentos_repetidos", "nao_executado", "orcamento_esgotado")

# Evidência opcional do executor em ``concluir``. Ausente (executor antigo) = desconhecido.
CREDENCIAL_NA_ETAPA = ("nao", "sim", "desconhecido")
# Etapa a que ``credencial_na_etapa`` se refere. Sem etapa conhecida, nada repete.
ETAPAS_EVIDENCIA = ("login_local", "login_remoto", "desconhecida")

# Política de repetição (desligada por padrão; liga com SIAA_RENOVACAO_REPETICAO=1).
REPETICAO_ENV = "SIAA_RENOVACAO_REPETICAO"
LIMITE_EXECUCOES_AUTOMATICAS = 3      # por episódio = por contexto de login compartilhado
ESPERAS_REPETICAO_S = (300, 900)      # depois da 1ª e da 2ª execução (a partir do fim)
LIMITE_COLETA_302 = 1                 # repetições por coleta 302 depois de login ok
LIMITE_TOTP = 1                       # repetições por código rejeitado
TOTP_REPETICAO_HABILITADA = False     # sem verificação confiável de relógio e código novo
# Só repetem com evidência de que nenhuma credencial saiu na etapa afetada.
REPETIVEIS_SEM_CREDENCIAL = ("tela_desconhecida", "desafio_expirado", "transacao_invalida",
                             "canvas_indisponivel", "navegador_falhou")
LIBERACOES_MAX = 20

# Falha técnica de coleta depois de login certo (desligada por padrão; só vale com a repetição ligada).
# Usa o orçamento e as esperas que já existem: nenhum limite de autenticação muda. O mesmo módulo
# falhando duas vezes encerra, porque repetir sem progresso não ajuda.
REPETICAO_TECNICA_ENV = "SIAA_RENOVACAO_REPETICAO_TECNICA"
LIMITE_COLETA_TECNICA = 2
# P1, prioridade do Acadêmico (desligada por padrão; só vale com a repetição ligada). Restringe, nunca
# amplia: o orçamento do episódio, as esperas e os limites de autenticação continuam os mesmos.
# Execução automática SEM o Acadêmico: no máximo LIMITE_SO_SECUNDARIO por episódio e nunca a última
# unidade do orçamento (reservada a execuções que incluam o Acadêmico).
PRIORIDADE_ENV = "SIAA_RENOVACAO_PRIORIDADE_ACADEMICO"
MODULO_PRIORITARIO = "academico"
LIMITE_SO_SECUNDARIO = 1

# Classificação técnica do recurso (26/12/2026; desligada por padrão; só vale com a repetição ligada).
# Uma falha do Windows App DEPOIS do login local comprovadamente concluído e ANTES de qualquer
# credencial do recurso (desconexão, canvas indisponível, VM inicializando, conexão parada) não é
# autenticação recusada nem incerta. Com a opção ligada, a atribuição oferece ``classificacao_tecnica``
# e só essas execuções podem relatar ``autenticacao_local``/``falha_tecnica`` na evidência. A classe
# ``tecnica_recurso`` repete uma vez por episódio, dentro do orçamento e das esperas de sempre: nenhum
# limite de autenticação ou de tentativa muda. Recusas, incertezas, prazo duro e falha de login com
# credencial do recurso ou do remoto continuam bloqueando como antes.
CLASSIFICACAO_TECNICA_ENV = "SIAA_RENOVACAO_CLASSIFICACAO_TECNICA"
FALHAS_TECNICAS = ("desconectado", "canvas_indisponivel", "vm_inicializando", "conectando")
ERROS_TECNICOS_RECURSO = ("canvas_indisponivel", "prazo_excedido")
LIMITE_TECNICA_RECURSO = 1
# Proteção contra desconexão persistente (desligada por padrão): com a opção, o episódio que já foi
# reavaliado numa abertura (a véspera falhou) não repete ``tecnica_recurso`` no mesmo dia. O primeiro
# dia continua com a repetição que recupera a falha transitória. Só diminui execuções.
TECNICA_UMA_POR_DIA_ENV = "SIAA_RENOVACAO_TECNICA_UMA_POR_DIA"


def prazos_c_ativos() -> bool:
    return os.environ.get(PRAZOS_C_ENV, "").strip() == "1"


def _prazo_da_execucao(ex: dict) -> int:
    prazo = ex.get("_prazo_s")
    return prazo if prazo in (PRAZO_S, PRAZO_C_S) and type(prazo) is int else PRAZO_S


def extensao_vm_ativa() -> bool:
    return os.environ.get(EXTENSAO_VM_ENV, "").strip() == "1"


def _oferta_extensao(ex: dict) -> bool:
    """A F depende da C NEGOCIADA na própria execução: só há oferta com ``_extensao_max_s`` E prazo
    660 gravados. Extensão gravada numa execução de perfil A (estado editado ou versão anterior) é
    ignorada: sem oferta, sem campo no progresso, sem tempo a mais. Não fica ilegível por isso."""
    return "_extensao_max_s" in ex and _prazo_da_execucao(ex) == PRAZO_C_S


def _extensao_da_execucao(ex: dict) -> int:
    """Total confirmado (0 sem oferta). Só cresce; limitado ao teto gravado na execução."""
    if not _oferta_extensao(ex):
        return 0
    return min(ex.get("_extensao_s") or 0, ex["_extensao_max_s"])


def repeticao_ativa() -> bool:
    return os.environ.get(REPETICAO_ENV, "").strip() == "1"


def repeticao_tecnica_ativa() -> bool:
    return repeticao_ativa() and os.environ.get(REPETICAO_TECNICA_ENV, "").strip() == "1"
def classificacao_tecnica_ativa() -> bool:
    return repeticao_ativa() and os.environ.get(CLASSIFICACAO_TECNICA_ENV, "").strip() == "1"


def tecnica_uma_por_dia() -> bool:
    return os.environ.get(TECNICA_UMA_POR_DIA_ENV, "").strip() == "1"


def prioridade_ativa() -> bool:
    return repeticao_ativa() and os.environ.get(PRIORIDADE_ENV, "").strip() == "1"


def _reserva_prioritario(ep: dict, alvo: list[str]) -> str | None:
    """P1: motivo para recusar uma execução automática sem o Acadêmico, ou None."""
    if not prioridade_ativa() or not alvo or MODULO_PRIORITARIO in alvo or MODULO_PRIORITARIO not in modulos_ativos():
        return None
    orc = ep["orcamento"]
    if orc.get("so_secundario", 0) >= LIMITE_SO_SECUNDARIO:
        return "limite_sem_academico"
    if orc["execucoes"] >= orc["limite"] - 1:
        return "reserva_academico"
    return None


def _orcamento_vazio() -> dict:
    return {"limite": LIMITE_EXECUCOES_AUTOMATICAS, "execucoes": 0, "coleta_302": 0, "totp": 0,
            "proxima_em": None, "ultima_falha": None, "liberacoes": [], "so_secundario": 0}
ETAPA_AUTENTICADO = ETAPAS.index("autenticado")

_EXEC_ID_RE = re.compile(r"^rn-[0-9a-f]{32}$")
_EP_ID_RE = re.compile(r"^ep-[0-9a-f]{16}$")
_PEDIDO_RE = re.compile(r"^[0-9a-f]{32}$")
_EXECUTOR_RE = re.compile(r"^[0-9a-f]{8,64}$")

_THREAD_LOCK = threading.RLock()


class Recusa(Exception):
    """Resposta de erro pronta: ``http`` e corpo JSON só com campos de lista fixa."""

    def __init__(self, http: int, erro: str, **extra) -> None:
        super().__init__(erro)
        self.http = http
        self.corpo = {"error": erro, **extra}


def agora_utc() -> datetime:
    return conexao.agora_utc()


iso = conexao.iso
parse_iso = conexao.parse_iso


def _agora(agora: datetime | None) -> datetime:
    return (agora or agora_utc()).astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Arquivos, trava e gravação atômica
# ---------------------------------------------------------------------------

def _dir() -> Path:
    return session_store.COOKIES_DIR


def estado_path() -> Path:
    return _dir() / "renovacao_estado.json"


def execucoes_path() -> Path:
    return _dir() / "renovacao_execucoes.jsonl"


@contextmanager
def _renovacao_lock():
    """Trava entre processos e entre threads (mesmo padrão de ``conexao``)."""
    with _THREAD_LOCK:
        path = _dir() / ".renovacao.lock"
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


# ---------------------------------------------------------------------------
# Estado persistido
# ---------------------------------------------------------------------------

def config_padrao() -> dict:
    return {"ativa": False, "suspensa": False, "versao": 0, "atualizada_em": None}


def estado_padrao() -> dict:
    return {
        "config": config_padrao(),
        "episodio": None,
        "execucao_atual": None,
        "ultima_execucao": None,
        "ultima_renovacao_ok": None,
        "executor": {"visto_em": None, "trava_livre": None},
        "corte_evidencia": None,   # evidência com em <= corte não abre episódio
        "pedidos": {},             # pedido_id -> execucao_id (idempotência do manual)
        "episodio_encerrado": None,  # resumo do último episódio fechado (contadores preservados)
    }


def _iso_ou_none(valor) -> bool:
    return valor is None or parse_iso(valor) is not None


def _checar(cond: bool) -> None:
    if not cond:
        raise ValueError("estado")


def _validar_execucao(ex) -> None:
    _checar(isinstance(ex, dict))
    _checar(isinstance(ex.get("id"), str) and bool(_EXEC_ID_RE.match(ex["id"])))
    _checar(ex.get("tipo") in TIPOS and ex.get("estado") in ESTADOS_EXECUCAO)
    _checar(parse_iso(ex.get("criada_em")) is not None)
    for chave in ("inicio", "fim", "_atribuida_em", "_heartbeat_em"):
        _checar(_iso_ou_none(ex.get(chave)))
    g = ex.get("gatilho")
    _checar(isinstance(g, dict) and g.get("motivo") in ("sessao_expirada", "manual"))
    _checar(isinstance(g.get("modulos"), list) and all(m in MODULOS_POSSIVEIS for m in g["modulos"]))
    _checar(type(ex.get("janela_fechou_durante")) is bool and type(ex.get("credenciais_enviadas")) is bool)
    _checar(ex.get("login") in LOGIN and (ex.get("erro") is None or ex.get("erro") in ERROS))
    _checar(isinstance(ex.get("modulos"), dict) and set(session_store.MODULOS_AUTOMATICOS) <= set(ex["modulos"]) <= set(MODULOS_POSSIVEIS))
    _checar(ex.get("episodio_id") is None or bool(_EP_ID_RE.match(str(ex.get("episodio_id")))))
    _checar(ex.get("proxima_acao") in PROXIMAS_ACOES)
    _checar(ex.get("_etapa_max") is None or (type(ex.get("_etapa_max")) is int and 0 <= ex["_etapa_max"] < len(ETAPAS)))
    vistas = ex.get("etapas_vistas") if ex.get("_vistas") is None else ex["_vistas"]
    _checar(vistas is None or (isinstance(vistas, list) and all(e in ETAPAS for e in vistas)))
    _checar(ex.get("_prazo_s") is None or (type(ex.get("_prazo_s")) is int and ex["_prazo_s"] in (PRAZO_S, PRAZO_C_S)))
    _checar(("_extensao_max_s" in ex) == ("_extensao_s" in ex))
    if "_extensao_max_s" in ex:
        _checar(type(ex["_extensao_max_s"]) is int and 0 < ex["_extensao_max_s"] <= EXTENSAO_MAX_S)
        _checar(type(ex["_extensao_s"]) is int and 0 <= ex["_extensao_s"] <= ex["_extensao_max_s"])
    sol = ex.get("modulos_solicitados")
    _checar(sol is None or (isinstance(sol, list) and sol and all(m in MODULOS_POSSIVEIS for m in sol)
                            and len(set(sol)) == len(sol)))
    _checar(ex.get("resultado") is None or ex.get("resultado") in RESULTADOS)
    ev = ex.get("evidencia")
    _checar(ev is None or (isinstance(ev, dict) and ev.get("credencial_na_etapa") in CREDENCIAL_NA_ETAPA
                           and ev.get("etapa", "desconhecida") in ETAPAS_EVIDENCIA))


def _validar_estado(dados) -> dict:
    """Estrutura completa ou ValueError (arquivo tratado como ilegível)."""
    _checar(isinstance(dados, dict))
    cfg = dados.get("config")
    _checar(isinstance(cfg, dict))
    _checar(type(cfg.get("ativa")) is bool and type(cfg.get("suspensa")) is bool)
    _checar(type(cfg.get("versao")) is int and cfg["versao"] >= 0 and _iso_ou_none(cfg.get("atualizada_em")))
    ep = dados.get("episodio")
    if ep is not None:
        _checar(isinstance(ep, dict) and bool(_EP_ID_RE.match(str(ep.get("id")))))
        _checar(parse_iso(ep.get("desde")) is not None and ep.get("motivo") == "sessao_expirada")
        _checar(isinstance(ep.get("modulos"), list) and all(m in MODULOS_POSSIVEIS for m in ep["modulos"]))
        _checar(type(ep.get("tentativas_automaticas")) is int and ep["tentativas_automaticas"] >= 0)
        _checar(type(ep.get("bloqueado")) is bool)
        _checar(ep.get("bloqueio_motivo") is None or ep.get("bloqueio_motivo") in BLOQUEIO_MOTIVOS)
        _checar(_iso_ou_none(ep.get("liberado_em")))
        ep.setdefault("canceladas_automaticas", 0)
        ep.setdefault("ultima_cancelada_em", None)
        _checar(type(ep["canceladas_automaticas"]) is int and ep["canceladas_automaticas"] >= 0)
        _checar(_iso_ou_none(ep["ultima_cancelada_em"]))
        orc = ep.setdefault("orcamento", _orcamento_vazio())
        _checar(isinstance(orc, dict))
        for chave, valor in _orcamento_vazio().items():
            orc.setdefault(chave, valor)
        _checar(all(type(orc[k]) is int and orc[k] >= 0
                    for k in ("limite", "execucoes", "coleta_302", "totp", "so_secundario")))
        _checar(_iso_ou_none(orc["proxima_em"]) and isinstance(orc["liberacoes"], list))
        me = ep.get("modulos_estado")
        if me is not None:
            _checar(isinstance(me, dict) and all(m in MODULOS_POSSIVEIS for m in me))
            for d in me.values():
                _checar(isinstance(d, dict))
                _checar(all(k in d for k in ("tentativas_automaticas", "bloqueado", "bloqueio_motivo",
                                             "resolvido", "resolvido_em", "liberado_em")))
                _checar(type(d.get("tentativas_automaticas")) is int and d["tentativas_automaticas"] >= 0)
                _checar(type(d.get("bloqueado")) is bool and type(d.get("resolvido")) is bool)
                _checar(d.get("bloqueio_motivo") is None or d.get("bloqueio_motivo") in BLOQUEIO_MOTIVOS)
                _checar(_iso_ou_none(d.get("resolvido_em")) and _iso_ou_none(d.get("liberado_em")))
                _checar(_iso_ou_none(d.get("reexpirado_em")))
        _garantir_modulos_estado(ep)
    atual = dados.get("execucao_atual")
    if atual is not None:
        _validar_execucao(atual)
        _checar(atual["estado"] in ESTADOS_ATIVOS)
    ultima = dados.get("ultima_execucao")
    if ultima is not None:
        _validar_execucao(ultima)
        _checar(ultima["estado"] in ESTADOS_FINAIS)
    _checar(_iso_ou_none(dados.get("ultima_renovacao_ok")) and _iso_ou_none(dados.get("corte_evidencia")))
    _checar(dados.get("episodio_encerrado") is None or isinstance(dados.get("episodio_encerrado"), dict))
    exe = dados.get("executor")
    _checar(isinstance(exe, dict) and _iso_ou_none(exe.get("visto_em")))
    _checar(exe.get("trava_livre") is None or type(exe.get("trava_livre")) is bool)
    ped = dados.get("pedidos")
    _checar(isinstance(ped, dict))
    _checar(all(_PEDIDO_RE.match(k) and isinstance(v, str) and _EXEC_ID_RE.match(v) for k, v in ped.items()))
    estado = estado_padrao()
    estado.update({k: dados[k] for k in estado if k in dados})
    return estado


def _ler_estado_unlocked() -> tuple[dict, bool]:
    """(estado, ilegivel). Ausente = padrão (desativada). Ilegível = padrão + flag."""
    path = estado_path()
    if not path.is_file():
        return estado_padrao(), False
    try:
        return _validar_estado(json.loads(path.read_text(encoding="utf-8"))), False
    except (OSError, ValueError, TypeError, AttributeError):
        return estado_padrao(), True


def _gravar_estado(estado: dict) -> None:
    conexao.gravar_json_atomico(estado_path(), estado)


def ler_estado() -> tuple[dict, bool]:
    with _renovacao_lock():
        return _ler_estado_unlocked()


# ---------------------------------------------------------------------------
# Registro das execuções (jsonl)
# ---------------------------------------------------------------------------

def execucao_publica(ex: dict | None) -> dict | None:
    """Sem campos internos. Acrescenta ``modulos_solicitados``, ``resultado`` e ``situacao`` por módulo
    (derivados também para execuções gravadas pela versão anterior)."""
    if ex is None:
        return None
    pub = {k: v for k, v in ex.items() if not k.startswith("_")}
    pub["modulos_solicitados"] = _solicitados(ex)
    pub["resultado"] = _resultado(ex)
    pub["modulos"] = {}
    sol = _solicitados(ex)
    for m in [m for m in MODULOS_POSSIVEIS if m in modulos_ativos() or m in sol or m in ex["modulos"]]:
        situacao = _situacao(ex, m)
        pub["modulos"][m] = {**(ex["modulos"].get(m) or {}), "situacao": situacao,
                             "motivo_situacao": _motivo_nao_executado(ex, m) if situacao == "nao_executado" else None}
    return pub


def _anexar_execucoes(execs: list[dict], agora: datetime) -> None:
    if not execs:
        return
    path = execucoes_path()
    # Este histórico diz se há recusa de credencial em aberto: não pode se perder numa queda.
    conexao.anexar_duravel(path, "".join(
        json.dumps({**execucao_publica(ex), "registrado_em": iso(agora, ms=True),
                    "etapas_vistas": sorted(etapas_vistas(ex), key=ETAPAS.index)}, ensure_ascii=True, sort_keys=True) + "\n"
        for ex in execs))
    try:
        linhas = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(linhas) > EXECUCOES_MAX_LINHAS + 200:
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            os.write(fd, ("\n".join(linhas[-EXECUCOES_MAX_LINHAS:]) + "\n").encode("utf-8"))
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


def _ler_execucoes_registradas() -> dict[str, dict]:
    """Última versão registrada de cada execução (linhas inválidas são ignoradas)."""
    path = execucoes_path()
    if not path.is_file():
        return {}
    try:
        linhas = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    por_id: dict[str, dict] = {}
    for linha in linhas:
        try:
            bruto = json.loads(linha)
            bruto.pop("registrado_em", None)
            if isinstance(bruto.get("modulos"), dict):
                bruto["modulos"] = {m: {k: v for k, v in (d or {}).items() if k != "situacao"}
                                    for m, d in bruto["modulos"].items()}
            _validar_execucao({**bruto, "_atribuida_em": None, "_heartbeat_em": None})
        except (ValueError, TypeError, AttributeError):
            continue
        por_id[bruto["id"]] = bruto
    return por_id


# ---------------------------------------------------------------------------
# Observação do keepalive (só leitura de arquivos locais; nunca o SIAA)
# ---------------------------------------------------------------------------

def observar(agora: datetime) -> dict:
    """Recorte do status da conexão usado pelas regras. Falha -> tudo bloqueia."""
    try:
        st = conexao.status_publico(agora)
        bruto = conexao.ler_status() or {}
        agenda = st["agenda"]
        pausa = st["pausa_manual"]
        # Maior intervalo possível do modo em vigor (fixo: o fixo; aleatório: o máximo).
        intervalo = conexao.espera_maxima_s(st["worker"], agenda) or INTERVALO_PADRAO_S
        sondas = bruto.get("sondas") if isinstance(bruto, dict) and isinstance(bruto.get("sondas"), dict) else {}
        modulos = {}
        for m in modulos_ativos():
            ur = (st["modulos"].get(m) or {}).get("ultimo_resultado") or {}
            sonda = sondas.get(m) if isinstance(sondas.get(m), dict) else {}
            hash_sonda = sonda.get("hash_versao")
            hash_persistido = sonda.get("hash_persistido")
            try:
                hash_atual = session_store.read_module_state(m)[1].get("hash")
            except Exception:
                hash_atual = None
            modulos[m] = {
                "classe": ur.get("classe"),
                "em": parse_iso(ur.get("em")),
                "sonda_em": parse_iso(sonda.get("em")),
                "inicio_ciclo": parse_iso(sonda.get("inicio_ciclo")),
                "hash_sonda": hash_sonda if isinstance(hash_sonda, str) and hash_sonda else None,
                "hash_persistido": hash_persistido if isinstance(hash_persistido, str) and hash_persistido else None,
                "hash_atual": hash_atual or None,
            }
        return {
            "ok": True,
            "agenda_ativa": bool(agenda.get("ativa")),
            "agenda_aberta": bool(agenda.get("aberta_agora")),
            "agenda_ilegivel": bool(agenda.get("ilegivel")),
            "pausa_ativa": bool(pausa.get("ativa")),
            "pausa_ilegivel": bool(pausa.get("ilegivel")),
            "disponibilidade": st["disponibilidade"].get("estado") or "desconhecido",
            "ativo_desde": parse_iso(bruto.get("ativo_desde")) if isinstance(bruto, dict) else None,
            "estado_worker": bruto.get("estado_worker") if isinstance(bruto, dict) else None,
            "intervalo": int(intervalo),
            "modulos": modulos,
        }
    except Exception:
        return {
            "ok": False, "agenda_ativa": False, "agenda_aberta": False, "agenda_ilegivel": True,
            "pausa_ativa": False, "pausa_ilegivel": True, "disponibilidade": "desconhecido",
            "ativo_desde": None, "estado_worker": None, "intervalo": INTERVALO_PADRAO_S,
            "modulos": {m: {"classe": None, "em": None, "sonda_em": None, "inicio_ciclo": None,
                            "hash_sonda": None, "hash_persistido": None, "hash_atual": None}
                       for m in modulos_ativos()},
        }


# ---------------------------------------------------------------------------
# Estado por módulo do episódio (renovação seletiva)
# ---------------------------------------------------------------------------

def _modulo_estado_vazio() -> dict:
    return {"tentativas_automaticas": 0, "bloqueado": False, "bloqueio_motivo": None,
            "resolvido": False, "resolvido_em": None, "liberado_em": None,
            "repetir": False, "recuperacao_vista_em": None, "recuperacao_hash": None}


def _garantir_modulos_estado(ep: dict) -> None:
    """Episódio gravado pela versão anterior (sem ``modulos_estado``): herda os valores do episódio."""
    me = ep.get("modulos_estado")
    if not isinstance(me, dict):
        me = {}
        for m in ep.get("modulos") or []:
            d = _modulo_estado_vazio()
            d["tentativas_automaticas"] = int(ep.get("tentativas_automaticas") or 0)
            d["bloqueado"] = bool(ep.get("bloqueado"))
            d["bloqueio_motivo"] = ep.get("bloqueio_motivo") if ep.get("bloqueado") else None
            d["liberado_em"] = ep.get("liberado_em")
            me[m] = d
        ep["modulos_estado"] = me
    for m in ep.get("modulos") or []:
        me.setdefault(m, _modulo_estado_vazio())
    for d in me.values():
        d.setdefault("repetir", False)
        d.setdefault("recuperacao_vista_em", None)
        d.setdefault("recuperacao_hash", None)
    _derivar_episodio(ep)


def _derivar_episodio(ep: dict) -> None:
    """Campos antigos do episódio a partir do estado por módulo (compatibilidade)."""
    me = ep["modulos_estado"]
    ep["modulos"] = sorted(set(ep.get("modulos") or []) | set(me))
    ep["tentativas_automaticas"] = max([d["tentativas_automaticas"] for d in me.values()], default=0)
    bloqueados = [m for m in modulos_ativos() if m in me and me[m]["bloqueado"]]
    ep["bloqueado"] = bool(bloqueados)
    ep["bloqueio_motivo"] = me[bloqueados[0]]["bloqueio_motivo"] if bloqueados else None


def _solicitados(ex: dict) -> list[str]:
    """Execução antiga (sem ``modulos_solicitados``) atingia os dois módulos."""
    sol = ex.get("modulos_solicitados")
    if isinstance(sol, list) and sol:
        # A lista gravada vale mesmo que a configuração tenha mudado depois.
        return [m for m in MODULOS_POSSIVEIS if m in sol]
    return list(session_store.MODULOS_AUTOMATICOS)


def _modulo_ok(dados: dict) -> bool:
    return dados.get("publicacao") == "ok" and dados.get("sessao_validada") is True


def _situacao(ex: dict, m: str) -> str:
    if m not in _solicitados(ex):
        return "nao_solicitado"
    if ex["estado"] in ESTADOS_ATIVOS or ex["estado"] == "cancelada":
        return "pendente"
    dados = ex["modulos"].get(m) or {}
    if _modulo_ok(dados):
        return "ok"
    if dados.get("publicacao") in PUBLICACAO_INCERTA:
        return "incerto"
    if _nao_tentado(dados):
        if ex["estado"] == "interrompida":
            # Interrompida não traz dados por módulo e a publicação é imediata: o módulo pode
            # ter sido publicado antes da interrupção. Não afirmar "não executado".
            return "incerto"
        # Solicitado, mas a execução parou antes de chegar a ele: não é falha de coleta.
        return "nao_executado"
    return "falhou"


def _nao_tentado(dados: dict) -> bool:
    return dados.get("coleta", "nao_executada") == "nao_executada" and \
        dados.get("publicacao", "nao_executada") == "nao_executada"


def _motivo_nao_executado(ex: dict, m: str) -> str:
    """``falha_anterior``: outro módulo pedido foi tentado e a execução parou nele;
    ``falha_antes_da_coleta``: parou antes de qualquer coleta (login, navegador, prazo...)."""
    outros = [o for o in _solicitados(ex) if o != m]
    if any(not _nao_tentado(ex["modulos"].get(o) or {}) for o in outros):
        return "falha_anterior"
    return "falha_antes_da_coleta"


def _resultado(ex: dict) -> str | None:
    estado = ex["estado"]
    if estado in ESTADOS_ATIVOS:
        return None
    if estado == "concluida":
        return "completo"
    if estado == "cancelada":
        return "cancelada"
    if any(_modulo_ok(ex["modulos"].get(m) or {}) for m in _solicitados(ex)):
        return "parcial"
    return "falha"


def _episodio_id(desde: datetime) -> str:
    return "ep-" + hashlib.sha256(iso(desde, ms=True).encode("ascii")).hexdigest()[:16]


def _evidencia_valida(d: dict, estado: dict, agora: datetime) -> bool:
    """``sessao_expirada`` amarrada à versão ATUAL do cookie e a um ciclo iniciado depois do corte.

    O keepalive grava (só no status interno) o hash da versão sondada e o início
    do ciclo. Um ciclo em voo durante uma publicação/re-semeadura sondou a versão
    antiga: o hash não confere e a evidência é recusada. ``em`` no futuro
    (relógio voltou / keepalive parado) também é recusado.
    """
    em = d.get("em")
    if d.get("classe") != "sessao_expirada" or em is None:
        return False
    if (em - agora).total_seconds() > FUTURO_MAX_S:
        return False
    if d.get("sonda_em") is None or d["sonda_em"] != em:
        return False
    if not d.get("hash_sonda") or d["hash_sonda"] != d.get("hash_atual"):
        return False
    inicio = d.get("inicio_ciclo")
    corte = parse_iso(estado.get("corte_evidencia"))
    if inicio is None or (corte is not None and inicio <= corte):
        return False
    return True


def _modulo_fresco(m: str, obs: dict, agora: datetime, ep: dict, estado: dict) -> bool:
    """Evidência válida do módulo, fresca, depois da abertura e do início do episódio."""
    ativo_desde = obs["ativo_desde"]
    if ativo_desde is None or obs["estado_worker"] != "ativo":
        return False
    d = obs["modulos"].get(m) or {}
    if not _evidencia_valida(d, estado, agora):
        return False
    em = d["em"]
    if em < ativo_desde or em < parse_iso(ep["desde"]):
        return False
    return (agora - em).total_seconds() <= 2 * obs["intervalo"] + FRESCOR_FOLGA_S


def _evidencia_fresca(obs: dict, agora: datetime, ep: dict, estado: dict) -> bool:
    """Algum módulo com evidência válida, fresca, depois da abertura e do início do episódio."""
    return any(_modulo_fresco(m, obs, agora, ep, estado) for m in modulos_ativos())


def _alvos_automatica(estado: dict, obs: dict, agora: datetime) -> list[str]:
    """Módulos que uma execução automática atingiria agora (sem checar config/agenda/pausa)."""
    ep = estado.get("episodio")
    if ep is None:
        return []
    me = ep["modulos_estado"]
    if repeticao_ativa():
        return _alvos_politica(estado, obs, agora, ep)
    return [m for m in modulos_ativos() if m in me and not me[m]["resolvido"] and not me[m]["bloqueado"]
            and me[m]["tentativas_automaticas"] == 0 and _modulo_fresco(m, obs, agora, ep, estado)]


def _alvos_politica(estado: dict, obs: dict, agora: datetime, ep: dict, reserva: bool = True) -> list[str]:
    """Política ativa: orçamento por episódio (login compartilhado), espera e conferência fresca.

    Módulo que entra depois no episódio não ganha orçamento próprio: usa o do episódio. A
    conferência é uma sonda de sessão expirada feita depois da hora prevista da repetição.
    """
    me = ep["modulos_estado"]
    orc = ep["orcamento"]
    if orc["execucoes"] >= orc["limite"]:
        return []
    proxima = parse_iso(orc["proxima_em"])
    if proxima is not None and agora < proxima:
        return []
    saida = []
    for m in modulos_ativos():
        d = me.get(m)
        if d is None or d["resolvido"] or d["bloqueado"] or d.get("recuperacao_vista_em"):
            continue
        if d["tentativas_automaticas"] > 0 and not d.get("repetir"):
            continue
        if not _modulo_fresco(m, obs, agora, ep, estado):
            continue
        if proxima is not None and obs["modulos"][m]["em"] < proxima:
            continue
        saida.append(m)
    if reserva and _reserva_prioritario(ep, saida):
        return []
    return saida


def _alvos_liberar(ep: dict) -> list[str]:
    """Bloqueados e pendentes com a tentativa automática já consumida (ex.: reexpirado depois de
    resolvido). Liberar dá exatamente uma tentativa a cada um."""
    me = ep["modulos_estado"]
    return [m for m in modulos_ativos() if m in me and not me[m]["resolvido"]
            and (me[m]["bloqueado"] or me[m]["tentativas_automaticas"] > 0)]


def alvos(estado: dict, obs: dict, agora: datetime) -> dict:
    ep = estado.get("episodio")
    if ep is None:
        renovar, liberar_ = list(modulos_ativos()), []
    else:
        me = ep["modulos_estado"]
        renovar = [m for m in modulos_ativos() if m in me and not me[m]["resolvido"]] or list(modulos_ativos())
        # Com execução em andamento "Liberar" é recusado (409): não é oferecido.
        liberar_ = [] if estado.get("execucao_atual") is not None else _alvos_liberar(ep)
    ok, _motivo = _elegivel_automatica(estado, obs, agora)
    return {"renovar_agora": renovar, "liberar": liberar_,
            "automatica": _alvos_automatica(estado, obs, agora) if ok else []}


# ---------------------------------------------------------------------------
# Transições
# ---------------------------------------------------------------------------

def _modulos_vazios(extra=()) -> dict:
    """Módulos atuais da renovação mais os de ``extra`` (os já pedidos por uma execução gravada)."""
    return {
        m: {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
            "sessao_validada": None}
        for m in MODULOS_POSSIVEIS if m in modulos_ativos() or m in extra
    }


def _nova_execucao(tipo: str, modulos: list[str], motivo: str, agora: datetime, episodio_id: str | None) -> dict:
    ex = _nova_execucao_base(tipo, modulos, motivo, agora, episodio_id)
    if classificacao_tecnica_ativa():
        # Oferta gravada na criação: desligar a opção no meio não a retira desta execução.
        ex["_classificacao_tecnica"] = True
    if prazos_c_ativos():
        ex["_prazo_s"] = PRAZO_C_S  # só com a opção ligada: desligada, a execução é idêntica à anterior
    if extensao_vm_ativa() and ex.get("_prazo_s") == PRAZO_C_S:
        # F só sobre a C efetivamente gravada nesta execução (F ligada sem C = execução como antes).
        ex["_extensao_max_s"] = EXTENSAO_MAX_S
        ex["_extensao_s"] = 0
    return ex


def _nova_execucao_base(tipo: str, modulos: list[str], motivo: str, agora: datetime, episodio_id: str | None) -> dict:
    return {
        "id": "rn-" + secrets.token_hex(16),
        "tipo": tipo,
        "estado": "pendente",
        "gatilho": {"modulos": sorted(modulos), "motivo": motivo},
        "modulos_solicitados": [m for m in modulos_ativos() if m in modulos],
        "resultado": None,
        "criada_em": iso(agora, ms=True),
        "inicio": None,
        "fim": None,
        "duracao_ms": None,
        "ultimo_progresso": None,
        "janela_fechou_durante": False,
        "login": "nao_executado",
        "modulos": _modulos_vazios(),
        "erro": None,
        "proxima_acao": "aguardar",
        "episodio_id": episodio_id,
        "credenciais_enviadas": False,
        "relato_tardio": None,
        "evidencia": None,
        "_executor_id": None,
        "_pedido_id": None,
        "_atribuida_em": None,
        "_heartbeat_em": None,
        "_etapa_max": None,
        "_vistas": [],
    }


def _proxima_acao_execucao(ex: dict) -> str:
    estado = ex["estado"]
    if estado in ESTADOS_ATIVOS:
        return "aguardar"
    if estado in ("concluida", "cancelada"):
        return "nenhuma"
    if estado == "falhou" and ex.get("erro") in ERROS_INTERVENCAO:
        return "intervencao_humana"
    return "revisar_e_liberar"


def _motivo_bloqueio(ex: dict) -> str:
    if ex["estado"] == "incerta":
        return "resultado_incerto"
    if ex["estado"] == "interrompida":
        return "execucao_interrompida"
    erro = ex.get("erro")
    if erro in ERROS_LOGIN:
        return "falha_login"
    if erro:
        # Erro do executor (canvas indisponível, exceção, navegador…), mesmo com o login
        # interrompido no meio: não é falha de autenticação.
        return "falha_execucao"
    return "falha_login" if ex.get("login") == "falhou" else "falha_execucao"


def _ativos_resolvidos(me: dict) -> bool:
    """Todos os módulos ATIVOS do episódio resolvidos (e pelo menos um ativo no episódio).

    Módulo desligado (Inscrições com ``SIAA_RENOVACAO_INSCRICOES=0``) não é observado nem renovado:
    não segura o episódio aberto, e também não é marcado como resolvido (05/12/2026: episódio de
    02/12 aberto com Inscrições bloqueada ficou "orçamento esgotado" depois de Acadêmico e
    Financeiro recuperados).
    """
    ativos = [m for m in modulos_ativos() if m in me]
    return bool(ativos) and all(me[m]["resolvido"] for m in ativos)


def _encerrar_episodio(estado: dict, instante: datetime) -> None:
    ep = estado.get("episodio")
    if ep is not None:
        # Histórico e contadores do episódio fechado, como estavam (nada é zerado nem marcado).
        estado["episodio_encerrado"] = {
            "id": ep.get("id"), "desde": ep.get("desde"), "encerrado_em": iso(instante, ms=True),
            "modulos_estado": json.loads(json.dumps(ep.get("modulos_estado") or {})),
            "orcamento": json.loads(json.dumps(ep.get("orcamento") or {})),
            "canceladas_automaticas": ep.get("canceladas_automaticas", 0),
            "fora_do_escopo": sorted(m for m, d in (ep.get("modulos_estado") or {}).items()
                                     if m not in modulos_ativos() and not d.get("resolvido")),
        }
    estado["episodio"] = None
    corte = parse_iso(estado.get("corte_evidencia"))
    if corte is None or instante > corte:
        estado["corte_evidencia"] = iso(instante, ms=True)


def _atribuir(ex: dict, executor_id: str, agora: datetime) -> None:
    ex["estado"] = "atribuida"
    ex["inicio"] = iso(agora, ms=True)
    ex["_executor_id"] = executor_id
    ex["_atribuida_em"] = iso(agora, ms=True)
    ex["proxima_acao"] = "aguardar"


def _finalizar(estado: dict, ex: dict, novo: str, erro: str | None, agora: datetime,
               duracao_ms: int | None = None) -> None:
    ex["estado"] = novo
    ex["erro"] = erro
    ex["fim"] = iso(agora, ms=True)
    if duracao_ms is not None:
        ex["duracao_ms"] = duracao_ms
    else:
        base = parse_iso(ex.get("inicio")) or parse_iso(ex["criada_em"])
        ex["duracao_ms"] = max(0, int((agora - base).total_seconds() * 1000))
    ex["proxima_acao"] = _proxima_acao_execucao(ex)
    ex["resultado"] = _resultado(ex)
    estado["execucao_atual"] = None
    estado["ultima_execucao"] = ex
    ep = estado.get("episodio")
    solicitados = _solicitados(ex)
    if ep is not None and novo != "cancelada":
        # Por módulo: só os solicitados mudam. Publicação confirmada e validada resolve o
        # módulo (nunca é desfeita); o que falhou ou ficou incerto é bloqueado sozinho.
        me = ep["modulos_estado"]
        reservas: dict = {}
        for m in solicitados:
            if m not in me:
                continue
            dados = ex["modulos"].get(m) or {}
            if _modulo_ok(dados):
                me[m].update(resolvido=True, resolvido_em=iso(agora, ms=True), bloqueado=False, bloqueio_motivo=None,
                             reexpirado_em=None)
            elif novo in ESTADOS_BLOQUEIAM and _repetir_modulo(ep, ex, m, dados, agora, reservas):
                pass  # fica pendente, sem bloqueio, aguardando a repetição prevista no orçamento
            elif novo in ESTADOS_BLOQUEIAM:
                motivo = "resultado_incerto" if dados.get("publicacao") in PUBLICACAO_INCERTA else _motivo_bloqueio(ex)
                if reservas.get("sem_orcamento") and _classe_repeticao(ex, dados) is not None:
                    motivo = "orcamento_esgotado"
                if (motivo != "resultado_incerto" and ex["estado"] != "interrompida" and _nao_tentado(dados)
                        and _motivo_nao_executado(ex, m) == "falha_anterior"):
                    # Bloqueio conservador de um módulo que nem foi tentado (a execução parou no
                    # anterior): o motivo diz isso, não "falha de coleta".
                    motivo = "nao_executado"
                if motivo == "resultado_incerto" and ex["estado"] == "interrompida":
                    motivo = "execucao_interrompida"
                me[m].update(bloqueado=True, bloqueio_motivo=motivo)
        if ex["tipo"] == "automatica" and ex.get("episodio_id") == ep["id"]:
            # Qualquer execução automática seguinte do episódio (repetição ou reexpiração) espera
            # 5 min depois da 1ª e 15 min depois da 2ª, contados do fim desta.
            orc = ep["orcamento"]
            espera = ESPERAS_REPETICAO_S[min(max(orc["execucoes"] - 1, 0), len(ESPERAS_REPETICAO_S) - 1)]
            orc["proxima_em"] = iso(agora + timedelta(seconds=espera), ms=True)
        _derivar_episodio(ep)
    elif novo == "cancelada" and ep is not None and ex["tipo"] == "automatica" and ex.get("episodio_id") == ep["id"]:
        # Devolve a tentativa dos solicitados, com teto e espera por episódio: availability
        # transitória ou trava ocupada não podem gerar atribuições automáticas sem fim.
        me = ep["modulos_estado"]
        for m in solicitados:
            if m in me:
                me[m]["tentativas_automaticas"] = max(0, me[m]["tentativas_automaticas"] - 1)
        ep["canceladas_automaticas"] = ep.get("canceladas_automaticas", 0) + 1
        ep["ultima_cancelada_em"] = iso(agora, ms=True)
        if ep["canceladas_automaticas"] >= CANCELADAS_MAX:
            for d in me.values():
                if not d["resolvido"] and not d["bloqueado"]:
                    d.update(bloqueado=True, bloqueio_motivo="cancelamentos_repetidos")
        _derivar_episodio(ep)
    if ex["resultado"] == "completo":
        estado["ultima_renovacao_ok"] = ex["fim"]
    ep = estado.get("episodio")
    if ep is not None and _ativos_resolvidos(ep["modulos_estado"]):
        _encerrar_episodio(estado, agora)
    elif ep is None and novo == "concluida":
        _encerrar_episodio(estado, agora)


def _falha_tecnica_de_coleta(ex: dict, dados: dict) -> bool:
    """A coleta parou por motivo técnico com o login já certo: a credencial foi aceita ou nem precisou
    sair. Fica de fora tudo que envolve resposta HTTP (302 tem regra própria), publicação ou coleta boa.
    Módulo não executado só acompanha outro que falhou assim; depois de 302 ou 500, não."""
    if ex.get("erro") != "coleta_falhou" or ex.get("login") != "ok":
        return False
    return (dados.get("http") is None and dados.get("publicacao", "nao_executada") == "nao_executada"
            and (dados.get("coleta") == "falhou" or (
                dados.get("coleta") == "nao_executada" and any(
                    m.get("coleta") == "falhou" and m.get("http") is None
                    and m.get("publicacao") == "nao_executada"
                    for m in ex["modulos"].values()))))


def _assinatura_tecnica(ex: dict) -> str:
    """Módulo(s) em que a coleta parou. A etapa relatada fica de fora: varia entre "coleta" e
    "finalizando" na mesma falha e abriria uma repetição a mais."""
    falhos = [m for m in _solicitados(ex) if (ex["modulos"].get(m) or {}).get("coleta") == "falhou"]
    return "+".join(falhos) or "antes_da_coleta"


def etapas_vistas(ex: dict) -> set[str]:
    """Todas as etapas informadas nesta execução, em qualquer ordem. A última não basta: ``finalizando`` e
    ``credenciais_enviadas`` sobrescrevem ``login_remoto``. Registro antigo só tem a última."""
    vistas = ex.get("etapas_vistas") if ex.get("_vistas") is None else ex["_vistas"]
    return {e for e in [*(vistas or []), (ex.get("ultimo_progresso") or {}).get("etapa")] if e in ETAPAS}


def autenticou(ex: dict) -> bool:
    """Login aceito, segundo o próprio executor. ``finalizando`` não prova nada: o executor o envia antes de
    qualquer relato final, com ou sem login."""
    return ex.get("login") == "ok" or any(
        ETAPA_AUTENTICADO <= ETAPAS.index(e) < ETAPAS.index("finalizando") for e in etapas_vistas(ex))


def chegou_ao_remoto(ex: dict) -> bool:
    return "login_remoto" in etapas_vistas(ex) or autenticou(ex)


def _tecnica_coerente(ex: dict, ev: dict) -> bool:
    """O relato técnico só vale se o resto dele concorda: login não concluído, credencial local enviada,
    login remoto nunca alcançado e nenhum módulo executado. Contradição nunca repete."""
    return (ex.get("login") == "falhou" and ex.get("credenciais_enviadas") is True
            and ev.get("credencial_na_etapa") == "sim"
            and not chegou_ao_remoto(ex)
            and all((ex["modulos"].get(m) or {}).get(c, "nao_executada") == "nao_executada"
                    for m in _solicitados(ex) for c in ("coleta", "publicacao")))


def _classe_repeticao(ex: dict, dados: dict) -> str | None:
    """Classe que permite repetir (política ativa), ou None. Sem presumir: erro genérico, resultado
    incerto, interrupção, recusa explícita e falta de evidência nunca repetem."""
    if ex.get("estado") != "falhou" or ex.get("tipo") != "automatica":
        return None
    erro = ex.get("erro")
    ev = ex.get("evidencia") or {}
    if (erro in ERROS_TECNICOS_RECURSO and ex.get("_classificacao_tecnica") is True
            and classificacao_tecnica_ativa() and ev.get("etapa") == "login_local"
            and ev.get("autenticacao_local") == "concluida" and ev.get("falha_tecnica") in FALHAS_TECNICAS):
        return "tecnica_recurso" if _tecnica_coerente(ex, ev) else None
    if erro in REPETIVEIS_SEM_CREDENCIAL:
        # Só com evidência explícita de que nenhuma credencial saiu na etapa afetada, e com a
        # etapa identificada. Sem etapa, ou com dúvida sobre o envio, não repete.
        etapa_ok = ev.get("etapa") in ("login_local", "login_remoto")
        # ``login_local`` é a primeira etapa: "nao" com credencial enviada na execução é contraditório
        # (recusa depois do reinício da transação expirada) e não repete.
        contraditorio = ev.get("etapa") == "login_local" and ex.get("credenciais_enviadas")
        return "transitorio" if etapa_ok and ev.get("credencial_na_etapa") == "nao" and not contraditorio else None
    if (erro == "coleta_falhou" and ex.get("login") == "ok" and dados.get("coleta") == "falhou"
            and dados.get("http") == 302):
        return "coleta_302"
    if repeticao_tecnica_ativa() and _falha_tecnica_de_coleta(ex, dados):
        return "coleta_tecnica"
    if (erro == "codigo_rejeitado" and TOTP_REPETICAO_HABILITADA and ev.get("relogio_verificado") is True
            and ev.get("codigo_novo") is True):
        return "totp"
    return None


def _repetir_modulo(ep: dict, ex: dict, m: str, dados: dict, agora: datetime, reservas: dict) -> bool:
    """Marca o módulo para repetição se a política e o orçamento permitem. Reserva os limites
    específicos uma vez por execução (login compartilhado)."""
    if not repeticao_ativa() or ex.get("episodio_id") != ep["id"]:
        return False
    classe = _classe_repeticao(ex, dados)
    if classe is None:
        return False
    if classe == "tecnica_recurso" and ep.get("reavaliado") and tecnica_uma_por_dia():
        return False
    orc = ep["orcamento"]
    limites = {"coleta_302": LIMITE_COLETA_302, "totp": LIMITE_TOTP, "tecnica_recurso": LIMITE_TECNICA_RECURSO}
    if orc["execucoes"] >= orc["limite"]:
        reservas["sem_orcamento"] = True
        return False
    if classe in limites and classe not in reservas:
        if orc.get(classe, 0) >= limites[classe]:
            reservas["sem_orcamento"] = True
            return False
        orc[classe] = orc.get(classe, 0) + 1
        reservas[classe] = True
    if classe == "coleta_tecnica" and classe not in reservas:
        vistas, atual = orc.get("falhas_tecnicas") or [], _assinatura_tecnica(ex)
        if atual in vistas or len(vistas) >= LIMITE_COLETA_TECNICA:
            return False  # sem progresso: fica o bloqueio de sempre (falha_execucao)
        orc["falhas_tecnicas"] = vistas + [atual]
        reservas[classe] = True
    orc["ultima_falha"] = ex.get("erro")
    ep["modulos_estado"][m].update(repetir=True, bloqueado=False, bloqueio_motivo=None)
    return True


def _confirmar_recuperacoes(estado: dict, obs: dict, agora: datetime) -> None:
    """Política ativa: 200 autenticado (mesmo hash ou não) suspende a renovação do módulo e só fecha
    depois de uma segunda sonda autenticada, de ciclo posterior, na mesma linhagem persistida.

    Cada sonda autenticada traz a versão que testou (``hash_sonda``) e a que gravou depois da
    rotação dos cookies (``hash_persistido``, do commit CAS). Ela só vale se a versão gravada for a
    atual: uma publicação (ou outra escrita) depois dela invalida a evidência. A segunda sonda
    confirma só se testou exatamente a versão gravada pela primeira. Sem ``hash_persistido``
    (keepalive anterior), a versão gravada é a testada, como antes: sem rotação, a regra é a mesma.
    30/11/2026: com o TS01 rotacionando a cada 200, a comparação testada == atual nunca valia e
    nenhum episódio fechava por reconciliação.

    Vale também para módulo bloqueado por resultado incerto (reconciliação): sem repetir, só a
    evidência da versão gravada e da sonda autenticada resolve.
    """
    ep = estado.get("episodio")
    if ep is None or estado.get("execucao_atual") is not None:
        return
    desde = parse_iso(ep["desde"])
    me = ep["modulos_estado"]
    for m, d in me.items():
        if d["resolvido"]:
            continue
        o = obs["modulos"].get(m) or {}
        if o.get("classe") == "sessao_expirada" and _evidencia_valida(o, estado, agora):
            vista = parse_iso(d.get("recuperacao_vista_em"))
            if vista is not None and o.get("inicio_ciclo") and o["inicio_ciclo"] > vista:
                d.update(recuperacao_vista_em=None, recuperacao_hash=None)
            continue
        persistido = o.get("hash_persistido") or o.get("hash_sonda")
        autenticada = (
            o.get("classe") == "disponivel" and o.get("em") is not None and o["em"] > desde
            and o.get("sonda_em") == o.get("em") and o.get("hash_sonda") and persistido
            and persistido == o.get("hash_atual")
            and o.get("inicio_ciclo") is not None and (agora - o["em"]).total_seconds() <= FUTURO_MAX_S + 2 * obs["intervalo"]
        )
        if not autenticada:
            continue
        vista = parse_iso(d.get("recuperacao_vista_em"))
        if vista is not None and o["inicio_ciclo"] <= vista:
            continue  # mesma sonda (ou anterior) já contada: nada muda
        if vista is None or o["hash_sonda"] != d.get("recuperacao_hash"):
            # Primeira evidência, ou a cadeia quebrou (outra versão entrou entre as sondas).
            d.update(recuperacao_vista_em=iso(o["inicio_ciclo"], ms=True), recuperacao_hash=persistido)
        else:
            d.update(resolvido=True, resolvido_em=iso(agora, ms=True), bloqueado=False, bloqueio_motivo=None,
                     repetir=False, recuperacao_vista_em=None, recuperacao_hash=None, reexpirado_em=None)
    _derivar_episodio(ep)
    if _ativos_resolvidos(me):
        _encerrar_episodio(estado, agora)


# Valores que a versão anterior (main f75da78) aceita; usados só no rebaixamento.
_ERROS_ANTERIORES = (
    "prova_ja_ativa", "preparacao_recusada", "disponibilidade_bloqueia", "navegador_falhou",
    "canvas_indisponivel", "login_falhou", "mfa_herdado_ou_ambiguo", "conta_divergente", "autenticacao_recusada",
    "politica_inesperada", "coleta_falhou", "publicacao_incerta", "prazo_excedido",
    "saida_inesperada", "desconhecido",
) + ERROS_API
_BLOQUEIOS_ANTERIORES = ("falha_login", "falha_execucao", "resultado_incerto", "execucao_interrompida",
                         "cancelamentos_repetidos", "nao_executado")
# Classe nova -> classe antiga equivalente, preservando "intervenção" vs "revisar e liberar".
_ERRO_ANTERIOR = {
    "tela_desconhecida": "login_falhou",
    "desafio_expirado": "login_falhou",
    "transacao_invalida": "login_falhou",
    "credencial_rejeitada": "autenticacao_recusada",
    "codigo_rejeitado": "autenticacao_recusada",
    "solicitacao_negada": "autenticacao_recusada",
    "conta_bloqueada": "autenticacao_recusada",
}


def rebaixar_estado(estado: dict) -> list[str]:
    """Deixa o estado legível pela versão anterior, sem perder execuções nem publicações.

    Só troca valores que a versão anterior recusaria: classe nova de erro -> equivalente antiga (a
    original fica em ``erro_detalhado``) e bloqueio ``orcamento_esgotado`` -> ``falha_login`` ou
    ``falha_execucao`` (continua bloqueado). Campos novos ficam (a versão anterior os ignora).
    Idempotente. Devolve a lista do que mudou (sem segredos).
    """
    mudancas: list[str] = []
    for chave in ("execucao_atual", "ultima_execucao"):
        ex = estado.get(chave)
        if ex and ex.get("erro") is not None and ex["erro"] not in _ERROS_ANTERIORES:
            ex["erro_detalhado"] = ex["erro"]
            ex["erro"] = _ERRO_ANTERIOR.get(ex["erro"], "desconhecido")
            if ex.get("proxima_acao") not in PROXIMAS_ACOES:
                ex["proxima_acao"] = "revisar_e_liberar"
            mudancas.append(f"{chave}.erro {ex['erro_detalhado']} -> {ex['erro']}")
    ep = estado.get("episodio")
    if ep:
        ult = estado.get("ultima_execucao") or {}
        substituto = "falha_login" if (ult.get("erro_detalhado") or ult.get("erro")) in ERROS_LOGIN else "falha_execucao"
        for m, d in (ep.get("modulos_estado") or {}).items():
            if d.get("bloqueio_motivo") not in (None,) + _BLOQUEIOS_ANTERIORES:
                mudancas.append(f"{m}.bloqueio_motivo {d['bloqueio_motivo']} -> {substituto}")
                d["bloqueio_motivo"] = substituto
        if ep.get("bloqueio_motivo") not in (None,) + _BLOQUEIOS_ANTERIORES:
            ep["bloqueio_motivo"] = substituto
            mudancas.append(f"episodio.bloqueio_motivo -> {substituto}")
    return mudancas


def rebaixar_para_versao_anterior(*, aplicar: bool = False, agora: datetime | None = None) -> dict:
    """Prepara o estado gravado para voltar ao binário anterior. Sem ``aplicar``, só simula.

    Recusa com execução ativa. Antes de gravar, guarda uma cópia do arquivo atual ao lado
    (``renovacao_estado.json.antes-rebaixar-<UTC>``); nunca restaura backup antigo, e o
    histórico de execuções (arquivo só de acréscimo) não é reescrito.
    """
    agora = _agora(agora)
    with _renovacao_lock():
        estado, ilegivel = _ler_estado_unlocked()
        if ilegivel:
            raise Recusa(503, "estado_ilegivel")
        if estado.get("execucao_atual") is not None:
            raise Recusa(409, "execucao_ativa")
        mudancas = rebaixar_estado(estado)
        if aplicar and mudancas:
            caminho = estado_path()
            copia = caminho.with_name(caminho.name + ".antes-rebaixar-" + agora.strftime("%Y%m%dT%H%M%SZ"))
            copia.write_bytes(caminho.read_bytes())
            _gravar_estado(estado)
        return {"mudancas": mudancas, "aplicado": bool(aplicar and mudancas)}


def _expirar(estado: dict, obs: dict, agora: datetime) -> None:
    ex = estado.get("execucao_atual")
    if ex is None:
        return
    if ex["estado"] in ("atribuida", "em_execucao") and obs["agenda_ativa"] and not obs["agenda_aberta"]:
        ex["janela_fechou_durante"] = True
    criada = parse_iso(ex["criada_em"])
    if ex["estado"] == "pendente":
        if (agora - criada).total_seconds() > PENDENTE_MAX_S:
            _finalizar(estado, ex, "cancelada", "nao_atribuida", agora)
        return
    inicio = parse_iso(ex.get("inicio")) or criada
    if (agora - inicio).total_seconds() > _prazo_da_execucao(ex) + _extensao_da_execucao(ex) + FOLGA_PRAZO_S:
        _finalizar(estado, ex, "interrompida", "prazo_excedido", agora)
        return
    if ex["estado"] == "atribuida":
        atribuida = parse_iso(ex.get("_atribuida_em")) or inicio
        if (agora - atribuida).total_seconds() > LEASE_S:
            _finalizar(estado, ex, "interrompida", "lease_expirado", agora)
        return
    batida = parse_iso(ex.get("_heartbeat_em")) or inicio
    if (agora - batida).total_seconds() > HEARTBEAT_MAX_S:
        _finalizar(estado, ex, "interrompida", "sem_heartbeat", agora)


def _atualizar_episodio(estado: dict, obs: dict, agora: datetime) -> None:
    mods = obs["modulos"]
    expirados = {m: d["em"] for m, d in mods.items() if _evidencia_valida(d, estado, agora)}
    ep = estado.get("episodio")
    if ep is None:
        corte = parse_iso(estado.get("corte_evidencia"))
        validos = {m: em for m, em in expirados.items() if corte is None or em > corte}
        if validos:
            desde = min(validos.values())
            estado["episodio"] = {
                "id": _episodio_id(desde),
                "desde": iso(desde, ms=True),
                "modulos": sorted(validos),
                "motivo": "sessao_expirada",
                "tentativas_automaticas": 0,
                "bloqueado": False,
                "bloqueio_motivo": None,
                "liberado_em": None,
                "canceladas_automaticas": 0,
                "ultima_cancelada_em": None,
                "orcamento": _orcamento_vazio(),
                "modulos_estado": {m: _modulo_estado_vazio() for m in sorted(validos)},
            }
            _derivar_episodio(estado["episodio"])
        return
    desde = parse_iso(ep["desde"])
    me = ep["modulos_estado"]
    novos = {m for m, em in expirados.items() if em >= desde} - set(me)
    for m in novos:
        me[m] = _modulo_estado_vazio()
    if estado.get("execucao_atual") is None:
        _reabrir_reexpirados(me, mods, expirados, agora)
    _derivar_episodio(ep)
    if estado.get("execucao_atual") is not None:
        return  # não encerra no meio de uma execução
    if repeticao_ativa():
        _confirmar_recuperacoes(estado, obs, agora)
        return
    validos = [mods[m]["em"] for m in modulos_ativos() if mods[m]["classe"] == "disponivel" and mods[m]["em"] and mods[m]["em"] > desde]
    if len(validos) == len(modulos_ativos()):
        _encerrar_episodio(estado, max(validos))


def _reabrir_reexpirados(me: dict, mods: dict, expirados: dict, agora: datetime) -> None:
    """Módulo resolvido que expirou de novo volta a pendente, sem tentativa automática nova.

    Só com evidência válida (``_evidencia_valida``: cookie atual, ciclo depois do corte) registrada
    **e** com ciclo iniciado depois de ``resolvido_em``: a sonda da versão publicada, não a de
    antes da publicação. Nunca durante uma execução (publicação concorrente). Bloqueios e
    tentativas não são apagados; a tentativa conta como consumida (``max(atual, 1)``): a volta
    só acontece por ação humana ("Renovar agora" ou "Liberar").
    """
    for m, em in expirados.items():
        d = me.get(m)
        if d is None or not d["resolvido"]:
            continue
        resolvido = parse_iso(d.get("resolvido_em"))
        inicio = mods[m].get("inicio_ciclo")
        if resolvido is None or inicio is None or em <= resolvido or inicio <= resolvido:
            continue
        d.update(resolvido=False, reexpirado_em=iso(em, ms=True),
                 tentativas_automaticas=max(d["tentativas_automaticas"], 1))
        if repeticao_ativa():
            # Política ativa: a reexpiração usa o saldo restante do episódio (sem orçamento novo).
            d["repetir"] = True


def _manter(estado: dict, obs: dict, agora: datetime) -> None:
    _expirar(estado, obs, agora)
    renovacao_abertura.reavaliar(estado, obs, agora)  # desligado por padrão
    _atualizar_episodio(estado, obs, agora)


def _elegivel_automatica(estado: dict, obs: dict, agora: datetime) -> tuple[bool, str]:
    cfg = estado["config"]
    if estado.get("execucao_atual") is not None:
        return False, "execucao_ativa"
    if not cfg["ativa"]:
        return False, "config_inativa"
    if cfg["suspensa"]:
        return False, "suspensa"
    if not obs["ok"] or obs["agenda_ilegivel"] or obs["pausa_ilegivel"]:
        return False, "configuracao_ilegivel"
    if not obs["agenda_aberta"]:
        return False, "janela_fechada"
    if obs["pausa_ativa"]:
        return False, "pausa_manual"
    if obs["disponibilidade"] == "pausa":
        return False, "disponibilidade_pausa"
    if obs["disponibilidade"] not in ("disponivel", "expirada"):
        return False, "disponibilidade_desconhecida"
    ep = estado.get("episodio")
    if ep is None:
        return False, "sem_evidencia"
    me = ep["modulos_estado"]
    pendentes = [m for m in modulos_ativos() if m in me and not me[m]["resolvido"]]
    livres = [m for m in pendentes if not me[m]["bloqueado"]]
    if pendentes and not livres:
        return False, "episodio_bloqueado"
    if repeticao_ativa():
        livres = [m for m in livres if not me[m].get("recuperacao_vista_em")]
        if pendentes and not livres:
            return False, "confirmando_recuperacao"
        orc = ep["orcamento"]
        if livres and all(me[m]["tentativas_automaticas"] > 0 and not me[m].get("repetir") for m in livres):
            return False, "tentativa_consumida"
        if orc["execucoes"] >= orc["limite"]:
            return False, "orcamento_esgotado"
        proxima = parse_iso(orc["proxima_em"])
        if proxima is not None and agora < proxima:
            return False, "aguardando_repeticao"
    elif livres and all(me[m]["tentativas_automaticas"] > 0 for m in livres):
        return False, "tentativa_consumida"
    if not pendentes:
        return False, "sem_evidencia"
    cancelada = parse_iso(ep.get("ultima_cancelada_em"))
    if cancelada is not None and (agora - cancelada).total_seconds() < ESPERA_APOS_CANCELADA_S:
        return False, "espera_apos_cancelamento"
    if repeticao_ativa():
        reservado = _reserva_prioritario(ep, _alvos_politica(estado, obs, agora, ep, reserva=False))
        if reservado:
            return False, reservado
    if not _alvos_automatica(estado, obs, agora):
        return False, "evidencia_nao_fresca"
    return True, "aguardando_executor"


def _chave_registro(ex: dict | None):
    if ex is None:
        return None
    return (ex["estado"], ex["janela_fechou_durante"], ex.get("relato_tardio"))


class _Tx:
    def __init__(self, estado: dict, obs: dict, ilegivel: bool) -> None:
        self.estado = estado
        self.obs = obs
        self.ilegivel = ilegivel
        self.reparar = False


def _execs(estado: dict) -> dict[str, dict]:
    return {ex["id"]: ex for ex in (estado.get("execucao_atual"), estado.get("ultima_execucao")) if ex}


@contextmanager
def _transacao(agora: datetime, *, exigir_legivel: bool = True):
    """Lê, aplica prazos e episódio, entrega ao chamador e grava se mudou (sob a trava)."""
    with _renovacao_lock():
        estado, ilegivel = _ler_estado_unlocked()
        if ilegivel and exigir_legivel:
            raise Recusa(503, "estado_ilegivel")
        obs = observar(agora)
        antes = json.dumps(estado, sort_keys=True)
        registros = {i: _chave_registro(ex) for i, ex in _execs(estado).items()}
        tx = _Tx(estado, obs, ilegivel)
        if not ilegivel:
            _manter(estado, obs, agora)
        try:
            yield tx
        finally:
            if not tx.ilegivel or tx.reparar:
                if json.dumps(tx.estado, sort_keys=True) != antes or tx.reparar:
                    _gravar_estado(tx.estado)
                mudadas = [ex for i, ex in _execs(tx.estado).items() if registros.get(i) != _chave_registro(ex)]
                mudadas.sort(key=lambda ex: ex["estado"] in ESTADOS_ATIVOS)  # final antes do novo
                _anexar_execucoes(mudadas, agora)


# ---------------------------------------------------------------------------
# Validação de entrada
# ---------------------------------------------------------------------------

def _objeto(corpo, permitidos: tuple[str, ...], obrigatorios: tuple[str, ...]) -> dict:
    if not isinstance(corpo, dict):
        raise Recusa(400, "corpo: deve ser um objeto JSON")
    extras = sorted(set(corpo) - set(permitidos))
    if extras:
        raise Recusa(400, f"{_campo_seguro(extras[0])}: campo nao permitido")
    for campo in obrigatorios:
        if campo not in corpo:
            raise Recusa(400, f"{campo}: obrigatorio")
    return corpo


def _modulos_confirmados(corpo: dict) -> list[str] | None:
    """``modulos`` mostrados na confirmação (opcional; ordem canônica). None = cliente antigo."""
    if "modulos" not in corpo:
        return None
    lista = corpo["modulos"]
    if (not isinstance(lista, list) or not lista or len(lista) > len(modulos_ativos())
            or any(m not in modulos_ativos() for m in lista) or len(set(lista)) != len(lista)):
        raise Recusa(400, "modulos: lista de modulos da renovacao sem repeticao")
    return [m for m in modulos_ativos() if m in lista]


def _campo_seguro(nome) -> str:
    texto = str(nome)
    return texto if re.fullmatch(r"[a-z_]{1,40}", texto) else "campo"


def _versao(corpo: dict) -> int:
    versao = corpo.get("versao")
    if type(versao) is not int or versao < 0:
        raise Recusa(400, "versao: inteiro obrigatorio")
    return versao


def _booleano(corpo: dict, campo: str) -> bool:
    valor = corpo.get(campo)
    if type(valor) is not bool:
        raise Recusa(400, f"{campo}: deve ser booleano")
    return valor


def validar_id_execucao(execucao_id: str) -> str:
    if not isinstance(execucao_id, str) or not _EXEC_ID_RE.match(execucao_id):
        raise Recusa(400, "execucao_id: formato rn-<32 hex>")
    return execucao_id


# ---------------------------------------------------------------------------
# Status público
# ---------------------------------------------------------------------------

def _validada_depois(obs: dict, instante: datetime | None) -> bool:
    if instante is None:
        return False
    return all(
        obs["modulos"][m]["classe"] == "disponivel" and obs["modulos"][m]["em"] and obs["modulos"][m]["em"] > instante
        for m in modulos_ativos()
    )


def _resumo(estado: dict, obs: dict, agora: datetime) -> tuple[str, str, str]:
    """(estado, motivo_estado, proxima_acao) do status."""
    ep = estado.get("episodio")
    ult = estado.get("ultima_execucao")
    if estado.get("execucao_atual") is not None:
        return "em_execucao", "execucao_ativa", "aguardar"
    if repeticao_ativa() and ep is not None and _elegivel_automatica(estado, obs, agora)[1] == "aguardando_repeticao":
        # Há módulo aguardando a próxima tentativa; um eventual bloqueado aparece em
        # ``episodio.repeticao.intervencao_necessaria``.
        return "monitorando", "aguardando_repeticao", "aguardar"
    elegivel = _elegivel_automatica(estado, obs, agora)[0] if ep is not None and ep["bloqueado"] else False
    if ep is not None and ep["bloqueado"] and ep.get("bloqueio_motivo") == "cancelamentos_repetidos" and not elegivel:
        return "bloqueada", "cancelamentos_repetidos", "revisar_e_liberar"
    if ep is not None and ep["bloqueado"] and not elegivel:
        acao = ult["proxima_acao"] if ult and ult["proxima_acao"] in ("intervencao_humana", "revisar_e_liberar") \
            else "revisar_e_liberar"
        return "bloqueada", "episodio_bloqueado", acao
    if ep is None and ult and ult["estado"] in ESTADOS_BLOQUEIAM and not _validada_depois(obs, parse_iso(ult["fim"])):
        return "falhou", "ultima_execucao_falhou", ult["proxima_acao"]
    ok, motivo = _elegivel_automatica(estado, obs, agora)
    if motivo in ("config_inativa", "suspensa"):
        return "desativada", motivo, "renovacao_manual" if ep else "nenhuma"
    if motivo == "janela_fechada":
        return "aguardando_agenda", motivo, "aguardar" if ep else "nenhuma"
    if ep is None and ult and ult["estado"] == "concluida":
        fim = parse_iso(ult["fim"])
        if fim and 0 <= (agora - fim).total_seconds() <= EXIBIR_CONCLUIDA_S:
            return "concluida", "renovacao_ok", "nenhuma"
    if ok or ep is None:
        return "monitorando", motivo, "aguardar" if ok else "nenhuma"
    if motivo in ("tentativa_consumida", "reserva_academico", "limite_sem_academico"):
        return "monitorando", motivo, "renovacao_manual"
    if motivo == "orcamento_esgotado":
        return "bloqueada", motivo, "revisar_e_liberar"
    return "monitorando", motivo, "aguardar"


def _executor_publico(estado: dict) -> dict:
    ex = estado.get("execucao_atual")
    ocupado = (ex is not None and ex["estado"] in ("atribuida", "em_execucao")) or \
        estado["executor"].get("trava_livre") is False
    return {"visto_em": estado["executor"].get("visto_em"), "ocupado": bool(ocupado)}


def funcoes_habilitadas() -> dict:
    """Valores efetivos das flags neste processo (as mesmas variáveis do Compose que o keepalive
    recebe). Função habilitada não significa atividade em andamento: sem episódio não há tentativa
    agendada nem ping espaçado."""
    try:
        from src import espacamento_pings

        espacamento = espacamento_pings.ativo()
    except Exception:
        espacamento = None
    return {"repeticao_automatica": repeticao_ativa(), "espacamento_pings": espacamento,
            "renovacao_inscricoes": session_store.inscricoes_renovaveis()}


def _status_corpo(estado: dict, obs: dict, agora: datetime, ilegivel: bool) -> dict:
    if ilegivel:
        resumo = ("bloqueada", "estado_ilegivel", "intervencao_humana")
    else:
        resumo = _resumo(estado, obs, agora)
    config = dict(estado["config"])
    if ilegivel:
        config["ilegivel"] = True
    return {
        "gerado_em": iso(agora),
        "estado": resumo[0],
        "motivo_estado": resumo[1],
        "config": config,
        "executor": _executor_publico(estado),
        "episodio": _episodio_publico(estado, obs, agora),
        "execucao_atual": execucao_publica(estado.get("execucao_atual")),
        "ultima_execucao": execucao_publica(estado.get("ultima_execucao")),
        "ultima_renovacao_ok": estado.get("ultima_renovacao_ok"),
        "proxima_acao": resumo[2],
        "alvos": {"renovar_agora": [], "liberar": [], "automatica": []} if ilegivel else alvos(estado, obs, agora),
        "funcoes": funcoes_habilitadas(),
    }


def _repeticao_publica(estado: dict, obs: dict, agora: datetime) -> dict:
    """O que o painel precisa antes de ativar a política: saldo, próxima tentativa, intervenção."""
    ep = estado["episodio"]
    me = ep["modulos_estado"]
    orc = ep["orcamento"]
    ativa = repeticao_ativa()
    saldo = max(orc["limite"] - orc["execucoes"], 0)
    pendentes = [m for m in modulos_ativos() if m in me and not me[m]["resolvido"]]
    aguardando = [m for m in pendentes if not me[m]["bloqueado"] and me[m].get("repetir")]
    confirmando = [m for m in pendentes if me[m].get("recuperacao_vista_em")]
    bloqueados = [m for m in pendentes if me[m]["bloqueado"]]
    proxima = orc["proxima_em"] if ativa and aguardando and saldo > 0 else None
    return {
        "politica_ativa": ativa,
        "limite": orc["limite"],
        "execucoes": orc["execucoes"],
        "saldo": saldo,
        "proxima_tentativa_em": proxima,
        "aguardando_repeticao": aguardando if ativa else [],
        "confirmando_recuperacao": confirmando if ativa else [],
        "intervencao_necessaria": bool(bloqueados) or (bool(pendentes) and ativa and saldo == 0 and not confirmando),
        "ultima_falha": orc["ultima_falha"],
        "liberacoes": len(orc["liberacoes"]),
    } | ({"prioridade_academico": {"sem_academico_usadas": orc.get("so_secundario", 0),
                                   "sem_academico_limite": LIMITE_SO_SECUNDARIO,
                                   "reservada_academico": 1 if saldo >= 1 else 0}}
         if prioridade_ativa() else {})


def _proxima_verificacao(m: str, agora: datetime) -> dict | None:
    """Próximo ping do módulo quando ele está espaçado (não é tentativa de login)."""
    agora_ms = int(agora.timestamp() * 1000)
    candidatos = []
    try:
        from src import espacamento_pings

        d = espacamento_pings.ler().get(m)
        if d and espacamento_pings.ativo() and d["proxima_sonda"] > agora_ms:
            candidatos.append((d["proxima_sonda"], "espacamento"))
    except Exception:
        pass
    try:
        d = session_store.ler_modulos_indisponiveis().get(m)
        if d and d["proxima_sonda"] > agora_ms:
            candidatos.append((d["proxima_sonda"], "indisponibilidade"))
    except Exception:
        pass
    if not candidatos:
        return None
    em, motivo = max(candidatos)
    return {"em": iso(datetime.fromtimestamp(em / 1000, tz=timezone.utc), ms=True), "motivo": motivo}


def _visao_modulos(estado: dict, obs: dict, agora: datetime) -> dict:
    """Por módulo do episódio, o que o painel mostra. Nunca apresenta repetição se desligada.

    ``estado``: ``resolvido`` | ``confirmando_recuperacao`` | ``aguardando_tentativa`` (repetição
    prevista) | ``aguardando_primeira_tentativa`` | ``acao_manual``. ``proxima_tentativa`` (login) e
    ``proxima_verificacao`` (ping) são campos distintos.
    """
    ep = estado["episodio"]
    me = ep["modulos_estado"]
    orc = ep["orcamento"]
    ativa = repeticao_ativa()
    ult = estado.get("ultima_execucao") or {}
    saldo = max(orc["limite"] - orc["execucoes"], 0)
    saida = {}
    for m in modulos_ativos():
        d = me.get(m)
        if d is None:
            continue
        falha = None
        if ult.get("episodio_id") == ep["id"] and m in _solicitados(ult) and ult.get("estado") in ESTADOS_BLOQUEIAM:
            falha = ult.get("erro") or ult.get("estado")
        if ativa:
            tentativas = {"compartilhado": True, "usadas": orc["execucoes"], "limite": orc["limite"], "restantes": saldo}
        else:
            usadas = d["tentativas_automaticas"]
            tentativas = {"compartilhado": False, "usadas": usadas, "limite": 1, "restantes": 0 if usadas else 1}
        proxima_tentativa = None
        if d["resolvido"]:
            situacao = "resolvido"
        elif d.get("recuperacao_vista_em"):
            situacao = "confirmando_recuperacao"
        elif d["bloqueado"]:
            situacao = "acao_manual"
        elif ativa and d.get("repetir"):
            if saldo > 0:
                situacao = "aguardando_tentativa"
                proxima_tentativa = orc["proxima_em"]
            else:
                situacao = "acao_manual"
        elif d["tentativas_automaticas"] > 0:
            situacao = "acao_manual"
        else:
            situacao = "aguardando_primeira_tentativa"
        saida[m] = {
            "estado": situacao,
            "motivo": d["bloqueio_motivo"] if d["bloqueado"] else None,
            "ultima_falha": falha,
            "proxima_tentativa": proxima_tentativa,
            "proxima_verificacao": None if d["resolvido"] else _proxima_verificacao(m, agora),
            "tentativas": tentativas,
            "repeticao_ativa": ativa,
            "acao_manual": situacao == "acao_manual",
        }
    return saida


def _episodio_publico(estado: dict, obs: dict, agora: datetime) -> dict | None:
    if not estado.get("episodio"):
        return None
    ep = dict(estado["episodio"])
    ep["repeticao"] = _repeticao_publica(estado, obs, agora)
    ep["modulos_visao"] = _visao_modulos(estado, obs, agora)
    return ep


def status(agora: datetime | None = None) -> dict:
    """GET /renovacao/status. Só arquivos locais; aplica prazos vencidos."""
    agora = _agora(agora)
    with _transacao(agora, exigir_legivel=False) as tx:
        return _status_corpo(tx.estado, tx.obs, agora, tx.ilegivel)


def execucoes(*, limite: int = EXECUCOES_LIMITE_PADRAO, antes: datetime | None = None,
              agora: datetime | None = None) -> dict:
    """Mais recentes primeiro (por ``criada_em``); cursor ``antes`` exclusivo."""
    agora = _agora(agora)
    # Linhas registradas são republicadas: situação e motivo derivados de novo (contrato).
    por_id = {i: execucao_publica(ex) for i, ex in _ler_execucoes_registradas().items()}
    try:
        with _transacao(agora) as tx:
            for i, ex in _execs(tx.estado).items():
                por_id[i] = execucao_publica(ex)
    except Recusa:
        pass  # estado ilegível: lista o que está registrado
    itens = []
    for ex in por_id.values():
        criada = parse_iso(ex["criada_em"])
        if antes is not None and criada >= antes:
            continue
        itens.append((criada, ex))
    itens.sort(key=lambda par: (par[0], par[1]["id"]), reverse=True)
    pagina = itens[:limite]
    proximo = None
    if len(itens) > limite:
        corte = pagina[-1][0]
        while len(pagina) < len(itens) and itens[len(pagina)][0] == corte:
            pagina.append(itens[len(pagina)])
        if len(pagina) < len(itens):
            proximo = iso(corte, ms=True)
    return {"itens": [ex for _, ex in pagina], "proximo_antes": proximo}


# ---------------------------------------------------------------------------
# Controles do painel
# ---------------------------------------------------------------------------

def _reparo(tx: _Tx, agora: datetime) -> None:
    """Arquivo ilegível: recomeça desativado, sem herdar evidência anterior ao reparo."""
    tx.estado = estado_padrao()
    tx.estado["corte_evidencia"] = iso(agora, ms=True)
    tx.reparar = True


def _alterar_config(corpo, campo: str, agora: datetime | None) -> dict:
    corpo = _objeto(corpo, (campo, "versao"), (campo, "versao"))
    valor = _booleano(corpo, campo)
    versao = _versao(corpo)
    agora = _agora(agora)
    with _transacao(agora, exigir_legivel=False) as tx:
        if tx.ilegivel:
            _reparo(tx, agora)
        elif versao != tx.estado["config"]["versao"]:
            raise Recusa(409, "versao", atual=tx.estado["config"]["versao"])
        cfg = tx.estado["config"]
        cfg[campo] = valor
        cfg["versao"] = versao + 1 if tx.reparar else cfg["versao"] + 1
        cfg["atualizada_em"] = iso(agora)
        return {"config": dict(cfg)}


def salvar_config(corpo, agora: datetime | None = None) -> dict:
    """PUT /renovacao/config ``{"ativa", "versao"}``."""
    return _alterar_config(corpo, "ativa", agora)


def salvar_suspensao(corpo, agora: datetime | None = None) -> dict:
    """POST /renovacao/suspensao ``{"suspensa", "versao"}``. Não mexe na execução em andamento."""
    return _alterar_config(corpo, "suspensa", agora)


def liberar(corpo, agora: datetime | None = None) -> dict:
    """POST /renovacao/liberar: zera bloqueio e tentativas daquele episódio; não inicia nada."""
    corpo = _objeto(corpo, ("episodio_id", "versao", "modulos"), ("episodio_id", "versao"))
    ep_id = corpo.get("episodio_id")
    confirmados = _modulos_confirmados(corpo)
    if not isinstance(ep_id, str) or not _EP_ID_RE.match(ep_id):
        raise Recusa(400, "episodio_id: formato ep-<16 hex>")
    versao = _versao(corpo)
    agora = _agora(agora)
    with _transacao(agora) as tx:
        cfg = tx.estado["config"]
        if versao != cfg["versao"]:
            raise Recusa(409, "versao", atual=cfg["versao"])
        ep = tx.estado.get("episodio")
        if ep is None or ep["id"] != ep_id:
            raise Recusa(409, "episodio", atual=ep["id"] if ep else None)
        if tx.estado.get("execucao_atual") is not None:
            raise Recusa(409, "execucao_ativa")
        alvo = _alvos_liberar(ep)
        if not alvo:
            raise Recusa(409, "episodio_nao_bloqueado")
        if confirmados is not None and confirmados != alvo:
            raise Recusa(409, "alvos_mudaram", atual=alvo)
        liberados = []
        for m in alvo:
            # Exatamente uma tentativa automática para cada alvo; resolvidos não mudam.
            ep["modulos_estado"][m].update(bloqueado=False, bloqueio_motivo=None, tentativas_automaticas=0,
                                           liberado_em=iso(agora), reexpirado_em=None)
            liberados.append(m)
        ep["canceladas_automaticas"] = 0
        ep["ultima_cancelada_em"] = None
        ep["liberado_em"] = iso(agora)
        # Autorização auditada de um orçamento novo; não marca a sessão como recuperada.
        orc = ep["orcamento"]
        orc["liberacoes"] = (orc["liberacoes"] + [{
            "em": iso(agora), "versao_config": cfg["versao"], "modulos": liberados,
            "execucoes_antes": orc["execucoes"], "ultima_falha": orc["ultima_falha"],
        }])[-LIBERACOES_MAX:]
        orc.pop("falhas_tecnicas", None)
        orc.update(execucoes=0, coleta_302=0, totp=0, proxima_em=None, so_secundario=0)
        for m in liberados:
            ep["modulos_estado"][m]["repetir"] = False
        _derivar_episodio(ep)
        cfg["versao"] += 1
        cfg["atualizada_em"] = iso(agora)
        return {"episodio": dict(ep), "config": dict(cfg), "modulos_liberados": liberados}


def _procurar_execucao(estado: dict, execucao_id: str) -> dict | None:
    ex = _execs(estado).get(execucao_id)
    if ex is not None:
        return ex
    return _ler_execucoes_registradas().get(execucao_id)


def solicitar(corpo, agora: datetime | None = None) -> tuple[int, dict]:
    """POST /renovacao/solicitar (manual). 201 nova, 200 mesmo ``pedido_id``."""
    corpo = _objeto(corpo, ("pedido_id", "confirmacao", "modulos"), ("pedido_id", "confirmacao"))
    pedido = corpo.get("pedido_id")
    confirmados = _modulos_confirmados(corpo)
    if not isinstance(pedido, str) or not _PEDIDO_RE.match(pedido):
        raise Recusa(400, "pedido_id: 32 caracteres hexadecimais minusculos")
    if corpo.get("confirmacao") != CONFIRMACAO:
        raise Recusa(400, f"confirmacao: deve ser {CONFIRMACAO}")
    agora = _agora(agora)
    with _transacao(agora) as tx:
        estado, obs = tx.estado, tx.obs
        anterior = estado["pedidos"].get(pedido)
        if anterior:
            ex = _procurar_execucao(estado, anterior)
            if ex is not None:
                return 200, {"execucao": execucao_publica(ex)}
        if estado.get("execucao_atual") is not None:
            raise Recusa(409, "execucao_ativa")
        if obs["pausa_ativa"] or obs["pausa_ilegivel"]:
            raise Recusa(409, "pausa_manual")
        if obs["disponibilidade"] not in ("disponivel", "expirada", "pausa"):
            raise Recusa(409, "disponibilidade_desconhecida")
        ep = estado.get("episodio")
        modulos = alvos(estado, obs, agora)["renovar_agora"]
        if confirmados is not None and confirmados != modulos:
            raise Recusa(409, "alvos_mudaram", atual=modulos)
        ex = _nova_execucao("manual", modulos, "manual", agora, ep["id"] if ep else None)
        ex["_pedido_id"] = pedido
        estado["execucao_atual"] = ex
        estado["pedidos"][pedido] = ex["id"]
        while len(estado["pedidos"]) > PEDIDOS_MAX:
            estado["pedidos"].pop(next(iter(estado["pedidos"])))
        return 201, {"execucao": execucao_publica(ex)}


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

def sondar(corpo, agora: datetime | None = None) -> dict:
    """POST /renovacao/executor/sondar: atribuição atômica (no máximo uma execução ativa)."""
    corpo = _objeto(corpo, ("executor_id", "trava_livre"), ("executor_id", "trava_livre"))
    executor_id = corpo.get("executor_id")
    if not isinstance(executor_id, str) or not _EXECUTOR_RE.match(executor_id):
        raise Recusa(400, "executor_id: 8 a 64 caracteres hexadecimais minusculos")
    trava_livre = _booleano(corpo, "trava_livre")
    agora = _agora(agora)
    nenhuma = {"acao": "nenhuma"}
    with _transacao(agora, exigir_legivel=False) as tx:
        if tx.ilegivel:
            return nenhuma  # falha fechada: não atribui nada nem grava
        estado, obs = tx.estado, tx.obs
        estado["executor"] = {"visto_em": iso(agora), "trava_livre": trava_livre}
        if not trava_livre:
            return nenhuma
        ex = estado.get("execucao_atual")
        if ex is not None:
            if ex["estado"] == "atribuida" and ex["_executor_id"] == executor_id:
                # Reentrega: a resposta anterior pode ter se perdido; nenhum progresso ainda.
                # O prazo recomeça agora, alinhado ao prazo local que o executor vai contar.
                _atribuir(ex, executor_id, agora)
                return _resposta_renovar(ex)
            if ex["estado"] != "pendente":
                return nenhuma
            # Manual pendente: reavalia o que ela respeita.
            if obs["pausa_ativa"] or obs["pausa_ilegivel"]:
                _finalizar(estado, ex, "cancelada", "pausa_manual", agora)
                return nenhuma
            if obs["disponibilidade"] not in ("disponivel", "expirada", "pausa"):
                _finalizar(estado, ex, "cancelada", "disponibilidade_bloqueia", agora)
                return nenhuma
            _atribuir(ex, executor_id, agora)
            return _resposta_renovar(ex)
        ok, _motivo = _elegivel_automatica(estado, obs, agora)
        alvo = _alvos_automatica(estado, obs, agora) if ok else []
        if not alvo:
            return nenhuma
        ep = estado["episodio"]
        ex = _nova_execucao("automatica", alvo, "sessao_expirada", agora, ep["id"])
        _atribuir(ex, executor_id, agora)
        # Uma execução = um login compartilhado: conta uma vez para o episódio.
        ep["orcamento"]["execucoes"] += 1
        if prioridade_ativa() and MODULO_PRIORITARIO not in alvo:
            ep["orcamento"]["so_secundario"] = ep["orcamento"].get("so_secundario", 0) + 1
        for m in alvo:
            ep["modulos_estado"][m]["tentativas_automaticas"] += 1
            ep["modulos_estado"][m]["repetir"] = False
        _derivar_episodio(ep)
        estado["execucao_atual"] = ex
        return _resposta_renovar(ex)


def _resposta_renovar(ex: dict) -> dict:
    resposta = {"acao": "renovar", "execucao_id": ex["id"], "prazo_s": _prazo_da_execucao(ex), "modulos": _solicitados(ex)}
    if _oferta_extensao(ex):
        resposta["extensao_max_s"] = ex["_extensao_max_s"]
    if ex.get("_classificacao_tecnica") is True:
        resposta["classificacao_tecnica"] = True
    return resposta


def _execucao_do_executor(tx: _Tx, execucao_id: str) -> dict:
    estado = tx.estado
    ex = estado.get("execucao_atual")
    if ex is not None and ex["id"] == execucao_id:
        if ex["estado"] == "pendente":
            raise Recusa(409, "execucao_nao_atribuida")
        return ex
    antiga = _procurar_execucao(estado, execucao_id)
    if antiga is None:
        raise Recusa(404, "execucao_desconhecida")
    raise Recusa(409, "execucao_encerrada", estado=antiga["estado"])


def progresso(execucao_id: str, corpo, agora: datetime | None = None) -> dict:
    validar_id_execucao(execucao_id)
    permitidos: tuple[str, ...] = ("etapa",)
    if isinstance(corpo, dict) and "extensao_s" in corpo and _extensao_oferecida(execucao_id):
        permitidos = ("etapa", "extensao_s")
    corpo = _objeto(corpo, permitidos, ("etapa",))
    etapa = corpo.get("etapa")
    if etapa not in ETAPAS:
        raise Recusa(400, "etapa: valor fora da lista")
    pedido = corpo.get("extensao_s")
    if "extensao_s" in corpo and (type(pedido) is not int or not 0 <= pedido <= EXTENSAO_MAX_S):
        raise Recusa(400, f"extensao_s: inteiro 0..{EXTENSAO_MAX_S}")
    agora = _agora(agora)
    with _transacao(agora) as tx:
        ex = _execucao_do_executor(tx, execucao_id)
        if "extensao_s" in corpo and _oferta_extensao(ex):
            # Absoluto e monotônico; sem aumento depois de autenticado (a VM já subiu).
            if (ex.get("_etapa_max") or 0) < ETAPAS.index("autenticado") and ETAPAS.index(etapa) < ETAPAS.index("autenticado"):
                ex["_extensao_s"] = max(ex["_extensao_s"], min(pedido, ex["_extensao_max_s"]))
        tx.estado["executor"]["visto_em"] = iso(agora)
        ex["estado"] = "em_execucao"
        ex["_heartbeat_em"] = iso(agora, ms=True)
        ex["ultimo_progresso"] = {"etapa": etapa, "em": iso(agora, ms=True)}
        ex["_etapa_max"] = max(ex.get("_etapa_max") or 0, ETAPAS.index(etapa))
        ex["_vistas"] = sorted(etapas_vistas(ex) | {etapa}, key=ETAPAS.index)
        if etapa == "credenciais_enviadas":
            ex["credenciais_enviadas"] = True
        if _oferta_extensao(ex):
            return {"ok": True, "estado": ex["estado"], "extensao_s": ex["_extensao_s"]}
        return {"ok": True, "estado": ex["estado"]}


def _extensao_oferecida(execucao_id: str) -> bool:
    """Leitura sem trava, só para decidir se ``extensao_s`` é campo permitido (o valor é conferido
    de novo dentro da transação). Recusa (400, como antes) só a execução ATUAL sem a oferta. Execução
    encerrada ou desconhecida segue para a transação e recebe 409/404 como qualquer progresso: o
    renovador precisa desses códigos para reconhecer a execução fantasma."""
    try:
        ex = ler_estado()[0].get("execucao_atual")
    except Exception:  # noqa: BLE001
        return True  # a transação decide (503 estado_ilegivel, 404, 409)
    if isinstance(ex, dict) and ex.get("id") == execucao_id:
        return _oferta_extensao(ex)
    return True


def _validar_modulos(valor) -> dict:
    if not isinstance(valor, dict):
        raise Recusa(400, "modulos: deve ser um objeto")
    # Nome fora dos módulos possíveis: recusa já. Módulo possível mas fora da renovação atual só
    # vale se a execução o pediu (conferido em ``concluir``, com a execução em mãos).
    if sorted(set(valor) - set(MODULOS_POSSIVEIS)):
        raise Recusa(400, "modulos: modulo desconhecido")
    saida = _modulos_vazios(extra=tuple(valor))
    for m, dados in valor.items():
        if not isinstance(dados, dict):
            raise Recusa(400, f"modulos.{m}: deve ser um objeto")
        if set(dados) - set(CAMPOS_MODULO):
            raise Recusa(400, f"modulos.{m}: campo nao permitido")
        alvo = saida[m]
        if "coleta" in dados:
            if dados["coleta"] not in COLETA:
                raise Recusa(400, f"modulos.{m}.coleta: valor fora da lista")
            alvo["coleta"] = dados["coleta"]
        if "http" in dados:
            h = dados["http"]
            if h is not None and (type(h) is not int or not 100 <= h <= 599):
                raise Recusa(400, f"modulos.{m}.http: null ou inteiro 100..599")
            alvo["http"] = h
        if "publicacao" in dados:
            if dados["publicacao"] not in PUBLICACAO:
                raise Recusa(400, f"modulos.{m}.publicacao: valor fora da lista")
            alvo["publicacao"] = dados["publicacao"]
        if "vinculo" in dados:
            if dados["vinculo"] is not None and dados["vinculo"] not in VINCULOS:
                raise Recusa(400, f"modulos.{m}.vinculo: valor fora da lista")
            alvo["vinculo"] = dados["vinculo"]
        if "sessao_validada" in dados:
            if dados["sessao_validada"] is not None and type(dados["sessao_validada"]) is not bool:
                raise Recusa(400, f"modulos.{m}.sessao_validada: booleano ou null")
            alvo["sessao_validada"] = dados["sessao_validada"]
    return saida


def _validar_evidencia(valor) -> dict:
    """Evidência opcional do executor. Ausente = nada comprovado (``desconhecido``)."""
    if valor is None:
        return {"credencial_na_etapa": "desconhecido", "etapa": "desconhecida"}
    if not isinstance(valor, dict):
        raise Recusa(400, "evidencia: deve ser um objeto")
    extras = sorted(set(valor) - {"credencial_na_etapa", "etapa", "relogio_verificado", "codigo_novo",
                                  "autenticacao_local", "falha_tecnica"})
    if extras:
        raise Recusa(400, "evidencia: campo nao permitido")
    cred = valor.get("credencial_na_etapa", "desconhecido")
    if cred not in CREDENCIAL_NA_ETAPA:
        raise Recusa(400, "evidencia.credencial_na_etapa: nao, sim ou desconhecido")
    etapa = valor.get("etapa", "desconhecida")
    if etapa not in ETAPAS_EVIDENCIA:
        raise Recusa(400, "evidencia.etapa: login_local, login_remoto ou desconhecida")
    saida = {"credencial_na_etapa": cred, "etapa": etapa}
    for campo in ("relogio_verificado", "codigo_novo"):
        if campo in valor:
            if type(valor[campo]) is not bool:
                raise Recusa(400, f"evidencia.{campo}: deve ser booleano")
            saida[campo] = valor[campo]
    tecnicos = {"autenticacao_local", "falha_tecnica"} & set(valor)
    if tecnicos:
        # Os dois juntos, com valores da lista. A oferta da execução é conferida em ``concluir``.
        if tecnicos != {"autenticacao_local", "falha_tecnica"} or valor["autenticacao_local"] != "concluida" \
                or valor["falha_tecnica"] not in FALHAS_TECNICAS:
            raise Recusa(400, "evidencia: classificacao tecnica invalida")
        saida["autenticacao_local"] = "concluida"
        saida["falha_tecnica"] = valor["falha_tecnica"]
    return saida


def concluir(execucao_id: str, corpo, agora: datetime | None = None) -> dict:
    validar_id_execucao(execucao_id)
    corpo = _objeto(
        corpo,
        ("estado", "login", "modulos", "erro", "credenciais_enviadas", "duracao_ms", "evidencia"),
        ("estado", "credenciais_enviadas"),
    )
    evidencia = _validar_evidencia(corpo.get("evidencia"))
    relatado = corpo.get("estado")
    if relatado not in ESTADOS_CONCLUIR:
        raise Recusa(400, "estado: valor fora da lista")
    login = corpo.get("login", "nao_executado")
    if login not in LOGIN:
        raise Recusa(400, "login: valor fora da lista")
    modulos = _validar_modulos(corpo.get("modulos", {}))
    erro = corpo.get("erro")
    if erro is not None and erro not in ERROS_EXECUTOR:
        raise Recusa(400, "erro: valor fora da lista")
    cred = _booleano(corpo, "credenciais_enviadas")
    duracao = corpo.get("duracao_ms")
    if duracao is not None and (type(duracao) is not int or not 0 <= duracao <= 3_600_000):
        raise Recusa(400, "duracao_ms: inteiro 0..3600000")
    agora = _agora(agora)
    with _transacao(agora) as tx:
        try:
            ex = _execucao_do_executor(tx, execucao_id)
        except Recusa as exc:
            if exc.corpo.get("error") == "execucao_encerrada":
                # Relato depois do prazo: guarda o que o executor disse, sem mudar o estado.
                atual = tx.estado.get("ultima_execucao")
                if atual is not None and atual["id"] == execucao_id and atual.get("relato_tardio") is None:
                    atual["relato_tardio"] = relatado
            raise
        if "falha_tecnica" in evidencia and ex.get("_classificacao_tecnica") is not True:
            # Sem oferta nesta execução: como a API anterior, campo não permitido.
            raise Recusa(400, "evidencia: campo nao permitido")
        tx.estado["executor"]["visto_em"] = iso(agora)
        cred = cred or ex["credenciais_enviadas"]
        solicitados = _solicitados(ex)
        if set(modulos) - set(modulos_ativos()) - set(solicitados) - {
                m for m in modulos if modulos[m] == _modulos_vazios(extra=(m,))[m]}:
            raise Recusa(400, "modulos: modulo desconhecido")
        for m in solicitados:
            modulos.setdefault(m, _modulos_vazios(extra=(m,))[m])
        for m in [m for m in modulos if m not in modulos_ativos() and m not in solicitados]:
            del modulos[m]  # vazio e fora da renovação atual: não grava
        fora = False
        for m in list(modulos):
            if m in solicitados:
                continue
            if modulos[m]["publicacao"] != "nao_executada":
                # Publicou módulo não solicitado (ex.: executor antigo): não afirmar nada e
                # guardar o que foi relatado; o episódio desse módulo não muda.
                fora = True
            else:
                modulos[m] = _modulos_vazios(extra=(m,))[m]
        incerta_pub = fora or any(modulos[m]["publicacao"] in PUBLICACAO_INCERTA for m in solicitados)
        etapa_max = ex.get("_etapa_max")
        final = relatado
        if incerta_pub:
            final = "incerta"
            erro = erro or "publicacao_incerta"
        elif relatado == "cancelada" and cred:
            final = "incerta"  # credenciais já saíram: não é cancelamento limpo
        elif relatado == "cancelada" and etapa_max is not None and etapa_max >= ETAPA_AUTENTICADO:
            # Já autenticado: não é cancelamento antes de começar; não devolve a tentativa.
            final = "falhou"
            erro = "saida_inesperada"
        elif relatado == "concluida" and (
            login != "ok" or not all(_modulo_ok(modulos[m]) for m in solicitados)
        ):
            final = "incerta"
        ex["login"] = login
        ex["modulos"] = modulos
        ex["credenciais_enviadas"] = cred
        ex["evidencia"] = evidencia
        _finalizar(tx.estado, ex, final, erro, agora, duracao)
        return {"execucao": execucao_publica(ex)}


def interrompida(execucao_id: str, corpo, agora: datetime | None = None) -> dict:
    validar_id_execucao(execucao_id)
    corpo = _objeto(corpo, ("motivo",), ("motivo",))
    motivo = corpo.get("motivo")
    if motivo not in MOTIVOS_INTERROMPIDA:
        raise Recusa(400, "motivo: valor fora da lista")
    agora = _agora(agora)
    with _transacao(agora) as tx:
        ex = _execucao_do_executor(tx, execucao_id)
        tx.estado["executor"]["visto_em"] = iso(agora)
        _finalizar(tx.estado, ex, "interrompida", motivo, agora)
        return {"execucao": execucao_publica(ex)}
