"""Durações reais por etapa a partir dos logs rn-*.log do executor (sem segredos: só nomes de etapa e tempos).

uso: python etapas_reais.py <dir_logs> > etapas.md
"""
import glob, os, re, statistics, sys
from collections import defaultdict

VERSOES = [("2026-11-30T14:43", "#52"), ("2026-11-30T18:52", "#54"), ("2026-12-01T14:55", "#56"), ("2026-12-01T17:39", "#57"),
           ("2026-12-02T16:12", "#58"), ("2026-12-02T19:24", "#59"), ("2026-12-05T20:17", "#60"), ("2026-12-08T16:37", "#68"),
           ("2026-12-10T13:18", "#69"), ("2026-12-10T15:24", "#71"), ("2026-12-10T17:42", "#72"), ("2026-12-14T15:44", "#73/74"),
           ("2026-12-15T18:58", "#82"), ("2026-12-16T20:54", "#86")]


def versao(iso):
    v = "pre-52"
    for t, n in VERSOES:
        if iso >= t:
            v = n
    return v


def q(xs, p):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


por_etapa = defaultdict(list)
total, login, ocr_canvas, falhas = [], [], [], defaultdict(int)
execs = []
for f in sorted(glob.glob(os.path.join(sys.argv[1], "rn-*.log"))):
    txt = open(f, encoding="utf-8", errors="replace").read()
    ini = re.search(r"inicio_execucao (\S+)", txt)
    iso = ini.group(1) if ini else "?"
    etapas = re.findall(r"^etapa (\w+) ([\d.]+)s (\w+)", txt, re.M)
    for nome, s, st in etapas:
        chave = re.sub(r"^(academico|financeiro|inscricoes)_", "", nome)
        if st == "ok":
            por_etapa[chave].append(float(s))
        else:
            falhas[(chave, st)] += 1
    for d in re.findall(r"fim ocr canvas duracao=([\d.]+)s", txt):
        ocr_canvas.append(float(d))
    tl = re.search(r"^t=([\d.]+)s login concluido", txt, re.M)
    ts = [float(x) for x in re.findall(r"t=([\d.]+)s", txt)]
    soma = sum(float(s) for _, s, _ in etapas)
    execs.append((iso, versao(iso), float(tl.group(1)) if tl else None, soma, len(etapas),
                  "ok" if etapas and all(st == "ok" for _, _, st in etapas) else "falha/parcial"))
    if tl:
        login.append(float(tl.group(1)))

print(f"# Durações reais por etapa ({len(execs)} execuções com log)\n")
print("| etapa | n | mediana s | p90 s | p95 s | máx s |\n|---|---|---|---|---|---|")
for k, xs in sorted(por_etapa.items(), key=lambda kv: -statistics.median(kv[1])):
    print(f"| {k} | {len(xs)} | {statistics.median(xs):.1f} | {q(xs,.9):.1f} | {q(xs,.95):.1f} | {max(xs):.1f} |")
print(f"| login (até 'login concluido') | {len(login)} | {statistics.median(login):.1f} | {q(login,.9):.1f} | {q(login,.95):.1f} | {max(login):.1f} |")
print(f"| OCR do canvas inteiro (login) | {len(ocr_canvas)} | {statistics.median(ocr_canvas):.2f} | {q(ocr_canvas,.9):.2f} | {q(ocr_canvas,.95):.2f} | {max(ocr_canvas):.2f} |")
print("\n## Etapas que não terminaram ok\n\n| etapa | status | n |\n|---|---|---|")
for (k, st), n in sorted(falhas.items()):
    print(f"| {k} | {st} | {n} |")
print("\n## Por execução (sem identificadores)\n\n| início (UTC) | versão | login s | soma das etapas s | etapas | situação |\n|---|---|---|---|---|---|")
for e in sorted(execs):
    print(f"| {e[0][:16]} | {e[1]} | {e[2] if e[2] is not None else '-'} | {e[3]:.1f} | {e[4]} | {e[5]} |")
