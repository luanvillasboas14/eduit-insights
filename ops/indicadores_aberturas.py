"""Indicadores por abertura (dia de agenda), antes e depois de uma implantação. Offline: só lê cópias.

python ops/indicadores_aberturas.py PASTA [PASTA ...] [--corte 2026-12-27T15:25:51Z] [--desde AAAA-MM-DD] [--ate AAAA-MM-DD]
                                    [--maximo-depois 7] [--json saida.json]
Procura, em qualquer subpasta: keepalive_history*.tsv, conexao_eventos*.jsonl, renovacao_execucoes*.jsonl e rn-*.log.
Cópias sobrepostas podem ser passadas juntas: registros repetidos contam uma vez. É preciso copiar antes de a
produção descartar (eventos: 3000 linhas, ~9 dias; sondas: 5000 linhas, ~12 dias; logs: 30 últimos).

Definições (horário de Brasília, agenda seg–sáb 07:30–23:51):
- disponível: última evidência boa. Evidência = sonda do keepalive, ou publicação confirmada e validada. Sonda boa vale
  20 min; sonda ruim vale até a próxima, no máximo 120 min. Fora disso o minuto é "sem dado", nunca "disponível".
- 1ª tentativa: a primeira execução automática do dia (até 08:30) terminou concluída e os dois módulos ficaram bons.
- 1ª incompleta: terminou bem, mas só cobriu um módulo; o outro já estava bloqueado de antes.
- sem pessoa: os dois módulos bons sem execução manual antes, no dia. "Liberar" e religar o executor não ficam no
  histórico: informe em --intervencao AAAA-MM-DD.
- autenticação: execução em que saiu credencial. Envios por tipo: só logs com a instrumentação (desde 18/12).
"""
import argparse, json, re, statistics as st, sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

BR = timezone(timedelta(hours=-3)); MODS = ("academico", "financeiro"); NOME = {"academico": "Acadêmico", "financeiro": "Financeiro"}
INI, FIM, META = (7, 30), (23, 51), (8, 30); DIAS = (0, 1, 2, 3, 4, 5)
BOA_MIN, RUIM_MIN = 20, 120
BOAS, RUINS = {"disponivel"}, {"sessao_expirada", "visao_expirada", "http_403", "falha", "indisponivel_siaa"}
CORTE = "2026-12-27T15:25:51Z"
# Simulação de 26 e 27/12 (RODADA-JANEIRO §7 cfg C; VALIDACAO-JANEIRO §4 com #110). Não é medição.
SIMULADO = {"Disponibilidade Acadêmico": "88,4 %", "Disponibilidade Financeiro": "82,7 a 85,6 %", "Os dois prontos às 08:30": "85,6 %",
            "Minutos indisponíveis por dia": "121"}

def t(v):
    try: return datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(BR)
    except ValueError: return None
def linhas_json(p):
    for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try: d = json.loads(l.strip("\0 "))
        except ValueError: continue  # linha danificada na queda do servidor
        if isinstance(d, dict): yield d

def ler(pastas):
    ev, execs, logs = {m: {} for m in MODS}, {}, {}
    for raiz in map(Path, pastas):
        if not raiz.exists(): sys.exit(f"pasta inexistente: {raiz}")
        for p in raiz.rglob("keepalive_history*.tsv"):
            for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
                c = l.strip("\0").split("\t")
                if len(c) > 3 and c[1] in MODS and (c[3] in BOAS | RUINS) and t(c[0]): ev[c[1]][t(c[0])] = c[3]
        for p in raiz.rglob("conexao_eventos*.jsonl"):
            for d in linhas_json(p):
                if d.get("modulo") in MODS and d.get("classe") in BOAS | RUINS and t(d.get("em")): ev[d["modulo"]][t(d["em"])] = d["classe"]
        for p in raiz.rglob("renovacao_execucoes*.jsonl"):
            for d in linhas_json(p):
                a = execs.get(d.get("id"))
                if d.get("id") and (a is None or str(d.get("registrado_em")) >= str(a.get("registrado_em"))): execs[d["id"]] = d
        for p in raiz.rglob("rn-*.log"):
            if len(p.stem) == 35 and (p.stem not in logs or p.stat().st_size > logs[p.stem].stat().st_size): logs[p.stem] = p
    for d in execs.values():
        for m in MODS:
            x = (d.get("modulos") or {}).get(m) or {}
            if x.get("publicacao") == "ok" and x.get("sessao_validada") and t(d.get("fim")): ev[m][t(d["fim"])] = "disponivel"
    return {m: sorted(x.items()) for m, x in ev.items()}, sorted(execs.values(), key=lambda d: d["criada_em"]), logs

CAUSAS = ((r"desconectado", "desconexão do Windows App"), (r"canvas nao ficou pronto|tempo esgotado (inicializando|conectando|abrindo)", "Windows App não abriu"),
          (r"credencial rejeitada|erro de codigo|conta bloqueada|recusa", "credencial recusada"), (r"tempo esgotado", "tempo do login esgotado"),
          (r"coleta nao concluida", None), (r"estado nao suportado|transicao nao ocorreu|camada local", "tela não reconhecida"))
def ler_log(p):
    r = {"etapas": {}, "envios": Counter(), "reconexoes": 0, "ocr": [], "rede": [], "causa": None, "instrumentado": False}
    if p is None: return r
    interrompida, excecao, parada, repetido = None, None, None, False
    for l in p.read_text(encoding="utf-8", errors="replace").splitlines():
        repetido = repetido or l.strip() == "diagnostico"  # daí em diante o log repete linhas: só a causa interessa
        if repetido: pass
        elif m := re.match(r"etapa (\w+) ([\d.]+)s (\w+)", l): r["etapas"][m[1]] = r["etapas"].get(m[1], 0) + float(m[2])
        elif m := re.search(r"intencao credencial (\w+) (local|recurso|remoto)", l): r["envios"][f"{m[1]} {m[2]}"] += 1
        elif re.search(r"acao reconectar unica", l): r["reconexoes"] += 1
        elif m := re.search(r"fim ocr canvas duracao=([\d.]+)s", l): r["ocr"].append(float(m[1]))
        elif m := re.search(r"rede_limpa leitura .*dur=([\d.]+)s", l): r["rede"].append(float(m[1]))
        elif m := re.search(r"t=([\d.]+)s login concluido", l): r["etapas"]["login"] = float(m[1])
        elif l.startswith("instrumentacao credencial ativa"): r["instrumentado"] = True
        if m := re.match(r"etapa_interrompida (\w+)", l): interrompida = interrompida or m[1]
        if m := re.match(r"(?:[\w.]+\.)?(\w+(?:Error|Exception))\b", l): excecao = m[1]
        if m := re.search(r"\bparado (.+)", l): parada = parada or m[1]
    if parada: r["causa"] = next((n for e, n in CAUSAS if re.search(e, parada)), None)
    r["causa"] = r["causa"] or (f"coleta parou em {interrompida}" if interrompida else f"exceção {excecao}" if excecao else None)
    return r

class Linha:
    """Estado de um módulo em qualquer instante, só pela última evidência ainda válida."""
    def __init__(self, ev): self.ev = ev; self.ts = [e[0] for e in ev]
    def em(self, x):
        from bisect import bisect_right
        i = bisect_right(self.ts, x) - 1
        if i < 0: return None
        idade = (x - self.ts[i]).total_seconds() / 60; e = self.ev[i][1]
        if e in BOAS: return True if idade <= BOA_MIN else None
        return False if idade <= RUIM_MIN else None

def dia(D, linhas, execs, logs, intervencoes, ate):
    a, f, meta = (datetime(D.year, D.month, D.day, *h, tzinfo=BR) for h in (INI, FIM, META)); f = f if ate >= f - timedelta(minutes=20) else ate  # a última sonda do dia sai minutos antes do fim
    ex = [e for e in execs if a <= t(e["criada_em"]) <= f and set(e.get("modulos_solicitados") or MODS) & set(MODS) and e["estado"] != "cancelada"]
    r = {"dia": D.isoformat(), "execucoes": len(ex), "completo": f == datetime(D.year, D.month, D.day, *FIM, tzinfo=BR)}
    minutos = [a + timedelta(minutes=i) for i in range(int((f - a).total_seconds() // 60))]
    s = {m: [linhas[m].em(x) for x in minutos] for m in MODS}
    for m in MODS:
        r[m] = {"as_0830": linhas[m].em(meta) if meta <= f else None, "min_indisp": s[m].count(False), "min_sem_dado": s[m].count(None), "min_ok": s[m].count(True)}
        # Pronto: primeira evidência boa do dia, desta manhã (nunca a da véspera).
        r[m]["pronto"] = next((x.strftime("%H:%M") for x, v in linhas[m].ev if a <= x <= f and v in BOAS), None)
    ambos = [None if x is False or y is False else (x and y) for x, y in zip(*s.values())]
    r["min_algum_indisp"] = sum(x is False or y is False for x, y in zip(*s.values()))
    v = [r[m]["as_0830"] for m in MODS]; r["as_0830"] = False if False in v else None if None in v else True
    prontos = [next((x for x, e in linhas[m].ev if a <= x <= f and e in BOAS), None) for m in MODS]
    cedo = [e for e in ex if t(e["criada_em"]) <= meta]; autos = [e for e in cedo if e["tipo"] == "automatica"]
    p = autos[0] if autos else None
    if p is None: r["abertura"] = "sessão já boa" if r["as_0830"] else "sem tentativa automática"
    else:
        fim = (t(p.get("fim")) or a) + timedelta(minutes=15)
        r["abertura"] = "falhou na 1ª" if p["estado"] != "concluida" else "1ª tentativa" if all(x and x <= fim for x in prontos) else "1ª incompleta"
    manual = [t(e["criada_em"]) for e in ex if e["tipo"] == "manual"]; r["manuais"] = len(manual)
    if r["abertura"] in ("falhou na 1ª", "1ª incompleta", "sem tentativa automática"):
        if D.isoformat() in intervencoes: r["recuperacao"] = "com pessoa"
        elif None in prontos: r["recuperacao"] = "não recuperou no dia" if not manual else "com pessoa, parcial"
        else: r["recuperacao"] = "com pessoa" if any(x <= max(prontos) for x in manual) else "sem pessoa"
    else: r["recuperacao"] = "-"
    r["autenticacoes"] = sum(bool(e.get("credenciais_enviadas")) for e in ex)
    L = [(e, ler_log(logs.get(e["id"]))) for e in ex]; r["logs"] = sum(e["id"] in logs for e in ex)
    inst = [x for _, x in L if x["instrumentado"]]
    r["envios"] = sum((x["envios"] for x in inst), Counter()) if inst else None
    r["reconexoes"] = sum(x["reconexoes"] for _, x in L)
    r["ocr"] = [y for _, x in L for y in x["ocr"]]; r["rede"] = [y for _, x in L for y in x["rede"]]
    r["etapas"] = [x["etapas"] for e, x in L if e["estado"] == "concluida" and x["etapas"]]
    r["duracoes"] = [e["duracao_ms"] / 1000 for e in ex if e["estado"] == "concluida" and e.get("duracao_ms") and len(set(e.get("modulos_solicitados") or MODS) & set(MODS)) == 2]
    r["causas"] = [(t(e["criada_em"]).strftime("%H:%M"), x["causa"] or e.get("erro") or e["estado"]) for e, x in L if e["estado"] != "concluida"]
    return r

pct = lambda n, d: f"{100 * n / d:.0f} % ({n} de {d})".replace(".", ",") if d else "sem dado"
num = lambda x, n=0: f"{x:.{n}f}".replace(".", ",")
def p90(x): return sorted(x)[max(0, -(-9 * len(x) // 10) - 1)]
def resumo(R):
    o = {}; k = [r for r in R if r["completo"]]
    for m in MODS:
        x = [r[m]["as_0830"] for r in R if r[m]["as_0830"] is not None]; o[f"{NOME[m]} às 08:30"] = pct(sum(x), len(x))
    x = [r["as_0830"] for r in R if r["as_0830"] is not None]; o["Os dois prontos às 08:30"] = pct(sum(x), len(x))
    x = [r for r in R if r["abertura"] != "sessão já boa"]; o["Sucesso na 1ª tentativa"] = pct(sum(r["abertura"] == "1ª tentativa" for r in x), len(x))
    x = [r for r in R if r["recuperacao"] != "-"]; o["Falhas recuperadas sem pessoa, no dia"] = pct(sum(r["recuperacao"] == "sem pessoa" for r in x), len(x))
    o["Dias com execução manual"] = pct(sum(r["manuais"] > 0 for r in R), len(R))
    for m in MODS:
        b, n = sum(r[m]["min_ok"] for r in R), sum(r[m]["min_ok"] + r[m]["min_indisp"] for r in R); o[f"Disponibilidade {NOME[m]}"] = f"{num(100 * b / n, 1)} %" if n else "sem dado"
    o["Minutos indisponíveis por dia"] = (f"mediana {num(st.median(r['min_algum_indisp'] for r in k))}, média {num(st.mean(r['min_algum_indisp'] for r in k))}, máximo {max(r['min_algum_indisp'] for r in k)}") if k else "sem dia completo"
    n = sum(len(r["duracoes"]) for r in R); x = [d for r in R for d in r["duracoes"]]; o["Duração de uma renovação dos dois"] = f"mediana {num(st.median(x))} s, máxima {num(max(x))} s ({n})" if x else "sem dado"
    o["Autenticações por dia"] = f"{num(st.mean(r['autenticacoes'] for r in R), 1)}, máximo {max(r['autenticacoes'] for r in R)}" if R else "sem dado"
    o["Reconexões tentadas"] = str(sum(r["reconexoes"] for r in R)) if any(r["logs"] for r in R) else "sem dado"
    for ch, nome in (("ocr", "Leitura da tela (OCR)"), ("rede", "Leitura da Rede (OCR)")):
        x = [y for r in R for y in r[ch]]; o[nome] = f"mediana {num(st.median(x), 1)} s, p90 {num(p90(x), 1)} s ({len(x)})" if x else "sem dado"
    return o

def relatorio(R, corte):
    antes = [r for r in R if r["grupo"] == "antes"]; depois = [r for r in R if r["grupo"] == "depois"]
    ult = antes[-7:]; A, U, B = (resumo(g) if g else {} for g in (antes, ult, depois)); per = lambda g: f"{g[0]['dia'][8:]}/{g[0]['dia'][5:7]} a {g[-1]['dia'][8:]}/{g[-1]['dia'][5:7]}, {len(g)} dias" if g else "nenhuma abertura ainda"
    o = ["# Aberturas: antes e depois do #135", "", f"Corte: {corte.strftime('%d/%m/%Y %H:%M')} (Brasília). As três primeiras colunas são **medidas**; a última coluna é **simulação** e pode usar definições um pouco diferentes.", "",
         f"| Indicador | Todo o histórico ({per(antes)}) | 7 aberturas anteriores ({per(ult)}) | Depois ({per(depois)}) | Simulado p/ janeiro |", "|---|---|---|---|---|"]
    o += [f"| {k} | {A.get(k, '–')} | {U.get(k, '–')} | {B.get(k, '–')} | {SIMULADO.get(k, '–')} |" for k in (A or B)]
    if 0 < len(depois) < 7: o += ["", f"**Amostra parcial: {len(depois)} de 7 aberturas.**"]
    if depois: o += ["", "Com 7 aberturas, uma falha a mais ou a menos muda o resultado em 14 pontos: serve para achar problema, não para provar melhora."]
    for nome, g in (("Depois", depois), ("Antes", antes)):
        if not g: continue
        o += ["", f"## {nome}: dia a dia", "", "| Dia | Abertura | Recuperação | Pronto Ac. / Fin. | 08:30 Ac. / Fin. | Min. indisp. Ac. / Fin. | Sem dado | Autent. | Reconex. | Falhas |", "|---|---|---|---|---|---|---|---|---|---|"]
        sn = lambda v: {True: "sim", False: "**não**", None: "?"}[v]; q = lambda f: " / ".join(str(f(r[m])) for m in MODS)
        for r in g:
            o.append(f"| {r['dia'][8:]}/{r['dia'][5:7]}{'' if r['completo'] else ' (parcial)'} | {r['abertura']} | {r['recuperacao']} | {q(lambda x: x['pronto'] or '–')} | {q(lambda x: sn(x['as_0830']))} | {q(lambda x: x['min_indisp'])} | {q(lambda x: x['min_sem_dado'])} | {r['autenticacoes']} | {r['reconexoes'] if r['logs'] else '?'} | {'; '.join(h + ' ' + c for h, c in r['causas']) or '–'} |")
        c = Counter(x for r in g for _, x in r["causas"]); et = defaultdict(list)
        for r in g:
            for e in r["etapas"]:
                for k, v in e.items(): et[k].append(v)
        if c: o += ["", f"**Falhas por causa ({nome.lower()}):** " + "; ".join(f"{k}: {n}" for k, n in c.most_common())]
        if et: o += ["", f"**Etapas das renovações concluídas ({nome.lower()}), mediana e máxima:** " + "; ".join(f"{k} {num(st.median(v))}/{num(max(v))} s" for k, v in et.items())]
        en = sum((r["envios"] for r in g if r["envios"] is not None), Counter())
        if en: o += ["", f"**Envios de credencial ({nome.lower()}, logs instrumentados):** " + "; ".join(f"{k}: {n}" for k, n in en.items())]
    return "\n".join(o) + "\n"

def analisar(pastas, corte, desde=None, ate=None, maximo=7, intervencoes=(), agora=None):
    ev, execs, logs = ler(pastas); linhas = {m: Linha(e) for m, e in ev.items()}
    ts = [x for m in MODS for x in linhas[m].ts]
    if not ts: sys.exit("nenhuma sonda nas pastas")
    fim = max(ts + [t(e.get("fim")) for e in execs if t(e.get("fim"))]); D, R, n = (desde or min(ts).date()), [], 0
    while D <= (ate or fim.date()):
        a = datetime(D.year, D.month, D.day, *INI, tzinfo=BR)
        # O último dia dos dados pode estar pela metade: conta só até a última evidência.
        if D.weekday() in DIAS and a < fim:
            g = "depois" if a > corte else "antes"; n += g == "depois"
            if g == "antes" or n <= maximo:
                x = dia(D, linhas, execs, logs, intervencoes, max(fim, a) if D == fim.date() else datetime.max.replace(tzinfo=BR)); x["grupo"] = g; R.append(x)
        D += timedelta(days=1)
    return R

def main():
    a = argparse.ArgumentParser(); a.add_argument("pastas", nargs="+"); a.add_argument("--corte", default=CORTE); a.add_argument("--json")
    a.add_argument("--maximo-depois", type=int, default=7); a.add_argument("--intervencao", action="append", default=[])
    for x in ("--desde", "--ate"): a.add_argument(x, type=lambda v: datetime.strptime(v, "%Y-%m-%d").date())
    o = a.parse_args(); R = analisar(o.pastas, t(o.corte), o.desde, o.ate, o.maximo_depois, o.intervencao)
    if o.json: Path(o.json).write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8"); print(relatorio(R, t(o.corte)))
if __name__ == "__main__": main()
