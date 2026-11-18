"""Módulo "Consulta de inscrições": cURL colado no painel -> header Cookie da sessão.

O cURL é tratado como DADO: é tokenizado aqui (sintaxe bash do "Copy as cURL
(bash)" do navegador) e nunca chega a um shell. Dele só sai o header Cookie,
depois de conferir que a requisição é HTTPS para a única página permitida.
Método, corpo (a busca original tem CPF), demais headers e a própria URL são
descartados: nada disso é devolvido, registrado ou gravado.

``testar_sessao`` faz o GET da página e um ping AJAX ``execute=@none`` com o
cookie colado, sem gravar nada (nem cookie, nem visão, nem disponibilidade).
Nunca devolve valores de cookie ou ViewState.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

MODULO = "inscricoes"
HOST = "siaa.cruzeirodosul.edu.br"
CAMINHO = "/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf"
URL = f"https://{HOST}{CAMINHO}"

TAMANHO_MAXIMO = 256 * 1024
COOKIE_MAXIMO = 16 * 1024

# Opções do curl que recebem argumento (o argumento é ignorado, exceto URL e cookie).
_COM_ARGUMENTO = {
    "-H", "--header", "-b", "--cookie", "-X", "--request",
    "-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode",
    "-F", "--form", "--form-string", "-A", "--user-agent", "-e", "--referer", "--url",
    "-m", "--max-time", "--connect-timeout",
}
# Opções sem argumento que os navegadores costumam emitir.
_SEM_ARGUMENTO = {
    "--compressed", "-k", "--insecure", "-s", "--silent", "-S", "--show-error",
    "-L", "--location", "-i", "--include", "-v", "--verbose", "-g", "--globoff",
    "--http1.1", "--http2", "-G", "--get",
}

_NOME_COOKIE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]{1,128}$")
# ASCII visível, sem ``;`` (valor fora disso não é enviável por HTTP e quebraria o ping).
_VALOR_COOKIE = re.compile(r"^[\x21-\x3a\x3c-\x7e]*$")
_JSESSIONID_PATH = re.compile(r";jsessionid=[^?#/]*", re.IGNORECASE)

MENSAGENS = {
    "vazio": "Cole o comando cURL copiado do navegador.",
    "grande_demais": "O texto colado é grande demais para um cURL.",
    "nao_e_curl": 'O texto não é um comando cURL (use "Copy as cURL (bash)").',
    "formato_cmd": 'Formato do Windows (cmd/PowerShell) não é aceito; use "Copy as cURL (bash)".',
    "aspas_abertas": "O cURL está incompleto (aspas sem fechar).",
    "opcao_nao_suportada": "O cURL tem uma opção não suportada.",
    "opcao_sem_argumento": "O cURL termina numa opção sem valor.",
    "sem_url": "O cURL não tem endereço.",
    "varias_urls": "O cURL tem mais de um endereço.",
    "destino_recusado": "O endereço não é a página de Consulta de inscrições do SIAA (HTTPS).",
    "sem_cookie": "O cURL não traz cookies de sessão.",
    "cookie_arquivo": "O cURL lê cookies de um arquivo; copie o cURL do navegador.",
    "cookie_ambiguo": "O cURL traz cookies em -b e em -H com valores diferentes.",
    "cookie_invalido": "Os cookies do cURL têm formato inválido.",
    "sem_jsessionid": "Os cookies do cURL não têm JSESSIONID.",
}


class CurlRecusado(ValueError):
    """Entrada recusada. ``codigo`` é estável; a mensagem não repete a entrada."""

    def __init__(self, codigo: str) -> None:
        super().__init__(MENSAGENS.get(codigo, "cURL recusado."))
        self.codigo = codigo


@dataclass(frozen=True)
class CurlSessao:
    """Só o que a sessão precisa. ``repr`` não mostra valores."""

    cookie_header: str

    def __repr__(self) -> str:  # pragma: no cover - proteção de log
        return f"CurlSessao(cookie=<{len(self.cookie_header)} chars>)"


# ---------------------------------------------------------------------------
# Tokenização bash (sem shell)
# ---------------------------------------------------------------------------

_ESCAPES_ANSI = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"', "a": "\a",
                 "b": "\b", "e": "\x1b", "f": "\f", "v": "\v", "?": "?"}


def _ansi_c(texto: str, i: int) -> tuple[str, int]:
    """Conteúdo de $'...' a partir de ``i`` (logo após a aspa). Devolve (valor, índice após a aspa)."""
    saida = []
    while i < len(texto):
        c = texto[i]
        if c == "'":
            return "".join(saida), i + 1
        if c == "\\" and i + 1 < len(texto):
            n = texto[i + 1]
            if n in _ESCAPES_ANSI:
                saida.append(_ESCAPES_ANSI[n])
                i += 2
                continue
            if n == "x":
                m = re.match(r"[0-9A-Fa-f]{1,2}", texto[i + 2:])
                if m:
                    saida.append(chr(int(m.group(0), 16)))
                    i += 2 + len(m.group(0))
                    continue
            if n == "u":
                m = re.match(r"[0-9A-Fa-f]{1,4}", texto[i + 2:])
                if m:
                    saida.append(chr(int(m.group(0), 16)))
                    i += 2 + len(m.group(0))
                    continue
            saida.append("\\" + n)
            i += 2
            continue
        saida.append(c)
        i += 1
    raise CurlRecusado("aspas_abertas")


def tokenizar(texto: str) -> list[str]:
    """Palavras de uma linha de comando bash: aspas simples, duplas, $'...' e barra."""
    texto = re.sub(r"\\\r?\n", " ", texto)  # continuação de linha
    tokens: list[str] = []
    atual: list[str] = []
    em_palavra = False
    i = 0
    while i < len(texto):
        c = texto[i]
        if c in " \t\r\n":
            if em_palavra:
                tokens.append("".join(atual))
                atual, em_palavra = [], False
            i += 1
            continue
        em_palavra = True
        if c == "'":
            fim = texto.find("'", i + 1)
            if fim < 0:
                raise CurlRecusado("aspas_abertas")
            atual.append(texto[i + 1:fim])
            i = fim + 1
        elif c == "$" and i + 1 < len(texto) and texto[i + 1] == "'":
            valor, i = _ansi_c(texto, i + 2)
            atual.append(valor)
        elif c == '"':
            i += 1
            while True:
                if i >= len(texto):
                    raise CurlRecusado("aspas_abertas")
                d = texto[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < len(texto) and texto[i + 1] in '"\\$`':
                    atual.append(texto[i + 1])
                    i += 2
                    continue
                atual.append(d)
                i += 1
        elif c == "\\" and i + 1 < len(texto):
            atual.append(texto[i + 1])
            i += 2
        else:
            atual.append(c)
            i += 1
    if em_palavra:
        tokens.append("".join(atual))
    return tokens


# ---------------------------------------------------------------------------
# Validação
# ---------------------------------------------------------------------------

def destino_permitido(url: str) -> bool:
    """HTTPS, host exato, sem credenciais, porta 443 e caminho exato da página."""
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError:
        return False
    if partes.scheme != "https" or (partes.hostname or "").lower() != HOST:
        return False
    if partes.username or partes.password or porta not in (None, 443):
        return False
    caminho = _JSESSIONID_PATH.sub("", partes.path)
    return caminho == CAMINHO


def _pares_cookie(bruto: str) -> list[tuple[str, str]]:
    pares = []
    for parte in bruto.split(";"):
        parte = parte.strip()
        if not parte:
            continue
        nome, sep, valor = parte.partition("=")
        nome, valor = nome.strip(), valor.strip()
        if not sep or not _NOME_COOKIE.match(nome) or not _VALOR_COOKIE.match(valor):
            raise CurlRecusado("cookie_invalido")
        pares.append((nome, valor))
    return pares


def _normalizar_cookie(bruto: str) -> str:
    pares = _pares_cookie(bruto)
    vistos: dict[str, str] = {}
    for nome, valor in pares:
        # Regra de parsing: nome repetido fica com a PRIMEIRA ocorrência e as demais são
        # descartadas. O header não diz o caminho de cada cookie, então isto não comprova qual
        # valor o SIAA usa; quem confirma é o Testar. Se a validação falhar, nada tenta os
        # outros valores: o operador copia um cURL novo.
        vistos.setdefault(nome, valor)
    if not vistos.get("JSESSIONID"):
        raise CurlRecusado("sem_jsessionid")
    header = "; ".join(f"{n}={v}" for n, v in vistos.items())
    if len(header) > COOKIE_MAXIMO:
        raise CurlRecusado("cookie_invalido")
    return header


def interpretar_curl(texto) -> CurlSessao:
    """cURL (bash) -> cookie da sessão. Levanta ``CurlRecusado`` com código estável."""
    if not isinstance(texto, str) or not texto.strip():
        raise CurlRecusado("vazio")
    if len(texto) > TAMANHO_MAXIMO:
        raise CurlRecusado("grande_demais")
    if re.search(r'\^"|\^\s*\r?\n|`\r?\n', texto):
        raise CurlRecusado("formato_cmd")
    tokens = tokenizar(texto.strip())
    if not tokens or tokens[0].lower() not in ("curl", "curl.exe"):
        raise CurlRecusado("nao_e_curl")

    urls: list[str] = []
    cookies_b: list[str] = []
    cookies_h: list[str] = []
    i = 1
    while i < len(tokens):
        t = tokens[i]
        opcao, valor_junto = t, None
        if t.startswith("--") and "=" in t:
            opcao, _, valor_junto = t.partition("=")
        if opcao in _COM_ARGUMENTO:
            if valor_junto is None:
                if i + 1 >= len(tokens):
                    raise CurlRecusado("opcao_sem_argumento")
                valor = tokens[i + 1]
                i += 2
            else:
                valor = valor_junto
                i += 1
            if opcao == "--url":
                urls.append(valor)
            elif opcao in ("-b", "--cookie"):
                if "=" not in valor:
                    raise CurlRecusado("cookie_arquivo")
                cookies_b.append(valor)
            elif opcao in ("-H", "--header"):
                nome, sep, conteudo = valor.partition(":")
                if sep and nome.strip().lower() == "cookie":
                    cookies_h.append(conteudo)
            continue
        if t in _SEM_ARGUMENTO:
            i += 1
            continue
        if t.startswith("-") and t != "-":
            raise CurlRecusado("opcao_nao_suportada")
        urls.append(t)
        i += 1

    if not urls:
        raise CurlRecusado("sem_url")
    if len(urls) > 1:
        raise CurlRecusado("varias_urls")
    if not destino_permitido(urls[0].strip()):
        raise CurlRecusado("destino_recusado")
    if not cookies_b and not cookies_h:
        raise CurlRecusado("sem_cookie")
    if cookies_b and cookies_h and _normalizar_cookie("; ".join(cookies_b)) != _normalizar_cookie("; ".join(cookies_h)):
        raise CurlRecusado("cookie_ambiguo")
    return CurlSessao(cookie_header=_normalizar_cookie("; ".join(cookies_b or cookies_h)))


# ---------------------------------------------------------------------------
# Teste sem gravação
# ---------------------------------------------------------------------------

def _resultado(alive: bool, classe: str, status, etapa: str, motivo: str, **extra) -> dict:
    corpo = {"module": MODULO, "alive": alive, "status": status, "classe": classe,
             "etapa": etapa, "motivo": motivo}
    corpo.update(extra)
    return corpo


def testar_sessao(cookie_header: str, *, sessao=None) -> dict:
    """GET da página + ping ``execute=@none`` com o cookie colado. Não grava nada.

    ``sessao`` (injetável nos testes) precisa de ``get``/``post`` como em
    ``requests.Session``; o padrão é uma sessão isolada semeada com o cookie.
    """
    import requests

    from src import session_jsf as jsf
    from src.session_keepalive import _seed_jar
    from src.session_situacao import situacao_operacional
    from src.siaa_http_client import BROWSER_BASE_HEADERS, GET_EXTRA_HEADERS, _ajax_headers

    if sessao is None:
        sessao = requests.Session()
        sessao.headers.update(BROWSER_BASE_HEADERS)
        _seed_jar(sessao, cookie_header)
    try:
        resp = sessao.get(URL, headers={**GET_EXTRA_HEADERS}, timeout=60, allow_redirects=False)
    except requests.RequestException:
        return _resultado(False, "indisponivel_siaa", 0, "get_inicial", "rede")
    status = resp.status_code
    classe = situacao_operacional(status, dict(resp.headers), resp.text, module=MODULO)
    if classe != "disponivel":
        return _resultado(False, classe, status, "get_inicial", classe)

    visao, motivo = jsf.extrair_visao(MODULO, resp.text, URL)
    if visao is None:
        return _resultado(False, "inconclusivo", status, "formulario", motivo,
                          formularios_encontrados=jsf.ids_de_formulario(resp.text))
    try:
        ping = sessao.post(
            visao.action,
            data=jsf.corpo_do_ping(visao),
            headers={**_ajax_headers(), "Referer": visao.referer},
            timeout=jsf.TIMEOUT_PING,
            allow_redirects=False,
        )
    except requests.Timeout:
        return _resultado(False, "indisponivel_siaa", 0, "ping", "timeout", formulario=visao.form_id)
    except requests.RequestException:
        return _resultado(False, "indisponivel_siaa", 0, "ping", "rede", formulario=visao.form_id)
    res = jsf.classificar_ping(ping.status_code, dict(ping.headers), ping.text)
    return _resultado(res.classe == jsf.DISPONIVEL, res.classe, res.status, "ping", res.motivo,
                      formulario=visao.form_id)
