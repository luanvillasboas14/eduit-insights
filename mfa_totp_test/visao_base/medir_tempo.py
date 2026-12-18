"""Tempo, CPU e memória de um motor, sozinho na máquina e com 1 thread. 40 células críticas iguais para todos.

Uso: OCR_THREADS=1 python -m visao_base.medir_tempo <motor>"""
import json
import statistics as st
import sys
import time

import psutil

from visao_base.decisao import _DA_CAMADA
from visao_base.ler_motor import base, easy, paddle, tess_atual, tess_otimo


def main():
    nome = sys.argv[1]
    p = psutil.Process()
    s = [(a, c) for a, c in base() if a["componente"] in _DA_CAMADA and a["conjunto"] != "adversarial"][::11][:40]
    m0, t0 = p.memory_info().rss, time.perf_counter()
    ler = {"tess_atual": tess_atual, "tess_otimo": tess_otimo, "paddle": paddle, "easyocr": easy}[nome]()
    inicio = time.perf_counter() - t0
    ler(*s[0])
    c0, t0, ms, interno = p.cpu_times(), time.perf_counter(), [], []
    for a, c in s:
        t = time.perf_counter()
        r = ler(a, c)
        ms.append((time.perf_counter() - t) * 1000)
        interno += [v for k, v in r.items() if k in ("latin_ap_ms", "ap_ms")]
    c1, dur = p.cpu_times(), time.perf_counter() - t0
    q = sorted(interno or ms)
    print(json.dumps(dict(motor=nome, n=len(q), inicio_s=round(inicio, 1), mediana_ms=round(st.median(q)), p95_ms=round(q[int(len(q) * .95) - 1]),
                          max_ms=round(q[-1]), cpu_do_processo=round((c1.user + c1.system - c0.user - c0.system) / dur, 2),
                          rss_mb=round(p.memory_info().rss / 1e6), extra_mb=round((p.memory_info().rss - m0) / 1e6),
                          pico_mb=round(getattr(p.memory_info(), "peak_wset", 0) / 1e6))))


if __name__ == "__main__":
    main()
