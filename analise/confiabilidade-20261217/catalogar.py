"""Catálogo do banco histórico de capturas (só metadados; nenhum pixel sai daqui).

uso (na imagem de testes): python catalogar.py <dir_capturas> <manifesto.tsv> > catalogo.tsv
Classifica cada arquivo por: incidente/execução (pelo caminho), módulo, etapa, versão implantada na
data, origem (sanitizada | original | reconstruída) e tamanho. Deduplicado por md5 (manifesto do
servidor lista todos os caminhos de cada conteúdo).
"""
import csv, os, re, sys
from datetime import datetime, timezone

import cv2

VERSOES = [("pre-52", "2026-01-01"), ("#52", "2026-11-30T14:43"), ("#54", "2026-11-30T18:52"),
           ("#56", "2026-12-01T14:55"), ("#57", "2026-12-01T17:39"), ("#58", "2026-12-02T16:12"),
           ("#59", "2026-12-02T19:24"), ("#60", "2026-12-05T20:17"), ("#68", "2026-12-08T16:37"),
           ("#69", "2026-12-10T13:18"), ("#71", "2026-12-10T15:24"), ("#72", "2026-12-10T17:42"),
           ("#73/74", "2026-12-14T15:44"), ("#82", "2026-12-15T18:58"), ("#86", "2026-12-16T20:54")]


def versao(ts: float) -> str:
    iso = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M")
    v = VERSOES[0][0]
    for nome, desde in VERSOES:
        if iso >= desde:
            v = nome
    return v


def etapa(nome: str) -> str:
    n = nome.lower()
    for chave, e in (("menu-observacao", "menu_observacao"), ("menu-captura", "menu_parada"), ("menu", "menu"),
                     ("recusa", "formulario_recusa"), ("rede", "rede"), ("filtro", "filtro"), ("login", "login"),
                     ("parada-decisao", "login"), ("ctx", "copia"), ("contexto", "copia"), ("copia", "copia"),
                     ("aviso", "aviso"), ("devtools", "devtools"), ("botoes", "devtools"), ("form", "formulario"),
                     ("tela", "tela"), ("obs", "tela")):
        if chave in n:
            return e
    return "outra"


def modulo(caminho: str) -> str:
    n = caminho.lower()
    for m in ("academico", "financeiro", "inscricoes"):
        if m in n or (m == "inscricoes" and "insc" in n) or (m == "academico" and "acad" in n):
            return m
    return "-"


def origem(caminho: str) -> str:
    n = caminho.lower()
    if "nao-sanitizada" in n or "bruta" in n:
        return "original"
    if "/fixtures/" in n or "fixture" in n:
        return "reconstruida_ou_fixture"
    return "sanitizada"


def main(base: str, manifesto: str) -> None:
    caminhos: dict[str, list[str]] = {}
    tempo: dict[str, float] = {}
    for md5, ts, _tam, p in csv.reader(open(manifesto, encoding="utf-8"), delimiter="\t"):
        caminhos.setdefault(md5, []).append(p)
        if float(ts) > 0:
            tempo[md5] = min(tempo.get(md5, 9e12), float(ts))
    w = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    w.writerow(["md5", "arquivo", "execucao", "incidente", "modulo", "etapa", "versao", "origem", "largura",
                "altura", "copias"])
    for md5, ps in sorted(caminhos.items(), key=lambda kv: tempo.get(kv[0], 0)):
        p = sorted(ps)[0]
        local = os.path.join(base, p.lstrip("/"))
        if not p.endswith((".png", ".jpg")) or not os.path.exists(local):
            continue
        img = cv2.imread(local)
        h, wd = (img.shape[:2] if img is not None else (0, 0))
        rn = next((m.group(0) for q in ps for m in [re.search(r"rn-[0-9a-f]{8}", q)] if m), "-")
        inc = next((q.split("/")[4] for q in ps if q.startswith("/var/lib/siaa-retencao/")), "estado_executor")
        w.writerow([md5, os.path.basename(p), rn, inc, modulo(" ".join(ps)), etapa(os.path.basename(p)),
                    versao(tempo.get(md5, 0)), origem(" ".join(ps)), wd, h, len(ps)])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
