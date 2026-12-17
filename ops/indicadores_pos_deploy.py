"""Indicadores por módulo a partir de um instante de implantação (reutilizável, só leitura de cópias).

Uso (na raiz do repositório):

    python -m ops.indicadores_pos_deploy <pasta_com_copias> --desde 2026-12-17T11:51:25Z [--ate ISO] [--json]

A pasta recebe CÓPIAS de ``conexao_eventos.jsonl``, ``renovacao_execucoes.jsonl``,
``renovacao_estado.json`` e ``conexao_agenda.json`` do volume ``cookies``. Os leitores são os da
própria API (``src.conexao``/``src.renovacao``) apontados para a pasta: nenhum serviço é consultado e
nada é gravado fora dela. Nada de cookie, id de sessão ou dado pessoal sai no relatório (ids de
execução e episódio também não: só horários, estados e contagens).

Separação de versões: só entram sondas com ``em >= desde`` e execuções com ``criada_em >= desde``.
Uma queda que já estava aberta no ``desde`` é "herdada": aparece separada e não entra no tempo de
recuperação nem na contagem de expirações do período.

Definições:

- disponibilidade em agenda: minutos com agenda aberta (agenda atual, ver limitação) em que a última
  sonda do módulo era ``disponivel``, sobre os minutos de agenda com estado conhecido;
- sessão: de uma sonda ``disponivel`` que inicia período válido até a 1ª ``sessao_expirada`` seguinte
  (sessões ainda abertas no fim são censuradas e listadas à parte);
- expiração: transição de ``disponivel`` para ``sessao_expirada``;
- recuperação: 1ª ``disponivel`` depois de uma queda; origem ``renovacao_<tipo>`` se uma execução
  publicou e validou o módulo até 15 min antes, ``espontanea`` se a sonda informa ``retorno`` =
  ``mesma_sessao`` ou não houve publicação no intervalo, senão ``indeterminada``;
- autenticação realizada: execução com ``credenciais_enviadas`` verdadeiro;
- intervenção humana: execução manual, liberação de orçamento e mudança de configuração da
  renovação dentro do período.

Limitação: a agenda é a atual (a do arquivo copiado); se ela mudou no período, a disponibilidade em
agenda usa a regra nova para todo o período.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

from src import conexao, renovacao, session_store

JANELA_RECUPERACAO = timedelta(minutes=15)
FALHA = ("sessao_expirada", "indisponivel_siaa", "inconclusivo", "visao_expirada", "http_403", "falha")
NEUTRAS = ("fora_da_agenda", "pausa_manual", "adiado")


def _p(v) -> datetime | None:
    return conexao.parse_iso(v) if v else None


def _carregar(pasta: Path) -> tuple[list, list, dict, dict | None]:
    session_store.COOKIES_DIR = Path(pasta)
    eventos = conexao.ler_eventos()
    execucoes = list(renovacao._ler_execucoes_registradas().values())
    try:
        estado = json.loads((Path(pasta) / "renovacao_estado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        estado = {}
    agenda, ilegivel = conexao.ler_agenda()
    return eventos, execucoes, estado if isinstance(estado, dict) else {}, None if ilegivel else agenda


def _valida(ex: dict, m: str) -> bool:
    d = (ex.get("modulos") or {}).get(m) or {}
    return d.get("publicacao") == "ok" and d.get("sessao_validada") is True


def _origem(em: datetime, retorno, execucoes: list, m: str) -> str:
    for ex in sorted(execucoes, key=lambda e: e.get("fim") or "", reverse=True):
        fim = _p(ex.get("fim"))
        if fim and em - JANELA_RECUPERACAO <= fim <= em and _valida(ex, m):
            return f"renovacao_{ex.get('tipo') or 'indeterminada'}"
    if retorno == "mesma_sessao":
        return "espontanea"
    return "espontanea" if retorno in (None, "") else "indeterminada"


def _s(x: float | None) -> int | None:
    return None if x is None else int(round(x))


def modulo(m: str, eventos: list, execucoes: list, estado: dict, agenda, desde: datetime, ate: datetime) -> dict:
    sondas = sorted((e for e in eventos if e.get("modulo") == m and e.get("classe") not in NEUTRAS),
                    key=lambda e: e["em"])
    anteriores = [e for e in sondas if _p(e["em"]) < desde]
    periodo = [e for e in sondas if desde <= _p(e["em"]) <= ate]
    estado_inicial = anteriores[-1]["classe"] if anteriores else None

    # Disponibilidade em agenda (amostra por minuto).
    ok = conhecido = agenda_min = 0
    idx, atual = 0, estado_inicial
    t = desde
    while t < ate:
        while idx < len(periodo) and _p(periodo[idx]["em"]) <= t:
            atual = periodo[idx]["classe"]
            idx += 1
        aberta = False
        if isinstance(agenda, dict):
            try:
                aberta = conexao.janela_aberta(agenda, t)
            except Exception:
                aberta = False
        if aberta:
            agenda_min += 1
            if atual is not None:
                conhecido += 1
                ok += atual == "disponivel"
        t += timedelta(minutes=1)

    # Quedas, recuperações e sessões.
    quedas, sessoes, abertas = [], [], []
    caido = estado_inicial in FALHA
    herdada = {"desde_antes_do_periodo": True, "recuperada_em": None, "origem": None} if caido else None
    inicio_queda = None
    inicio_sessao = desde if estado_inicial == "disponivel" else None
    sessao_censurada_no_inicio = estado_inicial == "disponivel"
    expiracoes = 0
    for e in periodo:
        em, classe = _p(e["em"]), e["classe"]
        if classe == "disponivel":
            if caido:
                origem = _origem(em, e.get("retorno"), execucoes, m)
                if inicio_queda is None and herdada is not None:
                    herdada.update(recuperada_em=e["em"], origem=origem)
                elif inicio_queda is not None:
                    quedas.append({"inicio": conexao.iso(inicio_queda), "fim": e["em"],
                                   "duracao_s": _s((em - inicio_queda).total_seconds()), "origem": origem,
                                   "sinal": e.get("queda_sinal")})
                caido, inicio_queda = False, None
                inicio_sessao, sessao_censurada_no_inicio = em, False
        elif classe in FALHA and not caido:
            caido, inicio_queda = True, em
            if classe == "sessao_expirada":
                expiracoes += 1
                if inicio_sessao is not None:
                    sessoes.append({"inicio": conexao.iso(inicio_sessao), "fim": e["em"],
                                    "duracao_s": _s((em - inicio_sessao).total_seconds()),
                                    "inicio_censurado": sessao_censurada_no_inicio})
            inicio_sessao = None
    if inicio_sessao is not None:
        abertas.append({"inicio": conexao.iso(inicio_sessao), "ate": conexao.iso(ate),
                        "duracao_ate_agora_s": _s((ate - inicio_sessao).total_seconds())})
    queda_aberta = conexao.iso(inicio_queda) if caido and inicio_queda else None

    # Renovações do período (execuções criadas depois do desde).
    exs = [ex for ex in execucoes if (_p(ex.get("criada_em")) or desde - timedelta(1)) >= desde
           and m in (ex.get("modulos_solicitados") or [])]
    finais = [ex for ex in exs if ex.get("estado") in renovacao.ESTADOS_FINAIS]
    sucesso = [ex for ex in finais if _valida(ex, m)]
    falhas_etapa: dict = {}
    for ex in finais:
        if _valida(ex, m):
            continue
        d = (ex.get("modulos") or {}).get(m) or {}
        etapa = (ex.get("ultimo_progresso") or {}).get("etapa") or "sem_progresso"
        chave = f"{ex.get('estado')}|{ex.get('erro') or '-'}|etapa={etapa}|coleta={d.get('coleta') or '-'}"
        falhas_etapa[chave] = falhas_etapa.get(chave, 0) + 1
    rec = [q["duracao_s"] for q in quedas]
    duracoes = [s["duracao_s"] for s in sessoes if not s["inicio_censurado"]]
    return {
        "disponibilidade_em_agenda": {
            "minutos_agenda": agenda_min, "minutos_conhecidos": conhecido, "minutos_disponivel": ok,
            "percentual": round(100 * ok / conhecido, 1) if conhecido else None},
        "sondas_no_periodo": len(periodo),
        "estado_no_inicio": estado_inicial,
        "queda_herdada": herdada,
        "expiracoes": expiracoes,
        "quedas_encerradas": quedas,
        "queda_aberta_desde": queda_aberta,
        "recuperacoes_por_origem": {o: sum(1 for q in quedas if q["origem"] == o)
                                    for o in sorted({q["origem"] for q in quedas})},
        "recuperacoes_espontaneas": sum(1 for q in quedas if q["origem"] == "espontanea"),
        "tempo_recuperacao_s": {"medio": _s(mean(rec)) if rec else None, "maximo": max(rec) if rec else None,
                                "n": len(rec)},
        "sessoes_encerradas": sessoes,
        "sessoes_abertas": abertas,
        "duracao_sessao_s": {"media": _s(mean(duracoes)) if duracoes else None,
                             "maxima": max(duracoes) if duracoes else None, "n_completas": len(duracoes)},
        "renovacoes": {"automaticas": sum(1 for ex in exs if ex.get("tipo") == "automatica"),
                       "manuais": sum(1 for ex in exs if ex.get("tipo") == "manual"),
                       "finalizadas": len(finais), "com_sucesso": len(sucesso),
                       "taxa_sucesso_pct": round(100 * len(sucesso) / len(finais), 1) if finais else None,
                       "em_andamento": len(exs) - len(finais)},
        "falhas_por_etapa": falhas_etapa,
        "autenticacoes_realizadas": sum(1 for ex in exs if ex.get("credenciais_enviadas") is True),
    }


def intervencoes(execucoes: list, estado: dict, desde: datetime, ate: datetime) -> dict:
    manuais = [ex for ex in execucoes if ex.get("tipo") == "manual"
               and desde <= (_p(ex.get("criada_em")) or desde - timedelta(1)) <= ate]
    liberacoes = 0
    for chave in ("episodio", "episodio_encerrado"):
        ep = estado.get(chave) if isinstance(estado.get(chave), dict) else {}
        for lib in ((ep.get("orcamento") or {}).get("liberacoes") or []):
            em = _p(lib.get("em")) if isinstance(lib, dict) else None
            liberacoes += bool(em and desde <= em <= ate)
    cfg = estado.get("config") if isinstance(estado.get("config"), dict) else {}
    mudou = _p(cfg.get("atualizada_em"))
    return {"renovacoes_manuais": len(manuais), "liberacoes_de_orcamento": liberacoes,
            "config_alterada_no_periodo": bool(mudou and desde <= mudou <= ate),
            "total": len(manuais) + liberacoes + int(bool(mudou and desde <= mudou <= ate))}


def gerar(pasta: Path, desde: datetime, ate: datetime | None = None) -> dict:
    eventos, execucoes, estado, agenda = _carregar(pasta)
    if ate is None:
        ultimos = [_p(e["em"]) for e in eventos] + [_p(ex.get("fim") or ex.get("criada_em")) for ex in execucoes]
        ate = max([d for d in ultimos if d] + [desde])
    mods = {m: modulo(m, eventos, execucoes, estado, agenda, desde, ate) for m in ("academico", "financeiro")}
    exs = [ex for ex in execucoes if (_p(ex.get("criada_em")) or desde - timedelta(1)) >= desde]
    return {"desde": conexao.iso(desde), "ate": conexao.iso(ate),
            "horas": round((ate - desde).total_seconds() / 3600, 2),
            "agenda_legivel": agenda is not None, "modulos": mods,
            "execucoes_no_periodo": {"total": len(exs),
                                     "por_estado": {s: sum(1 for ex in exs if ex.get("estado") == s)
                                                    for s in sorted({ex.get("estado") for ex in exs})},
                                     "autenticacoes_realizadas": sum(1 for ex in exs
                                                                     if ex.get("credenciais_enviadas") is True)},
            "intervencoes_humanas": intervencoes(execucoes, estado, desde, ate)}


def markdown(r: dict) -> str:
    def hm(s):
        return "—" if s is None else f"{s // 3600}h{(s % 3600) // 60:02d}min" if s >= 3600 else f"{s // 60} min {s % 60} s"

    linhas = [f"# Indicadores de {r['desde']} a {r['ate']} ({r['horas']} h)", ""]
    linhas += ["| Indicador | Acadêmico | Financeiro |", "|---|---|---|"]
    a, f = r["modulos"]["academico"], r["modulos"]["financeiro"]

    def lin(nome, fn):
        linhas.append(f"| {nome} | {fn(a)} | {fn(f)} |")

    lin("Disponibilidade em agenda", lambda x: "—" if x["disponibilidade_em_agenda"]["percentual"] is None else
        f"{x['disponibilidade_em_agenda']['percentual']}% ({x['disponibilidade_em_agenda']['minutos_disponivel']}"
        f"/{x['disponibilidade_em_agenda']['minutos_conhecidos']} min)")
    lin("Sondas no período", lambda x: x["sondas_no_periodo"])
    lin("Estado no início", lambda x: x["estado_no_inicio"] or "—")
    lin("Queda herdada (versão anterior)", lambda x: "não" if not x["queda_herdada"] else
        f"sim; voltou {x['queda_herdada']['recuperada_em'] or 'não voltou'} ({x['queda_herdada']['origem'] or '—'})")
    lin("Expirações", lambda x: x["expiracoes"])
    lin("Quedas encerradas / aberta", lambda x: f"{len(x['quedas_encerradas'])} / "
        f"{'desde ' + x['queda_aberta_desde'] if x['queda_aberta_desde'] else 'nenhuma'}")
    lin("Recuperações espontâneas", lambda x: x["recuperacoes_espontaneas"])
    lin("Recuperações por origem", lambda x: ", ".join(f"{k}: {v}" for k, v in x["recuperacoes_por_origem"].items())
        or "—")
    lin("Tempo de recuperação médio / máximo", lambda x: f"{hm(x['tempo_recuperacao_s']['medio'])} / "
        f"{hm(x['tempo_recuperacao_s']['maximo'])}")
    lin("Duração de sessão (completas)", lambda x: f"média {hm(x['duracao_sessao_s']['media'])}, máx "
        f"{hm(x['duracao_sessao_s']['maxima'])} (n={x['duracao_sessao_s']['n_completas']})")
    lin("Sessão aberta no fim", lambda x: ", ".join(hm(s["duracao_ate_agora_s"]) for s in x["sessoes_abertas"]) or "—")
    lin("Renovações automáticas / manuais", lambda x: f"{x['renovacoes']['automaticas']} / {x['renovacoes']['manuais']}")
    lin("Taxa de sucesso", lambda x: "—" if x["renovacoes"]["taxa_sucesso_pct"] is None else
        f"{x['renovacoes']['taxa_sucesso_pct']}% ({x['renovacoes']['com_sucesso']}/{x['renovacoes']['finalizadas']})")
    lin("Falhas por etapa", lambda x: "; ".join(f"{k}: {v}" for k, v in x["falhas_por_etapa"].items()) or "nenhuma")
    lin("Autenticações realizadas", lambda x: x["autenticacoes_realizadas"])
    i = r["intervencoes_humanas"]
    linhas += ["", f"Intervenções humanas no período: {i['total']} (renovações manuais {i['renovacoes_manuais']}, "
               f"liberações {i['liberacoes_de_orcamento']}, configuração alterada: "
               f"{'sim' if i['config_alterada_no_periodo'] else 'não'}).",
               f"Execuções no período: {r['execucoes_no_periodo']['total']} "
               f"({', '.join(f'{k}: {v}' for k, v in r['execucoes_no_periodo']['por_estado'].items()) or '—'}); "
               f"autenticações realizadas: {r['execucoes_no_periodo']['autenticacoes_realizadas']}."]
    if not r["agenda_legivel"]:
        linhas.append("Agenda ilegível na cópia: disponibilidade em agenda não calculada.")
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pasta", type=Path)
    ap.add_argument("--desde", required=True)
    ap.add_argument("--ate")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    desde, ate = _p(a.desde), _p(a.ate) if a.ate else None
    if desde is None or (a.ate and ate is None):
        ap.error("horário inválido (use ISO com Z)")
    r = gerar(a.pasta, desde, ate)
    sys.stdout.write(json.dumps(r, ensure_ascii=False, indent=2) + "\n" if a.json else markdown(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
