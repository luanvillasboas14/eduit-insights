"""Resumo do bench_ocr: mediana/p90/p95 por componente e versão, repetições e chamadores."""
import json, statistics, sys
from collections import defaultdict, Counter


def q(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


g = defaultdict(list); cham = defaultdict(Counter)
for l in open(sys.argv[1], encoding="utf-8"):
    d = json.loads(l)
    g[(d["componente"], d["versao"])].append(d)
    for k, v in d["chamadores"].items():
        cham[(d["componente"], d["versao"])][k] += v
print("| componente | versão | n | total ms mediana | p90 | p95 | OCR % do total | chamadas OCR (mediana) | repetidas (mediana) | px por decisão (mediana, Mpx) | RSS máx MB |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
for (c, v), ds in sorted(g.items()):
    t = [d["total_ms"] for d in ds]; o = [d["ocr_ms"] for d in ds]
    print(f"| {c} | {v} | {len(ds)} | {statistics.median(t):.0f} | {q(t,.9):.0f} | {q(t,.95):.0f} | {100*sum(o)/sum(t):.0f}% | "
          f"{statistics.median(d['chamadas'] for d in ds):.0f} | {statistics.median(d['repetidas'] for d in ds):.0f} | "
          f"{statistics.median(d['px_total'] for d in ds)/1e6:.2f} | {max(d['rss_max_mb'] for d in ds):.0f} |")
print("\n## Chamadores de OCR (total de chamadas em todas as repetições)\n")
for k, c in sorted(cham.items()):
    print(f"- {k[0]} / {k[1]}: " + ", ".join(f"{a} {b}" for a, b in c.most_common(6)))
