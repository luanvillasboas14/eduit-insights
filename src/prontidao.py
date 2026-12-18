"""Prontidão matinal da conexão SIAA (proposta; desligada por padrão).

O objetivo é começar o expediente (08:30–22:30 BRT) com as sessões disponíveis. A abertura da
agenda continua às 07:30 e a renovação automática não muda: aqui só se lê o que a API, o keepalive e
o executor já gravam. Nenhuma requisição ao SIAA, nenhuma ação.

Verificações (horários locais, padrão 07:50, 08:00 e 08:20; ``SIAA_PRONTIDAO_HORARIOS``):

- disponibilidade dos módulos (``conexao.status_publico``);
- saúde do executor (sinal do renovador) e do keepalive (sinal do worker);
- episódio bloqueado ou orçamento automático esgotado;
- renovação desativada ou suspensa;
- falha na abertura: execução automática de hoje (desde a abertura da agenda) que terminou em falha.

Um único incidente por dia (``prontidao|AAAA-MM-DD``), com o nível dos alertas escalonados (#96),
que sobe a cada verificação e nunca abre outro incidente:

| verificação | Acadêmico afetado | só Financeiro ou infraestrutura |
|---|---|---|
| 07:50 | aviso | aviso |
| 08:00 | atenção | aviso |
| 08:20 | crítico | atenção |

O Acadêmico é crítico. O Financeiro é secundário e sozinho nunca passa de atenção. Um módulo
indisponível com execução em andamento só conta como problema a partir da última verificação, quando
falta pouco para o expediente.

Sem duplicar alertas:

- cada causa tem o alerta que já a cobre (executor, keepalive, renovacao, renovacao_suspensa). Se todas
  as causas já estiverem em alertas ativos, a prontidão só fica registrada como coberta, sem aviso;
- da abertura da agenda até o início do expediente, ``modulo_indisponivel`` (#96) não abre: a prontidão
  é o aviso dessa fase. Depois das 08:30, enquanto a prontidão estiver ativa, ela cobre a mesma queda:
  a dos módulos ruins sem interrupção desde a preparação. Módulo que voltou e caiu de novo avisa à parte.

O incidente só nasce antes das 08:30 e acompanha o problema até a recuperação confirmada (mensagem de
recuperação) ou até o fim da janela (22:30), quando sai sem aviso. No dia seguinte é outro incidente.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from src import conexao, renovacao

TIPO = "prontidao"
FONTE = {TIPO: "status_publico"}
_ROTULO = {"academico": "Acadêmico", "financeiro": "Financeiro"}
_FALHAS = ("falhou", "incerta", "interrompida")
# Causa -> alerta existente que já avisa a mesma coisa (None: só a prontidão avisa).
COBERTURA_CAUSA = {"executor": "executor", "keepalive": "keepalive", "bloqueio": "renovacao",
                   "suspensa": "renovacao_suspensa", "abertura": "renovacao", "modulo": None}


def _hhmm(texto: str, padrao: time) -> time:
    try:
        h, m = str(texto).strip().split(":")
        return time(int(h), int(m))
    except (ValueError, TypeError):
        return padrao


@dataclass(frozen=True)
class ConfigProntidao:
    ativo: bool = False
    observar: bool = False
    horarios: tuple = (time(7, 50), time(8, 0), time(8, 20))
    inicio: time = time(8, 30)     # início do expediente
    fim: time = time(22, 30)       # fim do expediente

    @classmethod
    def do_ambiente(cls, env: dict | None = None) -> "ConfigProntidao":
        env = os.environ if env is None else env
        modo = (env.get("SIAA_PRONTIDAO") or "0").strip().lower()
        horarios = cls.horarios
        bruto = env.get("SIAA_PRONTIDAO_HORARIOS")
        if bruto:
            lidos = [_hhmm(h, time(0, 0)) for h in bruto.split(",")]
            if len(lidos) == 3 and lidos == sorted(lidos) and time(0, 0) not in lidos:
                horarios = tuple(lidos)
        return cls(ativo=modo == "1", observar=modo == "observar", horarios=horarios,
                   inicio=_hhmm(env.get("SIAA_EXPEDIENTE_INICIO") or "", cls.inicio),
                   fim=_hhmm(env.get("SIAA_EXPEDIENTE_FIM") or "", cls.fim))

    @property
    def liga(self) -> bool:
        return self.ativo or self.observar


def _local(agora: datetime) -> datetime:
    return agora.astimezone(conexao.FUSO)


def etapa(agora: datetime, cfg: ConfigProntidao) -> int | None:
    """0, 1 ou 2 (verificação já alcançada hoje); None antes da primeira ou depois do fim."""
    h = _local(agora).time()
    if h >= cfg.fim or h < cfg.horarios[0]:
        return None
    return max(i for i, hv in enumerate(cfg.horarios) if h >= hv)


def em_preparacao(agora: datetime, cfg: ConfigProntidao, agenda) -> bool:
    """Agenda aberta e ainda antes do expediente: ``modulo_indisponivel`` espera a prontidão."""
    try:
        aberta = isinstance(agenda, dict) and conexao.janela_aberta(agenda, agora)
    except Exception:
        aberta = False
    return cfg.liga and aberta and _local(agora).time() < cfg.inicio


def referencia(agora: datetime) -> str:
    return f"{TIPO}|{_local(agora).date().isoformat()}"


def descartar(inc: dict, agora: datetime, cfg: ConfigProntidao) -> bool:
    """Incidente de prontidão de outro dia ou depois do fim do expediente: sai sem aviso."""
    if inc.get("tipo") != TIPO:
        return False
    ref = str(inc.get("referencia") or "")
    hoje = referencia(agora)
    return not (ref == hoje or ref.startswith(hoje + "#")) or _local(agora).time() >= cfg.fim


def _abertura_de_hoje(inst: dict, agora: datetime) -> datetime:
    agenda = inst.get("agenda") if isinstance(inst.get("agenda"), dict) else {}
    ini = _hhmm(agenda.get("inicio") or "", time(7, 30))
    return datetime.combine(_local(agora).date(), ini, tzinfo=conexao.FUSO)


def legivel(d) -> bool:
    """Estado de módulo lido e conhecido. Ausente, incompleto ou fora da lista não é sessão saudável
    nem queda: é falta de leitura (nada fecha por ele)."""
    return isinstance(d, dict) and d.get("estado") in conexao.ESTADOS_MODULO


def causas(inst: dict, agora: datetime, et: int, executor_max_s: int, keepalive_max_s: int) -> list[tuple]:
    """Lista de (causa, módulo afetado ou None, texto). Só leitura do instantâneo."""
    saida: list[tuple] = []
    est = inst.get("renovacao") if isinstance(inst.get("renovacao"), dict) else {}
    st = inst.get("status_publico") if isinstance(inst.get("status_publico"), dict) else {}
    mods = st.get("modulos") if isinstance(st.get("modulos"), dict) else {}
    ex = est.get("execucao_atual") if isinstance(est.get("execucao_atual"), dict) else None
    em_curso = ex is not None and ex.get("estado") in ("pendente", "atribuida", "em_execucao")

    vis = conexao.parse_iso((est.get("executor") or {}).get("visto_em"))
    if vis is None or (agora - vis).total_seconds() > executor_max_s:
        saida.append(("executor", None, "executor sem sinal"))
    wk = conexao.parse_iso(((inst.get("status") or {}).get("worker") or {}).get("visto_em"))
    if wk is None or (agora - wk).total_seconds() > keepalive_max_s:
        saida.append(("keepalive", None, "keepalive sem sinal"))

    cfgr = est.get("config") if isinstance(est.get("config"), dict) else {}
    if cfgr.get("ativa") is False or cfgr.get("suspensa") is True:
        saida.append(("suspensa", None, "renovação automática desativada ou suspensa"))

    ep = est.get("episodio") if isinstance(est.get("episodio"), dict) else None
    if ep is not None:
        me = ep.get("modulos_estado") if isinstance(ep.get("modulos_estado"), dict) else {}
        orc = ep.get("orcamento") if isinstance(ep.get("orcamento"), dict) else {}
        limite, usadas = orc.get("limite"), orc.get("execucoes")
        esgotado = isinstance(limite, int) and isinstance(usadas, int) and usadas >= limite > 0
        bloq = [m for m, d in me.items() if isinstance(d, dict) and d.get("bloqueado") and not d.get("resolvido")]
        if ep.get("bloqueado") or bloq or esgotado:
            alvo = "academico" if ("academico" in bloq or (not bloq and "academico" in (ep.get("modulos") or []))) \
                else (bloq[0] if bloq else None)
            txt = "orçamento automático esgotado" if esgotado else "renovação bloqueada"
            nomes = ", ".join(_ROTULO.get(m, m) for m in bloq)
            saida.append(("bloqueio", alvo, f"{txt}{f' ({nomes})' if nomes else ''}; só pelo painel"))

    abertura = _abertura_de_hoje(inst, agora)
    # Qualquer execução de hoje (automática ou manual): uma recuperação manual posterior supera a falha.
    hoje = [e for e in inst.get("execucoes") or [] if isinstance(e, dict)
            and (conexao.parse_iso(e.get("criada_em")) or abertura - timedelta(1)) >= abertura]
    finais = [e for e in hoje if e.get("estado") in renovacao.ESTADOS_FINAIS]
    # Falha antiga só importa enquanto algum módulo lido não está válido.
    algum_ruim = any(legivel(mods.get(m)) and mods[m]["estado"] != "valida" for m in ("academico", "financeiro"))
    if finais and not em_curso and algum_ruim:
        ultima = max(finais, key=lambda e: e.get("fim") or e.get("criada_em") or "")
        if ultima.get("estado") in _FALHAS:
            alvo = "academico" if "academico" in (ultima.get("modulos_solicitados") or []) else None
            saida.append(("abertura", alvo, f"renovação de abertura terminou em {ultima.get('estado')}"))

    for m in ("academico", "financeiro"):
        d = mods.get(m)
        if not legivel(d) or d.get("estado") == "valida":
            continue  # sem leitura: nem saudável nem queda (o incidente fica congelado)
        # Até a última verificação, uma execução em andamento ainda pode resolver.
        if em_curso and et < 2:
            continue
        saida.append(("modulo", m, f"{_ROTULO[m]} {d.get('estado') or 'sem estado'}"))
    return saida


def nivel(et: int, lista: list[tuple], mods: dict) -> int:
    acad_ruim = legivel(mods.get("academico")) and mods["academico"]["estado"] != "valida"
    acad = acad_ruim or any(alvo == "academico" for _, alvo, _ in lista)
    return et if acad else min(et, 1)


def avaliar(inst: dict, agora: datetime, cfg: ConfigProntidao, memoria: dict, condicao,
            executor_max_s: int, keepalive_max_s: int):
    """Devolve (condições ativas por chave, fontes lidas). ``memoria`` guarda só o dia em que a
    prontidão nasceu (para continuar depois das 08:30). Fora do horário, nada."""
    ativas: dict = {}
    fontes: set = set()
    st = inst.get("status_publico")
    if not cfg.liga or not isinstance(st, dict) or not isinstance(inst.get("renovacao"), dict):
        return ativas, fontes  # sem leitura: nada abre e nada fecha
    mods_lidos = st.get("modulos") if isinstance(st.get("modulos"), dict) else {}
    if all(legivel(mods_lidos.get(m)) for m in ("academico", "financeiro")):
        fontes.add("status_publico")  # só com os dois módulos lidos o incidente pode fechar
    et = etapa(agora, cfg)
    try:
        aberta = isinstance(inst.get("agenda"), dict) and conexao.janela_aberta(inst["agenda"], agora)
    except Exception:
        aberta = False
    if et is None or not aberta:
        return ativas, fontes
    hoje = _local(agora).date().isoformat()
    antes = _local(agora).time() < cfg.inicio
    if not antes and memoria.get("dia") != hoje:
        return ativas, fontes  # depois do início do expediente a prontidão não nasce
    lista = causas(inst, agora, et, executor_max_s, keepalive_max_s)
    if not lista:
        if not antes and "status_publico" in fontes:
            memoria.pop("dia", None)  # recuperada com o expediente aberto: não renasce à tarde
            memoria.pop("ruins", None)
        return ativas, fontes
    mods = st.get("modulos") if isinstance(st.get("modulos"), dict) else {}
    # Módulos ruins sem interrupção desde a preparação: só a queda deles é a mesma da prontidão.
    ruins = [m for m in ("academico", "financeiro") if not legivel(mods.get(m)) or mods[m]["estado"] != "valida"]
    if not antes:
        ruins = [m for m in ruins if m in (memoria.get("ruins") or [])]
    memoria.update(dia=hoje, ruins=ruins)
    nv = nivel(et, lista, mods)
    estados = "; ".join(f"{_ROTULO[m]}: {mods[m]['estado'] if legivel(mods.get(m)) else 'sem leitura'}"
                        for m in ("academico", "financeiro"))
    itens = "; ".join(t for _, _, t in lista)
    hora = _local(agora).strftime("%H:%M")
    falta = int((datetime.combine(_local(agora).date(), cfg.inicio, tzinfo=conexao.FUSO) - _local(agora))
                .total_seconds() // 60)
    prazo = f"faltam {falta} min para o expediente" if falta > 0 else "expediente em andamento"
    cobertura = tuple(dict.fromkeys(COBERTURA_CAUSA.get(c) for c, _, _ in lista))
    c = condicao(TIPO, referencia(agora),
                 f"SIAA: prontidão {hora} ({prazo}). {estados}. Problemas: {itens}.",
                 "prontidão do expediente", titulo="Prontidão do expediente", modulo="Acadêmico e Financeiro",
                 motivo=f"{itens}.", nivel=nv)
    ativas[c.chave] = (c, cobertura)
    return ativas, fontes


def coberta(cobertura: tuple, tipos_ativos: set) -> str | None:
    """Coberta só se TODAS as causas têm um alerta ativo que as avisa."""
    if cobertura and None not in cobertura and set(cobertura) <= tipos_ativos:
        return ",".join(cobertura)
    return None


def mesma_queda(memoria: dict, modulo) -> bool:
    """A queda deste módulo (rótulo do alerta) é a que a prontidão já avisou? Módulo que voltou e caiu de
    novo é outra queda e tem o alerta dele."""
    return any(_ROTULO.get(m) == modulo for m in memoria.get("ruins") or [])


def texto_recuperado(inc: dict, agora: datetime) -> str | None:
    if inc.get("tipo") != TIPO:
        return None
    return f"SIAA: prontidão normalizada às {_local(agora).strftime('%H:%M')} (sessões disponíveis)."
