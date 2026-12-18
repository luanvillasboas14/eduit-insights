"""Exportação de diagnóstico da conexão SIAA (``GET /conexao/diagnostico``).

Só lê arquivos que já existem no diretório dos cookies (eventos, status,
agenda, pausa, disponibilidade, estado e execuções da renovação); nunca
consulta o SIAA e nunca grava nada. Tudo passa por lista branca: cada campo
exportado é copiado explicitamente, com tipo e valores de lista fixa.

Nunca sai daqui: cookies, ViewState, tokens, cabeçalhos, hash de cookie ou de
versão (``sondas``/``hash_versao``), ``publicacao_id``, JSESSIONID,
``executor_id``, ``pedido_id``, ids de execução ou episódio, RGM ou dado de
aluno, o texto livre do motivo da pausa e linhas de log brutas.

Contrato: ``docs/CONTRATO-INTERVALO-DIAGNOSTICO.md``.
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import conexao, session_store

FORMATO = "conexao-siaa-diagnostico"
# 2 (17/12/2026): seções aditivas ``versoes``, ``renovacao.orcamento``, ``renovacao.elegibilidade``,
# ``renovacao.coletor_remoto``, ``renovacao.episodio.idade_s``, ``renovacao.episodio_anterior``,
# ``publicacoes`` e ``quedas``. Nada da versão 1 foi removido ou renomeado.
VERSAO_FORMATO = 2
PERIODO_PADRAO = timedelta(hours=24)
PERIODO_MAX = timedelta(days=7)
MAX_SONDAS = 5000
MAX_RENOVACOES = 500

_ESTADOS_DISPONIBILIDADE = ("disponivel", "pausa", "expirada", "desconhecido")


class PeriodoInvalido(Exception):
    """Mensagem no formato ``<campo>: <motivo>`` (vai direto no 400)."""


def periodo(desde_txt: str | None, ate_txt: str | None, agora: datetime) -> tuple[datetime, datetime]:
    """Valida ``desde``/``ate`` (ISO 8601 com fuso). Padrão: últimas 24 h; máximo 7 dias."""
    ate = agora
    if ate_txt:
        ate = conexao.parse_iso(ate_txt)
        if ate is None:
            raise PeriodoInvalido("ate: data ISO 8601 com fuso")
    desde = ate - PERIODO_PADRAO
    if desde_txt:
        desde = conexao.parse_iso(desde_txt)
        if desde is None:
            raise PeriodoInvalido("desde: data ISO 8601 com fuso")
    if desde >= ate:
        raise PeriodoInvalido("desde: deve ser anterior a ate")
    if ate - desde > PERIODO_MAX:
        raise PeriodoInvalido("periodo: maximo de 7 dias")
    return desde, ate


def _iso_valido(valor) -> str | None:
    dt = conexao.parse_iso(valor)
    return conexao.iso(dt, ms=True) if dt is not None else None


def _int_ou_none(valor) -> int | None:
    return valor if type(valor) is int else None


def _bool_ou_none(valor) -> bool | None:
    return valor if type(valor) is bool else None


def _lista_fixa(valor, permitidos) -> str | None:
    return valor if isinstance(valor, str) and valor in permitidos else None


def _agenda(status: dict) -> dict:
    ag = status.get("agenda") or {}
    return {
        "ativa": _bool_ou_none(ag.get("ativa")),
        "dias": [d for d in (ag.get("dias") or []) if type(d) is int and 0 <= d <= 6],
        "inicio": ag.get("inicio") if conexao._hhmm(ag.get("inicio")) else None,
        "fim": ag.get("fim") if conexao._hhmm(ag.get("fim")) else None,
        "fuso": conexao.FUSO_NOME,
        "intervalo_s": _int_ou_none(ag.get("intervalo_s")),
        "intervalo_modo": _lista_fixa(ag.get("intervalo_modo"), conexao.INTERVALO_MODOS),
        "intervalo_min_min": _int_ou_none(ag.get("intervalo_min_min")),
        "intervalo_max_min": _int_ou_none(ag.get("intervalo_max_min")),
        "versao": _int_ou_none(ag.get("versao")),
        "atualizada_em": _iso_valido(ag.get("atualizada_em")),
        "aberta_agora": _bool_ou_none(ag.get("aberta_agora")),
        "proxima_mudanca": _iso_valido(ag.get("proxima_mudanca")),
        "ilegivel": ag.get("ilegivel") is True,
    }


def _intervalos(status: dict, agenda_bruta: dict) -> dict:
    w = status.get("worker") or {}
    # Intervalo fixo do comando, como o worker o gravou (só no status interno).
    bruto = conexao.ler_status() or {}
    w_bruto = bruto.get("worker") if isinstance(bruto.get("worker"), dict) else {}
    comando = conexao._segundos_ok(w_bruto.get("intervalo_fixo_s"))
    lim = conexao.limites_intervalo(agenda_bruta, comando)
    return {
        "modo": lim["modo"],
        "fixo_s": lim["fixo_s"],
        "min_s": lim["min_s"],
        "max_s": lim["max_s"],
        "sorteado_s": _int_ou_none(w.get("intervalo_sorteado_s")),
        "proxima_execucao": _iso_valido(w.get("proxima_execucao")),
    }


def _ultimo_resultado(valor) -> dict | None:
    if not isinstance(valor, dict):
        return None
    campos = [c for c in conexao._CAMPOS_EVENTO if c != "modulo"]
    return {c: valor.get(c) for c in campos}


def _modulos(status: dict) -> dict:
    saida = {}
    for m in session_store.TODOS_MODULOS:
        d = (status.get("modulos") or {}).get(m) or {}
        saida[m] = {
            "estado": _lista_fixa(d.get("estado"), conexao.ESTADOS_MODULO),
            "ultima_confirmacao": _iso_valido(d.get("ultima_confirmacao")),
            "ultima_verificacao": _iso_valido(d.get("ultima_verificacao")),
            "proxima_execucao": _iso_valido(d.get("proxima_execucao")),
            "modo_usado": _lista_fixa(d.get("modo_usado"), conexao.MODOS_USADOS),
            "precisa_renovacao": d.get("precisa_renovacao") is True,
            "ultimo_resultado": _ultimo_resultado(d.get("ultimo_resultado")),
        }
    return saida


def _sondas(desde: datetime, ate: datetime) -> tuple[list[dict], bool]:
    """Eventos do keepalive no período (já sanitizados por ``conexao.evento``), cronológicos."""
    itens = []
    for ev in conexao.ler_eventos():
        em = conexao.parse_iso(ev["em"])
        if em is None or em < desde or em > ate:
            continue
        itens.append((em, {c: ev.get(c) for c in conexao._CAMPOS_EVENTO}))
    itens.sort(key=lambda par: par[0])
    truncado = len(itens) > MAX_SONDAS
    if truncado:
        itens = itens[-MAX_SONDAS:]  # os mais recentes
    return [ev for _, ev in itens], truncado


def _estado_renovacao_calculado(agora: datetime) -> tuple[dict, dict | None, bool]:
    """(estado, obs, ilegivel): cópia do estado com os prazos vencidos aplicados; nada é gravado."""
    from src import renovacao

    try:
        estado, ilegivel = renovacao.ler_estado()
    except Exception:
        return renovacao.estado_padrao(), None, True
    if ilegivel:
        return estado, None, True
    estado = copy.deepcopy(estado)
    obs = renovacao.observar(agora)
    renovacao._manter(estado, obs, agora)  # só na cópia: nada é gravado
    return estado, obs, False


def _segundos_desde(valor, agora: datetime) -> int | None:
    dt = conexao.parse_iso(valor)
    if dt is None or dt > agora:
        return None
    return int((agora - dt).total_seconds())


def _motivo(valor) -> str | None:
    return valor if isinstance(valor, str) and conexao._MOTIVO_RE.match(valor) else None


def _orcamento(ep) -> dict:
    """Orçamento efetivo do episódio aberto (sem episódio: o limite inteiro disponível)."""
    from src import renovacao

    orc = ep.get("orcamento") if isinstance(ep, dict) and isinstance(ep.get("orcamento"), dict) else None
    if orc is None:
        limite = renovacao.LIMITE_EXECUCOES_AUTOMATICAS
        return {"episodio_aberto": False, "limite": limite, "execucoes": 0, "saldo": limite, "coleta_302": 0,
                "totp": 0, "proxima_em": None, "ultima_falha": None, "liberacoes": 0}
    limite = _int_ou_none(orc.get("limite"))
    execucoes = _int_ou_none(orc.get("execucoes"))
    saldo = max(0, limite - execucoes) if limite is not None and execucoes is not None else None
    return {
        "episodio_aberto": True,
        "limite": limite,
        "execucoes": execucoes,
        "saldo": saldo,
        "coleta_302": _int_ou_none(orc.get("coleta_302")),
        "totp": _int_ou_none(orc.get("totp")),
        "proxima_em": _iso_valido(orc.get("proxima_em")),
        "ultima_falha": _motivo(orc.get("ultima_falha")),
        "liberacoes": len(orc.get("liberacoes")) if isinstance(orc.get("liberacoes"), list) else 0,
    }


def _elegibilidade(estado: dict, obs: dict | None, agora: datetime, ilegivel: bool) -> dict:
    """Por módulo: a execução automática o atingiria agora? Se não, o motivo exato (lista fixa).

    O motivo do módulo (resolvido, bloqueado, tentativa consumida, recuperação em confirmação) vem
    antes do motivo geral (suspensa, janela fechada, pausa, orçamento...), que vale para todos.
    """
    from src import renovacao

    if ilegivel or obs is None:
        return {m: {"elegivel": False, "motivo": "estado_ilegivel"} for m in renovacao.MODULOS}
    try:
        ok, geral = renovacao._elegivel_automatica(estado, obs, agora)
        alvos = set(renovacao._alvos_automatica(estado, obs, agora)) if ok else set()
        ativos = set(renovacao.modulos_ativos())
        repeticao = renovacao.repeticao_ativa()
    except Exception:
        return {m: {"elegivel": False, "motivo": "estado_ilegivel"} for m in renovacao.MODULOS}
    ep = estado.get("episodio") if isinstance(estado.get("episodio"), dict) else None
    me = ep.get("modulos_estado") if ep and isinstance(ep.get("modulos_estado"), dict) else {}
    saida = {}
    for m in renovacao.MODULOS:
        d = me.get(m) if isinstance(me.get(m), dict) else None
        if m not in ativos:
            motivo = "modulo_inativo"
        elif ep is None or d is None:
            motivo = "sem_queda"
        elif d.get("resolvido"):
            motivo = "resolvido"
        elif d.get("bloqueado"):
            motivo = "bloqueado"
        elif repeticao and d.get("recuperacao_vista_em"):
            motivo = "confirmando_recuperacao"
        elif (d.get("tentativas_automaticas") or 0) > 0 and not (repeticao and d.get("repetir")):
            motivo = "tentativa_consumida"
        elif m in alvos:
            motivo = None
        elif not ok:
            motivo = _motivo(geral) or "outro"
        else:
            motivo = "sem_evidencia_fresca"
        saida[m] = {
            "elegivel": motivo is None,
            "motivo": motivo,
            "bloqueio_motivo": _lista_fixa((d or {}).get("bloqueio_motivo"), renovacao.BLOQUEIO_MOTIVOS)
            if motivo == "bloqueado" else None,
        }
    return saida


def _renovacao_estado(agora: datetime, calculado=None) -> dict:
    """Recorte do estado da renovação, calculado sem gravar (cópia do estado)."""
    from src import renovacao

    estado, obs, ilegivel = calculado or _estado_renovacao_calculado(agora)
    cfg = estado["config"]
    if ilegivel:
        resumo = ("bloqueada", "estado_ilegivel")
    else:
        resumo = renovacao._resumo(estado, obs, agora)[:2]
    ep = estado.get("episodio") if not ilegivel else None
    episodio = None
    if isinstance(ep, dict):
        episodio = {
            "desde": _iso_valido(ep.get("desde")),
            "idade_s": _segundos_desde(ep.get("desde"), agora),
            "modulos": [m for m in (ep.get("modulos") or []) if m in renovacao.MODULOS],
            "motivo": _lista_fixa(ep.get("motivo"), ("sessao_expirada",)),
            "tentativas_automaticas": _int_ou_none(ep.get("tentativas_automaticas")),
            "bloqueado": ep.get("bloqueado") is True,
            "bloqueio_motivo": _lista_fixa(ep.get("bloqueio_motivo"), renovacao.BLOQUEIO_MOTIVOS),
            "modulos_estado": _modulos_estado(ep.get("modulos_estado")),
        }
    anterior = estado.get("episodio_encerrado") if not ilegivel else None
    episodio_anterior = None
    if isinstance(anterior, dict):
        ini, fim = conexao.parse_iso(anterior.get("desde")), conexao.parse_iso(anterior.get("encerrado_em"))
        episodio_anterior = {
            "desde": _iso_valido(anterior.get("desde")),
            "encerrado_em": _iso_valido(anterior.get("encerrado_em")),
            "duracao_s": int((fim - ini).total_seconds()) if ini and fim and fim >= ini else None,
            "modulos_estado": _modulos_estado(anterior.get("modulos_estado")),
            "orcamento": _orcamento(anterior),
        }
    ex = estado.get("executor") if not ilegivel and isinstance(estado.get("executor"), dict) else {}
    return {
        "config": {
            "ativa": cfg.get("ativa") is True,
            "suspensa": cfg.get("suspensa") is True,
            "versao": _int_ou_none(cfg.get("versao")),
            "atualizada_em": _iso_valido(cfg.get("atualizada_em")),
        },
        "estado": _lista_fixa(resumo[0], renovacao.ESTADOS_STATUS),
        "motivo_estado": resumo[1] if isinstance(resumo[1], str) and conexao._MOTIVO_RE.match(resumo[1]) else None,
        "ultima_renovacao_ok": _iso_valido(estado.get("ultima_renovacao_ok")) if not ilegivel else None,
        "episodio": episodio,
        "episodio_anterior": episodio_anterior,
        "orcamento": _orcamento(ep),
        "elegibilidade": _elegibilidade(estado, obs, agora, ilegivel),
        # Sem o id do executor: só quando foi visto, a trava e se há execução em andamento.
        "coletor_remoto": {
            "visto_em": _iso_valido(ex.get("visto_em")),
            "visto_ha_s": _segundos_desde(ex.get("visto_em"), agora),
            "trava_livre": _bool_ou_none(ex.get("trava_livre")),
            "execucao_em_andamento": (estado.get("execucao_atual") is not None) if not ilegivel else None,
        },
    }


def _modulos_estado(me) -> dict | None:
    """Estado por módulo do episódio (renovação seletiva), só campos fixos."""
    from src import renovacao

    if not isinstance(me, dict):
        return None
    saida = {}
    for m in renovacao.MODULOS:
        d = me.get(m)
        if not isinstance(d, dict):
            continue
        saida[m] = {
            "tentativas_automaticas": _int_ou_none(d.get("tentativas_automaticas")),
            "bloqueado": d.get("bloqueado") is True,
            "bloqueio_motivo": _lista_fixa(d.get("bloqueio_motivo"), renovacao.BLOQUEIO_MOTIVOS),
            "resolvido": d.get("resolvido") is True,
            "resolvido_em": _iso_valido(d.get("resolvido_em")),
            "liberado_em": _iso_valido(d.get("liberado_em")),
            "reexpirado_em": _iso_valido(d.get("reexpirado_em")),
        }
    return saida


def _execucao(ex: dict) -> dict:
    from src import renovacao

    g = ex.get("gatilho") if isinstance(ex.get("gatilho"), dict) else {}
    mods_brutos = ex.get("modulos") if isinstance(ex.get("modulos"), dict) else {}
    # Campos da renovação seletiva derivados como na API (também para execuções da versão anterior).
    try:
        pub = renovacao.execucao_publica({**ex, "modulos": mods_brutos}) or {}
    except Exception:
        pub = {}
    pub_mods = pub.get("modulos") if isinstance(pub.get("modulos"), dict) else {}
    modulos = {}
    for m in renovacao.MODULOS:
        d = mods_brutos.get(m) if isinstance(mods_brutos.get(m), dict) else {}
        modulos[m] = {
            "coleta": _lista_fixa(d.get("coleta"), renovacao.COLETA),
            "http": _int_ou_none(d.get("http")),
            "publicacao": _lista_fixa(d.get("publicacao"), renovacao.PUBLICACAO),
            "vinculo": _lista_fixa(d.get("vinculo"), renovacao.VINCULOS),
            "sessao_validada": _bool_ou_none(d.get("sessao_validada")),
            "situacao": _lista_fixa((pub_mods.get(m) or {}).get("situacao"), renovacao.SITUACOES),
            "motivo_situacao": _lista_fixa((pub_mods.get(m) or {}).get("motivo_situacao"),
                                           renovacao.MOTIVOS_NAO_EXECUTADO),
        }
    return {
        "criada_em": _iso_valido(ex.get("criada_em")),
        "inicio": _iso_valido(ex.get("inicio")),
        "fim": _iso_valido(ex.get("fim")),
        "tipo": _lista_fixa(ex.get("tipo"), renovacao.TIPOS),
        "estado": _lista_fixa(ex.get("estado"), renovacao.ESTADOS_EXECUCAO),
        "gatilho": {
            "motivo": _lista_fixa(g.get("motivo"), ("sessao_expirada", "manual")),
            "modulos": [m for m in (g.get("modulos") or []) if m in renovacao.MODULOS],
        },
        "duracao_ms": _int_ou_none(ex.get("duracao_ms")),
        "login": _lista_fixa(ex.get("login"), renovacao.LOGIN),
        "modulos_solicitados": [m for m in (pub.get("modulos_solicitados") or []) if m in renovacao.MODULOS],
        "resultado": _lista_fixa(pub.get("resultado"), renovacao.RESULTADOS),
        "modulos": modulos,
        "erro": _lista_fixa(ex.get("erro"), renovacao.ERROS),
        "janela_fechou_durante": ex.get("janela_fechou_durante") is True,
    }


def _renovacoes(desde: datetime, ate: datetime) -> tuple[list[dict], bool]:
    """Última versão de cada execução criada no período (registro + estado atual), cronológica."""
    from src import renovacao

    por_id = renovacao._ler_execucoes_registradas()
    try:
        estado, ilegivel = renovacao.ler_estado()
        if not ilegivel:
            for ex in (estado.get("execucao_atual"), estado.get("ultima_execucao")):
                if isinstance(ex, dict) and isinstance(ex.get("id"), str):
                    por_id[ex["id"]] = ex
    except Exception:
        pass
    itens = []
    for ex in por_id.values():
        criada = conexao.parse_iso(ex.get("criada_em"))
        if criada is None or criada < desde or criada > ate:
            continue
        itens.append((criada, _execucao(ex)))
    itens.sort(key=lambda par: par[0])
    truncado = len(itens) > MAX_RENOVACOES
    if truncado:
        itens = itens[-MAX_RENOVACOES:]
    return [ex for _, ex in itens], truncado


_HEX_COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
_ORIGENS_VINCULO = ("publicacao", "sonda", "manual")
# Janela para ligar o fim de uma queda a uma execução que publicou o módulo logo antes.
JANELA_RECUPERACAO_EXECUCAO = timedelta(minutes=15)


def _impressao_api() -> str | None:
    """Impressão do código da API (sha256 dos ``src/*.py``, 16 hex). Compara com um commit sem depender
    de git no contêiner: o mesmo cálculo sobre ``git archive`` do commit dá o mesmo valor."""
    try:
        h = hashlib.sha256()
        for arq in sorted(Path(__file__).resolve().parent.glob("*.py")):
            h.update(arq.name.encode("utf-8") + b"\0" + arq.read_bytes().replace(b"\r\n", b"\n") + b"\0")
        return h.hexdigest()[:16]
    except OSError:
        return None


def _commit_env(nome: str) -> str | None:
    valor = (os.environ.get(nome) or "").strip().lower()
    return valor if _HEX_COMMIT.match(valor) else None


def _versoes() -> dict:
    """Versões implantadas, quando disponíveis. O commit só vem de variável de ambiente opcional
    (``EDUIT_API_COMMIT``/``EDUIT_COLETOR_COMMIT``, hex); o coletor remoto não informa a própria
    versão, então sai ``null`` até a variável existir."""
    return {
        "api": {"commit": _commit_env("EDUIT_API_COMMIT"), "impressao_codigo": _impressao_api()},
        "coletor": {"commit": _commit_env("EDUIT_COLETOR_COMMIT")},
    }


def _todas_execucoes() -> list[dict]:
    from src import renovacao

    try:
        por_id = renovacao._ler_execucoes_registradas()
    except Exception:
        por_id = {}
    try:
        estado, ilegivel = renovacao.ler_estado()
        if not ilegivel:
            for ex in (estado.get("execucao_atual"), estado.get("ultima_execucao")):
                if isinstance(ex, dict) and isinstance(ex.get("id"), str):
                    por_id[ex["id"]] = ex
    except Exception:
        pass
    return [ex for ex in por_id.values() if isinstance(ex, dict)]


def _publicacao_valida(ex: dict, m: str) -> bool:
    d = (ex.get("modulos") or {}).get(m) if isinstance(ex.get("modulos"), dict) else None
    return isinstance(d, dict) and d.get("publicacao") == "ok" and d.get("sessao_validada") is True


def _publicacoes(execucoes: list[dict]) -> dict:
    """Por módulo: a última publicação válida (publicada e sessão validada) e a origem do vínculo atual
    do arquivo de sessão (publicacao/sonda/manual). Sem id de publicação nem hash."""
    from src import renovacao

    saida = {}
    for m in renovacao.MODULOS:
        ultima = None
        for ex in execucoes:
            fim = conexao.parse_iso(ex.get("fim"))
            if fim is None or not _publicacao_valida(ex, m):
                continue
            if ultima is None or fim > ultima[0]:
                ultima = (fim, ex)
        try:
            origem = session_store._read_meta_unlocked(m).get("origem")
        except Exception:
            origem = None
        saida[m] = {
            "ultima_valida_em": conexao.iso(ultima[0], ms=True) if ultima else None,
            "ultima_valida_tipo": _lista_fixa(ultima[1].get("tipo"), renovacao.TIPOS) if ultima else None,
            "vinculo_atual": _lista_fixa(origem, _ORIGENS_VINCULO),
        }
    return saida


_CAMPOS_QUEDA = ("em", "classe", "motivo", "etapa", "modo", "status_http", "origem", "queda_sinal",
                 "ping_destino", "ping_jsessionid", "ping_afinidade", "ping_marca", "ping_familia", "ping_caminho",
                 "ping_vs_formato", "get_destino", "get_jsessionid", "get_afinidade", "get_marca", "get_familia",
                 "get_caminho", "diag_falha")
_FALHAS = ("sessao_expirada", "indisponivel_siaa", "http_403", "inconclusivo", "falha")


def _origem_recuperacao(retorno: str | None, em: datetime, execucoes: list[dict], m: str) -> str:
    """De onde veio a volta do módulo: execução que publicou logo antes, a mesma sessão, ou outro."""
    for ex in execucoes:
        fim = conexao.parse_iso(ex.get("fim"))
        if fim is not None and fim <= em <= fim + JANELA_RECUPERACAO_EXECUCAO and _publicacao_valida(ex, m):
            return "renovacao_manual" if ex.get("tipo") == "manual" else "renovacao_automatica"
    return {"mesma_sessao": "espontanea", "mesma_sessao_com_execucao": "espontanea",
            "publicacao": "publicacao", "intervencao_externa": "intervencao_externa"}.get(retorno, "indeterminada")


def _quedas(sondas: list[dict], execucoes: list[dict]) -> dict:
    """Quedas e retornos do período, por módulo, a partir das sondas já sanitizadas.

    Uma queda começa na primeira sonda de falha depois de uma disponível (ou no início do período) e
    termina na próxima ``disponivel``. Eventos antigos, sem os campos de diagnóstico, entram com ``None``.
    """
    from src import renovacao

    saida = {}
    for m in renovacao.MODULOS:
        quedas, aberta = [], None
        for ev in sondas:
            if ev.get("modulo") != m:
                continue
            classe = ev.get("classe")
            if classe in _FALHAS and aberta is None:
                aberta = {"inicio": {c: ev.get(c) for c in _CAMPOS_QUEDA}, "fim": None}
                quedas.append(aberta)
            elif classe == "disponivel" and aberta is not None:
                em = conexao.parse_iso(ev.get("em"))
                ini = conexao.parse_iso(aberta["inicio"]["em"])
                aberta["fim"] = {
                    "em": ev.get("em"),
                    "retorno": ev.get("retorno"),
                    "queda_s": ev.get("queda_s"),
                    "duracao_observada_s": int((em - ini).total_seconds()) if em and ini else None,
                    "origem_recuperacao": _origem_recuperacao(ev.get("retorno"), em, execucoes, m) if em else None,
                }
                aberta = None
        saida[m] = {"quedas": quedas, "aberta": aberta is not None}
    return saida


def exportar(desde: datetime, ate: datetime, agora: datetime | None = None) -> dict:
    agora = (agora or conexao.agora_utc()).astimezone(timezone.utc)
    status = conexao.status_publico(agora)
    try:
        agenda_bruta, _ = conexao.ler_agenda()
    except Exception:
        agenda_bruta = conexao.agenda_padrao()
    w = status.get("worker") or {}
    pausa = status.get("pausa_manual") or {}
    disp = status.get("disponibilidade") or {}
    sondas, sondas_truncado = _sondas(desde, ate)
    renovacoes, ren_truncado = _renovacoes(desde, ate)
    execucoes = _todas_execucoes()
    return {
        "formato": FORMATO,
        "versao_formato": VERSAO_FORMATO,
        "exportado_em": conexao.iso(agora),
        "periodo": {"desde": conexao.iso(desde), "ate": conexao.iso(ate)},
        "agenda": _agenda(status),
        "intervalos": _intervalos(status, agenda_bruta),
        "worker": {
            "visto_em": _iso_valido(w.get("visto_em")),
            "iniciado_em": _iso_valido(w.get("iniciado_em")),
            "modo": _lista_fixa(w.get("modo"), ("get", "jsf")),
        },
        # Sem o texto livre do motivo da pausa.
        "pausa_manual": {"ativa": pausa.get("ativa") is True, "desde": _iso_valido(pausa.get("desde"))},
        "disponibilidade": {
            "estado": _lista_fixa(disp.get("estado"), _ESTADOS_DISPONIBILIDADE) or "desconhecido",
            "motivo": conexao.sanitizar_motivo(disp.get("motivo")) if disp.get("motivo") else None,
        },
        "modulos": _modulos(status),
        "renovacao": _renovacao_estado(agora),
        "versoes": _versoes(),
        "publicacoes": _publicacoes(execucoes),
        "quedas": _quedas(sondas, execucoes),
        "sondas": sondas,
        "renovacoes": renovacoes,
        "limites": {
            "max_sondas": MAX_SONDAS,
            "max_renovacoes": MAX_RENOVACOES,
            "truncado": sondas_truncado or ren_truncado,
        },
    }
