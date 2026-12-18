"""Camada visual centralizada (protótipo offline de 18/12/2026). DESLIGADA por padrão.

Começa pelos dois componentes que mais pararam a coleta: a lista da Rede e o menu. O caminho atual
(#103) continua sendo a referência e o padrão. ``SIAA_VISAO`` escolhe o modo:

- vazio ou qualquer outro valor: desligada, nada muda;
- ``sombra``: lê também pela camada nova e registra só a comparação; a decisão é a atual;
- ``apoio``: a leitura atual decide; a nova só entra quando a atual recusou por não conseguir ler;
- ``primaria``: a nova lê primeiro; a atual entra se ela não fechar.

Regras que valem em todos os modos:

1. **Posição antes do texto.** Tabela, colunas e linhas saem do desenho (``visao_geometria``); o OCR só
   lê células já delimitadas. Estrutura que não fecha → ``None`` (quem chama recusa ou usa a atual).
2. **Nada é aproximado.** Um texto só vale se for IGUAL a um valor da lista (maiúsculas, acentos e
   espaços à parte). "208" não vira "200"; "consultaAcademica.jsf" não vira "consultaAcademico.jsf".
3. **Duas leituras iguais.** Uma célula só é confirmada com duas leituras do mesmo valor e nenhuma de
   outro valor conhecido. O segundo motor só é chamado se o primeiro não bastou.
4. **Contradição recusa.** Valores conhecidos diferentes, na mesma célula ou entre a leitura atual e a
   nova, nunca são desempatados por maioria nem por pontuação de confiança.
5. **Captura nova é observação nova.** O reaproveitamento vale só dentro da mesma captura; as
   confirmações em duas capturas seguidas continuam relendo tudo.
6. **Registro sem texto lido**: só componente, estado, contagens e tempo.
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from dataclasses import dataclass, field, replace

from canvas_remote import visao_geometria as geo
from canvas_remote.visao_preparo import normalizar, preparar

ILEGIVEL, DESCONHECIDO, CONTRADITORIO, UNICO = "ilegivel", "desconhecido", "contraditorio", "unico"
MODOS = ("sombra", "apoio", "primaria")
MINIMO_IGUAIS = 2
# Recusas da leitura atual que podem ser só dificuldade de leitura. ``leitura_contraditoria``,
# ``redirecionado``, ``quantidade_N`` e ``trafego_concorrente`` são fatos da tela: nunca são revistos.
RECUSAS_REVISTAS = ("lista_ilegivel", "nome_nao_exato", "nome_ambiguo", "tipo_nao_xhr", "sem_200")


def modo() -> str:
    valor = os.environ.get("SIAA_VISAO", "").strip().lower()
    return valor if valor in MODOS else ""


# --- valores ----------------------------------------------------------------------------------

def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").replace("…", "..."))
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def letras(texto: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm(texto))


MENU = (
    "academico", "administrativo", "centralatendimentoaoaluno", "financeiro", "vestibular", "consultas",
    "relatorios", "rotinaseventuais", "contratosdescontos", "gestaoderepassedospolos", "cadastros",
    "rotinasdiarias", "campanhadescontos", "consultaacademica", "consultaalunoscaf",
    "consultadecandidatosporcpf", "acessoaonovoportaldoalunosuporte", "consultaenviodedadosparaocampusv",
    "consultatitulospendentesporcpf",
)
CABECALHOS = ("nome", "status", "tipo", "iniciador", "tamanho", "hora")


def valor(componente: str, texto: str) -> tuple[str, str | None]:
    """(estado, valor canônico). ``desconhecido``: leu algo que não está na lista; não é corrigido."""
    from canvas_remote import rede_limpa as rl

    if not letras(texto):
        return ILEGIVEL, None
    c = re.sub(r"\s", "", _norm(texto))
    if componente == "rede_status":
        c = c.strip(".,:;|_-'\"")
        return (UNICO, c) if rl._status_concreto(c) else (DESCONHECIDO, None)
    if componente == "rede_tipo":
        # "xhr / Redirecionamento" aparece truncado: tipo concreto próprio, que não é o "xhr" do Buscar.
        if re.fullmatch(r"xhr/(\.{1,3}|redir.*)?", c):
            return UNICO, "xhr/"
        if c.startswith("docu") and "documento".startswith(c.rstrip(".")):
            return UNICO, "documento"
        c = c.strip(".,:;|_-'\"")
        return (UNICO, c) if rl._tipo_concreto(c) else (DESCONHECIDO, None)
    if componente == "rede_nome":
        for modulo, (regra, _tipo) in rl.REGRAS.items():
            if regra.match(c):
                return UNICO, modulo
        return DESCONHECIDO, None
    x = letras(texto)
    if componente == "rede_cabecalho":
        return (UNICO, x) if x in CABECALHOS else (DESCONHECIDO, None)
    if componente == "menu_item":
        return (UNICO, x) if x in MENU else (DESCONHECIDO, None)
    raise ValueError(f"componente desconhecido: {componente}")


@dataclass(frozen=True)
class Veredito:
    estado: str
    valor: str | None = None
    leituras: int = 0
    motores: tuple[str, ...] = ()


def decidir(componente: str, leituras, minimo: int = MINIMO_IGUAIS) -> Veredito:
    """``leituras``: iterável de (motor, texto), consumido só até bastar. Para assim que ``minimo``
    leituras dão o mesmo valor. Dois valores conhecidos diferentes: contraditório, sem desempate."""
    votos: dict[str, int] = {}
    motores: list[str] = []
    n, lidas = 0, 0
    for motor, texto in leituras:
        n += 1
        if motor not in motores:
            motores.append(motor)
        estado, v = valor(componente, texto)
        if estado != ILEGIVEL:
            lidas += 1
        if estado != UNICO:
            continue
        votos[v] = votos.get(v, 0) + 1
        if len(votos) > 1:
            return Veredito(CONTRADITORIO, None, n, tuple(motores))
        if votos[v] >= minimo:
            return Veredito(UNICO, v, n, tuple(motores))
    return Veredito(DESCONHECIDO if lidas else ILEGIVEL, None, n, tuple(motores))


# --- motores ----------------------------------------------------------------------------------

class Tesseract:
    """Duas leituras do mesmo recorte: aparado na tinta (3x) e célula inteira (4x)."""
    nome = "tesseract"

    def ler(self, recorte):
        import cv2
        import pytesseract

        from remoteapp_ocr import _tesseract_lang
        from tesseract_paths import configure_pytesseract

        configure_pytesseract()
        lang, config = _tesseract_lang(), "--psm 7 -c user_defined_dpi=300"
        aparado = preparar(recorte)
        if aparado is None:
            return
        yield pytesseract.image_to_string(aparado, lang=lang, config=config)
        cinza = cv2.cvtColor(normalizar(recorte), cv2.COLOR_BGR2GRAY)
        cinza = cv2.resize(cinza, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        cinza = cv2.normalize(cinza, None, 0, 255, cv2.NORM_MINMAX)
        cinza = cv2.copyMakeBorder(cinza, 12, 12, 16, 16, cv2.BORDER_REPLICATE)
        yield pytesseract.image_to_string(cinza, lang=lang, config=config)


class Paddle:
    """Segundo motor, opcional, mantido em memória. Só existe se ``SIAA_VISAO_PADDLE`` apontar para a
    pasta dos modelos (nada é baixado). Sem ele, a camada segue só com o Tesseract e recusa na dúvida."""
    nome = "paddle"
    _modelo = None
    _indisponivel = False

    def ler(self, recorte):
        pasta = os.environ.get("SIAA_VISAO_PADDLE", "").strip()
        if not pasta or Paddle._indisponivel:
            return
        aparado = preparar(recorte)
        if aparado is None:
            return
        if Paddle._modelo is None:
            try:
                from paddleocr import TextRecognition

                Paddle._modelo = TextRecognition(model_name="latin_PP-OCRv5_mobile_rec", model_dir=pasta,
                                                 enable_mkldnn=True, cpu_threads=1)
            except Exception:  # noqa: BLE001 - motor opcional: sem ele, a leitura continua estrita
                Paddle._indisponivel = True
                return
        # Duas preparações do mesmo recorte. Na base (446 células críticas): nenhum valor trocado, e o
        # nome com ponto, que o Tesseract lê com vírgula (",jsf") e a regra de nome exato recusa.
        yield Paddle._modelo.predict(aparado)[0]["rec_text"]
        yield Paddle._modelo.predict(normalizar(recorte))[0]["rec_text"]


MOTORES = (Paddle(), Tesseract())


@dataclass
class Leitor:
    """Leituras de UMA captura. O reaproveitamento nunca passa para outra captura."""
    bgr: object
    motores: tuple = MOTORES
    _feitas: dict = field(default_factory=dict)
    celulas: int = 0
    leituras: int = 0
    com_segundo_motor: int = 0

    def celula(self, componente: str, caixa: tuple[int, int, int, int]) -> Veredito:
        chave = (componente, caixa)
        if chave not in self._feitas:
            x0, y0, x1, y1 = (max(0, int(v)) for v in caixa)
            recorte = self.bgr[y0:y1, x0:x1]
            if recorte.size == 0:
                v = Veredito(ILEGIVEL)
            else:
                v = decidir(componente, ((m.nome, t) for m in self.motores for t in m.ler(recorte)))
            self._feitas[chave] = v
            self.celulas += 1
            self.leituras += v.leituras
            self.com_segundo_motor += len(v.motores) > 1
        return self._feitas[chave]


# --- Rede -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LinhaVisual:
    y: float
    x_nome: float
    nome: Veredito
    status: Veredito
    tipo: Veredito
    selecionada: bool


@dataclass(frozen=True)
class RedeVisual:
    linhas: tuple[LinhaVisual, ...]
    colunas: dict
    leitor: Leitor


def ler_rede(bgr, *, regiao=None, motores=MOTORES) -> RedeVisual | None:
    """Lista da Rede pelo desenho da tabela. ``None``: estrutura ou cabeçalho não confirmados (inclui a
    lista vazia, que continua só com a leitura atual)."""
    h, w = bgr.shape[:2]
    tabela = geo.tabela_da_rede(bgr, regiao or (int(w * 0.5), 60, w - 2, h - 2))
    if tabela is None or not tabela.linhas:
        return None
    leitor = Leitor(bgr, motores)
    colunas: dict[str, int] = {}
    for i, (a, b) in enumerate(tabela.colunas()):
        if {"nome", "status", "tipo"} <= set(colunas):
            break
        v = leitor.celula("rede_cabecalho", (a, tabela.topo + 1, b, tabela.base_cabecalho - 1))
        if v.estado == CONTRADITORIO:
            return None
        if v.estado == UNICO:
            if v.valor in colunas:
                return None
            colunas[v.valor] = i
    if colunas.get("nome") != 0 or not {"status", "tipo"} <= set(colunas):
        return None
    linhas = []
    for i, (topo, base) in enumerate(tabela.linhas):
        nx0, ny0, nx1, ny1 = tabela.celula(i, 0)
        linhas.append(LinhaVisual(
            y=(topo + base) / 2,
            x_nome=nx0 + geo.ICONE_PX + 30,
            # +1: mesma caixa da base; 2 px antes, a borda do ícone entra e vira "I" ou "|".
            nome=leitor.celula("rede_nome", (nx0 + geo.ICONE_PX + 1, ny0, nx1, ny1)),
            status=leitor.celula("rede_status", tabela.celula(i, colunas["status"])),
            tipo=leitor.celula("rede_tipo", tabela.celula(i, colunas["tipo"])),
            selecionada=tabela.selecionadas[i],
        ))
    return RedeVisual(tuple(linhas), colunas, leitor)


def leitura_da_rede(rede: RedeVisual | None, spec: dict):
    """Converte para a ``LeituraLista`` que ``avaliar_requisicoes_buscar`` já avalia. As regras de
    aceitação (nome, tipo, 200, quantidade) continuam todas lá; nenhuma é repetida nem afrouxada."""
    from canvas_remote import rede_limpa as rl

    if rede is None:
        return None
    modulo, tipo = spec["modulo"], rl._regra(spec)[1]
    ls = rede.linhas
    contra = tuple(l.y for l in ls if CONTRADITORIO in (l.nome.estado, l.status.estado, l.tipo.estado))
    return rl.LeituraLista(
        textos=(),
        modulo=tuple(l.y for l in ls),
        ok_200=tuple(l.y for l in ls if l.status.valor == "200"),
        exato=tuple(l.y for l in ls if l.nome.valor == modulo),
        documento=tuple(l.y for l in ls if l.tipo.valor == tipo),
        cabecalho=True,
        redirecionado=tuple(l.y for l in ls if re.fullmatch(r"3\d\d", l.status.valor or "")),
        contraditorio=contra,
        concretos=tuple((l.y, l.status.valor or "", l.tipo.valor or "") for l in ls),
        alvo_x=ls[0].x_nome if ls else None,
    )


def conferir(atual, nova):
    """Leitura nova conferida com o que a atual leu de concreto na MESMA captura. Status ou Tipo
    conhecidos e diferentes na mesma linha, ou a atual vendo mais linhas, tornam a linha contraditória."""
    from canvas_remote import rede_limpa as rl

    if atual is None or nova is None:
        return nova
    contra = set(nova.contraditorio) | {y for y in nova.modulo if rl._perto(atual.contraditorio, y)}
    for y, status, tipo in nova.concretos:
        for ya, sa, ta in atual.concretos:
            if abs(y - ya) > rl.TOL_LINHA:
                continue
            if (sa and status and sa != status) or (ta and tipo and ta != tipo):
                contra.add(y)
    if len(atual.modulo) > len(nova.modulo):
        contra.update(nova.modulo)
    if contra == set(nova.contraditorio):
        return nova
    return replace(nova, contraditorio=tuple(sorted(contra)))


def resumo(rede: RedeVisual | None, segundos: float) -> str:
    if rede is None:
        return f"estrutura=nao dur={segundos:.1f}s"
    e = [l for l in rede.linhas]
    conta = {n: sum(getattr(l, n).estado == UNICO for l in e) for n in ("nome", "status", "tipo")}
    return (f"estrutura=sim linhas={len(e)} selecionadas={sum(l.selecionada for l in e)} "
            + " ".join(f"{n}={v}/{len(e)}" for n, v in conta.items())
            + f" celulas={rede.leitor.celulas} leituras={rede.leitor.leituras}"
            + f" segundo_motor={rede.leitor.com_segundo_motor} dur={segundos:.1f}s")


def ler_lista(view, spec: dict, atual, registrar=None, *, modo_atual: str | None = None, motores=MOTORES):
    """Ponto de integração da Rede. ``atual``: função sem argumentos com a leitura do #103."""
    from canvas_remote import rede_limpa as rl

    m = modo() if modo_atual is None else modo_atual
    if not m or spec.get("modulo") not in rl.QUANTIDADES_BUSCAR:
        return atual()

    def avaliar(leitura):
        return rl.avaliar_requisicoes_buscar(leitura, spec)[1]

    def nova():
        t = time.perf_counter()
        try:
            rede = ler_rede(view.bgr, motores=motores)
            leitura, nota = leitura_da_rede(rede, spec), resumo(rede, time.perf_counter() - t)
            if rede is not None and any(l.selecionada for l in rede.linhas):
                # Texto selecionado: a desseleção do #103 vem antes. Não há prova de que copiar a
                # requisição com o texto selecionado funcione igual.
                leitura, nota = None, nota + " texto_selecionado=sim"
        except Exception as exc:  # noqa: BLE001 - a camada nova nunca derruba a leitura atual
            leitura, nota = None, f"erro={type(exc).__name__}"
        return leitura, nota

    def nota(texto):
        if registrar is not None:
            registrar(f"visao modo={m} modulo={spec['modulo']} {texto}")

    if m == "primaria":
        lida, texto = nova()
        if lida is not None and avaliar(lida) == "ok":
            nota(f"nova=ok usada=nova {texto}")
            return lida
        a = atual()
        # A atual aceitou e a nova leu algo concreto diferente: contradição, não desempate.
        if a is not None and avaliar(a) == "ok":
            final = conferir(lida, a) if lida is not None else a
        else:
            final = a if lida is None else conferir(a, lida)
        nota(f"nova={avaliar(lida)} atual={avaliar(a)} usada=conferida final={avaliar(final)} {texto}")
        return final
    a = atual()
    antes = avaliar(a)
    if m == "apoio" and antes not in RECUSAS_REVISTAS:
        return a
    lida, texto = nova()
    conferida = conferir(a, lida)
    if m == "sombra":
        nota(f"atual={antes} nova={avaliar(conferida)} usada=atual {texto}")
        return a
    usada = conferida is not None
    nota(f"atual={antes} nova={avaliar(conferida)} usada={'nova' if usada else 'atual'} {texto}")
    return conferida if usada else a


# --- menu -------------------------------------------------------------------------------------

def leitor_do_menu(*, modo_atual: str | None = None, motores=MOTORES):
    """Leitor de rótulo para ``menu_arvore.arvore``, ou ``None`` (leitura atual) fora de apoio/primaria.

    A leitura atual acertou todos os itens da base (274 de 274): ela continua primeiro. A nova só entra
    num rótulo que a atual não reconheceu, com duas leituras iguais a um item conhecido. Folha destacada
    que a atual devolveu vazia fica vazia: ali o vazio também significa contradição."""
    m = modo() if modo_atual is None else modo_atual
    if m not in ("apoio", "primaria"):
        return None
    from canvas_remote import menu_arvore as ma

    def ler(bgr, item, x_fim, shot_w, shot_h, conhecidos=()):
        texto, ponto = ma.ler_rotulo_tesseract(bgr, item, x_fim, shot_w, shot_h, conhecidos)
        if letras(texto or "") in MENU:
            return texto, ponto
        if item.nivel == 2 and item.selecionado and texto is None:
            return texto, ponto
        caixa = (item.texto_x0, max(0, item.topo - 1), x_fim, min(shot_h, item.base + 2))
        v = Leitor(bgr, motores).celula("menu_item", caixa)
        if v.estado == CONTRADITORIO:
            return None, None
        if v.estado != UNICO:
            return texto, ponto
        # Posição pela geometria da linha; texto canônico, com os espaços que a decisão espera.
        return _ROTULOS[v.valor], (ponto or (min(item.texto_x0 + 20.0, x_fim - 2.0), item.cy))

    return ler


_ROTULOS = {letras(r): r for r in (
    "academico", "administrativo", "central atendimento ao aluno", "financeiro", "vestibular", "consultas",
    "relatorios", "rotinas eventuais", "contratos descontos", "gestao de repasse dos polos", "cadastros",
    "rotinas diarias", "campanha descontos", "consulta academica", "consulta alunos - caf",
    "consulta de candidatos por cpf", "acesso ao novo portal do aluno suporte",
    "consulta envio de dados para o campus v", "consulta titulos pendentes por cpf",
)}
