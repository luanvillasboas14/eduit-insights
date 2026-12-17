import glob, json, math
from math import comb
from datetime import datetime, timedelta, timezone
BRT = timezone(timedelta(hours=-3))
V = "/var/lib/docker/volumes/banco_eduit_insights_cookies/_data"
P = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
arqs = glob.glob("/var/lib/siaa-retencao/**/keepalive_history*.tsv", recursive=True) + [V + "/keepalive_history.tsv"]
pts = {}
for a in arqs:
    for ln in open(a, encoding="utf-8", errors="replace"):
        c = ln.rstrip("\n").split("\t")
        if len(c) >= 4 and c[1] == "academico" and c[0].startswith("2026"):
            pts[c[0]] = (c[2], c[3])
seq = sorted((P(t), v) for t, v in pts.items())
ex = {}
for ln in open(V + "/renovacao_execucoes.jsonl"):
    e = json.loads(ln); ex[e["id"]] = e
pubs, janelas, jan_ex = [], [], []
for e in ex.values():
    if e.get("inicio") and e.get("fim"):
        janelas.append((P(e["inicio"]), P(e["fim"]))); jan_ex.append(e)
    m = (e.get("modulos") or {}).get("academico") or {}
    if m.get("publicacao") == "ok" and e.get("fim"):
        pubs.append((P(e["fim"]), e.get("tipo") or "?"))
pubs.sort()
print("publicacoes academico:", len(pubs), "manuais:", sum(1 for _, t in pubs if t == "manual"))
VERS = [(datetime(2026, 1, 1, tzinfo=timezone.utc), "ate 05/12"), (datetime(2026, 12, 5, 20, 17, tzinfo=timezone.utc), "05-10/12"),
        (datetime(2026, 12, 10, 13, 18, tzinfo=timezone.utc), "10-15/12"), (datetime(2026, 12, 15, 18, 58, tzinfo=timezone.utc), "15/12+")]
def versao(t):
    v = VERS[0][1]
    for d, n in VERS:
        if t >= d: v = n
    return v
def idade_banda(h):
    for lim, n in ((1, "0-1h"), (3, "1-3h"), (6, "3-6h"), (12, "6-12h")):
        if h < lim: return n
    return ">12h"
def hbrt(t):
    l = t.astimezone(BRT); return l.hour + l.minute / 60
def comercial(t): return 10 <= hbrt(t) < 19
def executor_ativo(a, b):
    return any(i - timedelta(minutes=10) <= b and f + timedelta(minutes=10) >= a for i, f in janelas)
GAP = 25 * 60
linhas = []  # (horas, queda, idade_banda, comercial, dia, origem, ativo, versao, idade_certa)
pi = 0; pub = None; retorno_sem_pub = False; ultimo_estado = None; reaberturas = 0; cens_agenda = 0
for (t0, (s0, e0)), (t1, (s1, e1)) in zip(seq, seq[1:]):
    while pi < len(pubs) and pubs[pi][0] <= t0:
        pub = pubs[pi]; pi += 1; retorno_sem_pub = False
    if e0 == "disponivel" and ultimo_estado == "302":
        retorno_sem_pub = True; reaberturas += 1
    if s0 == "302": ultimo_estado = "302"
    elif e0 == "disponivel": ultimo_estado = "ok"
    if e0 != "disponivel" or pub is None:
        continue
    dt = (t1 - t0).total_seconds()
    if dt > GAP:
        if e1 == "pausa" or dt > 3600: cens_agenda += 1
        continue
    if pi < len(pubs) and pubs[pi][0] <= t1:
        continue  # publicação nova dentro do intervalo: não atribui
    idade = (t0 - pub[0]).total_seconds() / 3600
    linhas.append((dt / 3600, s1 == "302", idade_banda(idade), comercial(t0),
                   "sabado" if t0.astimezone(BRT).weekday() == 5 else "util", pub[1],
                   executor_ativo(t0, t1), versao(t0), not retorno_sem_pub))
H = sum(l[0] for l in linhas); N = sum(l[1] for l in linhas)
print(f"exposicao com publicacao conhecida: {H:.1f} h vivas, {N} quedas; intervalos censurados por agenda/lacuna: {cens_agenda}; retornos 302->200 sem publicacao: {reaberturas}")
def tab(nome, chave, filtro=lambda l: True):
    g = {}
    for l in linhas:
        if not filtro(l): continue
        k = chave(l); h, n = g.get(k, (0, 0)); g[k] = (h + l[0], n + l[1])
    print(f"\n{nome}\n| grupo | horas | quedas | quedas/h |\n|---|---|---|---|")
    for k in sorted(g, key=str):
        h, n = g[k]; print(f"| {k} | {h:.1f} | {n} | {n/h if h else float('nan'):.3f} |")
    return g
ORD = ["0-1h", "1-3h", "3-6h", "6-12h", ">12h"]
g = tab("idade x horario (10-19 = True)", lambda l: (l[2], l[3]))
def mh(g, estratos):
    """Razão de taxas Mantel-Haenszel 10-19 vs fora e teste exato condicional estratificado."""
    num = den = 0; dist = [1.0]; obs = 0; usados = []
    for s in estratos:
        h1, n1 = g.get((s, True), (0, 0)); h0, n0 = g.get((s, False), (0, 0))
        T = h1 + h0
        if T == 0 or n1 + n0 == 0: continue
        num += n1 * h0 / T; den += n0 * h1 / T
        n = n1 + n0; p = h1 / T; pmf = [comb(n, k) * p**k * (1-p)**(n-k) for k in range(n + 1)]
        nd = [0.0] * (len(dist) + n)
        for i, a in enumerate(dist):
            for k, b in enumerate(pmf): nd[i + k] += a * b
        dist = nd; obs += n1; usados.append(s)
    rr = num / den if den else float("inf")
    p_uni = sum(dist[obs:]); p_bi = min(1.0, sum(x for x in dist if x <= dist[obs] * (1 + 1e-9)))
    return rr, obs, p_uni, p_bi, usados
rr, obs, pu, pb, us = mh(g, ORD)
print(f"\nMH estratificado por idade: RR(10-19 vs fora)={rr:.2f}, quedas 10-19={obs}, p unilateral={pu:.4f}, p bilateral={pb:.4f}, estratos={us}")
g2 = {}
for l in linhas:
    if l[8]:
        k = (l[2], l[3]); h, n = g2.get(k, (0, 0)); g2[k] = (h + l[0], n + l[1])
rr2, obs2, pu2, pb2, _ = mh(g2, ORD)
print(f"Sensibilidade (sem intervalos de idade incerta): RR={rr2:.2f}, quedas 10-19={obs2}, p bilateral={pb2:.4f}")
g3 = {}
for l in linhas:
    if not l[6]:
        k = (l[2], l[3]); h, n = g3.get(k, (0, 0)); g3[k] = (h + l[0], n + l[1])
rr3, obs3, pu3, pb3, _ = mh(g3, ORD)
print(f"Sensibilidade (sem executor ativo +-10 min): RR={rr3:.2f}, quedas 10-19={obs3}, p bilateral={pb3:.4f}")

# --- refinamentos ---------------------------------------------------------------------------
def exec_antes(a, b):
    """Execução que JÁ estava em curso no intervalo (começou antes do 302 detectado em b)."""
    return [(i, f, e) for (i, f), e in zip(janelas, jan_ex) if i < b and f > a]
quedas = []  # instante da detecção, publicação, transitória?, execução em curso?, alvo da execução
idx = {t: k for k, (t, _v) in enumerate(seq)}
pi = 0; pub = None
for k, ((t0, (s0, e0)), (t1, (s1, e1))) in enumerate(zip(seq, seq[1:])):
    while pi < len(pubs) and pubs[pi][0] <= t0:
        pub = pubs[pi]; pi += 1
    if e0 != "disponivel" or s1 != "302" or pub is None or (t1 - t0).total_seconds() > GAP:
        continue
    prox_pub = pubs[pi][0] if pi < len(pubs) else None
    volta = None
    for t2, (s2, e2) in seq[k + 2:]:
        if prox_pub and t2 >= prox_pub: break
        if e2 == "disponivel": volta = t2; break
    em_curso = exec_antes(t0, t1)
    alvos = sorted({m for _i, _f, e in em_curso for m, v in (e.get("modulos") or {}).items()
                    if (v or {}).get("situacao") not in (None, "nao_solicitado")})
    quedas.append((t1, pub[0], volta, bool(em_curso), alvos, comercial(t0)))
print(f"\nquedas: {len(quedas)}; publicações distintas com queda: {len({q[1] for q in quedas})}")
print("transitórias (voltou a 200 sem publicação nova):", sum(1 for q in quedas if q[2]),
      "| duração mediana da volta (min):", sorted(round((q[2]-q[0]).total_seconds()/60) for q in quedas if q[2]))
print("com execução do executor JÁ em curso no intervalo:", sum(1 for q in quedas if q[3]),
      "| alvos dessas execuções:", [q[4] for q in quedas if q[3]])
for c in (True, False):
    qs = [q for q in quedas if q[5] == c]
    print(f"10-19={c}: {len(qs)} quedas, terminais {sum(1 for q in qs if not q[2])}, transitórias {sum(1 for q in qs if q[2])}, com execução em curso {sum(1 for q in qs if q[3])}")
# taxa de quedas TERMINAIS por idade x horário (o intervalo da queda transitória conta como exposição)
term = {}
for l in linhas:
    k = (l[2], l[3]); h, n = term.get(k, (0, 0)); term[k] = (h + l[0], n)
for q in quedas:
    if q[2]: continue
    idade = (q[0] - q[1]).total_seconds() / 3600
    k = (idade_banda(idade), q[5]); h, n = term.get(k, (0, 0)); term[k] = (h, n + 1)
rr4, obs4, pu4, pb4, _ = mh(term, ORD)
print(f"Só quedas terminais, MH por idade: RR={rr4:.2f}, terminais 10-19={obs4} de {sum(1 for q in quedas if not q[2])}, p bilateral={pb4:.4f}")
tab("idade (todas as horas)", lambda l: l[2])
tab("dia", lambda l: (l[4], l[3]))
tab("origem da publicacao", lambda l: (l[5], l[3]))
tab("executor ativo (+-10 min)", lambda l: l[6])
tab("versao (periodo)", lambda l: (l[7], l[3]))
