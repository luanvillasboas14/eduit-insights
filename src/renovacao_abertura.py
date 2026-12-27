"""Reavaliação de um episódio técnico herdado, uma vez por abertura da agenda. Desligada por padrão.

O episódio da renovação não tem noção de dia: só fecha quando todos os módulos se recuperam. Um bloqueio
técnico (ou o orçamento gasto) na véspera continuava valendo às 07:30 e o sistema nem tentava renovar. Foi
o que aconteceu em 13 das 28 aberturas entre 17/11 e 18/12/2026.

Liga com ``SIAA_RENOVACAO_ABERTURA=1`` **e** a política de repetição (``SIAA_RENOVACAO_REPETICAO=1``).

Não zera limites: o episódio herdado é arquivado e um novo nasce da evidência de hoje, com orçamento
**menor** que o de um episódio comum (``LIMITE_HERDADO`` contra 3), uma vez por dia de agenda e no máximo
``MAX_SEM_SUCESSO`` aberturas seguidas sem recuperação. Condições, todas necessárias:

- renovação ativa, sem suspensão, sem pausa, agenda aberta e nenhuma execução em andamento;
- o episódio começou antes da abertura de hoje e já gastou tentativa (ou tem módulo bloqueado);
- nenhuma execução desse episódio hoje: a reavaliação vem antes da primeira tentativa do dia, nunca depois
  de uma falha do próprio dia;
- sonda de hoje, depois da abertura, provando a expiração do cookie **atual** (a mesma evidência de sempre);
- nenhuma falha de autenticação em aberto: recusa de credencial, conta, código ou política, ou falha de
  login em que a credencial pode ter saído. Essas continuam esperando uma pessoa. Um login certo posterior,
  no mesmo episódio, encerra a dúvida.

Resultado incerto e execução interrompida entram só aqui, nunca no mesmo dia: a sonda nova prova que o
cookie publicado, qualquer que seja, está expirado, então não há publicação boa a preservar. Se a credencial
saiu e o login não foi confirmado, não entram: a dúvida é de autenticação e espera uma pessoa. O mesmo vale
para uma execução interrompida durante o login, mesmo sem o aviso de credencial (queda do servidor entre o
envio e o aviso). Interrompida depois do login confirmado entra: a credencial foi aceita.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from src import conexao
from src.conexao import iso, parse_iso

ATIVA_ENV = "SIAA_RENOVACAO_ABERTURA"
LIMITE_HERDADO = 2          # execuções automáticas do episódio reavaliado (comum: 3)
ETAPAS_DE_LOGIN = ("login_local", "login_remoto", "credenciais_enviadas")
MAX_SEM_SUCESSO = 5         # aberturas seguidas sem recuperar; depois, só uma pessoa
ESPERA_SONDAS_S = 600       # espera as sondas de todos os módulos parados (um login só para os dois)


def ativa() -> bool:
    from src import renovacao

    return renovacao.repeticao_ativa() and os.environ.get(ATIVA_ENV, "").strip() == "1"


def inicio_da_janela(agora: datetime) -> datetime | None:
    """Início da janela de agenda aberta agora. None: sem agenda, ilegível ou fechada."""
    try:
        agenda, ilegivel = conexao.ler_agenda()
        if ilegivel or not agenda.get("ativa"):
            return None
        abertas = [ini for ini, fim in conexao._janelas(agenda, agora, 0) if ini <= agora < fim]
    except Exception:  # noqa: BLE001 — sem certeza da abertura, não reavalia
        return None
    return max(abertas) if abertas else None


def _etapa(ex: dict) -> str | None:
    return (ex.get("ultimo_progresso") or {}).get("etapa")


def _autenticou(ex: dict) -> bool:
    """O próprio executor informou etapa posterior ao login nesta execução."""
    from src import renovacao as r

    etapa = _etapa(ex)
    return etapa in r.ETAPAS and r.ETAPAS.index(etapa) >= r.ETAPAS.index("autenticado")


def autenticacao_em_aberto(execucoes: list[dict]) -> bool:
    """Depois do último login certo, houve recusa ou falha de login com credencial possivelmente enviada?"""
    from src import renovacao as r

    pendente = False
    for ex in sorted(execucoes, key=lambda e: str(e.get("criada_em"))):
        if ex.get("estado") == "cancelada":
            continue
        erro, ev = ex.get("erro"), ex.get("evidencia") or {}
        falha_login = erro in r.ERROS_LOGIN or (erro is None and ex.get("login") == "falhou")
        if erro in r.ERROS_INTERVENCAO:
            pendente = True
        elif ex.get("login") == "ok":
            pendente = False
        elif ex.get("estado") in ("interrompida", "incerta") and _autenticou(ex):
            pendente = False  # o executor sumiu depois do login aceito: não há dúvida de credencial
        elif ex.get("estado") in ("interrompida", "incerta") and (
                ex.get("credenciais_enviadas") or _etapa(ex) in ETAPAS_DE_LOGIN):
            # Queda no meio do login: a credencial pode ter saído sem que o aviso chegasse.
            pendente = True
        elif falha_login and ex.get("credenciais_enviadas") and not (
                ev.get("credencial_na_etapa") == "nao" and ev.get("etapa") == "login_remoto"):
            # "nao" em ``login_local`` com credencial enviada é contraditório: conta como pendente.
            pendente = True
        elif ex.get("credenciais_enviadas") and ex.get("login") != "ok" and ev.get("credencial_na_etapa") != "nao" and (
                "login_remoto" in (ev.get("etapa"), (ex.get("ultimo_progresso") or {}).get("etapa"))):
            # Falha técnica ou de prazo já no login remoto, sem confirmação da credencial.
            pendente = True
    return pendente


def _execucoes_do_episodio(estado: dict, ep: dict) -> list[dict]:
    from src import renovacao as r

    todas = {**r._ler_execucoes_registradas(), **r._execs(estado)}
    return [e for e in todas.values() if e.get("episodio_id") == ep["id"]]


def _parado(ep: dict, d: dict) -> bool:
    orc = ep["orcamento"]
    return bool(d["bloqueado"] or (d["tentativas_automaticas"] > 0 and not d.get("repetir"))
                or orc["execucoes"] >= orc["limite"])


def reavaliar(estado: dict, obs: dict, agora: datetime) -> bool:
    """Troca o episódio herdado por um novo, se todas as condições valem. Devolve se trocou."""
    from src import renovacao as r

    ep, cfg = estado.get("episodio"), estado["config"]
    if not ativa() or ep is None or estado.get("execucao_atual") is not None:
        return False
    if (not cfg["ativa"] or cfg["suspensa"] or not obs["ok"] or obs["agenda_ilegivel"] or not obs["agenda_aberta"]
            or obs["pausa_ativa"] or obs["pausa_ilegivel"] or obs["disponibilidade"] not in ("disponivel", "expirada")):
        return False
    inicio = inicio_da_janela(agora)
    if inicio is None or parse_iso(ep["desde"]) >= inicio:
        return False
    me = ep["modulos_estado"]
    pendentes = [m for m in r.modulos_ativos() if m in me and not me[m]["resolvido"]]
    parado = any(_parado(ep, me[m]) for m in pendentes)
    if not parado and not (pendentes and ep["orcamento"]["execucoes"] > 0):
        return False
    anterior = ep.get("reavaliado") or {}
    vezes = int(anterior.get("vezes") or 0) + 1
    if vezes > MAX_SEM_SUCESSO:
        return False

    def sondado(m: str) -> bool:
        em = (obs["modulos"].get(m) or {}).get("em")
        return em is not None and em >= inicio

    # Com repetição ainda liberada na política comum não se espera: ela começaria antes da reavaliação.
    if parado and not all(sondado(m) for m in pendentes) and agora < inicio + timedelta(seconds=ESPERA_SONDAS_S):
        return False  # um módulo ainda não foi sondado hoje: esperar junta os dois num login só
    if any(me[m].get("recuperacao_vista_em") for m in pendentes):
        return False  # recuperação em confirmação
    corte = parse_iso(estado.get("corte_evidencia"))
    expirados = {}
    for m, d in obs["modulos"].items():
        if r._evidencia_valida(d, estado, agora) and d["em"] >= inicio and (corte is None or d["em"] > corte):
            expirados[m] = d["em"]
    if not any(m in expirados for m in pendentes):
        return False
    execucoes = _execucoes_do_episodio(estado, ep)
    if ep["orcamento"]["execucoes"] > 0 and not execucoes:
        return False  # histórico do episódio não encontrado: não há como afastar falha de autenticação
    if any(e.get("estado") != "cancelada" and (parse_iso(e.get("criada_em")) or agora) >= inicio for e in execucoes):
        return False  # o dia já teve a sua tentativa: vale o resultado dela
    if autenticacao_em_aberto(execucoes):
        return False
    desde = min(expirados.values())
    estado["episodio_encerrado"] = {
        "id": ep["id"], "desde": ep["desde"], "encerrado_em": iso(agora, ms=True), "motivo": "reavaliado_na_abertura",
        "modulos_estado": json.loads(json.dumps(me)), "orcamento": json.loads(json.dumps(ep["orcamento"])),
        "canceladas_automaticas": ep.get("canceladas_automaticas", 0), "fora_do_escopo": [],
    }
    orc = r._orcamento_vazio()
    orc["limite"] = LIMITE_HERDADO
    orc["liberacoes"] = ep["orcamento"]["liberacoes"]
    novo = {
        "id": r._episodio_id(desde), "desde": iso(desde, ms=True), "modulos": sorted(expirados),
        "motivo": "sessao_expirada", "tentativas_automaticas": 0, "bloqueado": False, "bloqueio_motivo": None,
        "liberado_em": None, "canceladas_automaticas": 0, "ultima_cancelada_em": None, "orcamento": orc,
        "modulos_estado": {m: r._modulo_estado_vazio() for m in sorted(expirados)},
        # Início e id do primeiro episódio da sequência: mantêm o mesmo incidente nos alertas.
        "reavaliado": {"em": iso(agora, ms=True), "vezes": vezes, "anterior": ep["id"],
                       "desde": anterior.get("desde") or ep["desde"]},
    }
    r._derivar_episodio(novo)
    estado["episodio"] = novo
    return True
