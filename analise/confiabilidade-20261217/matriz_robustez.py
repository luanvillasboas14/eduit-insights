import json, collections, sys
m = collections.defaultdict(collections.Counter); motivos = collections.Counter()
for l in open(sys.argv[1], encoding="utf-8"):
    d = json.loads(l)
    v = d["veredito"]
    if v == "PERIGOSO" and d["componente"] == "login" and d["caso"] in ("login:insira_senha", "login:verifique_identidade"):
        v = "igual_mesmo_elemento"  # conferência visual 17/12 (mesmo campo / mesma linha)
    m[(d["componente"], d["variacao"])][v] += 1
    if v == "recusa_segura": motivos[(d["componente"], str(d["nova"])[:45])] += 1
comps = sorted({c for c, _ in m}); vars_ = list(dict.fromkeys(v for _, v in m))
print("| variação | " + " | ".join(comps) + " |"); print("|---" * (len(comps) + 1) + "|")
for v in vars_:
    cel = []
    for c in comps:
        k = m.get((c, v))
        if not k: cel.append("-"); continue
        n = sum(k.values()); cel.append(f"{k['igual']+k['igual_mesmo_elemento']}/{n}" + (f" ⚠{k['PERIGOSO']}" if k["PERIGOSO"] else ""))
    print(f"| {v} | " + " | ".join(cel) + " |")
print("\nmotivos de recusa:")
for k, n in motivos.most_common(14): print(n, k)
