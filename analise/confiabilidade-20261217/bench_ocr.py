"""Custo de OCR por decisão (offline, fixtures sanitizadas).

uso (imagem de testes): python bench_ocr.py <codigo> <saida.jsonl> <rotulo_versao> [repeticoes]

Envolve as chamadas do pytesseract e registra, por decisão: número de chamadas, pixels, tempo de OCR,
tempo total, e chamadas REPETIDAS (mesma imagem, mesma configuração) dentro da mesma decisão.
"""
from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest.mock import patch

CODIGO, SAIDA, ROTULO = sys.argv[1], sys.argv[2], sys.argv[3]
REP = int(sys.argv[4]) if len(sys.argv) > 4 else 3
sys.path[:0] = [os.path.join(CODIGO, "mfa_totp_test"), CODIGO]

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pytesseract  # noqa: E402

from canvas_remote import collect_flow as cf  # noqa: E402
from canvas_remote import rede_limpa as rl  # noqa: E402
from canvas_remote.canvas_actions import RunLog, View  # noqa: E402

FIX = Path(CODIGO) / "mfa_totp_test" / "canvas_remote" / "fixtures"
SW, SH = 1919, 838
SPEC = {m["modulo"]: m for m in cf._MODULES}

REG: list[dict] = []
_orig = {n: getattr(pytesseract, n) for n in ("image_to_data", "image_to_string")}


def _embrulha(nome):
    def f(img, *a, **k):
        arr = np.asarray(img)
        chave = hashlib.md5(arr.tobytes()).hexdigest()[:12] + "|" + str(k.get("config", "")) + "|" + str(k.get("lang", ""))
        t = time.perf_counter()
        r = _orig[nome](img, *a, **k)
        pilha = [fr.name for fr in traceback.extract_stack(limit=8)[:-1] if "canvas_remote" in fr.filename or "remoteapp" in fr.filename]
        REG.append({"ms": (time.perf_counter() - t) * 1000, "px": int(arr.shape[0] * arr.shape[1]), "chave": chave,
                    "chamador": pilha[-1] if pilha else "?"})
        return r
    return f


for n in _orig:
    setattr(pytesseract, n, _embrulha(n))


class _Clicou(Exception):
    pass


def _menu(view, modulo):
    def clique(*_a, **_k):
        raise _Clicou()

    class _M:
        def click(self, *a, **k):
            raise _Clicou()

    class _P:
        mouse = _M()

        def wait_for_timeout(self, *_a):
            pass

    class _L:
        page = _P()
    view.loc = _L()
    ps = [patch.object(cf, n, side_effect=f) for n, f in {
        "refresh": lambda _p: view, "_pause": lambda *a, **k: None, "_raise_if_expired": lambda *a, **k: None,
        "ensure_deadline": lambda *a, **k: None, "_form_matches": lambda *a, **k: False,
        "_aguardar_formulario": lambda *a, **k: view, "_module_tab": lambda *a, **k: None,
        "_refuse_screen": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("recusa"))}.items() if hasattr(cf, n)]
    if hasattr(cf, "click_shot"):
        ps.append(patch.object(cf, "click_shot", side_effect=clique))
    with tempfile.TemporaryDirectory() as est, patch.dict(os.environ, {"SIAA_STATE_DIR": est}):
        for p in ps:
            p.start()
        try:
            cf.open_consulta(_L.page, SPEC[modulo], RunLog())
        except (_Clicou, Exception):
            pass
        finally:
            for p in ps:
                p.stop()


def casos():
    for f in sorted((FIX / "menu_linux").glob("*.png")):
        rec = cv2.imread(str(f))
        for mod in ("academico", "financeiro"):
            def fn(rec=rec, mod=mod):
                bgr = np.full((SH, SW, 3), 255, np.uint8)
                bgr[167:167 + rec.shape[0], :rec.shape[1]] = rec
                _menu(View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=1), mod)
            yield "menu_decisao", f.stem + ":" + mod, fn
    for arq, mod in (("rede_financeiro_tipo_c75_20261216.png", "financeiro"), ("rede_financeiro_ok_c19_20261210.png", "financeiro"),
                     ("rede_academico_tipo_c40_20261215.png", "academico"), ("rede_financeiro_302_c20_20261214.png", "financeiro")):
        rec = cv2.imread(str(FIX / "rede_linux" / arq))
        if rec is None:
            continue

        def fn(rec=rec, mod=mod):
            h, w = rec.shape[:2]
            bgr = np.full((SH, SW, 3), 255, np.uint8)
            x0 = SW - 2 - w
            bgr[109:109 + min(h, SH - 109), x0:x0 + w] = rec[:SH - 109]
            v = View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=3)
            with patch.object(cf, "_filter_evidence", return_value=(True, "")), patch.object(cf, "_rede", return_value=object()), \
                    patch.object(cf, "_panel_box", return_value=(x0, 109, SW - 2, SH - 4)):
                rl.avaliar_requisicoes_buscar(rl.ler_lista(v, SPEC[mod]), SPEC[mod])
        yield "rede_lista", arq, fn
    from canvas_remote.login_actions import observar
    U = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
    for f in sorted((FIX / "login_linux").glob("*.png")):
        img = cv2.imread(str(f))

        def fn(img=img):
            h, w = img.shape[:2]
            observar(View(None, float(w), float(h), w, h, img, 0, 0, capture_id=1), url=U, configured=U,
                     expected="aluno@example.com", confirmed=True)
        yield "login_observar", f.stem, fn
    full = cv2.imread(str(FIX / "rede_linux" / "rede_financeiro_com_rede_do_academico.png"))[:SH, :SW]

    def fn_filtro():
        cf._filter_evidence(View(None, float(SW), float(SH), SW, SH, full, 0, 0, capture_id=9), "consultaacademico")
    yield "filtro_evidencia", "rede_financeiro_com_rede_do_academico", fn_filtro
    for arq in sorted((FIX / "paradas_linux").glob("recusa_*.png")):
        rec = cv2.imread(str(arq))

        def fn(rec=rec):
            bgr = np.full((SH, SW, 3), 255, np.uint8)
            x0, y0 = int(SW * 0.14), int(SH * 0.16)
            bgr[y0:y0 + rec.shape[0], x0:x0 + rec.shape[1]] = rec
            cf.aviso_da_pagina(View(None, float(SW), float(SH), SW, SH, bgr, 0, 0, capture_id=4))
        yield "aviso_pagina", arq.stem, fn


if __name__ == "__main__":
    with open(SAIDA, "a", encoding="utf-8") as fo:
        for comp, caso, fn in casos():
            for r in range(REP):
                REG.clear()
                t = time.perf_counter()
                c0 = time.process_time()
                fn()
                total = (time.perf_counter() - t) * 1000
                cpu = (time.process_time() - c0) * 1000
                chaves = [x["chave"] for x in REG]
                chamadores = {}
                for x in REG:
                    chamadores[x["chamador"]] = chamadores.get(x["chamador"], 0) + 1
                fo.write(json.dumps({
                    "versao": ROTULO, "componente": comp, "caso": caso, "rep": r, "total_ms": round(total, 1),
                    "cpu_py_ms": round(cpu, 1), "ocr_ms": round(sum(x["ms"] for x in REG), 1), "chamadas": len(REG),
                    "repetidas": len(chaves) - len(set(chaves)), "px_total": sum(x["px"] for x in REG),
                    "px_max": max([x["px"] for x in REG], default=0), "chamadores": chamadores,
                    "rss_max_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}, ensure_ascii=False) + "\n")
                fo.flush()
