"""Alertas escalonados da conexão SIAA (proposta; desligada por padrão).

Regras puras sobre o mesmo instantâneo que ``alertas.coletar`` já lê (somente leitura dos arquivos da
API, do keepalive e do executor), mais o estado real dos módulos de ``conexao.status_publico`` (que já
resolve agenda, pausa manual e pausa por indisponibilidade). Nada aqui consulta o SIAA nem envia
nada para fora: quem entrega é o transporte de ``alertas`` (padrão: só o log; o painel puxa
``GET /alertas``).

Tipos (cada um pode ser desligado em ``SIAA_ESC_DESLIGADOS``):

- ``modulo_indisponivel``: módulo em estado ruim por ``modulo_min`` (15) minutos **contados só com a
  agenda aberta e sem pausa** (o tempo de noite e de pausa não conta). Um incidente por módulo e por
  queda; a identidade é a última confirmação válida antes da queda.
- ``recorrencia``: o mesmo módulo cai de novo (expirada/indisponível) até ``recorrencia_min`` (60)
  minutos depois de uma recuperação confirmada de uma queda que chegou a alertar.
- ``episodio``: episódio de renovação aberto, com nível que sobe: aberto há ``episodio_min`` (30)
  minutos -> nível 1; orçamento automático esgotado -> nível 2. Mesmo incidente (mesma ocorrência)
  nos dois níveis: a subida gera um único aviso ``escalado`` por nível, nunca um incidente novo.
- ``execucao_pendente``: execução criada e não assumida pelo executor por ``pendente_min`` (5)
  minutos (executor sem a atividade esperada; o sinal de vida do executor é o alerta ``executor``).
- ``execucao_prazo``: execução ativa há mais de ``prazo_s`` (600 s, o limite da API) desde o início.
- ``renovacao_suspensa``: renovação automática suspensa há mais de ``suspensa_min`` (240) minutos,
  medido só com a agenda aberta (a suspensão é uma pausa intencional; só a duração é o alerta).

A recuperação confirmada é o evento ``recuperado`` de ``alertas.ciclo``. Para os tipos daqui ela só
sai com evidência positiva: módulo ``valida`` (sonda que confirmou a sessão), episódio encerrado,
execução encerrada, suspensão retirada. Estado neutro (fora da agenda, pausa manual, pausa por
indisponibilidade, desatualizada, sem dados) congela o incidente: não abre, não sobe de nível e não
fecha. Fonte ilegível também congela (regra de ``alertas``).

Memória (``alertas_estado.json`` -> ``escalonados``): só horários e contadores por módulo, para somar
o tempo em agenda e lembrar a última recuperação. Perder a memória atrasa a abertura (conta de novo)
e esquece recorrências; nunca duplica: a identidade vem dos próprios dados.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src import conexao, renovacao

TIPOS = ("modulo_indisponivel", "recorrencia", "episodio", "execucao_pendente", "execucao_prazo",
         "renovacao_suspensa")
# Fonte de cada tipo para o fechamento (sem leitura da fonte, o incidente não fecha).
FONTE = {"modulo_indisponivel": "status_publico", "recorrencia": "status_publico", "episodio": "renovacao",
         "execucao_pendente": "renovacao", "execucao_prazo": "renovacao", "renovacao_suspensa": "renovacao"}
NIVEIS = {0: "aviso", 1: "atencao", 2: "critico"}
ESTADOS_RUINS = ("expirada", "indisponivel", "inconclusiva", "atualizacao_manual")
ESTADOS_QUEDA = ("expirada", "indisponivel")  # recorrência: só queda definitiva, não oscilação
ESTADO_BOM = "valida"
_ROTULO = {"academico": "Acadêmico", "financeiro": "Financeiro", "inscricoes": "Inscrições"}


@dataclass(frozen=True)
class ConfigEscalonada:
    ativo: bool = False
    observar: bool = False            # só log: avalia num estado-sombra e nada vai ao painel
    modulo_min: int = 15
    episodio_min: int = 30
    recorrencia_min: int = 60
    pendente_min: int = 5
    prazo_s: int = 600
    suspensa_min: int = 240
    recuperacao: bool = True          # avisar recuperação confirmada dos tipos daqui
    desligados: frozenset = field(default_factory=frozenset)

    @classmethod
    def do_ambiente(cls, env: dict | None = None) -> "ConfigEscalonada":
        env = os.environ if env is None else env

        def inteiro(nome: str, padrao: int, minimo: int) -> int:
            try:
                return max(minimo, int(env.get(nome, "") or padrao))
            except ValueError:
                return padrao

        desligados = frozenset(t.strip() for t in (env.get("SIAA_ESC_DESLIGADOS") or "").split(",")
                               if t.strip() in TIPOS)
        return cls(
            ativo=(env.get("SIAA_ALERTAS_ESCALONADOS") or "0").strip() == "1",
            observar=(env.get("SIAA_ALERTAS_ESCALONADOS") or "").strip().lower() == "observar",
            modulo_min=inteiro("SIAA_ESC_MODULO_MIN", 15, 1),
            episodio_min=inteiro("SIAA_ESC_EPISODIO_MIN", 30, 1),
            recorrencia_min=inteiro("SIAA_ESC_RECORRENCIA_MIN", 60, 1),
            pendente_min=inteiro("SIAA_ESC_PENDENTE_MIN", 5, 1),
            prazo_s=inteiro("SIAA_ESC_PRAZO_S", 600, 60),
            suspensa_min=inteiro("SIAA_ESC_SUSPENSA_MIN", 240, 1),
            recuperacao=(env.get("SIAA_ESC_RECUPERACAO") or "1").strip() != "0",
            desligados=desligados,
        )

    def liga(self, tipo: str) -> bool:
        return (self.ativo or self.observar) and tipo not in self.desligados


@dataclass(frozen=True)
class Avaliacao:
    """Condições ativas (por chave), chaves congeladas e fontes lidas."""
    ativas: dict
    congeladas: set
    fontes: set


def coletar_status(agora: datetime) -> dict | None:
    try:
        st = conexao.status_publico(agora)
        return st if isinstance(st, dict) else None
    except Exception:
        return None


def _min(segundos: float) -> int:
    return int(segundos // 60)


def _hora(dt: datetime | None) -> str:
    return "—" if dt is None else dt.astimezone(conexao.FUSO).strftime("%d/%m %H:%M")


def _janela_livre(inst: dict, agora: datetime) -> bool:
    """Agenda aberta e sem pausa manual: só assim o tempo conta e algo abre ou sobe de nível."""
    agenda = inst.get("agenda")
    try:
        aberta = isinstance(agenda, dict) and conexao.janela_aberta(agenda, agora)
    except Exception:
        aberta = False
    st = inst.get("status_publico") or {}
    pausa = (st.get("pausa_manual") or {}).get("ativa") is True
    disp = (st.get("disponibilidade") or {}).get("estado")
    return aberta and not pausa and disp != "pausa"


def avaliar(inst: dict, agora: datetime, cfg: ConfigEscalonada, memoria: dict, condicao,
            segurar_modulos: bool = False) -> Avaliacao:
    """``condicao`` é a fábrica ``alertas.Condicao`` (evita import circular). ``memoria`` é mutada."""
    ativas: dict = {}
    congeladas: set = set()
    fontes: set = set()
    if not (cfg.ativo or cfg.observar):
        return Avaliacao(ativas, congeladas, fontes)
    livre = _janela_livre(inst, agora)
    _modulos(inst, agora, cfg, memoria, condicao, livre, ativas, congeladas, fontes, segurar_modulos)
    _renovacao(inst, agora, cfg, memoria, condicao, livre, ativas, congeladas, fontes)
    return Avaliacao(ativas, congeladas, fontes)


def _modulos(inst, agora, cfg, memoria, condicao, livre, ativas, congeladas, fontes, segurar=False) -> None:
    """``segurar``: preparação do expediente com a prontidão ligada; o tempo conta, mas
    ``modulo_indisponivel`` só abre depois (a prontidão é o aviso dessa fase)."""
    st = inst.get("status_publico")
    if not isinstance(st, dict) or not isinstance(st.get("modulos"), dict):
        return  # sem leitura: nada abre e nada fecha (fonte ausente)
    fontes.add("status_publico")
    mem = memoria.setdefault("modulos", {})
    intervalo = max(15, int(memoria.get("intervalo_s") or 60))
    for m in renovacao.modulos_ativos():
        dados = st["modulos"].get(m)
        if not isinstance(dados, dict):
            continue
        estado = dados.get("estado")
        t = mem.get(m) if isinstance(mem.get(m), dict) else None
        if estado == ESTADO_BOM:
            if t is not None:
                if t.get("alertado"):
                    memoria.setdefault("recuperacoes", {})[m] = conexao.iso(agora)
                del mem[m]
            continue
        if estado not in ESTADOS_RUINS or not livre:
            # Neutro (fora da agenda, pausa, desatualizada, sem dados): congela o que houver.
            if t is not None:
                t["visto_em"] = conexao.iso(agora)
                for tipo in ("modulo_indisponivel", "recorrencia"):
                    congeladas.add(_chave(condicao, tipo, _referencia(m, t)))
            continue
        if t is None:
            t = mem[m] = {"desde": conexao.iso(agora), "acumulado_s": 0, "visto_em": conexao.iso(agora),
                          "ultima_confirmacao": dados.get("ultima_confirmacao"), "alertado": False}
        else:
            visto = conexao.parse_iso(t.get("visto_em")) or agora
            # Um ciclo perdido não vira meia hora de queda: no máximo dois intervalos por ciclo.
            t["acumulado_s"] = int(t.get("acumulado_s") or 0) + int(min(max(0.0, (agora - visto).total_seconds()),
                                                                     2 * intervalo))
            t["visto_em"] = conexao.iso(agora)
        ref = _referencia(m, t)
        rot = _ROTULO.get(m, m)
        recorrente = False
        if cfg.liga("recorrencia") and (estado in ESTADOS_QUEDA or t.get("recorrente")):
            rec = conexao.parse_iso((memoria.get("recuperacoes") or {}).get(m))
            inicio = conexao.parse_iso(t.get("desde")) or agora
            if rec is not None and timedelta(0) <= inicio - rec <= timedelta(minutes=cfg.recorrencia_min):
                c = condicao("recorrencia", ref,
                             f"SIAA: {rot} caiu de novo ({estado}) {_min((inicio - rec).total_seconds())} min depois "
                             f"de se recuperar ({_hora(rec)}).", f"recorrência no {rot}",
                             titulo=f"{rot}: queda recorrente", modulo=rot,
                             motivo=f"Nova queda ({estado}) até {cfg.recorrencia_min} min após a recuperação de "
                                    f"{_hora(rec)}.", nivel=1)
                ativas[c.chave] = c
                recorrente = t["recorrente"] = t["alertado"] = True
        if segurar and t.get("alertado"):
            # Queda já avisada na véspera e ainda aberta: segurar não é recuperação, o aviso só congela.
            congeladas.add(_chave(condicao, "modulo_indisponivel", ref))
        # Queda recorrente já avisada (nível acima): não repete como "indisponível" na mesma queda.
        if cfg.liga("modulo_indisponivel") and not recorrente and not segurar \
                and t["acumulado_s"] >= cfg.modulo_min * 60:
            t["alertado"] = True
            c = condicao("modulo_indisponivel", ref,
                         f"SIAA: {rot} indisponível ({estado}) há {_min(t['acumulado_s'])} min de agenda aberta "
                         f"(desde {_hora(conexao.parse_iso(t['desde']))}).", f"{rot} disponível",
                         titulo=f"{rot} indisponível", modulo=rot,
                         motivo=f"Estado {estado} por {_min(t['acumulado_s'])} min com a agenda aberta.", nivel=0)
            ativas[c.chave] = c


def _referencia(m: str, t: dict) -> str:
    """Identidade da queda: a última confirmação válida antes dela (dado da sonda, parado durante a
    queda). Perder a memória não troca o id. Sem nenhuma confirmação, vale a 1ª detecção."""
    conf = t.get("ultima_confirmacao")
    return f"{m}|{conf}" if conf else f"{m}|sem-confirmacao|{t.get('desde')}"


def _chave(condicao, tipo: str, ref: str) -> str:
    return condicao(tipo, ref, "", "").chave


def _renovacao(inst, agora, cfg, memoria, condicao, livre, ativas, congeladas, fontes) -> None:
    estado = inst.get("renovacao")
    if not isinstance(estado, dict):
        return
    fontes.add("renovacao")
    ep = estado.get("episodio") if isinstance(estado.get("episodio"), dict) else None
    if ep is not None and cfg.liga("episodio"):
        desde = conexao.parse_iso(ep.get("desde"))
        ref = f"episodio|{ep.get('desde')}"
        orc = ep.get("orcamento") if isinstance(ep.get("orcamento"), dict) else {}
        limite, execs = orc.get("limite"), orc.get("execucoes")
        esgotado = isinstance(limite, int) and isinstance(execs, int) and execs >= limite > 0
        idade = (agora - desde).total_seconds() if desde else 0
        nivel = 2 if esgotado else (1 if idade >= cfg.episodio_min * 60 else None)
        mods = ", ".join(_ROTULO.get(m, m) for m in (ep.get("modulos") or [])) or "Renovação"
        if nivel is not None and livre:
            motivo = (f"Orçamento automático esgotado ({execs} de {limite}); nova tentativa só pelo painel."
                      if esgotado else f"Episódio aberto há {_min(idade)} min.")
            c = condicao("episodio", ref, f"SIAA: renovação em aberto desde {_hora(desde)} ({mods}). {motivo}",
                         "episódio de renovação", titulo="Renovação SIAA em aberto", modulo=mods,
                         motivo=motivo, nivel=nivel)
            ativas[c.chave] = c
        elif nivel is not None or not livre:
            congeladas.add(_chave(condicao, "episodio", ref))
    ex = estado.get("execucao_atual") if isinstance(estado.get("execucao_atual"), dict) else None
    if ex is not None:
        criada = conexao.parse_iso(ex.get("criada_em"))
        ref = f"execucao|{ex.get('criada_em')}"
        if cfg.liga("execucao_pendente") and ex.get("estado") == "pendente" and criada \
                and agora - criada >= timedelta(minutes=cfg.pendente_min):
            c = condicao("execucao_pendente", ref,
                         f"SIAA: renovação criada às {_hora(criada)} e não assumida pelo executor há "
                         f"{_min((agora - criada).total_seconds())} min.", "execução assumida",
                         titulo="Executor sem a atividade esperada", modulo="Renovação automática",
                         motivo="Execução pendente sem executor.", nivel=1)
            ativas[c.chave] = c
        inicio = conexao.parse_iso(ex.get("inicio")) or criada
        if cfg.liga("execucao_prazo") and ex.get("estado") in ("atribuida", "em_execucao") and inicio \
                and (agora - inicio).total_seconds() > cfg.prazo_s:
            c = condicao("execucao_prazo", ref,
                         f"SIAA: renovação iniciada às {_hora(inicio)} passou do prazo "
                         f"({int((agora - inicio).total_seconds())} s de {cfg.prazo_s} s).", "execução encerrada",
                         titulo="Renovação acima do prazo", modulo="Renovação automática",
                         motivo=f"Execução ativa além de {cfg.prazo_s} s.", nivel=2)
            ativas[c.chave] = c
    cfgr = estado.get("config") if isinstance(estado.get("config"), dict) else {}
    if cfg.liga("renovacao_suspensa") and cfgr.get("suspensa") is True:
        desde = conexao.parse_iso(cfgr.get("atualizada_em"))
        ref = f"suspensa|{cfgr.get('atualizada_em')}"
        mem = memoria.setdefault("suspensa", {})
        if mem.get("ref") != ref:
            mem.clear()
            mem.update({"ref": ref, "acumulado_s": 0, "visto_em": conexao.iso(agora)})
        visto = conexao.parse_iso(mem.get("visto_em")) or agora
        if livre:
            intervalo = max(15, int(memoria.get("intervalo_s") or 60))
            mem["acumulado_s"] = int(mem.get("acumulado_s") or 0) + int(min(max(0.0, (agora - visto).total_seconds()),
                                                                           2 * intervalo))
        mem["visto_em"] = conexao.iso(agora)
        if mem["acumulado_s"] >= cfg.suspensa_min * 60 and livre:
            c = condicao("renovacao_suspensa", ref,
                         f"SIAA: renovação automática suspensa desde {_hora(desde)} "
                         f"({_min(mem['acumulado_s'])} min de agenda aberta).", "renovação retomada",
                         titulo="Renovação automática suspensa", modulo="Renovação automática",
                         motivo=f"Suspensa há mais de {cfg.suspensa_min} min de agenda aberta.", nivel=0)
            ativas[c.chave] = c
        elif mem["acumulado_s"] >= cfg.suspensa_min * 60:
            congeladas.add(_chave(condicao, "renovacao_suspensa", ref))
    else:
        memoria.pop("suspensa", None)


# Mesma causa provável: o alerta coberto não notifica enquanto o que cobre estiver ativo.
COBERTURA = {"execucao_pendente": ("executor",), "modulo_indisponivel": ("prontidao",)}


def cobertos(candidatas: dict, ativas_reais: dict) -> dict:
    """chave da condição coberta -> tipo que a cobre (só se o que cobre está ativo agora)."""
    tipos_ativos = {c.tipo for c in ativas_reais.values()}
    saida = {}
    for chave, c in candidatas.items():
        por = next((t for t in COBERTURA.get(c.tipo, ()) if t in tipos_ativos), None)
        if por:
            saida[chave] = por
    return saida


class TransporteObservacao:
    """Modo observação: só o log, com prefixo próprio; nunca chega ao painel."""

    def enviar(self, mensagem: dict) -> bool:
        print(f"[alerta-observacao:{mensagem['evento']}:{mensagem.get('tipo')}:{mensagem.get('nivel', '-')}] "
              f"{mensagem['texto']}", flush=True)
        return True


def texto_recuperado(inc: dict, agora: datetime) -> str | None:
    """Texto da recuperação confirmada dos tipos daqui (None = tipo de ``alertas``)."""
    if inc.get("tipo") not in TIPOS:
        return None
    aberto = conexao.parse_iso(inc.get("aberto_em"))
    dur = f" após {_min((agora - aberto).total_seconds())} min" if aberto else ""
    return f"SIAA: {inc.get('rotulo')} — recuperação confirmada às {_hora(agora)}{dur} (aberto em {_hora(aberto)})."
