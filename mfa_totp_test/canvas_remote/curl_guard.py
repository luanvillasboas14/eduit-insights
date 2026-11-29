"""Confere a URL e o nome do cookie no cURL, sem executar o comando."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

HOST = "siaa.cruzeirodosul.edu.br"
EXACT_PATHS = {
    "academico": (
        "/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf"
    ),
    "financeiro": "/siaa_financeiro/secure/fin/wteseve02/consultaTesouraria.jsf",
    # GET de abertura da Consulta de Candidatos por CPF (sem corpo).
    "inscricoes": "/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf",
}

_HEADER_ARG = re.compile(
    r"(?:-H|--header|-e|--referer)\s+(?:'[^']*'|\"[^\"]*\"|\S+)",
    re.IGNORECASE | re.DOTALL,
)
_URL = re.compile(r"https?://[^\s'\"\\]+")
_COOKIE_HEADER = re.compile(
    r"(?:-H|--header)\s+(['\"])cookie:\s*(.*?)\1",
    re.IGNORECASE | re.DOTALL,
)
_COOKIE_FLAG = re.compile(
    r"(?:-b|--cookie)\s+(['\"])(.*?)\1",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class CurlVerdict:
    ok: bool
    reason: str
    cookie_name_ok: bool
    url: str | None


def request_url(raw: str) -> str | None:
    """URL posicional ou --url. Headers, inclusive Referer, ficam de fora."""
    stripped = _HEADER_ARG.sub(" ", raw or "")
    match = _URL.search(stripped)
    if match is None:
        return None
    return match.group(0).rstrip("\\")


def cookie_names(raw: str) -> list[str]:
    texts = [match.group(2) for match in _COOKIE_HEADER.finditer(raw or "")]
    texts.extend(match.group(2) for match in _COOKIE_FLAG.finditer(raw or ""))
    names: list[str] = []
    for text in texts:
        for part in text.split(";"):
            if "=" not in part:
                continue
            name = part.split("=", 1)[0].strip()
            if name:
                names.append(name)
    return names


def assess_curl(raw: str, module: str) -> CurlVerdict:
    names = cookie_names(raw)
    cookie_ok = "JSESSIONID" in names
    url = request_url(raw)
    if not url:
        return CurlVerdict(False, "url_ausente", cookie_ok, None)
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        return CurlVerdict(False, "url_nao_https", cookie_ok, url)
    if parsed.hostname != HOST:
        return CurlVerdict(False, "host_incorreto", cookie_ok, url)
    expected = EXACT_PATHS.get(module)
    if expected is None or parsed.path != expected:
        return CurlVerdict(False, "path_incorreto", cookie_ok, url)
    if not cookie_ok:
        return CurlVerdict(False, "jsessionid_ausente", False, url)
    return CurlVerdict(True, "ok", True, url)
