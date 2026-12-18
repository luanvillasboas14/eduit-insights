"""Preparo do recorte de uma célula ou linha para qualquer motor de OCR (protótipo offline).

Medido em 18/12/2026 só no conjunto de desenvolvimento: sem aparar, o PaddleOCR lia 18 de 36 itens do
menu; com o recorte aparado na tinta, 36 de 36. O preparo é geométrico (cor e tinta) e não olha texto.
"""

from __future__ import annotations

TINTA = 170          # canal mínimo abaixo disto é texto, ícone ou faixa
VAO_ICONE = 4        # px vazios entre o ícone e o texto
ICONE_LARGURA = (10, 22)
ESCALA = 3


def normalizar(recorte):
    """Faixa azul (texto claro selecionado) vira texto escuro em fundo claro; o resto não muda."""
    import cv2
    import numpy as np

    from canvas_remote.visao_geometria import mascara_azul

    azul = mascara_azul(recorte)
    if azul.mean() < 0.06:
        return cv2.bitwise_not(recorte) if recorte.mean() < 110 else recorte
    ys, xs = np.nonzero(azul)
    faixa = recorte[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.cvtColor(cv2.bitwise_not(faixa.min(axis=2)), cv2.COLOR_GRAY2BGR)


def aparar(recorte, escala: int = ESCALA):
    """Só a tinta do texto, ampliada, com margem. O ícone à esquerda sai pela posição (aglomerado de
    10 a 22 px seguido de vão), nunca pelo texto. Sem tinta: ``None`` (célula vazia, nada a ler)."""
    import cv2

    tinta = recorte.min(axis=2) < TINTA
    cols, linhas = tinta.any(axis=0).nonzero()[0], tinta.any(axis=1).nonzero()[0]
    if not len(cols):
        return None
    x0, x1 = int(cols[0]), int(cols[-1]) + 1
    for a, b in zip(cols, cols[1:]):
        if b - a > VAO_ICONE:
            if ICONE_LARGURA[0] <= a - x0 + 1 <= ICONE_LARGURA[1]:
                x0 = int(b)
            break
    corte = recorte[max(0, int(linhas[0]) - 2):int(linhas[-1]) + 3, max(0, x0 - 3):x1 + 3]
    corte = cv2.resize(corte, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(corte, 6, 6, 12, 12, cv2.BORDER_REPLICATE)


def preparar(recorte):
    return aparar(normalizar(recorte))
