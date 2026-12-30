"""Um login novo derruba a sessão que já estava viva? Offline: só lê cópias do histórico.

python ops/logins_e_sessoes.py PASTA [PASTA ...]     (mesmas pastas de ciclo_vida_sessoes.py; *.log das execuções, se houver)
Caso contado: execução com login concluído que NÃO publicou o módulo M, com M vivo até 20 min antes. A sessão de M continua a
mesma; a pergunta é o que a sonda viu nela depois. O resultado vale para o OUTRO módulo: o histórico só sonda a versão atual, então
a sessão antiga do MESMO módulo, quando é substituída, deixa de ser observada.
"""
import math, re, statistics as st, sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
import ciclo_vida_sessoes as cv, indicadores_aberturas as ia

t = ia.t
SENHA_SIAA = re.compile(r"acao senha senha_siaa|intencao credencial senha remoto")
def senha_no_siaa(pastas):
    """{início do id: True/False} pelas linhas do log, que nunca trazem a senha. Sem log, a execução fica de fora do mapa."""
    o = {}
    for p in {q for pasta in pastas for q in Path(pasta).rglob("*.log")}:
        m = re.search(r"rn-[0-9a-f]{8}", p.name)
        if m: o[m.group()] = o.get(m.group(), False) or bool(SENHA_SIAA.search(p.read_text(encoding="utf-8", errors="replace")))
    return o
def casos(R, ev, execs, senha=None):
    o = []; senha = senha or {}
    for e in execs:
        a, f = t(e.get("inicio") or e["criada_em"]), t(e.get("fim"))
        if e["estado"] == "cancelada" or e.get("login") != "ok" or not f: continue
        for m in cv.MODS:
            publicou = lambda x: ((x.get("modulos") or {}).get(m) or {}).get("publicacao") == "ok"
            if publicou(e): continue
            s = cv.sem_repeticao(ev[m]); antes = [x for x in s if x[0] < a and a - x[0] < timedelta(minutes=20)]
            if not antes or antes[-1][1] not in cv.BOA: continue
            prox = min((t(z["fim"]) for z in execs if z.get("fim") and t(z["fim"]) > f and publicou(z)), default=None)
            dep = [x for x in s if x[0] > f and x[1] in cv.BOA | cv.EXPIRADA and (not prox or x[0] < prox)]
            if not dep: continue
            q = next((x for x, c in dep if c in cv.EXPIRADA), None); bons = [x for x, c in dep if c in cv.BOA and (not q or x < q)]
            minutos = lambda x: (x - f).total_seconds() / 60
            o.append({"modulo": m, "em": a, "credencial": bool(e.get("credenciais_enviadas")), "senha_siaa": senha.get(e["id"][:11]), "periodo": cv.periodo(a),
                      "viva_na_primeira": dep[0][1] in cv.BOA, "viva_ate": minutos(bons[-1]) if bons else 0, "queda": minutos(q) if q else None})
    return o
def esperado(C, R):
    """Quedas em 1 h que a taxa normal do módulo no período já produziria."""
    taxa = {m: {k: q / e if e else 0 for k, (e, q) in cv.exposicao([r for r in R if r["modulo"] == m], lambda r, x: cv.periodo(x)).items()} for m in cv.MODS}
    return sum(1 - math.exp(-taxa[c["modulo"]].get(c["periodo"], 0) * min(1, (60 if c["queda"] is not None else c["viva_ate"]) / 60)) for c in C)
def cauda(n, media): return 1 - sum(math.exp(-media) * media ** k / math.factorial(k) for k in range(n))
def relatorio(C, R, execs):
    n1 = lambda x, k=1: f"{x:.{k}f}".replace(".", ",")
    o = ["| Situação | Casos | Viva na primeira sonda | Viva 55 min ou mais | Quedas em 1 h | Esperadas | p |", "|---|---|---|---|---|---|---|"]
    for nome, cred in (("Login com credencial", True), ("Portal ainda aberto, sem credencial", False)):
        for m in cv.MODS:
            X = [c for c in C if c["credencial"] == cred and c["modulo"] == m]
            if not X: continue
            q, e = sum(c["queda"] is not None and c["queda"] <= 60 for c in X), esperado(X, R)
            o.append(f"| {nome}; {ia.NOME[m]} vivo | {len(X)} | {sum(c['viva_na_primeira'] for c in X)} | {sum(c['viva_ate'] >= 55 for c in X)} | {q} | {n1(e)} | {n1(cauda(q, e), 2)} |")
    S = [c for c in C if c["senha_siaa"]]
    o += ["", f"Senha do SIAA comprovada no log: {len(S)} casos, {sum(c['viva_na_primeira'] for c in S)} vivas na primeira sonda; maior sobrevida {n1(max((c['viva_ate'] for c in S), default=0) / 60)} h."]
    d = [e["duracao_ms"] / 60000 for e in execs if e["estado"] == "concluida" and e.get("duracao_ms")]
    if d: o.append(f"Renovações concluídas: {len(d)}; mediana {n1(st.median(d))} min, p90 {n1(cv.pct(d, .9))}, máximo {n1(max(d))}.")
    return "\n".join(o)
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); pastas = sys.argv[1:]; R, ev, execs = cv.carregar(pastas); print(relatorio(casos(R, ev, execs, senha_no_siaa(pastas)), R, execs))
