"""Lê todas as amostras com UM motor e grava os textos crus (sem decidir nada).

Uso: python -m visao_base.ler_motor <tess_atual|tess_otimo|paddle|easyocr> <saida.json> [parte/total]
Tudo local: nenhuma imagem sai da máquina. Paddle/EasyOCR usam os modelos já baixados em OCR_MODELOS.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from canvas_remote.visao_preparo import normalizar, preparar
from visao_base.construir import SAIDA, carregar
from visao_base.sinteticas import amostras as sint, desenhar


def base():
    m = json.load(open(SAIDA, encoding="utf-8"))
    cache = {}
    for a in m["amostras"]:
        if a["arquivo"] not in cache:
            cache = {a["arquivo"]: carregar(a["arquivo"])}
        x0, y0, x1, y1 = a["caixa"]
        img = cache[a["arquivo"]]
        yield a, img[max(0, y0):y1, max(0, x0):x1].copy()
    for a in sint(m["sinteticas"]):
        yield a, desenhar(a["esperado"], a["componente"], a["condicao"])


def tess_atual():
    from remoteapp_ocr import ocr_region_from_bgr_crop

    def ler(a, crop):
        h, w = crop.shape[:2]
        if a["componente"] == "menu_item":
            from canvas_remote import menu_arvore as ma

            nivel = a.get("nivel", 2)
            sel = a["condicao"] == "destacado"
            item = ma.ItemMenu(topo=2, base=h - 4, no_x=0, seta=None, texto_x0=0, selecionado=sel, nivel=nivel)
            conh = ma.RAIZES_CONHECIDAS if nivel == 0 else ma.GRUPOS_CONHECIDOS if nivel == 1 else ma.FOLHAS_CONHECIDAS if sel else ()
            return {"t": ma.ler_rotulo_tesseract(crop, item, w, w, h, conh)[0] or ""}
        escala = 3.0 if a["componente"].startswith("rede") else 2.0
        _l, p = ocr_region_from_bgr_crop(crop, 0, 0, w, h, w, h, scale=escala, psm=7)
        return {"t": " ".join(x.text for x in sorted(p, key=lambda x: x.box_left))}
    return ler


def tess_otimo():
    import pytesseract

    from remoteapp_ocr import _tesseract_lang
    from tesseract_paths import configure_pytesseract
    configure_pytesseract()
    lang = _tesseract_lang()

    def ler(a, crop):
        out = {}
        ap = preparar(crop)
        out["ap"] = "" if ap is None else pytesseract.image_to_string(ap, lang=lang, config="--psm 7 -c user_defined_dpi=300").strip()
        g = cv2.cvtColor(normalizar(crop), cv2.COLOR_BGR2GRAY)
        for nome, esc in (("x3", 3), ("x4", 4)):
            b = cv2.resize(g, None, fx=esc, fy=esc, interpolation=cv2.INTER_CUBIC)
            b = cv2.normalize(b, None, 0, 255, cv2.NORM_MINMAX)
            b = cv2.copyMakeBorder(b, 12, 12, 16, 16, cv2.BORDER_REPLICATE)
            out[nome] = pytesseract.image_to_string(b, lang=lang, config="--psm 7 -c user_defined_dpi=300").strip()
        return out
    return ler


def paddle():
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(Path(os.environ["OCR_MODELOS"]) / "paddle")
    from paddleocr import TextRecognition

    ms = {n: TextRecognition(model_name=m, enable_mkldnn=True, cpu_threads=int(os.environ.get("OCR_THREADS", "4")))
          for n, m in (("latin", "latin_PP-OCRv5_mobile_rec"), ("en", "en_PP-OCRv5_mobile_rec"))}

    def ler(a, crop):
        out = {}
        norm, ap = normalizar(crop), preparar(crop)
        for n, m in ms.items():
            for v, im in (("cru", crop), ("norm", norm), ("ap", ap)):
                if im is None:
                    out[f"{n}_{v}"] = ""
                    continue
                t = time.perf_counter()
                r = m.predict(im)[0]
                out[f"{n}_{v}"] = r["rec_text"]
                out[f"{n}_{v}_conf"] = round(float(r["rec_score"]), 4)
                out[f"{n}_{v}_ms"] = round((time.perf_counter() - t) * 1000, 1)
        return out
    return ler


def easy():
    import easyocr
    import torch

    torch.set_num_threads(int(os.environ.get("OCR_THREADS", "4")))
    r = easyocr.Reader(["pt", "en"], gpu=False, model_storage_directory=str(Path(os.environ["OCR_MODELOS"]) / "easyocr"),
                       download_enabled=False, verbose=False)

    def ler(a, crop):
        out = {}
        for v, im in (("cru", crop), ("norm", normalizar(crop)), ("ap", preparar(crop))):
            if im is None:
                out[v] = ""
                continue
            t = time.perf_counter()
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
            g = g if v == "ap" else cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            res = r.recognize(g, detail=1)
            out[v] = " ".join(x[1] for x in res)
            out[f"{v}_conf"] = round(float(min((x[2] for x in res), default=0)), 4)
            out[f"{v}_ms"] = round((time.perf_counter() - t) * 1000, 1)
        return out
    return ler


def main():
    import psutil

    motor, saida = sys.argv[1], sys.argv[2]
    i, n = (int(v) for v in (sys.argv[3].split("/") if len(sys.argv) > 3 else ("0", "1")))
    t0 = time.perf_counter()
    ler = {"tess_atual": tess_atual, "tess_otimo": tess_otimo, "paddle": paddle, "easyocr": easy}[motor]()
    inicio = time.perf_counter() - t0
    res = {}
    for k, (a, crop) in enumerate(base()):
        if k % n != i:
            continue
        t = time.perf_counter()
        try:
            r = ler(a, crop)
        except Exception as e:  # noqa: BLE001
            r = {"erro": type(e).__name__ + str(e)[:80]}
        r["ms"] = round((time.perf_counter() - t) * 1000, 1)
        res[a["id"]] = r
        if len(res) % 50 == 0:
            print(len(res), flush=True)
            json.dump(dict(motor=motor, inicio_s=inicio, res=res), open(saida, "w", encoding="utf-8"), ensure_ascii=False)
    mem = psutil.Process().memory_info()
    json.dump(dict(motor=motor, inicio_s=inicio, rss_mb=mem.rss / 1048576, pico_mb=getattr(mem, "peak_wset", mem.rss) / 1048576,
                   res=res), open(saida, "w", encoding="utf-8"), ensure_ascii=False)
    print("fim", len(res), round(inicio, 1))


if __name__ == "__main__":
    main()
