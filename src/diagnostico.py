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
from datetime import datetime, timedelta, timezone

from src import conexao, session_store

FORMATO = "conexao-siaa-diagnostico"
VERSAO_FORMATO = 1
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


def _renovacao_estado(agora: datetime) -> dict:
    """Recorte do estado da renovação, calculado sem gravar (cópia do estado)."""
    from src import renovacao

    try:
        estado, ilegivel = renovacao.ler_estado()
    except Exception:
        estado, ilegivel = renovacao.estado_padrao(), True
    if ilegivel:
        cfg = estado["config"]
        resumo = ("bloqueada", "estado_ilegivel")
    else:
        estado = copy.deepcopy(estado)
        obs = renovacao.observar(agora)
        renovacao._manter(estado, obs, agora)  # só na cópia: nada é gravado
        cfg = estado["config"]
        resumo = renovacao._resumo(estado, obs, agora)[:2]
    ep = estado.get("episodio") if not ilegivel else None
    episodio = None
    if isinstance(ep, dict):
        episodio = {
            "desde": _iso_valido(ep.get("desde")),
            "modulos": [m for m in (ep.get("modulos") or []) if m in renovacao.MODULOS],
            "motivo": _lista_fixa(ep.get("motivo"), ("sessao_expirada",)),
            "tentativas_automaticas": _int_ou_none(ep.get("tentativas_automaticas")),
            "bloqueado": ep.get("bloqueado") is True,
            "bloqueio_motivo": _lista_fixa(ep.get("bloqueio_motivo"), renovacao.BLOQUEIO_MOTIVOS),
            "modulos_estado": _modulos_estado(ep.get("modulos_estado")),
        }
    return {
        "config": {
            "ativa": cfg.get("ativa") is True,
            "suspensa": cfg.get("suspensa") is True,
            "versao": _int_ou_none(cfg.get("versao")),
        },
        "estado": _lista_fixa(resumo[0], renovacao.ESTADOS_STATUS),
        "motivo_estado": resumo[1] if isinstance(resumo[1], str) and conexao._MOTIVO_RE.match(resumo[1]) else None,
        "ultima_renovacao_ok": _iso_valido(estado.get("ultima_renovacao_ok")) if not ilegivel else None,
        "episodio": episodio,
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
        "sondas": sondas,
        "renovacoes": renovacoes,
        "limites": {
            "max_sondas": MAX_SONDAS,
            "max_renovacoes": MAX_RENOVACOES,
            "truncado": sondas_truncado or ren_truncado,
        },
    }
