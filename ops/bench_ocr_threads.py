"""Leitura e DECISAO reais do executor (343cf6d) nas capturas reais sanitizadas. Uso: bench.py <saida> <reps>
Gabarito: rotulos manuais do manifesto. Grava decisao, tempo, CPU e pico de memoria do Tesseract por item."""
import collections, hashlib, json, os, resource, sys, time
from pathlib import Path
from unittest.mock import patch
import cv2, numpy as np
from canvas_remote import collect_flow as cf, rede_limpa as rl, menu_arvore as ma, login_actions as la
from canvas_remote.canvas_actions import View
from remoteapp_ocr import normalize_text
FIX = Path("/ocr/fix"); reps = int(sys.argv[2]); M = json.load(open("/ocr/manifesto.json", encoding="utf-8"))["amostras"]
SPEC = {m["modulo"]: m for m in cf._MODULES}
def view(img, n=1): h, w = img.shape[:2]; return View(None, float(w), float(h), w, h, img, 0, 0, capture_id=n)
def filhos(): r = resource.getrusage(resource.RUSAGE_CHILDREN); return r.ru_utime + r.ru_stime
itens = []
# --- Rede: lista inteira x gabarito manual
arqs = collections.OrderedDict()
for a in M:
    if a["componente"] in ("rede_nome", "rede_status", "rede_tipo"): arqs.setdefault(a["arquivo"], []).append(a)
def leitura(img, spec):
    if not 400 < img.shape[1] < 1000: return rl.ler_lista(view(img), spec)
    tela = np.full((838, 1919, 3), 255, np.uint8); h, w = img.shape[:2]; y = 60 if h > 740 else 109
    tela[y:y + h, 1447:1447 + w] = img; painel = (690, y, 1917, 834)
    with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=painel), patch.object(cf, "_filter_evidence", return_value=(True, "")):
        return rl.ler_lista(view(tela), spec)
PREF = {"academico": "consultaacademico", "financeiro": "consultatesouraria"}
def gabarito(ls, m):
    ys = tuple(float(i * 21) for i in range(len(ls)))
    return rl.avaliar_requisicoes_buscar(rl.LeituraLista(textos=(), modulo=ys, ok_200=tuple(y for y, l in zip(ys, ls) if l["status"] == "200"),
        exato=tuple(y for y, l in zip(ys, ls) if normalize_text(l["nome"]).replace(" ", "").startswith(PREF[m])),
        documento=tuple(y for y, l in zip(ys, ls) if l["tipo"] == "xhr"), redirecionado=tuple(y for y, l in zip(ys, ls) if l["status"].startswith("3"))), SPEC[m])[1]
for arq, am in arqs.items():
    img = cv2.imread(str(FIX / arq))
    if img is None or (img.shape[1] < 1000 and img.shape[0] < 400): continue
    ls = collections.defaultdict(dict)
    for a in am: ls[a["caixa"][1]][a["componente"][5:]] = a["esperado"]
    ls = [ls[y] for y in sorted(ls)]
    for m in ("academico", "financeiro"):
        def f(img=img, m=m):
            l = leitura(img, SPEC[m]); return "sem_leitura" if l is None else rl.avaliar_requisicoes_buscar(l, SPEC[m])[1]
        cond = "rede_destacada" if any(a["condicao"] == "selecionado" for a in am) else "rede"
        itens.append((cond, f"{arq}|{m}", gabarito(ls, m), "ok", f))
# --- Menu: rotulo por linha
for a in M:
    if a["componente"] != "menu_item": continue
    img = cv2.imread(str(FIX / a["arquivo"])); x0, y0, x1, y1 = a["caixa"]; crop = img[max(0, y0):y1, max(0, x0):x1].copy()
    def f(crop=crop, a=a):
        h, w = crop.shape[:2]; n = a.get("nivel", 2); s = a["condicao"] == "destacado"
        it = ma.ItemMenu(topo=2, base=h - 4, no_x=0, seta=None, texto_x0=0, selecionado=s, nivel=n)
        c = ma.RAIZES_CONHECIDAS if n == 0 else ma.GRUPOS_CONHECIDOS if n == 1 else ma.FOLHAS_CONHECIDAS if s else ()
        return normalize_text(ma.ler_rotulo_tesseract(crop, it, w, w, h, c)[0] or "")
    itens.append(("menu_destacado" if a["condicao"] == "destacado" else "menu", a["id"], normalize_text(a["esperado"]), None, f))
# --- Login: estado reconhecido pela mesma observacao que decide a acao
AVD = "https://windows.cloud.microsoft/webclient/avd/x"
ESP = json.load(open("/ocr/login_esperado.json")) if os.path.exists("/ocr/login_esperado.json") else {}
for p in sorted((FIX / "login_linux").glob("*.png")):
    img = cv2.imread(str(p))
    def f(img=img):
        o = la.observar(view(img), url=AVD, configured=AVD, expected="ficticia@example.com", confirmed=True)
        s = la.decide(o); return f"{o.state_id}|" + repr(s)
    itens.append(("login", p.name, ESP.get(p.name), None, f))
_m = [i for i in itens if i[0] == "menu"]; _k = set(id(i) for i in _m[::4]); itens = [i for i in itens if i[0] != "menu" or id(i) in _k]
if len(sys.argv) > 3: itens = [i for i in itens if i[0].startswith(tuple(sys.argv[3].split(",")))]
t0 = time.time()
with open(sys.argv[1], "w") as out:
    for grupo, nome, certo, _k, f in itens:
        for r in range(reps):
            c0, t = filhos(), time.perf_counter()
            try: v = f()
            except Exception as e: v = "ERRO " + type(e).__name__ + str(e)[:80]
            d = time.perf_counter() - t
            out.write(json.dumps({"g": grupo, "n": nome, "certo": certo, "v": v, "s": round(d, 4), "cpu": round(filhos() - c0, 4),
                "rss": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024}, ensure_ascii=False) + "\n")
print("itens", len(itens), "total_s", round(time.time() - t0, 1))
