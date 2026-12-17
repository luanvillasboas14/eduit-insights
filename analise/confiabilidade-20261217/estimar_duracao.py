"""Duração total estimada de uma renovação do #93 (Monte Carlo sobre as etapas reais dos logs).

uso: python estimar_duracao.py <dir_logs> [delta_menu_s_por_decisao=0.4] [decisoes_menu=5]
Hipóteses (explícitas): etapas independentes; #93 = etapas reais + (delta OCR do menu × decisões) por módulo
+ 0,3 s do aviso pós-menu (#91); adverso = etapas no quartil superior + 1 reabertura por módulo (adverso_1mod: só no segundo),
reabertura só com >= 120 s restantes (RESERVA_REABERTURA_S), como no código.
"""
import glob, os, random, re, statistics, sys

D = sys.argv[1]
DELTA = float(sys.argv[2]) if len(sys.argv) > 2 else 0.4
NDEC = int(sys.argv[3]) if len(sys.argv) > 3 else 5
et = {}
login_curto, login_completo, fim_a_fim = [], [], []
for f in glob.glob(os.path.join(D, "rn-*.log")):
    txt = open(f, encoding="utf-8", errors="replace").read()
    etapas = re.findall(r"^etapa (\w+) ([\d.]+)s (\w+)", txt, re.M)
    for nome, s, st in etapas:
        if st == "ok":
            et.setdefault(re.sub(r"^(academico|financeiro|inscricoes)_", "", nome), []).append(float(s))
    tl = re.search(r"^t=([\d.]+)s login concluido", txt, re.M)
    if tl:
        (login_curto if float(tl.group(1)) < 30 else login_completo).append(float(tl.group(1)))
    if tl and etapas and all(st == "ok" for _, _, st in etapas) and any(n.startswith("financeiro_consulta") for n, _, _ in etapas):
        fim_a_fim.append(float(tl.group(1)) + sum(float(s) for _, s, _ in etapas))

POR_MOD = ["menu", "confirmacao", "formulario", "rede", "busca", "copia", "consulta"]
UMA = ["inicio", "limpeza"]
rnd = random.Random(20261217)


def amostra(k, cauda=False):
    xs = et.get(k) or [0.0]
    if cauda:
        xs = sorted(xs)[int(len(xs) * 0.75):] or xs
    return rnd.choice(xs)


PRAZO, RESERVA = 480.0, 120.0  # prova_sessao 480; collect_flow.RESERVA_REABERTURA_S


def simula(cenario):
    """Devolve (duração, reaberturas sem tempo, estourou o prazo)."""
    cauda = cenario.startswith("adverso")
    lg = rnd.choice(login_curto) if cenario == "normal" else rnd.choice(login_completo)
    t = lg + sum(amostra(k, cauda) for k in UMA)
    sem_tempo = 0
    for m in range(2):
        t += sum(amostra(k, cauda) for k in POR_MOD) + DELTA * NDEC + 0.3
        reabre = cenario == "adverso" or (cenario == "adverso_1mod" and m == 1)
        if reabre:
            if PRAZO - t < RESERVA:
                sem_tempo += 1
            else:
                t += 5.0 + sum(amostra(k, cauda) for k in ("menu", "confirmacao", "rede", "busca", "copia"))
    return t, sem_tempo, t > PRAZO


def q(xs, p):
    xs = sorted(xs); k = (len(xs) - 1) * p; i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


print(f"logins curtos (sessão válida) n={len(login_curto)}, completos n={len(login_completo)}; execuções ok ponta a ponta n={len(fim_a_fim)}")
if fim_a_fim:
    print(f"observado ponta a ponta (implantadas anteriores): mediana {statistics.median(fim_a_fim):.0f} s, máx {max(fim_a_fim):.0f} s")
print("\n| cenário | mediana s | p90 s | p95 s | p99 s | P(estouro 480 s) | reaberturas sem tempo (média por execução) |\n|---|---|---|---|---|---|---|")
for c in ("normal", "lento", "adverso_1mod", "adverso"):
    rs = [simula(c) for _ in range(20000)]
    xs = [r[0] for r in rs]
    print(f"| {c} | {statistics.median(xs):.0f} | {q(xs,.9):.0f} | {q(xs,.95):.0f} | {q(xs,.99):.0f} | "
          f"{sum(r[2] for r in rs)/len(rs):.2%} | {sum(r[1] for r in rs)/len(rs):.2f} |")
