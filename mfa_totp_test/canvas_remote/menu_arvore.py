"""Árvore do menu do SIAA reconhecida pela estrutura visual (16/12/2026, incidente rn-f8180c08).

Incidente: com o painel central à direita do menu (aba Início, aviso, foto), o psm 6 da caixa do
menu (x até 22 % da largura) não devolveu as linhas "Financeiro" e "Consultas" do Financeiro. O
grupo ficou sem "Consultas" e a abertura parou ("item de consulta ausente"). Com o painel apagado,
a mesma captura devolve as duas linhas.

Aqui a hierarquia não depende do OCR da tela inteira:

1. **Geometria (só pixels)** — dentro da coluna da árvore (sem o painel central), cada linha é uma
   faixa horizontal de tinta separada por linhas em branco. Um item tem ícone (aglomerado de pelo
   menos 11×11 px) e, se tem filhos, uma seta antes do ícone: aberta (▾, mais larga que alta) ou
   fechada (▸, mais alta que larga). Título, abas e barra de rolagem não têm ícone e ficam fora.
2. **Níveis relativos** — o nível é a posição da coluna do ícone entre as colunas distintas
   encontradas na própria captura (nada de coordenada fixa). O pai é o item anterior mais próximo
   um nível acima. Salto de nível ou coluna fora da grade → árvore incerta.
3. **Estado pela estrutura** — aberto = tem filhos visíveis logo abaixo. A seta confirma: seta
   aberta sem filhos ou fechada com filhos = em transição (espera e relê, não clica).
4. **Texto por linha** — cada rótulo é lido sozinho (recorte da própria linha, invertido se a
   linha está selecionada). O ponto de clique é o centro do rótulo lido, dentro da faixa da linha.
5. **Decisão** — o alvo só vale dentro do grupo certo: cabeçalho de nível 0 único, "Consultas"
   filho direto único desse cabeçalho, item filho direto único desse "Consultas". Ambiguidade
   para; ausência com linha ilegível relê; ausência com tudo legível para.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

from remoteapp_ocr import normalize_text

# Tinta: algum canal abaixo disto (mesmo limiar de screen_nav.recuo_do_no).
_FUNDO = 215
# Faixa azul do item selecionado (mesmo critério de collect_flow.rotulos_selecionados).
_AZUL_DIF, _AZUL_MIN = 50, 120
_AZUL_LINHA_SELECIONADA = 120  # pixels azuis na linha (medido: 782 e 1441 selecionadas; <= 67 nas demais)
# Altura de uma linha da árvore (medido: 13 a 16 px). Fora disto a faixa não é uma linha só.
_ALTURA_MIN, _ALTURA_MAX = 9, 22
# Seta: aglomerado pequeno (medido: 7x4 aberta, 4x7 fechada).
_SETA_MAX = 9
_SETA_FOLGA_ICONE = (2, 12)  # colunas entre o fim da seta e o início do ícone (medido: 5 e 6)
# Ícone (medido: 14x14). Na linha selecionada ícone e faixa azul formam um aglomerado só.
_ICONE_MIN = 11
_ICONE_MAX_LARGURA = 20
# Colunas de ícone do mesmo nível (tolerância) e distância entre níveis (medido: 16 px).
_TOL_COLUNA = 3
_PASSO_MIN, _PASSO_MAX = 10, 26
_LETRAS = re.compile(r"[a-z]{3}")
# Semelhança mínima de um rótulo de nível 0 ou de "Consultas" com o nome esperado (medido:
# "acadeemico" 0,947 e "consuttas" 0,889; o vizinho mais parecido fica em 0,526). Só nesses dois
# níveis e sempre com unicidade; os itens de consulta (folhas) exigem o padrão exato.
_SEMELHANCA_MIN = 0.85
# Raízes conhecidas do menu (nível 0). Uma raiz lida que não se parece com nenhuma delas conta
# como ilegível: relê em vez de concluir que o módulo não existe.
RAIZES_CONHECIDAS = ("academico", "administrativo", "central atendimento ao aluno", "financeiro", "vestibular")
# Grupos de nível 1 já vistos nos módulos (capturas de 14/11 a 16/12/2026). Mesmo critério.
GRUPOS_CONHECIDOS = (
    "consultas", "relatorios", "rotinas eventuais", "contratos descontos", "gestao de repasse dos polos",
    "cadastros", "rotinas diarias", "campanha descontos",
)
# Folhas (nível 2) já vistas sob "Consultas". Só servem para escolher entre as variantes de leitura de
# uma folha DESTACADA (texto claro na faixa azul): 18/12/2026, rn-16fbe511, a primeira variante leu
# "Consulta Acadêmica" destacada como "consulta" e o item foi dado como ausente; a faixa azul invertida
# lia o rótulo inteiro. A decisão continua exigindo o padrão exato do filho; uma folha que não se parece
# com nenhuma destas mantém a primeira leitura com letras (comportamento anterior).
FOLHAS_CONHECIDAS = (
    "consulta academica", "consulta alunos - caf", "consulta alunos caf", "consulta de candidatos",
    "acesso ao novo portal do aluno", "consulta envio de dados para o campus",
)


@dataclass(frozen=True)
class ItemMenu:
    topo: int
    base: int
    no_x: int  # coluna em que começa o ícone
    seta: str | None  # "aberta", "fechada", "incerta" ou None (sem seta: folha)
    texto_x0: int
    selecionado: bool
    nivel: int = -1
    pai: int | None = None
    texto: str | None = None  # normalizado; None = ilegível
    ponto: tuple[float, float] | None = None

    @property
    def cy(self) -> float:
        return (self.topo + self.base) / 2


@dataclass(frozen=True)
class Arvore:
    itens: tuple[ItemMenu, ...]
    incerta: str | None = None  # motivo quando a estrutura não fecha
    regiao: tuple[int, int, int, int] = (0, 0, 0, 0)

    def filhos(self, indice: int) -> list[int]:
        return [i for i, item in enumerate(self.itens) if item.pai == indice]

    def raizes(self) -> list[int]:
        return [i for i, item in enumerate(self.itens) if item.nivel == 0]

    def estado(self, indice: int) -> str:
        """aberto / fechado / transicao / folha, pela estrutura conferida com a seta."""
        tem_filhos = bool(self.filhos(indice))
        seta = self.itens[indice].seta
        if seta is None:
            return "transicao" if tem_filhos else "folha"
        if seta == "aberta":
            return "aberto" if tem_filhos else "transicao"
        if seta == "fechada":
            return "transicao" if tem_filhos else "fechado"
        return "aberto" if tem_filhos else "transicao"  # seta incerta: só filhos confirmam


@dataclass(frozen=True)
class Decisao:
    acao: str  # clicar_filho, abrir_consultas, abrir_cabecalho, aguardar, parar
    motivo: str
    ponto: tuple[float, float] | None = None
    resumo: dict = field(default_factory=dict)


# --- 1. geometria -----------------------------------------------------------------------------

def _tinta(bgr):
    return bgr.min(axis=2) < _FUNDO


def _azul(bgr):
    b = bgr[:, :, 0].astype(int)
    r = bgr[:, :, 2].astype(int)
    return ((b - r) > _AZUL_DIF) & (b > _AZUL_MIN)


def _aglomerados(colunas, maximo: int = 4) -> list[tuple[int, int]]:
    """Grupos de colunas com tinta; uma coluna vazia isolada não separa (como recuo_do_no)."""
    grupos: list[tuple[int, int]] = []
    x, total = 0, len(colunas)
    while x < total and len(grupos) < maximo:
        if not colunas[x]:
            x += 1
            continue
        inicio = x
        while x < total and (colunas[x] or (x + 1 < total and colunas[x + 1])):
            x += 1
        grupos.append((inicio, x - 1))
    return grupos


def faixas(bgr, x0: int, x1: int, y0: int, y1: int) -> list[tuple[int, int]]:
    """Faixas horizontais de tinta na coluna da árvore (coordenadas da captura)."""
    tem = _tinta(bgr[y0:y1, x0:x1]).any(axis=1)
    out: list[tuple[int, int]] = []
    y = 0
    while y < len(tem):
        if not tem[y]:
            y += 1
            continue
        a = y
        while y < len(tem) and tem[y]:
            y += 1
        out.append((y0 + a, y0 + y - 1))
    return out


def _altura_tinta(mask) -> int:
    linhas = mask.any(axis=1).nonzero()[0]
    return int(linhas[-1] - linhas[0] + 1) if len(linhas) else 0


def item_da_faixa(bgr, topo: int, base: int, x0: int, x1: int) -> ItemMenu | None | str:
    """Item da árvore numa faixa, só por pixels. None: a faixa não é item (título, abas, barra).
    "alta": faixa maior que uma linha (itens colados ou em movimento)."""
    altura = base - topo + 1
    if altura < _ALTURA_MIN:
        return None
    regiao = bgr[topo:base + 1, x0:x1]
    tinta = _tinta(regiao)
    grupos = _aglomerados(tinta.any(axis=0))
    if not grupos:
        return None
    if altura > _ALTURA_MAX:
        return "alta"
    selecionado = int(_azul(regiao).sum()) >= _AZUL_LINHA_SELECIONADA

    def dims(g):
        sub = tinta[:, g[0]:g[1] + 1]
        return g[1] - g[0] + 1, _altura_tinta(sub)

    seta = None
    icone = grupos[0]
    w, h = dims(grupos[0])
    if w <= _SETA_MAX and h <= _SETA_MAX and len(grupos) > 1:
        folga = grupos[1][0] - grupos[0][1] - 1
        if _SETA_FOLGA_ICONE[0] <= folga <= _SETA_FOLGA_ICONE[1]:
            seta = "aberta" if w - h >= 2 else "fechada" if h - w >= 2 else "incerta"
            icone = grupos[1]
    iw, ih = dims(icone)
    if ih < _ICONE_MIN or iw < _ICONE_MIN:
        return None
    if iw > _ICONE_MAX_LARGURA and not selecionado:
        return None  # texto ou barra, não ícone
    no_x = x0 + icone[0]
    texto_x0 = no_x + (iw + 2 if iw <= _ICONE_MAX_LARGURA else 16)
    return ItemMenu(topo=topo, base=base, no_x=no_x, seta=seta, texto_x0=texto_x0, selecionado=selecionado)


# --- 2. níveis e pais --------------------------------------------------------------------------

def _colunas(itens: list[ItemMenu]) -> list[float]:
    cols: list[list[int]] = []
    for x in sorted(item.no_x for item in itens):
        if cols and x - cols[-1][-1] <= _TOL_COLUNA:
            cols[-1].append(x)
        else:
            cols.append([x])
    return [sum(c) / len(c) for c in cols]


def hierarquia(itens: list[ItemMenu]) -> tuple[list[ItemMenu], str | None]:
    if not itens:
        return [], None
    cols = _colunas(itens)
    for a, b in zip(cols, cols[1:]):
        if not (_PASSO_MIN <= b - a <= _PASSO_MAX):
            return list(itens), "colunas de nivel fora da grade"
    def nivel(x):
        return min(range(len(cols)), key=lambda i: abs(cols[i] - x))
    out: list[ItemMenu] = []
    incerta = None
    for item in itens:
        n = nivel(item.no_x)
        pai = None
        if n > 0:
            for j in range(len(out) - 1, -1, -1):
                if out[j].nivel == n - 1:
                    pai = j
                    break
                if out[j].nivel < n - 1:
                    break
            if pai is None:
                incerta = incerta or "item sem pai"
        if out and n > out[-1].nivel + 1:
            incerta = incerta or "salto de nivel"
        out.append(replace(item, nivel=n, pai=pai))
    return out, incerta


# --- 3. texto por linha ------------------------------------------------------------------------

def _binarizado(recorte, selecionado: bool):
    """Texto preto em fundo branco: na linha selecionada o texto é claro sobre a faixa azul."""
    import numpy as np

    if selecionado:
        texto = recorte.min(axis=2) >= 190
    else:
        texto = recorte.max(axis=2) <= 140
    out = np.full(recorte.shape, 255, np.uint8)
    out[texto] = 0
    return out


def ler_rotulo_tesseract(bgr, item: ItemMenu, x_fim: int, shot_w: int, shot_h: int, conhecidos=()):
    """Rótulo de uma linha: recorte só da linha, psm 7. Variantes, na ordem: recorte da linha
    (invertido se selecionada) 3x; na linha selecionada, a faixa azul exata invertida (captura 38:
    "Consultas" selecionado sai "eons alot" no recorte da linha); binarizado 3x e 4x; original 2x. Sem ``conhecidos``, vale a primeira com
    letras. Com ``conhecidos``, a primeira que se parece com um deles; se nenhuma, a primeira com
    letras (que a decisão tratará como desconhecida)."""
    import cv2

    from remoteapp_ocr import ocr_lines_from_bgr_crop

    y0, y1 = max(0, item.topo - 1), min(shot_h, item.base + 2)
    x0, x1 = item.texto_x0, x_fim
    if x1 - x0 < 8:
        return None, None
    recorte = bgr[y0:y1, x0:x1]
    original = cv2.bitwise_not(recorte) if item.selecionado else recorte
    binario = _binarizado(recorte, item.selecionado)
    variantes = [(original, x0, 3.0)]  # (imagem, deslocamento x da imagem, escala)
    if item.selecionado:
        # Recorte exato da faixa azul, invertido (mesma leitura de rotulos_selecionados, que lê
        # "Consultas" e "Vestibular" selecionados): margem 0 e 2 px, escalas 4x, 3x e 2x.
        azul = _azul(bgr[item.topo:item.base + 1, item.no_x:x1]).any(axis=0).nonzero()[0]
        if len(azul):
            bx0, bx1 = item.no_x + int(azul[0]), item.no_x + int(azul[-1]) + 1
            invertida = cv2.bitwise_not(bgr)
            for margem, escala in ((0, 4.0), (2, 4.0), (0, 3.0), (0, 2.0)):
                a, b = max(0, bx0 - margem), min(shot_w, bx1 + margem)
                variantes.append((invertida[max(0, item.topo - margem):min(shot_h, item.base + 1 + margem), a:b], a, escala))
    variantes += [(binario, x0, 3.0), (binario, x0, 4.0), (original, x0, 2.0)]
    # Folha destacada: todas as variantes são lidas; duas folhas conhecidas DIFERENTES entre elas é
    # contradição e a linha fica ilegível (a decisão espera, nunca escolhe).
    todas = item.selecionado and item.nivel == 2 and bool(conhecidos)
    achadas: dict[str, tuple] = {}
    primeira = (None, None)
    for imagem, deslocamento, escala in variantes:
        h, w = imagem.shape[:2]
        if not h or not w:
            continue
        lidas = [
            linha
            for linha in ocr_lines_from_bgr_crop(imagem, 0, 0, w, h, w, h, scale=escala, psm=7)
            if linha.has_box() and normalize_text(linha.text)
        ]
        texto = normalize_text(" ".join(linha.text for linha in lidas))
        if lidas and _LETRAS.search(texto):
            esquerda = deslocamento + min(linha.box_left for linha in lidas)
            direita = deslocamento + max(linha.box_right for linha in lidas)
            lido = (texto, ((esquerda + direita) / 2, item.cy))
            if todas:
                canonica = _folha_canonica(texto, conhecidos)
                if canonica is not None:
                    achadas.setdefault(canonica, lido)
            elif not conhecidos or not _desconhecido(texto, conhecidos):
                return lido
            if primeira[0] is None:
                primeira = lido
    if todas and achadas:
        return next(iter(achadas.values())) if len(achadas) == 1 else (None, None)
    return primeira


def _folha_canonica(texto: str, conhecidos: tuple[str, ...]) -> str | None:
    """Letras da folha conhecida com que ``texto`` se parece (variações de pontuação são a mesma)."""
    parecidas = {re.sub(r"[^a-z]", "", c) for c in conhecidos if not _desconhecido(texto, (c,))}
    return next(iter(parecidas)) if len(parecidas) == 1 else ("ambigua" if parecidas else None)


def arvore(bgr, regiao: tuple[int, int, int, int], *, shot_w: int, shot_h: int, ler=None) -> Arvore:
    """Árvore do menu na região (x0, y0, x_fim, y1) — x_fim exclui o painel central."""
    x0, y0, x_fim, y1 = regiao
    ler = ler or ler_rotulo_tesseract
    itens: list[ItemMenu] = []
    incerta = None
    for topo, base in faixas(bgr, x0, x_fim, y0, y1):
        item = item_da_faixa(bgr, topo, base, x0, x_fim)
        if item == "alta":
            incerta = incerta or "linhas coladas"
            continue
        if item is not None:
            itens.append(item)
    com_nivel, motivo = hierarquia(itens)
    incerta = incerta or motivo
    lidos = []
    for item in com_nivel:
        conhecidos = (RAIZES_CONHECIDAS if item.nivel == 0 else GRUPOS_CONHECIDOS if item.nivel == 1
                      else FOLHAS_CONHECIDAS if item.selecionado else ())
        texto, ponto = ler(bgr, item, x_fim, shot_w, shot_h, conhecidos)
        lidos.append(replace(item, texto=texto, ponto=ponto))
    return Arvore(tuple(lidos), incerta, regiao)


# --- 4. decisão --------------------------------------------------------------------------------

def _nome(padrao: re.Pattern[str]) -> str:
    return padrao.pattern.replace("\\b", "").strip()


def _parecido(texto: str, nome: str) -> bool:
    """O rótulo (ou a palavra inicial, para nomes de uma palavra) se parece com o nome esperado."""
    if not texto:
        return False
    alvo = texto if " " in nome else texto.split()[0]
    return SequenceMatcher(None, alvo, nome).ratio() >= _SEMELHANCA_MIN


def _casa(texto: str | None, padrao: re.Pattern[str], tolerante: bool) -> bool:
    if not texto:
        return False
    return bool(padrao.search(texto)) or (tolerante and _parecido(texto, _nome(padrao)))


def _unicos(arv: Arvore, indices: list[int], padrao: re.Pattern[str], tolerante: bool = False):
    """(achados, ilegiveis) entre os índices dados."""
    achados = [i for i in indices if _casa(arv.itens[i].texto, padrao, tolerante)]
    ilegiveis = [i for i in indices if not arv.itens[i].texto]
    return achados, ilegiveis


def _desconhecido(texto: str | None, conhecidos: tuple[str, ...]) -> bool:
    """Rótulo ausente ou que não se parece com nenhum conhecido: pode ser o alvo mal lido."""
    if not texto:
        return True
    return not any(texto.startswith(c) or SequenceMatcher(None, texto[:len(c) + 2], c).ratio() >= _SEMELHANCA_MIN
                   for c in conhecidos)


def decidir(arv: Arvore, modulo: str, padroes: dict[str, re.Pattern[str]], filho: re.Pattern[str],
            consultas: re.Pattern[str]) -> Decisao:
    """Uma ação por captura estável. Nunca escolhe entre candidatos nem fora do grupo do módulo."""
    resumo: dict = {"itens": len(arv.itens), "incerta": arv.incerta}
    if arv.incerta:
        return Decisao("aguardar", f"arvore incerta ({arv.incerta})", resumo=resumo)
    padrao = padroes[modulo]
    raizes = arv.raizes()
    cabecalhos, _ = _unicos(arv, raizes, padrao, tolerante=True)
    ilegiveis = [i for i in raizes if _desconhecido(arv.itens[i].texto, RAIZES_CONHECIDAS) and i not in cabecalhos]
    # Um cabeçalho de outro módulo não pode casar com este (padrões disjuntos por construção);
    # dois cabeçalhos deste módulo é ambiguidade.
    if len(cabecalhos) > 1:
        return Decisao("parar", "cabecalho do modulo ambiguo", resumo=resumo)
    if not cabecalhos:
        if ilegiveis:
            return Decisao("aguardar", "cabecalho do modulo ilegivel", resumo=resumo)
        return Decisao("parar", "menu do modulo ausente", resumo=resumo)
    cab = cabecalhos[0]
    resumo["cabecalho"] = arv.estado(cab)
    if resumo["cabecalho"] == "transicao":
        return Decisao("aguardar", "cabecalho em transicao", resumo=resumo)
    if resumo["cabecalho"] in ("fechado", "folha"):
        if arv.itens[cab].seta != "fechada" or arv.itens[cab].ponto is None:
            return Decisao("parar", "cabecalho do modulo sem seta ou sem ponto", resumo=resumo)
        return Decisao("abrir_cabecalho", "grupo recolhido", arv.itens[cab].ponto, resumo)
    filhos_cab = arv.filhos(cab)
    lista_consultas, _ = _unicos(arv, filhos_cab, consultas, tolerante=True)
    ilegiveis = [i for i in filhos_cab if _desconhecido(arv.itens[i].texto, GRUPOS_CONHECIDOS) and i not in lista_consultas]
    resumo["consultas_no_grupo"] = len(lista_consultas)
    if len(lista_consultas) > 1:
        return Decisao("parar", "item de consulta ambiguo", resumo=resumo)
    if not lista_consultas:
        if ilegiveis:
            return Decisao("aguardar", "consultas ilegivel no grupo", resumo=resumo)
        return Decisao("parar", "consultas ausente no grupo", resumo=resumo)
    cons = lista_consultas[0]
    resumo["consultas"] = arv.estado(cons)
    if resumo["consultas"] == "transicao":
        return Decisao("aguardar", "consultas em transicao", resumo=resumo)
    if resumo["consultas"] in ("fechado", "folha"):
        if arv.itens[cons].seta != "fechada" or arv.itens[cons].ponto is None:
            return Decisao("parar", "consultas sem seta ou sem ponto", resumo=resumo)
        return Decisao("abrir_consultas", "consultas recolhido", arv.itens[cons].ponto, resumo)
    alvos, ilegiveis = _unicos(arv, arv.filhos(cons), filho)
    resumo["filho"] = len(alvos)
    if len(alvos) > 1:
        return Decisao("parar", "item de consulta ambiguo", resumo=resumo)
    if not alvos:
        if ilegiveis:
            return Decisao("aguardar", "item de consulta ilegivel", resumo=resumo)
        return Decisao("parar", "item de consulta ausente", resumo=resumo)
    item = arv.itens[alvos[0]]
    if item.ponto is None:
        return Decisao("aguardar", "item de consulta sem ponto", resumo=resumo)
    return Decisao("clicar_filho", "item de consulta visivel", item.ponto, resumo)


def descrever(arv: Arvore) -> str:
    """Resumo sem texto de tela além dos rótulos do menu (nível, estado e rótulo curto)."""
    partes = []
    for i, item in enumerate(arv.itens):
        rotulo = (item.texto or "?")[:18].replace(" ", "_")
        partes.append(f"{item.nivel}:{rotulo}:{arv.estado(i)}{'*' if item.selecionado else ''}")
    return " ".join(partes)


def assinatura(bgr, regiao: tuple[int, int, int, int]) -> bytes:
    """Pixels da árvore (sem o painel) para comparar capturas consecutivas."""
    x0, y0, x1, y1 = regiao
    return bytes(_tinta(bgr[y0:y1, x0:x1]).tobytes())
