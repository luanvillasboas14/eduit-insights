"""Rede limpa para Inscrições: só a requisição gerada nesta coleta pode ser copiada.

30/11/2026 (rn-8dea7652 e rn-4ce04875): com a sessão remota aberta, a lista da Rede acumula o GET
``wsvcon01.jsf`` de coletas anteriores (o F5 do portal não a limpa). Com mais de uma linha, a
escolha ``primeira_lista`` pegou a de cima — na ordem cronológica do DevTools, a mais antiga — e a
validação do cookie copiado deu 302, embora o navegador mostrasse o formulário de Inscrições.

02/12/2026 (rn-0afbe92d e rn-abe8fc2b): o mesmo no Acadêmico. Com o DevTools da coleta anterior
ainda aberto, a coleta achou uma linha ``consultaAcademico.jsf`` 200 já na lista, não clicou em
Buscar ("requisicao 200 ja visivel"), copiou essa linha e a sonda deu 302. Desde então Acadêmico e
Financeiro também passam por aqui (Limpar → vazia → um Buscar → só a linha nova), com o nome e o
tipo da requisição do próprio módulo (``REGRAS``): ``xhr`` do Buscar, não o ``documento`` de
Inscrições.

05/12/2026 (p60b-20261205): um único Buscar do Acadêmico gera DUAS XHRs ``consultaAcademico.jsf``
200 (lista vazia confirmada antes). Acadêmico e Financeiro aceitam então a quantidade validada por
módulo (``QUANTIDADES_BUSCAR``), com todas as linhas válidas e nas mesmas posições em duas capturas;
a escolha é a primeira de cima, reconfirmada na captura da cópia. Quantidade ou conteúdo fora disso
para com recorte sanitizado da lista. Tamanho da resposta não é critério.

Fluxo de Inscrições (inalterado; Acadêmico e Financeiro seguem os passos 1, 3 e 4 com a quantidade
validada no lugar de "exatamente uma"):

1. Antes da recarga do portal: um clique no botão Limpar da Rede e lista vazia **positiva** em duas
   capturas seguidas (indicador de lista vazia presente e nenhuma linha do módulo). OCR sem linhas e
   sem indicador não basta.
2. Depois da recarga, imediatamente antes do menu: a lista precisa continuar vazia.
3. Depois do menu: exatamente uma linha do módulo, com nome exato ``wsvcon01.jsf``, tipo documento e
   HTTP 200, na mesma posição em duas capturas. Duas ou mais → ``trafego_concorrente``.
4. Na captura da cópia, a mesma regra de novo, na mesma posição. Nunca ``primeira_lista`` nem a
   "última linha".

Qualquer falha para sem clicar, com diagnóstico só de contagens e motivo. O caminho completo
continua sendo conferido no cURL copiado (``curl_guard``: URL exata).

Origem: o aprendizado do PR #38 (aba ambígua → Rede limpa), que segue separado: indicador e botão
Limpar validados num Edge 158 pt-BR isolado (``fixtures/rede_edge158_isolado``). No Edge do
RemoteApp, indicador diferente dá ``sem_indicador`` e botão não localizado dá
``botao_limpar_ausente``: a coleta para sem copiar.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass

# Texto normalizado que o DevTools mostra no lugar da lista vazia (Edge 158 pt-BR isolado, PR #38).
MARCADORES_LISTA_VAZIA: tuple[str, ...] = ("no momento registrando a atividade",)

TOL_LINHA = 6            # px: mesma linha da lista entre capturas
# Confirmação da limpeza por NÚMERO de leituras, não por segundos. 01/12/2026 (rn-2b99d321): cada
# leitura (captura + OCR do painel) leva 2,8–3,6 s no Edge remoto (medido; mais sob carga), e a janela
# antiga de 6 s só cabia duas: uma única leitura não-vazia logo depois do clique derrubava a coleta
# mesmo com a lista vazia em seguida. Com até 5 leituras, ainda são exigidas duas "vazia" SEGUIDAS;
# duas "não vazia" seguidas param na hora (linhas não somem sozinhas). O prazo da coleta continua valendo.
LEITURAS_LIMPEZA = 5
ESPERA_LINHA_NOVA_S = 20.0

# Nome exato na coluna Nome (o OCR pode perder o ponto): "wsvcon01.jsf" ou "wsvcon01jsf".
_NOME_EXATO = re.compile(r"^wsvcon01\.?jsf$")

# Por módulo: nome exato da requisição copiada e prefixo do Tipo na Rede. Inscrições copia o GET de
# abertura (documento); Acadêmico e Financeiro, o POST do Buscar (xhr: capturas reais
# ``rede_linux/rede_lista_normal.png`` e ``rede_tesouraria_200.png``).
#
# 05/12/2026 (p60b-20261205, Edge do RemoteApp): a coluna Nome é estreita e o DevTools trunca o nome
# ("consultaAcademico...."). Na lista só se confirma o nome inteiro ou o prefixo com reticências (a
# lista já está filtrada pelo nome do módulo); o caminho completo é exigido depois, no cURL copiado
# (``curl_guard``: caminho exato do módulo), antes da sonda e de qualquer publicação.
_TRUNCADO = r"(?:\.?jsf|\.{2,}|…)"
REGRAS: dict[str, tuple[re.Pattern, str]] = {
    "inscricoes": (_NOME_EXATO, "documento"),
    "academico": (re.compile(rf"^consultaacademico{_TRUNCADO}$"), "xhr"),
    "financeiro": (re.compile(rf"^consultatesouraria{_TRUNCADO}$"), "xhr"),
}

# Quantas linhas novas um único Buscar gera, depois da limpeza confirmada (comportamento validado).
# Acadêmico: 2 XHRs ``consultaAcademico.jsf`` 200 de um único clique (p60b-20261205, captura real
# ``fixtures/rede_linux/rede_academico_duas_xhr_buscar.png``; já descrito no HANDOFF §18). Financeiro:
# 1, ainda não contado no SIAA real (só na página local de ``rede_edge158_isolado``): qualquer outra
# quantidade para com captura sanitizada, para ser verificada antes de ser aceita.
QUANTIDADES_BUSCAR: dict[str, tuple[int, ...]] = {"academico": (2,), "financeiro": (1,)}


def _regra(spec: dict | None) -> tuple[re.Pattern, str]:
    return REGRAS[(spec or {}).get("modulo", "inscricoes")]


@dataclass(frozen=True)
class LinhaNova:
    """A requisição do módulo escolhida depois da limpeza confirmada (posição na lista). ``posicoes``
    (Acadêmico/Financeiro): todas as linhas novas válidas, de cima para baixo; ``y`` é a primeira."""
    y: float
    posicoes: tuple[float, ...] = ()


@dataclass(frozen=True)
class LeituraLista:
    """Uma leitura da lista: textos normalizados e as posições (y) das linhas do módulo — todas, as de
    nome exato, as com 200 e as com tipo documento."""
    textos: tuple[str, ...]
    modulo: tuple[float, ...]
    ok_200: tuple[float, ...] = ()
    exato: tuple[float, ...] = ()
    documento: tuple[float, ...] = ()
    ambiguo: tuple[float, ...] = ()  # linhas com leitura ambígua do nome (ícone x texto)
    cabecalho: bool = False          # cabeçalhos da Rede (Nome, Status, ...) identificados
    filtro_ok: bool = False          # filtro do módulo confirmado no campo, nesta captura
    rodape: str = "ilegivel"         # "zero" / "nao_zero" / "ilegivel" (``avaliar_rodape``)
    releitura: str = ""              # "<confirmadas>/<relidas>" das células Nome relidas (vazio: nenhuma)
    redirecionado: tuple[float, ...] = ()  # linhas com Status 3xx (redirecionamento observado na Rede)
    releitura_celulas: str = ""      # "<confirmadas>/<relidas>" das células Status/Tipo relidas
    contraditorio: tuple[float, ...] = ()  # linhas em que painel e célula leram valores concretos diferentes
    colunas: str = ""                # delimitação das colunas (``com_divisores``), só para o registro
    concretos: tuple[tuple[float, str, str], ...] = ()  # (y, Status, Tipo) lidos por inteiro em cada linha
    alvo_x: float | None = None      # x do nome da primeira linha, só na leitura de ``visao``


def _compacto(texto: str) -> str:
    from remoteapp_ocr import normalize_text

    return normalize_text(texto).replace(" ", "")


@dataclass(frozen=True)
class LinhaLida:
    """Uma linha da lista (palavras agrupadas pela altura): nome compacto, 200 e tipo documento."""
    y: float
    nome: str
    ok_200: bool
    documento: bool
    x_nome: float | None
    nome_ambiguo: bool = False   # texto cruzando a fronteira ícone/nome, ou mais de um item no ícone
    tipo: str = ""               # texto compacto da célula Tipo ("documento", "xhr", ...)
    caixa_nome: tuple[float, float, float, float] | None = None  # palavras do nome (sem o ícone)
    status: str = ""             # texto compacto da célula Status ("200", "302", ...)
    faixa: tuple[float, float] | None = None  # topo e base das palavras da linha
    contraditoria: bool = False  # painel e célula leram Status ou Tipo concretos e diferentes


TOL_AGRUPAR = 8  # px: palavras da mesma linha da lista

# Coluna Nome (01/12/2026, rn-e037399b): o ícone de documento ocupa o começo da coluna (x 1455–1467 na
# captura real, coluna em 1455) e o texto começa em 1473. O OCR lê o ícone como "O", "o", "QO"...; ele é
# separado pela POSIÇÃO, nunca pelo texto: tudo que termina até a fronteira é ícone, tudo que começa
# depois é nome. Um item que cruza a fronteira (ícone e nome grudados) ou mais de um item na faixa do
# ícone torna a leitura ambígua — ela não é corrigida, é recusada.
FRONTEIRA_ICONE = 16      # px a partir do início da coluna Nome
FOLGA_NOME = 2            # px: o nome pode começar até aqui antes da fronteira
ICONE_MAX_CHARS = 3


def separar_nome(nomes, x_coluna: float) -> tuple[str, bool]:
    """``nomes``: palavras da célula Nome de uma linha (ordenadas por x). Devolve (nome compacto,
    ambíguo). Função pura: só posição, nenhum prefixo removido pelo texto."""
    fronteira = x_coluna + FRONTEIRA_ICONE
    icone, texto, ambiguo = [], [], False
    for w in nomes:
        if w.box_right <= fronteira:
            icone.append(w)
        elif w.box_left >= fronteira - FOLGA_NOME:
            texto.append(w)
        else:
            ambiguo = True
    if len(icone) > 1 or any(len(_compacto(w.text)) > ICONE_MAX_CHARS for w in icone):
        ambiguo = True
    if icone and texto and texto[0].box_left <= icone[-1].box_right:
        ambiguo = True
    return "".join(_compacto(w.text) for w in texto), ambiguo


# Releitura da célula Nome (14/12/2026, rn-200c5277, captura 78): o Financeiro parou em
# ``nome_nao_exato`` com uma única linha ``consultaTesouraria.jsf`` 200 xhr bem visível. O ícone foi
# separado pela posição (``QO`` em x 1453–1467, fronteira 1471) e o nome inteiro estava dentro da
# coluna (x 1473–1585, coluna Nome 1455–1597), mas a leitura do PAINEL INTEIRO (x 690–1917, com a página
# do SIAA à esquerda do DevTools) deu ``consultaTesouraria,jjsf``. Com os mesmos pixels do DevTools e
# outra página à esquerda a leitura muda (CLAHE e segmentação do Tesseract dependem do recorte todo).
# Quando a leitura do painel não dá o nome exato, a MESMA captura é relida só na célula Nome daquela
# linha: da fronteira do ícone ao início da coluna seguinte, na altura das palavras da linha, em escala
# 3 e uma linha (psm 7). A regra é a mesma (nome inteiro, ponto opcional, âncoras ^$): não há sufixo,
# troca de letras nem correção; leitura de outro nome, vazia ou com palavra fora da célula continua
# recusada. Linha ambígua (ícone x texto) não é relida.
ESCALA_CELULA = 3.0
MARGEM_CELULA = 3  # px acima e abaixo das palavras da linha


def reler_celula_nome(view, linha: LinhaLida, span: tuple[float, float]) -> str | None:
    """Nome compacto lido só na célula Nome de ``linha`` (mesma captura), ou None (nada lido, linha
    ambígua ou palavra cruzando os limites da célula)."""
    from remoteapp_ocr import ocr_region_from_bgr_crop

    if linha.nome_ambiguo or linha.caixa_nome is None:
        return None
    x0, x1 = int(span[0] + FRONTEIRA_ICONE - FOLGA_NOME), int(span[1])
    y0 = int(linha.caixa_nome[1]) - MARGEM_CELULA
    y1 = int(round(linha.caixa_nome[3])) + MARGEM_CELULA + 1
    _linhas, palavras = ocr_region_from_bgr_crop(view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h,
                                                 scale=ESCALA_CELULA, psm=7)
    palavras = sorted((w for w in palavras if w.text and _compacto(w.text)), key=lambda w: w.box_left)
    if not palavras or any(w.box_left < x0 - 1 or w.box_right > x1 + 1 for w in palavras):
        return None
    return "".join(_compacto(w.text) for w in palavras)


# Status 3xx (14/12/2026, prova do #75, captura 20): a busca do Financeiro devolveu 302 e o Chrome
# mostrou Tipo "xhr / Redirecionamento", truncado para "xhr / ...". A leitura parava como
# ``tipo_nao_xhr``, que confunde redirecionamento com OCR. O Status 3xx lido na célula (texto inteiro,
# três dígitos começando por 3) vira o estado ``redirecionado``: é só uma observação da Rede, não prova
# que a sessão caiu nem autoriza nova tentativa; a parada continua a mesma (a página é lida antes por
# ``_aviso_antes_da_parada``).
_STATUS_3XX = re.compile(r"^3\d\d$")


def _redirecionado(linha: LinhaLida) -> bool:
    return bool(_STATUS_3XX.match(linha.status))


# Releitura das células Status e Tipo (15/12/2026, rn-299568fd, captura 78): a mesma falha do #75
# na coluna Tipo. A linha ``consultaTesouraria.jsf`` 200 xhr estava visível e o painel inteiro não deu
# "xhr". Só para a linha de nome exato, e só quando o painel não confirmou 200 e o tipo: a MESMA captura
# é relida em cada célula (do início da coluna ao início da seguinte, na faixa da linha, escala 3,
# psm 7). Vale só o texto inteiro: "200" e o tipo do módulo ("xhr"); um 3xx lido na célula Status vira
# ``redirecionado``. Nada é corrigido, completado ou aproximado.
def reler_celula(view, x0: float, x1: float, faixa: tuple[float, float]) -> str | None:
    """Texto compacto de uma célula (mesma captura), ou None (nada lido ou palavra fora da célula)."""
    from remoteapp_ocr import ocr_region_from_bgr_crop

    x0, x1 = int(x0), int(x1)
    y0, y1 = int(faixa[0]) - MARGEM_CELULA, int(round(faixa[1])) + MARGEM_CELULA + 1
    _linhas, palavras = ocr_region_from_bgr_crop(view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h,
                                                 scale=ESCALA_CELULA, psm=7)
    palavras = sorted((w for w in palavras if w.text and _compacto(w.text)), key=lambda w: w.box_left)
    if not palavras or any(w.box_left < x0 - 1 or w.box_right > x1 + 1 for w in palavras):
        return None
    return "".join(_compacto(w.text) for w in palavras)


# Colunas pelos divisores da tabela (16/12/2026, rn-2ff2cbf4, captura 75; também c78 de 14 e 15/12 e c19).
# Causa comum das paradas ``tipo_nao_xhr`` com "200 xhr" visível no Financeiro: o OCR do painel inteiro
# não leu o cabeçalho "Iniciador" (nem "Tamanho", truncado como "Tama..."), então o fim da coluna Tipo
# virou o início de "Hora" e a célula juntou Tipo + Iniciador + Tamanho ("xhr70kbjquery..."). A releitura
# da célula (#82) usava os mesmos limites e falhava igual (``releitura_celulas=0/1``). O fim de cada
# coluna passa a vir da GEOMETRIA da tabela: os divisores verticais que o DevTools desenha entre as
# colunas, em quase toda a altura da lista. Uma célula sem rótulo lido ganha uma entrada própria em
# ``layout.columns`` (``_sem_rotulo_<n>``), e o fim das colunas vizinhas (``_column_end``) passa a ser o
# divisor. Só vale se os divisores forem coerentes com o cabeçalho lido: cada rótulo começa dentro de uma
# célula e nenhuma célula tem dois rótulos; senão o layout fica como estava (e a leitura continua estrita).
# Nada no texto é corrigido: Status "200" e Tipo "xhr" continuam valendo só inteiros.
DIVISOR_CONTRASTE = 12      # níveis de cinza abaixo dos dois vizinhos
DIVISOR_FUNDO = 200         # vizinhos claros (fundo da lista)
DIVISOR_FRACAO = 0.6        # fração mínima das linhas de pixels da lista com o divisor
DIVISOR_MINIMO = 3          # divisores mínimos dentro do painel
SEM_ROTULO = "_sem_rotulo_"


def divisores_da_lista(view, layout) -> list[int]:
    """Posições x (captura) dos divisores verticais da tabela, do topo do cabeçalho ao fim do painel."""
    import numpy as np

    x0, x1 = max(1, int(layout.data[0])), min(view.shot_w - 1, int(layout.data[2]))
    y0, y1 = max(0, int(layout.header_top)), min(view.shot_h, int(layout.data[3]))
    if x1 - x0 < 10 or y1 - y0 < 20:
        return []
    cinza = view.bgr[y0:y1, x0 - 1:x1 + 1].astype(np.int16).mean(axis=2)
    centro, esq, dir_ = cinza[:, 1:-1], cinza[:, :-2], cinza[:, 2:]
    marca = ((centro <= esq - DIVISOR_CONTRASTE) & (centro <= dir_ - DIVISOR_CONTRASTE)
             & (esq >= DIVISOR_FUNDO) & (dir_ >= DIVISOR_FUNDO))
    fracao = marca.mean(axis=0)
    xs: list[int] = []
    for i, f in enumerate(fracao):
        if f >= DIVISOR_FRACAO:
            x = x0 + i
            if xs and x - xs[-1] <= 2:
                continue
            xs.append(x)
    return xs


def colunas_por_divisores(layout, divisores: list[int]) -> dict[str, tuple[float, float]] | None:
    """``layout.columns`` com uma entrada para cada célula sem rótulo lido, ou None se os divisores não
    batem com o cabeçalho (rótulo fora de célula, dois rótulos na mesma célula, poucos divisores)."""
    if len(divisores) < DIVISOR_MINIMO:
        return None
    celulas = list(zip(divisores, divisores[1:]))
    if layout.data[2] - divisores[-1] > 8:
        celulas.append((divisores[-1], float(layout.data[2])))  # última coluna até a borda do painel
    ocupadas: dict[int, str] = {}
    for token, (inicio, _fim) in layout.columns.items():
        dentro = [i for i, (a, b) in enumerate(celulas) if a < inicio + 1 < b]
        if len(dentro) != 1 or dentro[0] in ocupadas:
            return None
        ocupadas[dentro[0]] = token
    if "nome" not in ocupadas.values():
        return None
    colunas = dict(layout.columns)
    primeira = min(ocupadas)
    for i, (a, b) in enumerate(celulas):
        if i > primeira and i not in ocupadas:
            colunas[f"{SEM_ROTULO}{i}"] = (float(a + 1), float(b))
    return colunas


def com_divisores(view, layout):
    """Layout com o fim das colunas pelos divisores (ver acima). Devolve ``(layout, nota)``; a nota vai
    para o registro da leitura (``divisores=<n> sem_rotulo=<n>`` ou ``divisores=incoerentes``)."""
    from dataclasses import replace as _replace

    try:
        xs = divisores_da_lista(view, layout)
        colunas = colunas_por_divisores(layout, xs)
    except Exception as exc:  # noqa: BLE001 - a geometria nunca derruba a leitura
        return layout, f"divisores=erro_{type(exc).__name__}"
    if colunas is None:
        return layout, f"divisores=incoerentes_{len(xs)}"
    extras = sum(1 for k in colunas if k.startswith(SEM_ROTULO))
    return _replace(layout, columns=colunas), f"divisores={len(xs)} sem_rotulo={extras}"


def _tipo_sem_coluna(grupo, status) -> str:
    """Célula Tipo quando o cabeçalho "Tipo" não foi lido (05/12/2026, p60b: o OCR leu Nome, Status,
    Iniciador... e não "Tipo"; o "xhr" ficou dentro do intervalo de Status). Só a palavra única entre
    o "200" da linha e o início da coluna seguinte a Status; mais de uma palavra ali é recusada."""
    if status is None:
        return ""
    oks = [w for w in grupo if status[0] <= w.center_x < status[1] and re.search(r"\b200\b", _compacto(w.text))]
    if len(oks) != 1:
        return ""
    entre = [w for w in grupo if oks[0].box_right < w.center_x < status[1] and w is not oks[0]]
    return _compacto(entre[0].text) if len(entre) == 1 else ""


def _celula_apos(columns, intervalo) -> tuple[float, float] | None:
    """Célula sem rótulo (``com_divisores``) que começa exatamente onde ``intervalo`` termina."""
    if intervalo is None:
        return None
    from canvas_remote.network_panel import _column_end

    for chave, (inicio, _fim) in columns.items():
        if chave.startswith(SEM_ROTULO) and abs(inicio - intervalo[1]) < 0.5:
            return inicio, _column_end(columns, chave)
    return None


def _palavra_unica(grupo, celula) -> str:
    """Texto da única palavra da linha dentro da célula; mais de uma (ou nenhuma) → ``""``."""
    dentro = [w for w in grupo if celula[0] <= w.center_x < celula[1]]
    return _compacto(dentro[0].text) if len(dentro) == 1 else ""


def linhas_da_lista(words, layout, tipo_sem_coluna: bool = False) -> list[LinhaLida]:
    """Todas as linhas da lista desta captura, de cima para baixo. A lista está filtrada pelo nome do
    módulo: qualquer linha conta (inclusive a selecionada, cujo nome o OCR pode não ler).

    ``tipo_sem_coluna`` (só Acadêmico e Financeiro): sem a coluna Tipo no cabeçalho, lê o tipo pela
    posição logo depois do "200" (``_tipo_sem_coluna``). Inscrições continua exigindo a coluna."""
    from canvas_remote.network_panel import _column_end, nome_column

    span = nome_column(layout.columns)
    if span is None:
        return []
    x_ini = span[0] - 8
    dados = [w for w in words
             if w.text and w.center_y > layout.header_bottom + 2
             and layout.data[0] <= w.center_x <= layout.data[2] and w.center_x >= x_ini
             and w.center_y <= layout.data[3]]
    dados.sort(key=lambda w: w.center_y)
    grupos: list[list] = []
    for w in dados:
        if grupos and abs(w.center_y - grupos[-1][0].center_y) <= TOL_AGRUPAR:
            grupos[-1].append(w)
        else:
            grupos.append([w])

    def _coluna(token: str):
        if token not in layout.columns:
            return None
        return layout.columns[token][0], _column_end(layout.columns, token)

    status, tipo = _coluna("status"), _coluna("tipo")
    saida = []
    for grupo in grupos:
        if re.search(r"solicita|transferid|recurso", "".join(_compacto(w.text) for w in grupo)):
            break  # barra de resumo do rodapé ("3 / 221 solicitações ..."): fim da lista
        nomes = sorted((w for w in grupo if span[0] - 2 <= w.center_x < span[1]), key=lambda w: w.center_x)
        nome, ambiguo = separar_nome(nomes, span[0])
        texto = [w for w in nomes if w.box_left >= span[0] + FRONTEIRA_ICONE - FOLGA_NOME]
        caixa = ((min(w.box_left for w in texto), min(w.box_top for w in texto),
                  max(w.box_right for w in texto), max(w.box_bottom for w in texto)) if texto else None)
        ok = status is not None and any(status[0] <= w.center_x < status[1]
                                        and re.search(r"\b200\b", _compacto(w.text)) for w in grupo)
        tipo_txt = "".join(_compacto(w.text) for w in grupo
                           if tipo is not None and tipo[0] <= w.center_x < tipo[1])
        if tipo is None and tipo_sem_coluna:
            # Com os divisores, Status termina no divisor: a célula seguinte (sem rótulo lido) é a do
            # tipo e vale só com uma única palavra, como na regra antiga entre o "200" e a coluna seguinte.
            seguinte = _celula_apos(layout.columns, status)
            tipo_txt = _palavra_unica(grupo, seguinte) if seguinte else _tipo_sem_coluna(grupo, status)
        doc = tipo_txt.startswith("docu")
        status_txt = "".join(_compacto(w.text) for w in grupo
                             if status is not None and status[0] <= w.center_x < status[1])
        y = sum(w.center_y for w in grupo) / len(grupo)
        faixa = (min(w.box_top for w in grupo), max(w.box_bottom for w in grupo))
        saida.append(LinhaLida(y, nome, ok, doc, nomes[0].center_x if nomes else None, ambiguo, tipo_txt,
                               caixa, status_txt, faixa))
    return saida


def _nome_exato(linha: LinhaLida, spec: dict | None = None) -> bool:
    """Nome inteiro igual ao do módulo (``wsvcon01.jsf`` sem ``spec``; ponto opcional), com o ícone
    já separado pela posição."""
    return not linha.nome_ambiguo and bool(_regra(spec)[0].match(linha.nome))


def _tipo_ok(linha: LinhaLida, spec: dict | None = None) -> bool:
    """Tipo da linha igual ao do módulo: ``documento`` (Inscrições) ou ``xhr`` (Buscar)."""
    tipo = _regra(spec)[1]
    if tipo == "documento":
        return linha.documento
    return linha.tipo == tipo


# Rodapé da Rede: "<filtradas> / <total> solicitações ...". Depois do F5 do portal com "Manter log"
# (prova do #56, 30/11/2026 20:15), a lista filtrada vazia mostra os cabeçalhos e "0 / 38
# solicitações" em vez do indicador. O OCR lê o zero como "O" e "solicitações" como "solicitagdes".
_RODAPE = re.compile(r"^\s*([^\s/]+)\s*/\s*(\d+)\s*solicit")
_ZERO = {"0", "o"}
# (deslocamento do topo da faixa a partir do fim do painel, escala) — tentativas da mesma captura.
_LEITURAS_RODAPE = ((26, 3.0), (26, 2.0), (28, 3.0))


def avaliar_rodape(textos) -> str:
    """``zero`` se ao menos uma leitura tem o formato do rodapé com zero antes da barra e nenhuma tem
    outro valor; ``nao_zero`` se alguma tem outro valor antes da barra; ``ilegivel`` sem leitura
    no formato. O zero precisa ser o primeiro token da faixa (zero em outra posição não conta)."""
    import unicodedata

    valores = []
    for texto in textos:
        t = unicodedata.normalize("NFKD", texto or "")
        t = "".join(c for c in t if not unicodedata.combining(c)).lower()
        m = _RODAPE.match(t)
        if m:
            valores.append(m.group(1))
    if not valores:
        return "ilegivel"
    if any(v not in _ZERO for v in valores):
        return "nao_zero"
    return "zero"


def ler_rodape(view, panel, layout) -> str:
    """Lê só a faixa do rodapé da Rede (da coluna Nome ao fim do painel, últimos ~26 px)."""
    from remoteapp_ocr import ocr_lines_from_bgr_crop

    x0 = max(0, int(layout.columns["nome"][0]) - 8)
    x1, y1 = int(panel[2]), int(panel[3])
    textos = []
    for altura, escala in _LEITURAS_RODAPE:
        y0 = max(int(layout.header_bottom) + 2, y1 - altura)
        linhas = ocr_lines_from_bgr_crop(view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h, scale=escala, psm=7)
        textos.append(" ".join(l.text for l in linhas))
    return avaliar_rodape(textos)


def ler_lista(view, spec: dict) -> LeituraLista | None:
    """Lê a lista da Rede nesta captura. None = Rede ausente ou lista ilegível.

    Com ``SIAA_VISAO`` desligada (padrão) é só a leitura atual (``_ler_lista_atual``)."""
    from canvas_remote import visao

    return visao.ler_lista(view, spec, lambda: _ler_lista_atual(view, spec), lambda nota: print(nota, flush=True))


def _ler_lista_atual(view, spec: dict) -> LeituraLista | None:
    from canvas_remote import collect_flow as cf
    from canvas_remote.network_panel import layout_of, nome_column
    from remoteapp_ocr import normalize_text

    rede = cf._rede(view)
    if rede is None:
        return None
    panel = cf._panel_box(view, rede)
    lines, words = cf.read_ocr(view, panel, psm=6)
    itens = [*lines, *words]
    textos = tuple(normalize_text(item.text) for item in itens if item.text)
    layout = layout_of(panel, itens)
    if layout is None:
        # Lista vazia não tem cabeçalho (o indicador ocupa a área). Só vale o que está abaixo da
        # linha de tipos (Tudo, Fetch/XHR, ... Manifesto): o campo de filtro, acima, contém o próprio
        # nome do módulo e não é linha da lista. Sem a linha de tipos → ilegível.
        tipos = [item.center_y for item in lines
                 if re.search(r"fetch.?xhr|manifesto|wasm", normalize_text(item.text))]
        if not tipos:
            return None
        corte = max(tipos) + 12
        abaixo = [item for item in itens if item.center_y > corte and item.text]
        modulo = tuple(item.center_y for item in lines if item.center_y > corte
                       and spec["nome"].search(re.sub(r"[^\w]", "", normalize_text(item.text))))
        return LeituraLista(tuple(normalize_text(i.text) for i in abaixo), modulo)
    layout, nota_divisores = com_divisores(view, layout)
    linhas = linhas_da_lista(words, layout, tipo_sem_coluna=_regra(spec)[1] == "xhr")
    cabecalho = "nome" in layout.columns and "status" in layout.columns
    exatas, relidas, confirmadas = [], 0, 0
    for l in linhas:
        if _nome_exato(l, spec):
            exatas.append(l.y)
        elif not l.nome_ambiguo and l.caixa_nome is not None:
            relidas += 1
            nome = reler_celula_nome(view, l, nome_column(layout.columns))
            if nome is not None and _regra(spec)[0].match(nome):
                exatas.append(l.y)
                confirmadas += 1
    linhas, celulas = _reler_status_tipo(view, layout, linhas, exatas, spec)
    filtro_ok, _ev = cf._filter_evidence(view, cf._filter_stem(spec["filtro"]))
    return LeituraLista(
        textos,
        tuple(l.y for l in linhas),
        tuple(l.y for l in linhas if l.ok_200),
        tuple(exatas),
        tuple(l.y for l in linhas if _tipo_ok(l, spec)),
        tuple(l.y for l in linhas if l.nome_ambiguo),
        cabecalho=cabecalho,
        filtro_ok=bool(filtro_ok),
        rodape=ler_rodape(view, panel, layout) if cabecalho and not linhas else "ilegivel",
        releitura=f"{confirmadas}/{relidas}" if relidas else "",
        redirecionado=tuple(l.y for l in linhas if _redirecionado(l)),
        releitura_celulas=celulas,
        contraditorio=tuple(l.y for l in linhas if l.contraditoria),
        colunas=nota_divisores,
        concretos=tuple((l.y, "200" if l.ok_200 else l.status if _status_concreto(l.status) else "",
                         l.tipo if _tipo_concreto(l.tipo) else "") for l in linhas),
    )


# Revisão do #80 (15/12/2026): a célula só CORRIGE uma leitura ilegível do painel; ela nunca vence uma
# leitura concreta e diferente. Concreto = Status com 3 dígitos ou estado textual do DevTools (falha,
# cancelado, bloqueado, pendente); Tipo da lista de tipos do DevTools. Se painel e célula leem valores
# concretos e diferentes (ex.: painel 404 e célula 200; painel "fetch" e célula "xhr"; painel 200 e
# célula 302), a linha fica ``contraditoria`` e a busca é recusada (``leitura_contraditoria``).
_STATUS_CONCRETO = re.compile(r"^(\d{3}|\(?falha\)?|\(?failed\)?|\(?cancelad[oa]\)?|\(?canceled\)?"
                              r"|\(?bloquead[oa]\)?|\(?blocked\)?|\(?pendente\)?|\(?pending\)?)$")
_TIPOS_CONCRETOS = frozenset({
    "documento", "document", "xhr", "fetch", "script", "folhadeestilo", "stylesheet", "png", "jpeg", "gif",
    "svg+xml", "webp", "x-icon", "fonte", "font", "outro", "other", "ping", "preflight", "manifesto",
    "manifest", "wasm", "websocket", "texto", "text", "midia", "media", "eventsource", "redirecionamento",
})


def _status_concreto(valor: str) -> bool:
    return bool(valor) and bool(_STATUS_CONCRETO.match(valor))


def _tipo_concreto(valor: str) -> bool:
    return valor in _TIPOS_CONCRETOS


def _reler_status_tipo(view, layout, linhas, exatas, spec) -> tuple[list[LinhaLida], str]:
    """Linhas de nome exato sem 200 ou sem o tipo no painel inteiro: relê Status e Tipo na mesma
    captura (``reler_celula``). Só Acadêmico e Financeiro (tipo xhr). Devolve as linhas (as relidas com o que a célula confirmou) e
    ``"<confirmadas>/<relidas>"``. Só com as colunas Status e Tipo no cabeçalho."""
    from dataclasses import replace
    from canvas_remote.network_panel import _column_end

    if _regra(spec)[1] != "xhr" or "status" not in layout.columns or "tipo" not in layout.columns:
        return linhas, ""  # Inscrições (documento) fica como está
    st = (layout.columns["status"][0], _column_end(layout.columns, "status"))
    tp = (layout.columns["tipo"][0], _column_end(layout.columns, "tipo"))
    tipo = _regra(spec)[1]
    saida, relidas, confirmadas = [], 0, 0
    for l in linhas:
        if (_perto(exatas, l.y) != 1 or l.faixa is None or _redirecionado(l)
                or (l.ok_200 and _tipo_ok(l, spec))):
            saida.append(l)
            continue
        relidas += 1
        status = reler_celula(view, st[0] - 2, st[1] - 1, l.faixa) or ""
        lido = reler_celula(view, tp[0] - 2, tp[1] - 1, l.faixa) or ""
        status_painel = "200" if l.ok_200 else l.status
        contra = ((_status_concreto(status_painel) and _status_concreto(status) and status != status_painel)
                  or (_tipo_concreto(l.tipo) and _tipo_concreto(lido) and lido != l.tipo))
        if contra:
            saida.append(replace(l, contraditoria=True))
            continue
        novo = replace(
            l,
            status=status if _STATUS_3XX.match(status) or status == "200" else l.status,
            ok_200=l.ok_200 or status == "200",
            tipo=lido if lido == tipo else l.tipo,
        )
        if novo.ok_200 and _tipo_ok(novo, spec) or _redirecionado(novo):
            confirmadas += 1
        saida.append(novo)
    return saida, f"{confirmadas}/{relidas}" if relidas else ""


def avaliar_lista_vazia(leitura: LeituraLista | None, marcadores=None) -> str:
    """``vazia`` só com evidência positiva: indicador presente e nenhuma linha do módulo."""
    marcadores = MARCADORES_LISTA_VAZIA if marcadores is None else marcadores
    if not marcadores:
        return "indicador_nao_confirmado"
    if leitura is None:
        return "lista_ilegivel"
    if leitura.modulo:
        return "nao_vazia"
    if any(m in t for t in leitura.textos for m in marcadores):
        return "vazia"
    # Alternativa (lista vazia com cabeçalhos, depois do F5 com "Manter log"): tudo na MESMA captura —
    # filtro confirmado, cabeçalhos identificados, nenhuma linha e rodapé "0 / N solicitações".
    if leitura.cabecalho:
        if not leitura.filtro_ok:
            return "filtro_nao_confirmado"
        if leitura.rodape == "zero":
            return "vazia"
        return "rodape_" + leitura.rodape
    return "sem_indicador"


def _perto(valores, y: float) -> int:
    return sum(1 for v in valores if abs(v - y) <= TOL_LINHA)


def avaliar_requisicao_unica(leitura: LeituraLista | None, tipo: str = "documento") -> tuple[float | None, str]:
    """Depois da limpeza: exatamente uma linha do módulo, com nome exato, tipo documento e 200."""
    if leitura is None:
        return None, "lista_ilegivel"
    if not leitura.modulo:
        return None, "sem_requisicao"
    if len(leitura.modulo) > 1:
        return None, "trafego_concorrente"
    y = leitura.modulo[0]
    if _perto(leitura.ambiguo, y):
        return None, "nome_ambiguo"
    if _perto(leitura.exato, y) != 1:
        return None, "nome_nao_exato"
    if _perto(leitura.redirecionado, y):
        return None, "redirecionado"
    if _perto(leitura.documento, y) != 1:
        return None, f"tipo_nao_{tipo}"
    if len(leitura.ok_200) != 1 or _perto(leitura.ok_200, y) != 1:
        return None, "sem_200"
    return y, "ok"


def avaliar_requisicoes_buscar(leitura: LeituraLista | None, spec: dict) -> tuple[tuple[float, ...], str]:
    """Acadêmico/Financeiro, depois da limpeza confirmada e de um único Buscar: todas as linhas da
    lista são do Buscar e cada uma precisa ter nome do módulo, tipo xhr e 200; a quantidade precisa
    ser a validada (``QUANTIDADES_BUSCAR``). Devolve as posições (de cima para baixo) e o motivo.
    O tamanho da resposta nunca entra: duas linhas válidas são iguais para a regra."""
    modulo = spec["modulo"]
    permitidas = QUANTIDADES_BUSCAR[modulo]
    tipo = _regra(spec)[1]
    if leitura is None:
        return (), "lista_ilegivel"
    ys = tuple(sorted(leitura.modulo))
    if not ys:
        return (), "sem_requisicao"
    if len(ys) > max(permitidas):
        return (), "trafego_concorrente"
    for y in ys:
        if _perto(leitura.ambiguo, y):
            return (), "nome_ambiguo"
        if _perto(leitura.exato, y) != 1:
            return (), "nome_nao_exato"
        if _perto(leitura.contraditorio, y):
            return (), "leitura_contraditoria"
        if _perto(leitura.redirecionado, y):
            return (), "redirecionado"
        if _perto(leitura.documento, y) != 1:
            return (), f"tipo_nao_{tipo}"
        if _perto(leitura.ok_200, y) != 1:
            return (), "sem_200"
    if len(leitura.ok_200) != len(ys):
        return (), "sem_200"
    if len(ys) not in permitidas:
        return (), f"quantidade_{len(ys)}"
    return ys, "ok"


def _mesmas_posicoes(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= TOL_LINHA for x, y in zip(a, b))


_DETALHES = re.compile(r"cookie|cabecalho|headers|payload|curl|set-?cookie")


def detalhes_visiveis(textos) -> bool:
    """Texto do painel de detalhes da requisição (cabeçalhos, cookie, payload): o recorte não é gravado."""
    return any(_DETALHES.search(t) for t in textos)


_TIPOS_REDE = ("tudo", "fetch", "xhr", "doc", "css", "js", "fonte", "img", "midia", "manifesto", "socket")
_MIN_TIPOS = 3          # tipos de recurso na MESMA fileira para ancorar o painel do DevTools
_TOPO_SEM_URL = 0.095   # fração da altura: acima fica a barra de endereço do Edge (nunca entra)


def _fileira_de_tipos(view):
    """Fileira de filtros por tipo da Rede (Tudo, Fetch/XHR, Doc, ...), lida na captura inteira.

    Independe do rótulo "Rede" (o localizador que falhou): devolve (x0, y0, x1, y1, quantidade)
    da maior fileira com pelo menos ``_MIN_TIPOS`` tipos, ou None."""
    from canvas_remote import collect_flow as cf
    from remoteapp_ocr import normalize_text

    linhas = cf.read_region(view, cf._full_box(view), psm=11)
    marcadas = []
    for linha in linhas:
        texto = normalize_text(linha.text)
        n = sum(1 for t in _TIPOS_REDE if re.search(rf"\b{t}\b", texto))
        if n and linha.has_box():
            marcadas.append((linha, n))
    melhor = None
    for base, _n in marcadas:
        fileira = [(l, n) for l, n in marcadas if abs(l.center_y - base.center_y) <= 8]
        total = sum(n for _l, n in fileira)
        if total >= _MIN_TIPOS and (melhor is None or total > melhor[4]):
            melhor = (min(l.box_left for l, _ in fileira), min(l.box_top for l, _ in fileira),
                      max(l.box_right for l, _ in fileira), max(l.box_bottom for l, _ in fileira), total)
    return melhor


def diagnostico_rede_ausente(view, spec: dict, log, motivo: str, *, preservar=None, ocultar=None) -> None:
    """Parada com a Rede não encontrada: preserva o painel do DevTools, sanitizado, ou só dados técnicos.

    Não usa ``_rede``. A âncora é a fileira de tipos da Rede; o recorte vai da borda esquerda dessa
    fileira até a borda direita da tela e começa abaixo da barra de endereço, então a página do SIAA
    (à esquerda) e a URL ficam de fora. Em seguida passa por ``_ocultar_captura`` (a mesma do login)
    e pela checagem de painel de detalhes (cabeçalhos/cookie). Sem âncora, DevTools fora da metade
    direita, painel de detalhes visível ou sanitização não garantida: grava só o texto técnico
    (motivo, módulo, captura, tamanho, caixas e contagens; nunca o texto lido). Usa a retenção de
    ``paradas.preservar``. Nada aqui levanta: a parada original continua sendo o erro relatado."""
    try:
        import cv2

        from canvas_remote import collect_flow as cf
        from canvas_remote import paradas
        from canvas_remote.login_actions import CapturaInsegura, _ocultar_captura
        from remoteapp_ocr import normalize_text

        preservar = preservar or paradas.preservar
        ocultar = ocultar or _ocultar_captura
        w, h = view.shot_w, view.shot_h
        fileira = _fileira_de_tipos(view)
        dados = [f"motivo={motivo}", f"modulo={spec['modulo']}", "localizador=rede_ausente",
                 f"captura={view.capture_id}", f"tela={w}x{h}"]
        png, sem_imagem = None, None
        if fileira is None:
            sem_imagem = "fileira_de_tipos_ausente"
        else:
            fx0, fy0, fx1, fy1, n = fileira
            dados.append(f"fileira_tipos={int(fx0)},{int(fy0)},{int(fx1)},{int(fy1)} tipos={n}")
            x0, y0 = max(0, int(fx0) - 12), int(h * _TOPO_SEM_URL)
            if x0 < w * 0.5:
                sem_imagem = "devtools_fora_da_metade_direita"
            else:
                dados.append(f"recorte={x0},{y0},{w},{h}")
                textos = [normalize_text(l.text) for l in cf.read_region(view, (x0, y0, w - 2, h - 2), psm=11)
                          if l.text]
                if detalhes_visiveis(textos):
                    sem_imagem = "detalhes_visiveis"
                else:
                    ok, bruto = cv2.imencode(".png", view.bgr[y0:h, x0:w])
                    if not ok:
                        sem_imagem = "codificacao_recusada"
                    else:
                        try:
                            png = ocultar(bruto.tobytes())
                        except CapturaInsegura as exc:
                            sem_imagem = f"sanitizacao_nao_garantida {exc}"
        if sem_imagem:
            dados.append(f"sem_imagem={sem_imagem}")
        nome = preservar(png, "\n".join(dados), origem=f"rede-ausente-{spec['modulo']}")
        nota = (f"diagnostico rede_ausente gravado {nome} imagem={'sim' if png else 'nao'}" if nome
                else "diagnostico rede_ausente nao gravado")
    except Exception as exc:
        nota = f"diagnostico rede_ausente nao gravado {type(exc).__name__}"
    log.diagnostics.append(nota)
    print(nota, flush=True)


def recorte_da_lista(view, spec: dict, log, motivo: str) -> None:
    """Captura sanitizada da lista da Rede numa parada: da coluna Nome até o fim do painel (a página do
    SIAA, à esquerda, fica de fora). Não grava se a leitura sugerir o painel de detalhes aberto
    (cabeçalhos da requisição, cookie) ou se o layout da lista não for identificado."""
    from canvas_remote import collect_flow as cf
    from canvas_remote.network_panel import layout_of
    from remoteapp_ocr import normalize_text

    try:
        rede = cf._rede(view)
        if rede is None:
            log.diagnostics.append("recorte da lista indisponivel rede_ausente")
            diagnostico_rede_ausente(view, spec, log, motivo)
            return
        panel = cf._panel_box(view, rede)
        lines, words = cf.read_ocr(view, panel, psm=6)
        layout = layout_of(panel, [*lines, *words])
        if layout is None or "nome" not in layout.columns or "status" not in layout.columns:
            log.diagnostics.append("recorte da lista indisponivel layout")
            return
        if detalhes_visiveis(normalize_text(i.text) for i in [*lines, *words] if i.text):
            log.diagnostics.append("recorte da lista omitido detalhes_visiveis")
            return
        x0 = max(int(panel[0]), int(layout.columns["nome"][0]) - 8)
        y0, x1, y1 = int(panel[1]), min(view.shot_w, int(panel[2])), min(view.shot_h, int(panel[3]))
        cf._gravar_diagnostico(log, view.bgr[y0:y1, x0:x1],
                               f"rede-captura-{view.capture_id}-{spec['modulo']}-{motivo}.png")
    except Exception as exc:
        log.diagnostics.append(f"recorte da lista incompleto={type(exc).__name__}")


def _parar_com_recorte(view, spec: dict, log, motivo: str, **contagens) -> None:
    if view is not None:
        recorte_da_lista(view, spec, log, motivo)
    _parar(log, motivo, spec["modulo"], **contagens)


# Seleção de texto na lista (18/12/2026, rn-5b4d0346, captura 68): as duas linhas do Buscar estavam na
# lista com 200 e xhr, mas o texto do painel inteiro estava selecionado (fundo azul, até o rodapé) e o
# nome não foi lido (``nome_nao_exato`` nas 3 leituras; a releitura da célula também falhou). Os mesmos
# pixels sem a seleção leem ``ok``. Recusas de leitura com seleção azul detectada na lista ganham UMA
# desseleção por espera: um clique numa área branca da lista (``collect_flow._remover_selecao``: sem
# tecla, sem mudar o filtro, sem nova consulta). Depois dela a confirmação recomeça (duas capturas
# seguidas iguais). Nenhuma regra de aceitação muda; sem seleção detectada, nada é clicado.
RECUSAS_DE_LEITURA = ("nome_nao_exato", "nome_ambiguo", "leitura_contraditoria", "sem_200", "lista_ilegivel")
# Depois da desseleção, a espera ganha este acréscimo (uma vez, sempre limitado pelo prazo global): a
# desseleção (~8 s) e as duas leituras novas não cabem nos 20 s da espera normal (às 07:30 de 18/12 as
# 3 leituras levaram ~24 s).
ESPERA_APOS_DESSELECAO_S = 25.0


def _desselecionar_se_preciso(page, view, spec: dict, log, motivo: str, usada: bool,
                              deadline: float | None) -> bool:
    """True se a desseleção foi feita agora (o chamador recomeça a confirmação)."""
    from canvas_remote import collect_flow as cf

    if usada or motivo not in RECUSAS_DE_LEITURA or view is None:
        return False
    nova = cf._remover_selecao(page, view, spec, log, deadline, confirmar_antes=True)
    if nova is None:
        return False
    nota = f"rede_limpa modulo={spec['modulo']} desselecao=feita motivo_antes={motivo}"
    log.diagnostics.append(nota)
    print(nota, flush=True)
    return True


def _aguardar_buscar(page, spec: dict, log, deadline: float | None) -> LinhaNova:
    """Linhas novas do Buscar (quantidade validada, todas válidas) nas mesmas posições em duas capturas
    seguidas. Escolha determinística: a primeira de cima (a mais antiga na ordem do DevTools)."""
    from canvas_remote import collect_flow as cf

    limite = time.perf_counter() + ESPERA_LINHA_NOVA_S
    if deadline is not None:
        limite = min(limite, deadline)
    anteriores: tuple[float, ...] = ()
    motivo, total, n, inicio, view = "sem_requisicao", 0, 0, time.perf_counter(), None
    desselecao = False
    while True:
        cf.ensure_deadline(deadline)
        n += 1
        t0 = time.perf_counter()
        view = cf.refresh(page)
        leitura = ler_lista(view, spec)
        if leitura is not None:
            total = len(leitura.modulo)
        ys, motivo = avaliar_requisicoes_buscar(leitura, spec)
        nota = (f"rede_limpa leitura fase=buscar n={n} t={t0 - inicio:.1f}s dur={time.perf_counter() - t0:.1f}s "
                f"linhas={total if leitura is not None else 'ilegivel'} estado={motivo}"
                + _nota_releitura(leitura) + _nota_colunas(leitura))
        log.diagnostics.append(nota)
        print(nota, flush=True)
        if motivo == "trafego_concorrente":
            break  # linhas não somem da lista: esperar não resolve
        if _desselecionar_se_preciso(page, view, spec, log, motivo, desselecao, deadline):
            desselecao, anteriores = True, ()
            limite = time.perf_counter() + ESPERA_APOS_DESSELECAO_S
            if deadline is not None:
                limite = min(limite, deadline)
            continue
        if ys and _mesmas_posicoes(ys, anteriores):
            nota = (f"rede_limpa modulo={spec['modulo']} linhas_depois={total} "
                    f"requisicao_nova=confirmada escolhida=1_de_{len(ys)}")
            log.diagnostics.append(nota)
            print(nota, flush=True)
            return LinhaNova(ys[0], ys)
        anteriores = ys
        if time.perf_counter() + 0.5 >= limite:
            break
        cf._pause(0.5, deadline)
    _aviso_antes_da_parada(view, spec, log, motivo, total)
    _parar_com_recorte(view, spec, log, motivo, linhas_depois=total)
    raise AssertionError("inalcançável")


def _aviso_antes_da_parada(view, spec: dict, log, motivo: str, total: int) -> None:
    """Na parada do Buscar, lê a página do módulo (a mesma captura, sem nova ação) antes de decidir.

    07/12/2026 (rn-385482d9): uma única XHR depois do Buscar parou como ``quantidade_1``; a página
    mostrava "Funcionalidade indisponível no momento". A quantidade de requisições não prova a
    causa: ela só é registrada como observação (``requisicoes=`` e ``estado=``). A causa vem do
    aviso lido na página: ``modulo_indisponivel`` → ``ModuloIndisponivel``; ``sessao_expirada`` →
    ``SessionExpired``; ``sem_aviso`` → a parada da Rede de sempre. Falha na leitura da página não
    muda a decisão (``pagina=ilegivel``)."""
    from canvas_remote import collect_flow as cf

    if view is None:
        aviso = "sem_captura"
    else:
        try:
            aviso = cf.aviso_da_pagina(view)
        except Exception as exc:  # noqa: BLE001 — diagnóstico não muda a decisão
            aviso = f"ilegivel_{type(exc).__name__}"
    nota = (f"rede_limpa modulo={spec['modulo']} pagina={aviso} "
            f"requisicoes={total} estado={motivo}")
    log.diagnostics.append(nota)
    print(nota, flush=True)
    if aviso == cf.AVISO_MODULO_INDISPONIVEL:
        recorte_da_lista(view, spec, log, f"{motivo}_modulo_indisponivel")
        raise cf.ModuloIndisponivel("modulo indisponivel")
    if aviso == cf.AVISO_SESSAO_EXPIRADA:
        recorte_da_lista(view, spec, log, f"{motivo}_sessao_expirada")
        raise cf.SessionExpired("sessao expirada")


def barra_da_rede(view, rede):
    """Faixa da barra de ferramentas da Rede à esquerda de "Manter log" (ou "Preserve log"), na mesma
    linha. É onde ficam os botões de gravação e Limpar. None = barra não identificada sem dúvida.

    01/12/2026 (prova do #57): a faixa antiga começava em x=729 e incluía a página do SIAA; o link
    vermelho "(sair)" da barra do usuário virou um segundo "botão de gravação" e a busca recusou."""
    from canvas_remote import collect_flow as cf
    from canvas_remote.canvas_actions import read_words
    from remoteapp_ocr import normalize_text

    if rede is None:
        return None
    palavras = read_words(view, cf._toolbar_box(view, rede, 46), psm=11)
    ancoras = []
    for w in palavras:
        if normalize_text(w.text) not in ("manter", "preserve", "preservar"):
            continue
        if any(normalize_text(o.text) == "log" and abs(o.center_y - w.center_y) <= 8
               and 0 < o.box_left - w.box_right <= 40 for o in palavras):
            ancoras.append(w)
    if len(ancoras) != 1:
        return None
    a = ancoras[0]
    if a.center_y <= rede.box_bottom:  # a barra fica abaixo da aba Rede
        return None
    x1 = int(a.box_left) - 4
    return max(0, x1 - 170), max(0, int(a.center_y) - 14), x1, min(view.shot_h, int(a.center_y) + 14)


def par_gravacao_limpar(circulos) -> tuple[float, float] | None:
    """Função pura. ``circulos``: [(x, y, r, vermelho)]. Exatamente um círculo vermelho (gravação) e,
    à direita dele (12–48 px, mesma linha), exatamente um círculo não-vermelho (Limpar). Senão None."""
    gravacao = [c for c in circulos if c[3]]
    if len(gravacao) != 1:
        return None
    gx, gy = gravacao[0][0], gravacao[0][1]
    limpar = [c for c in circulos if not c[3] and 12 <= c[0] - gx <= 48 and abs(c[1] - gy) <= 6]
    if len(limpar) != 1:
        return None
    return limpar[0][0], limpar[0][1]


def _circulos_da_barra(view, rede) -> list[tuple[float, float, float, bool]] | None:
    """Círculos da barra da Rede (``barra_da_rede``): (x, y, r, vermelho). None = barra não identificada."""
    import cv2

    faixa = barra_da_rede(view, rede)
    if faixa is None:
        return None
    x0, y0, x1, y1 = faixa
    band = view.bgr[y0:y1, x0:x1]
    if band.size == 0:
        return None
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    achados = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1, 18, param1=80, param2=16, minRadius=5, maxRadius=14)
    if achados is None:
        return []
    red = (band[:, :, 2] > 150) & (band[:, :, 1] < 120) & (band[:, :, 0] < 120)
    circulos = []
    for cx, cy, r in achados[0]:
        sub = red[max(0, int(cy - r)):int(cy + r) + 1, max(0, int(cx - r)):int(cx + r) + 1]
        circulos.append((x0 + float(cx), y0 + float(cy), float(r), int(sub.sum()) >= 18))
    return circulos


def botao_limpar(view, rede):
    """Botão "Limpar" da Rede: só dentro da barra identificada (``barra_da_rede``) e só com um único
    par gravação + Limpar (``par_gravacao_limpar``). Na dúvida, None (nada é clicado)."""
    circulos = _circulos_da_barra(view, rede)
    if not circulos:
        return None
    return par_gravacao_limpar(circulos)


# O botão de gravação é o primeiro controle da barra da Rede; a borda esquerda do DevTools fica ~17 px
# antes dele (captura de 07/12: gravação em x 1465, borda em x 1448).
MARGEM_BORDA_DEVTOOLS = 24


def borda_esquerda_devtools(view, rede) -> int | None:
    """x da borda esquerda do DevTools: à esquerda do único par gravação + Limpar da barra da Rede.
    None = não identificada sem dúvida (quem chama não clica)."""
    circulos = _circulos_da_barra(view, rede)
    if not circulos or par_gravacao_limpar(circulos) is None:
        return None
    gravacao = [c for c in circulos if c[3]]
    return int(gravacao[0][0]) - MARGEM_BORDA_DEVTOOLS


def _parar(log, motivo: str, modulo: str = "inscricoes", **contagens) -> None:
    extra = "".join(f" {k}={v}" for k, v in contagens.items())
    nota = f"rede_limpa modulo={modulo}{extra} resultado={motivo}"
    log.diagnostics.append(nota)
    print(nota, flush=True)
    raise RuntimeError("rede limpa " + motivo.replace("_", " "))


def _nota_colunas(leitura: LeituraLista | None) -> str:
    """`` divisores=<n> sem_rotulo=<n>`` (ou ``incoerentes_<n>``) da delimitação das colunas."""
    return f" {leitura.colunas}" if leitura is not None and leitura.colunas else ""


def _nota_releitura(leitura: LeituraLista | None) -> str:
    """`` releitura_nome=<confirmadas>/<relidas>`` quando alguma célula Nome foi relida (sem texto)."""
    if leitura is None:
        return ""
    return ((f" releitura_nome={leitura.releitura}" if leitura.releitura else "")
            + (f" releitura_celulas={leitura.releitura_celulas}" if leitura.releitura_celulas else ""))


def _evidencia(leitura: LeituraLista | None) -> str:
    """Qual evidência de lista vazia a leitura trouxe (só o tipo, nunca o texto)."""
    if leitura is None:
        return "ilegivel"
    if any(m in t for t in leitura.textos for m in MARCADORES_LISTA_VAZIA):
        return "indicador"
    if leitura.cabecalho and leitura.rodape == "zero":
        return "rodape_zero"
    return "nenhuma"


def _ler_e_registrar(page, spec: dict, log, fase: str, n: int, inicio: float) -> tuple[str, LeituraLista | None]:
    """Uma leitura da lista com o registro sanitizado: fase, número, instante desde o início da fase,
    duração (captura + OCR), linhas, evidência de lista vazia e estado/motivo. Nada da página."""
    from canvas_remote import collect_flow as cf

    t0 = time.perf_counter()
    leitura = ler_lista(cf.refresh(page), spec)
    dur = time.perf_counter() - t0
    estado = avaliar_lista_vazia(leitura)
    linhas = len(leitura.modulo) if leitura is not None else "ilegivel"
    nota = (f"rede_limpa leitura fase={fase} n={n} t={t0 - inicio:.1f}s dur={dur:.1f}s "
            f"linhas={linhas} evidencia={_evidencia(leitura)} estado={estado}")
    log.diagnostics.append(nota)
    print(nota, flush=True)
    return estado, leitura


def confirmar_limpeza(page, spec: dict, log, deadline: float | None) -> str | None:
    """Depois do clique em Limpar: ``None`` com duas leituras "vazia" seguidas (evidência positiva);
    senão o motivo. Até ``LEITURAS_LIMPEZA`` leituras; duas "nao_vazia" seguidas param na hora."""
    from canvas_remote import collect_flow as cf

    estados: list[str] = []
    inicio = time.perf_counter()
    for n in range(1, LEITURAS_LIMPEZA + 1):
        cf.ensure_deadline(deadline)
        cf._pause(0.3, deadline)
        estado, _leitura = _ler_e_registrar(page, spec, log, "limpeza", n, inicio)
        estados.append(estado)
        if estados[-2:] == ["vazia", "vazia"]:
            return None
        if estados[-2:] == ["nao_vazia", "nao_vazia"]:
            return "limpeza_malsucedida"
    ultimo = estados[-1]
    if ultimo in ("vazia", "nao_vazia"):
        return "limpeza_nao_confirmada"
    return ultimo


def limpar_rede(page, spec: dict, log, deadline: float | None) -> int | str:
    """Um clique em Limpar e lista vazia positiva em duas capturas seguidas. Devolve quantas linhas do
    módulo havia antes (ou "ilegivel"), só para o diagnóstico."""
    from canvas_remote import collect_flow as cf

    cf.ensure_deadline(deadline)
    if not MARCADORES_LISTA_VAZIA:
        _parar(log, "indicador_nao_confirmado", spec["modulo"])
    view = cf.refresh(page)
    rede = cf._rede(view)
    botao = botao_limpar(view, rede) if rede is not None else None
    if botao is None:
        _parar(log, "botao_limpar_ausente", spec["modulo"])
    antes = ler_lista(view, spec)
    linhas_antes = len(antes.modulo) if antes is not None else "ilegivel"
    cf.click_shot(view, botao[0], botao[1])
    motivo = confirmar_limpeza(page, spec, log, deadline)
    if motivo is not None:
        _parar(log, motivo, spec["modulo"], linhas_antes=linhas_antes)
    nota = f"rede_limpa modulo={spec['modulo']} linhas_antes={linhas_antes} limpeza=confirmada"
    log.diagnostics.append(nota)
    print(nota, flush=True)
    log.recoveries.append(f"rede limpa {spec['modulo']}")
    return linhas_antes


def confirmar_vazia(page, spec: dict, log, momento: str, deadline: float | None = None) -> None:
    """Reconferência sem clicar (ex.: imediatamente antes do menu): vazia em duas capturas seguidas."""
    from canvas_remote import collect_flow as cf

    seguidas, estado, inicio = 0, "lista_ilegivel", time.perf_counter()
    for tentativa in range(1, 7):
        estado, _leitura = _ler_e_registrar(page, spec, log, momento, tentativa, inicio)
        if estado == "nao_vazia":
            break
        seguidas = seguidas + 1 if estado == "vazia" else 0
        if seguidas >= 2:
            return
        cf._pause(0.4, deadline)
    _parar(log, f"trafego_antes_{momento}" if estado == "nao_vazia" else estado, spec["modulo"])


def aguardar_requisicao_nova(page, spec: dict, log, deadline: float | None) -> LinhaNova:
    """Exatamente uma requisição nova válida, na mesma posição em duas capturas seguidas.
    Acadêmico/Financeiro: as linhas do Buscar pela quantidade validada (``_aguardar_buscar``)."""
    from canvas_remote import collect_flow as cf

    if spec.get("modulo") in QUANTIDADES_BUSCAR:
        return _aguardar_buscar(page, spec, log, deadline)
    limite = time.perf_counter() + ESPERA_LINHA_NOVA_S
    if deadline is not None:
        limite = min(limite, deadline)
    anterior: float | None = None
    motivo, total, n, inicio = "sem_requisicao", 0, 0, time.perf_counter()
    desselecao = False
    while True:
        cf.ensure_deadline(deadline)
        n += 1
        t0 = time.perf_counter()
        view = cf.refresh(page)
        leitura = ler_lista(view, spec)
        if leitura is not None:
            total = len(leitura.modulo)
        y, motivo = avaliar_requisicao_unica(leitura, _regra(spec)[1])
        nota = (f"rede_limpa leitura fase=abertura n={n} t={t0 - inicio:.1f}s dur={time.perf_counter() - t0:.1f}s "
                f"linhas={total if leitura is not None else 'ilegivel'} estado={motivo}"
                + _nota_releitura(leitura) + _nota_colunas(leitura))
        log.diagnostics.append(nota)
        print(nota, flush=True)
        if motivo == "trafego_concorrente":
            break  # linhas não somem da lista: esperar não resolve
        if _desselecionar_se_preciso(page, view, spec, log, motivo, desselecao, deadline):
            desselecao, anterior = True, None
            limite = time.perf_counter() + ESPERA_APOS_DESSELECAO_S
            if deadline is not None:
                limite = min(limite, deadline)
            continue
        if y is not None and anterior is not None and abs(y - anterior) <= TOL_LINHA:
            nota = f"rede_limpa modulo={spec['modulo']} linhas_depois={total} requisicao_nova=confirmada"
            log.diagnostics.append(nota)
            print(nota, flush=True)
            return LinhaNova(y)
        anterior = y
        if time.perf_counter() + 0.5 >= limite:
            break
        cf._pause(0.5, deadline)
    _parar(log, motivo, spec["modulo"], linhas_depois=total)
    raise AssertionError("inalcançável")


def alvo_da_copia(view, spec: dict, log, linha_nova: LinhaNova):
    """Na captura da cópia, a mesma regra de novo e na mesma posição. Devolve o alvo do clique."""
    from canvas_remote import collect_flow as cf
    from canvas_remote.network_panel import layout_of

    leitura = ler_lista(view, spec)
    buscar = spec.get("modulo") in QUANTIDADES_BUSCAR
    if buscar:
        # Reconfirma tudo na captura da cópia: mesma quantidade, mesmas posições, todas válidas, e a
        # escolhida continua sendo a primeira de cima.
        ys, motivo = avaliar_requisicoes_buscar(leitura, spec)
        y = ys[0] if ys else None
        if ys and not _mesmas_posicoes(ys, linha_nova.posicoes or (linha_nova.y,)):
            y, motivo = None, "linha_deslocada"
    else:
        y, motivo = avaliar_requisicao_unica(leitura, _regra(spec)[1])
    if y is not None and abs(y - linha_nova.y) > TOL_LINHA:
        y, motivo = None, "linha_deslocada"
    if y is None:
        contagem = len(leitura.modulo) if leitura is not None else "ilegivel"
        if buscar:
            _parar_com_recorte(view, spec, log, f"copia_{motivo}", linhas=contagem)
        _parar(log, f"copia_{motivo}", spec["modulo"], linhas=contagem)
    rede = cf._rede(view)
    if leitura.alvo_x is not None:  # linha lida pela camada visual: posição pela tabela
        if rede is None:
            _parar(log, "copia_lista_ilegivel", spec["modulo"])
        log.diagnostics.append(f"captura {view.capture_id} linha linha_nova y={y:.0f} visao")
        return cf.ShotTarget(view.capture_id, cf._panel_box(view, rede), leitura.alvo_x, y, spec["filtro"])
    panel = cf._panel_box(view, rede)
    lines, words = cf.read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    linha = next(l for l in linhas_da_lista(words, layout, tipo_sem_coluna=buscar) if abs(l.y - y) <= TOL_LINHA)
    log.diagnostics.append(f"captura {view.capture_id} linha linha_nova y={linha.y:.0f}")
    return cf.ShotTarget(view.capture_id, panel, linha.x_nome, linha.y, linha.nome)


def impressao_digital(header: str) -> str:
    """Impressão digital do cookie copiado, para comparar com a versão publicada/sondada, sem valores:
    sha256 do header normalizado (o mesmo de ``session_store.hash_cookie``) e sha256 só do JSESSIONID.
    Prefixos de 16 e 12 hex."""
    header = (header or "").strip()
    if not header:
        return "cookie=ausente"
    jsid = ""
    for parte in header.split(";"):
        nome, _sep, valor = parte.strip().partition("=")
        if nome == "JSESSIONID":
            jsid = valor.strip()
            break
    completo = hashlib.sha256(header.encode("utf-8")).hexdigest()[:16]
    sessao = hashlib.sha256(jsid.encode("utf-8")).hexdigest()[:12] if jsid else "ausente"
    return f"cookie_sha256={completo} jsessionid_sha256={sessao}"
