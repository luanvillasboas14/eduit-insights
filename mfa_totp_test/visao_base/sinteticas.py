"""Células sintéticas (desenhadas com as fontes do Windows) para medir recusa de valores parecidos."""
from __future__ import annotations

import numpy as np

FONTES = {"rede": ("segoeui.ttf", 12), "menu": ("arial.ttf", 12)}
FUNDOS = {"claro": ((255, 255, 255), (40, 40, 40)), "selecionado": ((198, 88, 16), (255, 255, 255)),
          "destacado": ((184, 136, 24), (255, 255, 255))}  # BGR (fundo, texto)


def desenhar(texto: str, componente: str, condicao: str):
    from PIL import Image, ImageDraw, ImageFont

    nome, tam = FONTES["menu" if componente == "menu_item" else "rede"]
    fonte = ImageFont.truetype("C:/Windows/Fonts/" + nome, tam)
    fundo, cor = FUNDOS[condicao]
    larg = int(fonte.getlength(texto)) + 1
    largura = {"rede_nome": 124, "rede_status": 45, "rede_tipo": 62, "menu_item": 240}[componente]
    im = Image.new("RGB", (max(largura, larg + 12), 22), (255, 255, 255))
    d = ImageDraw.Draw(im)
    if condicao != "claro":
        d.rectangle((3, 2, 4 + larg, 19), fill=fundo[::-1])
    d.text((4, 2), texto, fill=cor[::-1], font=fonte)
    return np.asarray(im)[:, :, ::-1].copy()


def amostras(sinteticas: dict) -> list[dict]:
    out = []
    for comp, textos in sinteticas.items():
        for cond in ("claro", "destacado" if comp == "menu_item" else "selecionado"):
            for t in textos:
                out.append(dict(id=f"s{len(out):03d}", arquivo=None, incidente="sintetico", componente=comp, esperado=t,
                                condicao=cond, decisao="", conjunto="adversarial", inedita=False))
    return out
