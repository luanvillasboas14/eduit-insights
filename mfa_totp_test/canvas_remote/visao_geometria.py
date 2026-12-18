"""Geometria da lista da Rede só por pixels (sem OCR). Protótipo offline, não usado pelo executor.

O leitor implantado (``rede_limpa.ler_lista``) depende do OCR do cabeçalho para achar colunas e linhas.
Aqui a tabela sai do desenho: o DevTools traça divisores verticais contínuos do topo do cabeçalho ao
rodapé. Com eles ficam definidos cabeçalho, colunas e linhas de texto; o OCR só lê células já
delimitadas. Estrutura que não fecha devolve ``None`` (o chamador recusa, nunca adivinha).
"""

from __future__ import annotations

from dataclasses import dataclass

# Divisor: pixel mais escuro que os dois vizinhos claros (mesma ideia de rede_limpa.divisores_da_lista).
_CONTRASTE, _VIZINHO_CLARO = 6, 190
_ALTURA_MIN_DIVISOR = 60     # px contínuos até o fim da tabela
_FALHA_MAX = 3               # px sem marca tolerados dentro do divisor
_DIVISORES_MIN = 4
_ALTURA_LINHA = (5, 20)      # altura da tinta de uma linha de texto (medido: 8 a 14)
_FUNDO = 200                 # tinta: canal mínimo abaixo disto (texto, ícone ou faixa azul)
_PASSO = (17, 30)             # distância entre linhas (medido: 21 no Edge 156/158; 26 na captura antiga)
_PRIMEIRA_MAX = 26           # centro da primeira linha a partir da base do cabeçalho
ICONE_PX = 18                # o ícone de documento ocupa o começo da coluna Nome (x 5 a 17)


@dataclass(frozen=True)
class Tabela:
    divisores: tuple[int, ...]
    esquerda: int
    topo: int                                  # topo do cabeçalho
    base_cabecalho: int
    linhas: tuple[tuple[int, int], ...]        # (topo, base) da tinta de cada linha
    selecionadas: tuple[bool, ...]             # texto selecionado (faixa azul) em cada linha

    def colunas(self) -> list[tuple[int, int]]:
        xs = [self.esquerda, *self.divisores]
        return [(a + 1, b) for a, b in zip(xs, xs[1:])]

    def celula(self, linha: int, coluna: int, margem: int = 3) -> tuple[int, int, int, int]:
        x0, x1 = self.colunas()[coluna]
        y0, y1 = self.linhas[linha]
        return x0, y0 - margem, x1, y1 + margem + 1


def mascara_azul(bgr):
    """Faixa de texto selecionado (DevTools) ou item destacado (menu)."""
    import numpy as np

    b, r = bgr[:, :, 0].astype(np.int16), bgr[:, :, 2].astype(np.int16)
    return ((b - r) > 50) & (b > 120) & (r < 110)


def _divisores(bgr, x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    """(x, topo) das colunas de divisor que chegam ao fim da região."""
    import numpy as np

    cinza = bgr[y0:y1, x0:x1].astype(np.int16).mean(axis=2)
    marca = np.zeros(cinza.shape, bool)
    centro, esq, dir_ = cinza[:, 1:-1], cinza[:, :-2], cinza[:, 2:]
    marca[:, 1:-1] = ((centro <= esq - _CONTRASTE) & (centro <= dir_ - _CONTRASTE)
                      & (esq >= _VIZINHO_CLARO) & (dir_ >= _VIZINHO_CLARO))
    altura = marca.shape[0]
    achados = []
    for x in np.nonzero(marca[int(altura * 0.6):].mean(axis=0) > 0.7)[0]:
        ys = np.nonzero(marca[:, x])[0]
        topo = int(ys[-1])
        for y in ys[::-1]:
            if topo - y > _FALHA_MAX + 22:     # uma linha selecionada pode cobrir o divisor
                break
            topo = int(y)
        if ys[-1] - topo >= _ALTURA_MIN_DIVISOR and not (achados and x0 + x - achados[-1][0] <= 2):
            achados.append((int(x0 + x), int(y0 + topo)))
    return achados


def tabela_da_rede(bgr, regiao: tuple[int, int, int, int]) -> Tabela | None:
    """Tabela da Rede dentro da região (x0, y0, x1, y1) do painel do DevTools, ou ``None``."""
    import numpy as np

    x0, y0, x1, y1 = [int(v) for v in regiao]
    divs = _divisores(bgr, x0, x1, y0, y1)
    if len(divs) < _DIVISORES_MIN:
        return None
    topos = sorted(t for _x, t in divs)
    topo = topos[len(topos) // 2]
    xs = [x for x, t in divs if abs(t - topo) <= 4]
    if len(xs) < _DIVISORES_MIN:
        return None
    # Cabeçalho: do topo dos divisores à primeira linha horizontal contínua (borda do cabeçalho).
    faixa = bgr[topo:topo + 40, xs[0] + 1:xs[-1]].astype(np.int16).mean(axis=2)
    escuras = (faixa < 245).mean(axis=1)
    bordas = [i for i in range(14, len(escuras)) if escuras[i] > 0.9 and escuras[i - 1] < 0.9]
    base = topo + (bordas[0] if bordas else 26)
    # Linhas: tinta na coluna Nome (texto, depois do ícone), abaixo do cabeçalho.
    esquerda = _inicio_do_cabecalho(bgr, x0, xs[0], base)
    # O primeiro "divisor" é a própria borda do DevTools quando nada (ou só a página) vem antes dele.
    if xs[0] - esquerda <= 8 or xs[0] - esquerda > 400:
        esquerda, xs = xs[0], xs[1:]
    if len(xs) < _DIVISORES_MIN or not (40 <= xs[0] - esquerda <= 520):
        return None
    nome = bgr[base + 2:y1, esquerda + ICONE_PX:xs[0] - 2]
    tinta = (nome.min(axis=2) < 170).sum(axis=1) >= 2
    achadas, y = [], 0
    while y < len(tinta):
        if not tinta[y]:
            y += 1
            continue
        a = y
        while y < len(tinta) and (tinta[y] or (y + 1 < len(tinta) and tinta[y + 1])):
            y += 1
        achadas.append((base + 2 + a, base + 2 + y - 1))
    # Linhas em grade regular a partir do cabeçalho. O que vier depois de um vão é o rodapé da Rede
    # ("N / M solicitações") ou outro painel, nunca uma linha da lista.
    linhas: list[tuple[int, int]] = []
    centro_ant = None
    for a, b in achadas:
        c = (a + b) / 2
        if centro_ant is None:
            if c - base > _PRIMEIRA_MAX:
                break
        elif c - centro_ant > _PASSO[1]:
            break
        if not (_ALTURA_LINHA[0] <= b - a + 1 <= _ALTURA_LINHA[1]) or (
                centro_ant is not None and c - centro_ant < _PASSO[0]):
            return None                        # linhas coladas, cobertas ou em movimento
        linhas.append((a, b))
        centro_ant = c
    azul = mascara_azul(bgr)
    sel = tuple(bool(azul[a:b + 1, esquerda + ICONE_PX:xs[0]].mean() > 0.25) for a, b in linhas)
    return Tabela(tuple(xs), esquerda, topo, base, tuple(linhas), sel)


def _inicio_do_cabecalho(bgr, x0: int, x1: int, base: int) -> int:
    """Início da borda inferior do cabeçalho, seguida para a esquerda a partir do primeiro divisor."""
    import numpy as np

    faixa = bgr[max(0, base - 1):base + 2, x0:x1].astype(np.int16).mean(axis=2)
    linha = faixa.min(axis=0) < 245
    vazio, inicio = 0, x1 - x0
    for x in range(x1 - x0 - 1, -1, -1):
        if linha[x]:
            inicio, vazio = x, 0
        else:
            vazio += 1
            if vazio > 3:
                break
    return x0 + inicio
