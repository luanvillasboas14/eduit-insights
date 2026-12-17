"""Relatório final da observação de 72 h, offline, sobre CÓPIAS dos arquivos.

Cruza o que o observador gravou (``pings.tsv`` e ``eventos.jsonl``) com os campos do #90 em
``conexao_eventos.jsonl`` da API. Deduplica as execuções repetidas antes da correção de 16/12 e
separa tudo em antes e depois de um corte, por padrão a implantação do #93.

Não lê o servidor, não abre rede e não escreve fora de ``--saida``. Não imprime ids completos,
hashes nem cookies: execuções aparecem com 11 caracteres, e publicações só com o prefixo de 8
caracteres que o próprio observador já guarda.

Uso:
    python ops/relatorio_final_72h.py --observador COPIA_DIR --eventos COPIA/conexao_eventos.jsonl \
        [--execucoes COPIA/renovacao_execucoes.jsonl] [--corte 2026-12-17T11:51:25Z] [--saida DIR]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

MODULOS = ("academico", "financeiro")
CORTE_PADRAO = "2026-12-17T11:51:25Z"   # contêiner do executor com o #93 no ar
CAMPOS_90 = ("ping_marca", "ping_familia", "ping_caminho", "ping_vs_formato",
             "get_marca", "get_familia", "get_caminho", "queda_sinal", "retorno", "queda_s")
CASAMENTO_S = 120          # ping do histórico x evento da API do mesmo módulo
LACUNA_S = 15 * 60         # intervalo máximo esperado é 480 s; acima de 15 min é lacuna
# Agenda fechada (São Paulo 23:51–07:30) em UTC: 02:51–10:30.
NOITE_INI, NOITE_FIM = (2, 51), (10, 30)


def ts(valor) -> datetime | None:
    if not isinstance(valor, str) or not valor:
        return None
    try:
        dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def periodo(dt: datetime, corte: datetime) -> str:
    return "antes" if dt < corte else "depois"


def ler_jsonl(caminho: Path | None) -> tuple[list[dict], int]:
    """(linhas válidas, linhas ilegíveis)."""
    if caminho is None or not caminho.exists():
        return [], 0
    ok, ruins = [], 0
    for ln in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
        if not ln.strip():
            continue
        try:
            d = json.loads(ln)
        except json.JSONDecodeError:
            ruins += 1
            continue
        if isinstance(d, dict):
            ok.append(d)
        else:
            ruins += 1
    return ok, ruins


def ler_pings(caminho: Path) -> list[tuple[datetime, str, str, str]]:
    saida = []
    if not caminho.exists():
        return saida
    for ln in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
        p = ln.split("\t")
        if len(p) < 4 or p[1] not in MODULOS:
            continue
        dt = ts(p[0])
        if dt is not None:
            saida.append((dt, p[1], p[2], p[3]))
    return saida


def noturna(ini: datetime, fim: datetime) -> bool:
    """A lacuna cobre a agenda fechada de alguma noite (começa até 1 h antes e termina até 1 h depois)."""
    d = ini.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    while d <= fim:
        n_ini = d.replace(hour=NOITE_INI[0], minute=NOITE_INI[1])
        n_fim = d.replace(hour=NOITE_FIM[0], minute=NOITE_FIM[1])
        if ini <= n_ini + timedelta(hours=1) and fim >= n_fim - timedelta(hours=1) and ini < n_fim and fim > n_ini:
            return True
        d += timedelta(days=1)
    return False


# ---------------------------------------------------------------------------
# Seções
# ---------------------------------------------------------------------------

def secao_pings(pings, corte) -> dict:
    por = {m: {"antes": Counter(), "depois": Counter()} for m in MODULOS}
    estados = {m: {"antes": Counter(), "depois": Counter()} for m in MODULOS}
    vistos, duplicados = set(), 0
    lacunas = []
    ultimo: dict[str, datetime] = {}
    for dt, m, http, est in sorted(pings):
        chave = (dt, m)
        if chave in vistos:
            duplicados += 1
            continue
        vistos.add(chave)
        p = periodo(dt, corte)
        por[m][p][http] += 1
        estados[m][p][est] += 1
        if m in ultimo and (dt - ultimo[m]).total_seconds() > LACUNA_S:
            lacunas.append({"modulo": m, "de": iso(ultimo[m]), "ate": iso(dt),
                            "min": round((dt - ultimo[m]).total_seconds() / 60, 1),
                            "noturna": noturna(ultimo[m], dt)})
        ultimo[m] = dt
    return {"duplicados": duplicados, "http": por, "estado": estados, "lacunas": lacunas,
            "lacunas_diurnas": [x for x in lacunas if not x["noturna"]]}


def secao_sessoes(pings, corte) -> dict:
    """Trechos contínuos de ``disponivel`` por módulo; queda = saída de disponivel."""
    saida = {m: [] for m in MODULOS}
    for m in MODULOS:
        serie = sorted({(dt, est) for dt, mm, _h, est in pings if mm == m})
        ini = ult = None
        for dt, est in serie:
            if est == "disponivel":
                ini = ini or dt
                ult = dt
            elif ini is not None:
                saida[m].append({"inicio": iso(ini), "ultimo_ok": iso(ult), "queda_vista": iso(dt),
                                 "estado_queda": est, "duracao_min": round((ult - ini).total_seconds() / 60, 1),
                                 "periodo": periodo(ini, corte)})
                ini = ult = None
        if ini is not None:
            saida[m].append({"inicio": iso(ini), "ultimo_ok": iso(ult), "queda_vista": None, "estado_queda": None,
                             "duracao_min": round((ult - ini).total_seconds() / 60, 1),
                             "periodo": periodo(ini, corte), "aberta": True})
    return saida


def secao_90(pings, eventos, corte, inicio, fim) -> dict:
    """Cruzamento de cada ping do observador com o evento da API do mesmo módulo."""
    evs = [e for e in eventos if e.get("modulo") in MODULOS and ts(e.get("em"))]
    evs = [(ts(e["em"]), e) for e in evs if inicio <= ts(e["em"]) <= fim]
    com_campos = [(dt, e) for dt, e in evs if any(k in e for k in CAMPOS_90)]
    primeiro = min((dt for dt, _ in com_campos), default=None)
    por_mod = defaultdict(list)
    for dt, e in evs:
        por_mod[e["modulo"]].append((dt, e))
    casados, sem_evento, usados = Counter(), Counter(), set()
    for dt, m, _h, _e in sorted(set(pings)):
        cands = [(abs((edt - dt).total_seconds()), i) for i, (edt, _) in enumerate(por_mod[m])
                 if (m, i) not in usados and abs((edt - dt).total_seconds()) <= CASAMENTO_S]
        p = periodo(dt, corte)
        if cands:
            usados.add((m, min(cands)[1]))
            casados[p] += 1
        elif primeiro is None or dt >= primeiro:
            sem_evento[p] += 1
    valores = {k: Counter() for k in CAMPOS_90}
    preenchidos = Counter()
    for dt, e in com_campos:
        p = periodo(dt, corte)
        for k in CAMPOS_90:
            v = e.get(k)
            if v is not None:
                valores[k][f"{p}:{v}" if k != "queda_s" else p] += 1
                preenchidos[k] += 1
    quedas = [{"em": iso(dt), "modulo": e["modulo"], "classe": e.get("classe"), "queda_sinal": e.get("queda_sinal"),
               "periodo": periodo(dt, corte)} for dt, e in com_campos if e.get("queda_sinal")]
    retornos = [{"em": iso(dt), "modulo": e["modulo"], "retorno": e.get("retorno"), "queda_s": e.get("queda_s"),
                 "periodo": periodo(dt, corte)} for dt, e in com_campos if e.get("retorno")]
    return {"primeiro_com_campos": iso(primeiro), "eventos_na_janela": len(evs), "eventos_com_campos": len(com_campos),
            "pings_casados": casados, "pings_sem_evento_desde_campos": sem_evento,
            "campos_preenchidos": preenchidos, "valores": {k: dict(v) for k, v in valores.items() if v},
            "quedas": quedas, "retornos": retornos}


def chave_execucao(e: dict) -> tuple:
    return (e.get("id"), e.get("estado"), e.get("resultado"), e.get("inicio"), e.get("fim"), e.get("erro"),
            e.get("credenciais_enviadas"))


def secao_execucoes(obs_evs, api_execs, corte) -> dict:
    brutos = [e for e in obs_evs if e.get("tipo") == "execucao"]
    unicos: dict[tuple, dict] = {}
    for e in brutos:
        unicos.setdefault(chave_execucao(e), e)
    por_id: dict[str, list[dict]] = defaultdict(list)
    for e in unicos.values():
        if e.get("id"):
            por_id[e["id"]].append(e)
    finais = {}
    for i, lst in por_id.items():
        lst.sort(key=lambda x: x.get("obs_em") or "")
        finais[i] = lst[-1]
    api_ids = {e.get("id") for e in api_execs if e.get("id")}
    linhas = []
    for i, e in sorted(finais.items(), key=lambda kv: kv[1].get("criada_em") or kv[1].get("obs_em") or ""):
        quando = ts(e.get("inicio") or e.get("criada_em") or e.get("obs_em"))
        linhas.append({"id": (i or "")[:11], "tipo": e.get("tipo_execucao"), "estado": e.get("estado"),
                       "resultado": e.get("resultado"), "erro": e.get("erro"),
                       "credenciais": e.get("credenciais_enviadas"), "inicio": e.get("inicio"), "fim": e.get("fim"),
                       "modulos": e.get("modulos_solicitados"), "periodo": periodo(quando, corte) if quando else None,
                       "na_api": (i in api_ids) if api_execs else None,
                       "transicoes": len(por_id[i])})
    logs = [e for e in obs_evs if e.get("tipo") == "log_execucao"]
    return {"eventos_brutos": len(brutos), "eventos_unicos": len(unicos), "repeticoes_descartadas": len(brutos) - len(unicos),
            "execucoes": linhas, "logs_analisados": len({e.get("id") for e in logs}),
            "so_na_api": sorted(i[:11] for i in api_ids - set(finais)) if api_execs else None}


def secao_outros(obs_evs, corte) -> dict:
    cont = {"antes": Counter(), "depois": Counter()}
    pubs = []
    for e in obs_evs:
        dt = ts(e.get("obs_em"))
        if dt is None:
            continue
        p = periodo(dt, corte)
        cont[p][e.get("tipo")] += 1
        if e.get("tipo") == "publicacao_nova":
            pubs.append({"em": iso(dt), "modulo": e.get("modulo"), "origem": e.get("origem"), "periodo": p})
    return {"tipos": {p: dict(c) for p, c in cont.items()}, "publicacoes": pubs}


# ---------------------------------------------------------------------------

def consolidar(observador: Path, eventos: Path, execucoes: Path | None, corte: datetime) -> dict:
    pings = ler_pings(observador / "pings.tsv")
    obs_evs, obs_ruins = ler_jsonl(observador / "eventos.jsonl")
    api_evs, api_ruins = ler_jsonl(eventos)
    api_execs, exec_ruins = ler_jsonl(execucoes)
    if pings:
        inicio, fim = min(p[0] for p in pings), max(p[0] for p in pings)
    else:
        inicio = fim = corte
    return {
        "gerado_em": iso(datetime.now(timezone.utc)), "corte": iso(corte),
        "janela_pings": {"inicio": iso(inicio), "fim": iso(fim), "total": len(pings)},
        "linhas_ilegiveis": {"observador": obs_ruins, "api_eventos": api_ruins, "api_execucoes": exec_ruins},
        "pings": secao_pings(pings, corte),
        "sessoes": secao_sessoes(pings, corte),
        "campos_90": secao_90(pings, api_evs, corte, inicio - timedelta(seconds=CASAMENTO_S),
                              fim + timedelta(seconds=CASAMENTO_S)),
        "execucoes": secao_execucoes(obs_evs, api_execs, corte),
        "outros": secao_outros(obs_evs, corte),
    }


def texto(r: dict) -> str:
    L = [f"Relatório final 72 h (corte #93 = {r['corte']})",
         f"Janela de pings: {r['janela_pings']['inicio']} → {r['janela_pings']['fim']} ({r['janela_pings']['total']})",
         f"Linhas ilegíveis: {r['linhas_ilegiveis']}", "", "1. Pings"]
    p = r["pings"]
    L.append(f"   duplicados={p['duplicados']} lacunas={len(p['lacunas'])} (diurnas={len(p['lacunas_diurnas'])})")
    for m in MODULOS:
        for per in ("antes", "depois"):
            L.append(f"   {m:10s} {per:6s} http={dict(p['http'][m][per])} estado={dict(p['estado'][m][per])}")
    for x in p["lacunas_diurnas"]:
        L.append(f"   lacuna diurna {x['modulo']} {x['de']} → {x['ate']} ({x['min']} min)")
    L += ["", "2. Sessões (trechos contínuos disponíveis)"]
    for m in MODULOS:
        for s in r["sessoes"][m]:
            fim = "aberta" if s.get("aberta") else f"queda vista {s['queda_vista']} ({s['estado_queda']})"
            L.append(f"   {m:10s} [{s['periodo']}] {s['inicio']} → {s['ultimo_ok']} {s['duracao_min']} min; {fim}")
    c = r["campos_90"]
    L += ["", "3. Campos do #90 (API) cruzados com o observador",
          f"   primeiro evento com campos: {c['primeiro_com_campos']}; eventos na janela={c['eventos_na_janela']}, "
          f"com campos={c['eventos_com_campos']}",
          f"   pings casados={dict(c['pings_casados'])}; sem evento desde os campos={dict(c['pings_sem_evento_desde_campos'])}",
          f"   campos preenchidos={dict(c['campos_preenchidos'])}"]
    for q in c["quedas"]:
        L.append(f"   queda {q['em']} {q['modulo']} [{q['periodo']}] sinal={q['queda_sinal']} classe={q['classe']}")
    for q in c["retornos"]:
        L.append(f"   retorno {q['em']} {q['modulo']} [{q['periodo']}] {q['retorno']} queda_s={q['queda_s']}")
    e = r["execucoes"]
    L += ["", "4. Execuções (deduplicadas)",
          f"   eventos brutos={e['eventos_brutos']} únicos={e['eventos_unicos']} repetições descartadas="
          f"{e['repeticoes_descartadas']}; logs analisados={e['logs_analisados']}"]
    for x in e["execucoes"]:
        L.append(f"   {x['id']} [{x['periodo']}] {x['tipo']} {x['estado']}/{x['resultado']} erro={x['erro']} "
                 f"cred={x['credenciais']} mods={x['modulos']} transições={x['transicoes']} na_api={x['na_api']}")
    if e["so_na_api"]:
        L.append(f"   só na API (fora do observador): {e['so_na_api']}")
    o = r["outros"]
    L += ["", "5. Outros eventos do observador", f"   antes={o['tipos'].get('antes')}", f"   depois={o['tipos'].get('depois')}"]
    for x in o["publicacoes"]:
        L.append(f"   publicação {x['em']} {x['modulo']} [{x['periodo']}] origem={x['origem']}")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--observador", required=True, type=Path)
    ap.add_argument("--eventos", required=True, type=Path)
    ap.add_argument("--execucoes", type=Path)
    ap.add_argument("--corte", default=CORTE_PADRAO)
    ap.add_argument("--saida", type=Path)
    a = ap.parse_args(argv)
    corte = ts(a.corte)
    if corte is None:
        print("corte inválido", file=sys.stderr)
        return 2
    r = consolidar(a.observador, a.eventos, a.execucoes, corte)
    t = texto(r)
    if a.saida:
        a.saida.mkdir(parents=True, exist_ok=True)
        (a.saida / "RELATORIO-FINAL-72H.txt").write_text(t, encoding="utf-8")
        (a.saida / "relatorio-final-72h.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=dict),
                                                          encoding="utf-8")
    sys.stdout.write(t)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
