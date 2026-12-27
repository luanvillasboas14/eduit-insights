"""Tempo de uma leitura da lista da Rede (ler_lista) nas capturas reais. Só tempos e contagens."""
import json, os, sys, time
from pathlib import Path
import cv2, numpy as np
import pytesseract
from canvas_remote import collect_flow as cf, rede_limpa as rl
from canvas_remote.canvas_actions import View
FIX = Path("canvas_remote/fixtures/rede_linux"); W, H = 1919, 838
SPEC = {m["modulo"]: m for m in cf._MODULES}
chamadas = {"n": 0, "s": 0.0}
for nome in ("image_to_data", "image_to_string"):
    orig = getattr(pytesseract, nome)
    def emb(*a, _o=orig, **k):
        t = time.perf_counter(); r = _o(*a, **k); chamadas["n"] += 1; chamadas["s"] += time.perf_counter() - t; return r
    setattr(pytesseract, nome, emb)
def vista(arq):
    r = cv2.imread(str(FIX / arq))
    if r.shape[0] >= H and r.shape[1] >= W:
        b = r[:H, :W].copy()
    else:
        b = np.full((H, W, 3), 255, np.uint8); w = min(r.shape[1], W - 1447); h = min(r.shape[0], H - 60)
        b[60:60 + h, 1447:1447 + w] = r[:h, :w]
    return View(None, float(W), float(H), W, H, b, 0, 0, capture_id=1)
casos = [(a, "financeiro" if "financeiro" in a else "academico") for a in sorted(os.listdir(FIX))
         if a.startswith(("rede_academico", "rede_financeiro")) and a.endswith(".png")]
saida = []
for arq, mod in casos:
    v = vista(arq); tempos = []
    for _ in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
        chamadas.update(n=0, s=0.0); t = time.perf_counter()
        leitura = rl.ler_lista(v, SPEC[mod]); tempos.append(time.perf_counter() - t)
    saida.append({"captura": arq, "modulo": mod, "lida": leitura is not None, "s_min": round(min(tempos), 2),
                  "s_max": round(max(tempos), 2), "chamadas_ocr": chamadas["n"], "s_ocr": round(chamadas["s"], 2)})
    print(json.dumps(saida[-1]), flush=True)
