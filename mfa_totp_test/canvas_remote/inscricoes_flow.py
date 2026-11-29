"""Inscrições (Consulta de Candidatos por CPF) na coleta do executor.

A requisição usada é o **GET de abertura** de ``wsvcon01.jsf`` (Vestibular → Consultas →
Consulta De Candidatos Por Cpf), sem CPF: o corpo é vazio, não há ViewState nem dado de pessoa.
Prova de 29/11/2026: a abertura gera ``index.jsp?token=…`` (302) e ``wsvcon01.jsf`` (200,
documento); depois de aberto, o portal reaproveita o quadro, então uma requisição nova exige
recarregar o portal antes de abrir o item.

Validação: a mesma da API (``src.session_jsf``): GET da página, formulário identificado com
ViewState e um ping AJAX ``execute=@none``. HTTP 200 sozinho não autentica.

Publicação: ``POST /session/inscricoes`` (o Salvar manual da API) com um cURL mínimo montado
aqui, só com a URL exata e o cabeçalho Cookie normalizado como a API normaliza. Nada daqui
imprime ou grava valores de cookie, ViewState ou cURL.
"""
from __future__ import annotations

import re

MODULO = "inscricoes"
HOST = "siaa.cruzeirodosul.edu.br"
CAMINHO = "/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf"
URL = f"https://{HOST}{CAMINHO}"

SPEC = {
    "modulo": MODULO,
    "menu": re.compile(r"\bvestibular\b"),
    "child": re.compile(r"consulta de candidatos"),
    "filtro": "wsvcon01.jsf",
    "nome": re.compile(r"wsvcon01"),
    "needles": ("/siaa_vestibular/", "wsvcon01.jsf"),
    "url_parts": ("siaa_vestibular", "wsvcon01"),
}

_NOME_COOKIE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]{1,128}$")
_VALOR_COOKIE = re.compile(r"^[\x21-\x3a\x3c-\x7e]*$")
COOKIE_MAXIMO = 16 * 1024


def normalizar_cookie(bruto: str) -> str:
    """Mesma normalização de ``sessao_inscricoes._normalizar_cookie`` (API): pares válidos,
    nome repetido fica com a primeira ocorrência, ``"; "`` entre pares. Vazio se inválido."""
    vistos: dict[str, str] = {}
    for parte in (bruto or "").split(";"):
        parte = parte.strip()
        if not parte:
            continue
        nome, sep, valor = parte.partition("=")
        nome, valor = nome.strip(), valor.strip()
        if not sep or not _NOME_COOKIE.match(nome) or not _VALOR_COOKIE.match(valor):
            return ""
        vistos.setdefault(nome, valor)
    if not vistos.get("JSESSIONID"):
        return ""
    header = "; ".join(f"{n}={v}" for n, v in vistos.items())
    return header if len(header) <= COOKIE_MAXIMO else ""


def curl_minimo(header: str) -> str:
    """cURL (bash) que a API aceita no Salvar: URL exata + Cookie. Vazio se não for seguro citar."""
    if not header or "'" in header or "\\" in header or "\n" in header or "\r" in header:
        return ""
    return f"curl '{URL}' -H 'Cookie: {header}'"


def _resultado(cookie: bool, http, classe: str, autenticado: bool, **extra) -> dict[str, str]:
    item = {
        "modulo": MODULO,
        "cookie": "sim" if cookie else "nao",
        "http": str(http) if http is not None else "-",
        "classe": classe,
        "autenticado": "sim" if autenticado else "nao",
    }
    item.update({k: str(v) for k, v in extra.items()})
    return item


def validar(header: str, *, sessao=None) -> dict[str, str]:
    """GET da página + ping JSF com o cookie em memória. Não grava nada. ``sessao`` injetável."""
    import requests

    from src import session_jsf as jsf
    from src.session_keepalive import _seed_jar
    from src.siaa_http_client import BROWSER_BASE_HEADERS, GET_EXTRA_HEADERS, _ajax_headers

    if not header:
        return _resultado(False, None, "cookie_invalido", False)
    if sessao is None:
        sessao = requests.Session()
        sessao.headers.update(BROWSER_BASE_HEADERS)
        _seed_jar(sessao, header)
    try:
        resp = sessao.get(URL, headers={**GET_EXTRA_HEADERS}, timeout=60, allow_redirects=False)
    except requests.RequestException:
        return _resultado(True, 0, "indisponivel_siaa", False, etapa="get_inicial")
    status = int(getattr(resp, "status_code", 0) or 0)
    texto = resp.text or ""
    baixo = texto.lower()
    if 300 <= status < 400:
        destino = (resp.headers.get("Location") or resp.headers.get("location") or "").lower()
        expirada = any(m in destino for m in ("login", "my.policy", "access_denied", "logon"))
        return _resultado(True, status, "sessao_expirada" if expirada else "inconclusivo", False, etapa="get_inicial")
    if status >= 500 or status == 0:
        return _resultado(True, status, "indisponivel_siaa", False, etapa="get_inicial")
    if status != 200:
        return _resultado(True, status, "inconclusivo", False, etapa="get_inicial")
    if jsf._tem_login(baixo):
        return _resultado(True, status, "sessao_expirada", False, etapa="get_inicial")
    visao, motivo = jsf.extrair_visao(MODULO, texto, URL)
    if visao is None:
        return _resultado(True, status, "inconclusivo", False, etapa="formulario", motivo=motivo)
    try:
        ping = sessao.post(
            visao.action,
            data=jsf.corpo_do_ping(visao),
            headers={**_ajax_headers(), "Referer": visao.referer},
            timeout=jsf.TIMEOUT_PING,
            allow_redirects=False,
        )
    except requests.RequestException:
        return _resultado(True, 0, "indisponivel_siaa", False, etapa="ping")
    res = jsf.classificar_ping(int(getattr(ping, "status_code", 0) or 0), dict(ping.headers), ping.text or "")
    return _resultado(True, res.status, res.classe, res.classe == jsf.DISPONIVEL, etapa="ping",
                      motivo=res.motivo, formulario=visao.form_id)


def linha_consulta(item: dict[str, str]) -> str:
    """Evidência da consulta (o ping JSF): mesma forma das linhas ``<mod> consulta …``."""
    login = "nao" if item.get("classe") not in ("sessao_expirada",) else "sim"
    return (f"consulta buscar_wsvcon01 jsf={item.get('motivo', '-')} http={item.get('http')} "
            f"login={login} formulario={item.get('formulario', '-')}")
