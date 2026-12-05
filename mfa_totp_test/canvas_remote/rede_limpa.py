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

Fluxo de Inscrições (Acadêmico e Financeiro: Limpar, vazia, Buscar e os passos 3 e 4):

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
REGRAS: dict[str, tuple[re.Pattern, str]] = {
    "inscricoes": (_NOME_EXATO, "documento"),
    "academico": (re.compile(r"^consultaacademico\.?jsf$"), "xhr"),
    "financeiro": (re.compile(r"^consultatesouraria\.?jsf$"), "xhr"),
}


def _regra(spec: dict | None) -> tuple[re.Pattern, str]:
    return REGRAS[(spec or {}).get("modulo", "inscricoes")]


@dataclass(frozen=True)
class LinhaNova:
    """A única requisição do módulo surgida depois da limpeza confirmada (posição na lista)."""
    y: float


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


def linhas_da_lista(words, layout) -> list[LinhaLida]:
    """Todas as linhas da lista desta captura, de cima para baixo. A lista está filtrada pelo nome do
    módulo: qualquer linha conta (inclusive a selecionada, cujo nome o OCR pode não ler)."""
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
        ok = status is not None and any(status[0] <= w.center_x < status[1]
                                        and re.search(r"\b200\b", _compacto(w.text)) for w in grupo)
        tipo_txt = "".join(_compacto(w.text) for w in grupo
                           if tipo is not None and tipo[0] <= w.center_x < tipo[1])
        doc = tipo_txt.startswith("docu")
        y = sum(w.center_y for w in grupo) / len(grupo)
        saida.append(LinhaLida(y, nome, ok, doc, nomes[0].center_x if nomes else None, ambiguo, tipo_txt))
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
    """Lê a lista da Rede nesta captura. None = Rede ausente ou lista ilegível."""
    from canvas_remote import collect_flow as cf
    from canvas_remote.network_panel import layout_of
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
    linhas = linhas_da_lista(words, layout)
    cabecalho = "nome" in layout.columns and "status" in layout.columns
    filtro_ok, _ev = cf._filter_evidence(view, cf._filter_stem(spec["filtro"]))
    return LeituraLista(
        textos,
        tuple(l.y for l in linhas),
        tuple(l.y for l in linhas if l.ok_200),
        tuple(l.y for l in linhas if _nome_exato(l, spec)),
        tuple(l.y for l in linhas if _tipo_ok(l, spec)),
        tuple(l.y for l in linhas if l.nome_ambiguo),
        cabecalho=cabecalho,
        filtro_ok=bool(filtro_ok),
        rodape=ler_rodape(view, panel, layout) if cabecalho and not linhas else "ilegivel",
    )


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
    if _perto(leitura.documento, y) != 1:
        return None, f"tipo_nao_{tipo}"
    if len(leitura.ok_200) != 1 or _perto(leitura.ok_200, y) != 1:
        return None, "sem_200"
    return y, "ok"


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


def botao_limpar(view, rede):
    """Botão "Limpar" da Rede: só dentro da barra identificada (``barra_da_rede``) e só com um único
    par gravação + Limpar (``par_gravacao_limpar``). Na dúvida, None (nada é clicado)."""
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
        return None
    red = (band[:, :, 2] > 150) & (band[:, :, 1] < 120) & (band[:, :, 0] < 120)
    circulos = []
    for cx, cy, r in achados[0]:
        sub = red[max(0, int(cy - r)):int(cy + r) + 1, max(0, int(cx - r)):int(cx + r) + 1]
        circulos.append((x0 + float(cx), y0 + float(cy), float(r), int(sub.sum()) >= 18))
    return par_gravacao_limpar(circulos)


def _parar(log, motivo: str, modulo: str = "inscricoes", **contagens) -> None:
    extra = "".join(f" {k}={v}" for k, v in contagens.items())
    nota = f"rede_limpa modulo={modulo}{extra} resultado={motivo}"
    log.diagnostics.append(nota)
    print(nota, flush=True)
    raise RuntimeError("rede limpa " + motivo.replace("_", " "))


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
    """Exatamente uma requisição nova válida, na mesma posição em duas capturas seguidas."""
    from canvas_remote import collect_flow as cf

    limite = time.perf_counter() + ESPERA_LINHA_NOVA_S
    if deadline is not None:
        limite = min(limite, deadline)
    anterior: float | None = None
    motivo, total, n, inicio = "sem_requisicao", 0, 0, time.perf_counter()
    while True:
        cf.ensure_deadline(deadline)
        n += 1
        t0 = time.perf_counter()
        leitura = ler_lista(cf.refresh(page), spec)
        if leitura is not None:
            total = len(leitura.modulo)
        y, motivo = avaliar_requisicao_unica(leitura, _regra(spec)[1])
        nota = (f"rede_limpa leitura fase=abertura n={n} t={t0 - inicio:.1f}s dur={time.perf_counter() - t0:.1f}s "
                f"linhas={total if leitura is not None else 'ilegivel'} estado={motivo}")
        log.diagnostics.append(nota)
        print(nota, flush=True)
        if motivo == "trafego_concorrente":
            break  # linhas não somem da lista: esperar não resolve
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
    y, motivo = avaliar_requisicao_unica(leitura, _regra(spec)[1])
    if y is not None and abs(y - linha_nova.y) > TOL_LINHA:
        y, motivo = None, "linha_deslocada"
    if y is None:
        _parar(log, f"copia_{motivo}", spec["modulo"], linhas=len(leitura.modulo) if leitura is not None else "ilegivel")
    rede = cf._rede(view)
    panel = cf._panel_box(view, rede)
    lines, words = cf.read_ocr(view, panel, psm=6)
    layout = layout_of(panel, [*lines, *words])
    linha = next(l for l in linhas_da_lista(words, layout) if abs(l.y - y) <= TOL_LINHA)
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
