"""Diagnóstico de cURL/cookie SIAA (read-only, não grava cookies/)."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from src.session_keepalive import _DEAD_KEYWORDS, _MODULE_URLS, _seed_jar
from src.session_service import extract_cookie_header
from src.siaa_http_client import BROWSER_BASE_HEADERS, GET_EXTRA_HEADERS

_CURL_URL_RE = re.compile(
    r"(?:--url|-\s*url)\s+([\"'])(?P<url>https?://[^\"']+)\1",
    re.IGNORECASE,
)
_CURL_BARE_URL_RE = re.compile(
    r"curl\s+(?:[^'\"\\]|\\.)*?(?:'(?P<u1>https?://[^']+)'|\"(?P<u2>https?://[^\"]+)\")",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class CurlParseAudit:
    cookie_header_len: int
    cookie_names: tuple[str, ...]
    has_jsessionid: bool
    jsessionid_count: int
    parse_error: str | None
    curl_urls: tuple[str, ...]
    url_module_hint: str | None
    probe_url_for_module: str | None
    url_matches_module: bool | None


def extract_curl_urls(raw: str) -> list[str]:
    urls: list[str] = []
    for m in _CURL_URL_RE.finditer(raw):
        urls.append(m.group("url"))
    if not urls:
        m = _CURL_BARE_URL_RE.search(raw)
        if m:
            urls.append(m.group("u1") or m.group("u2") or "")
    return [u for u in urls if u.startswith("http")]


def _module_hint_from_url(url: str) -> str | None:
    path = (urlparse(url).path or "").lower()
    if "/siaa_academico/" in path:
        return "academico"
    if "/siaa_financeiro/" in path:
        return "financeiro"
    return None


def audit_curl_blob(raw: str, module: str | None = None) -> CurlParseAudit:
    cookie = extract_cookie_header(raw)
    parse_error = None
    if not cookie:
        parse_error = "extract_cookie_header nao encontrou JSESSIONID (ver -H Cookie, -b ou header cru)"

    names: list[str] = []
    js_count = 0
    for part in cookie.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, _val = part.partition("=")
        name = name.strip()
        if name:
            names.append(name)
        if name.upper() == "JSESSIONID":
            js_count += 1

    curl_urls = tuple(extract_curl_urls(raw))
    hints = [_module_hint_from_url(u) for u in curl_urls]
    url_hint = next((h for h in hints if h), None)
    probe_url = _MODULE_URLS.get(module) if module else None
    url_match: bool | None = None
    if module and url_hint:
        url_match = url_hint == module

    return CurlParseAudit(
        cookie_header_len=len(cookie),
        cookie_names=tuple(names),
        has_jsessionid=js_count > 0,
        jsessionid_count=js_count,
        parse_error=parse_error,
        curl_urls=curl_urls,
        url_module_hint=url_hint,
        probe_url_for_module=probe_url,
        url_matches_module=url_match,
    )


def _body_hints(body: str, limit: int = 4000) -> tuple[str, ...]:
    chunk = (body or "")[:limit].lower()
    keys = (
        "login",
        "authok",
        "access_denied",
        "access denied",
        "my.policy",
        "ssoid",
        "big-ip",
        "f5",
        "request rejected",
        "csrf",
        "viewstate",
        "javax.faces",
        "consultaacademico",
        "consultatesouraria",
        "erro",
        "forbidden",
    )
    return tuple(k for k in keys if k in chunk)


def classify_probe_response(
    status: int,
    headers: dict[str, str],
    body: str,
    *,
    module: str,
) -> str:
    """Classificacao conservadora — 403 nao implica automaticamente sessao expirada."""
    location = (headers.get("Location") or headers.get("location") or "").lower()
    hints = _body_hints(body)
    body_l = (body or "")[:4000].lower()

    if status in (200, 404):
        if any(k in location for k in _DEAD_KEYWORDS):
            return "redirect_login_no_location_header"
        if any(k in body_l for k in _DEAD_KEYWORDS):
            return "body_indica_login_ou_apm"
        if status == 404 and ("viewstate" in body_l or "javax.faces" in body_l):
            return "provavel_vivo_404_jsf"
        if status == 200 and ("viewstate" in body_l or "javax.faces" in body_l):
            return "provavel_vivo_200_jsf"
        if status == 200:
            return "http_200_sem_marcadores_jsf"
        return "http_404_sem_marcadores"

    if 300 <= status < 400:
        if any(k in location for k in _DEAD_KEYWORDS):
            return "redirect_sessao_expirada_ou_apm"
        return "redirect_outro"

    if status == 401:
        return "http_401_nao_autorizado"

    if status == 403:
        if "access denied" in body_l or "access_denied" in hints:
            return "http_403_access_denied"
        if "big-ip" in body_l or "f5" in body_l or "request rejected" in body_l:
            return "http_403_infra_ou_waf"
        return "http_403_inconclusivo"

    if status == 0:
        return "falha_rede"

    if 500 <= status <= 599:
        return "indisponivel_siaa"

    return f"http_{status}_outro"


_LOGIN_EXPLICITO = ("j_username", "j_password", "my.policy", "faca o login", "sessao expir")
_MANUTENCAO = ("em manutenção", "em manutencao", "under maintenance", "manutenção programada")
_SESSAO_CONFIRMADA = {"provavel_vivo_200_jsf", "provavel_vivo_404_jsf"}


def situacao_operacional(
    status: int,
    headers: dict[str, str] | None,
    body: str,
    *,
    module: str = "academico",
) -> str:
    """Sessão confirmada exige JSF. HTTP recebido sem essa prova fica inconclusivo."""
    if status == 0:
        return "indisponivel_siaa"
    classe = classify_probe_response(status, headers or {}, body or "", module=module)
    if classe in {"falha_rede", "indisponivel_siaa"} or classe.startswith("http_5"):
        return "indisponivel_siaa"
    if status == 403 or classe.startswith("http_403"):
        return "http_403"
    texto = f"{(headers or {}).get('Location', '')} {(headers or {}).get('location', '')} {body or ''}".lower()
    if any(marca in texto for marca in _LOGIN_EXPLICITO):
        return "sessao_expirada"
    if "access_denied" in texto or "access denied" in texto:
        return "http_403"
    if any(marca in texto for marca in _MANUTENCAO):
        return "inconclusivo"
    if classe in _SESSAO_CONFIRMADA:
        return "disponivel"
    return "inconclusivo"


def _sanitize_location(location: str) -> str:
    if not location:
        return ""
    if location.startswith("http"):
        p = urlparse(location)
        return f"{p.scheme}://{p.netloc}{p.path}"
    return location.split("?")[0].split("#")[0][:200]


def _curl_url_for_get(url: str) -> str:
    """URL do GET de leitura (sem fragmento; query preservada)."""
    p = urlparse(url.strip())
    if not p.scheme or not p.netloc:
        raise ValueError("URL do cURL invalida")
    base = f"{p.scheme}://{p.netloc}{p.path}"
    if p.query:
        return f"{base}?{p.query}"
    return base


def _url_path_key(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}{(p.path or '').lower()}"


def probe_readonly_url(
    url: str,
    cookie_header: str,
    *,
    module: str,
    label: str,
    allow_redirects: bool = False,
) -> dict[str, Any]:
    """GET read-only na URL capturada no cURL (nao POST de consulta)."""
    import requests

    get_url = _curl_url_for_get(url)
    session = requests.Session()
    session.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(session, cookie_header)

    try:
        resp = session.get(
            get_url,
            headers={**GET_EXTRA_HEADERS},
            timeout=60,
            allow_redirects=allow_redirects,
        )
    except requests.RequestException as exc:
        return {
            "label": label,
            "probe_url": _sanitize_location(get_url),
            "method": "GET",
            "status": 0,
            "classification": "falha_rede",
            "location": "",
            "body_hints": (),
            "error": type(exc).__name__,
        }

    hdrs = {k: v for k, v in resp.headers.items()}
    location = hdrs.get("Location") or hdrs.get("location") or ""
    classification = classify_probe_response(
        resp.status_code, hdrs, resp.text, module=module
    )
    return {
        "label": label,
        "probe_url": _sanitize_location(get_url),
        "method": "GET",
        "status": resp.status_code,
        "classification": classification,
        "location": _sanitize_location(location),
        "body_hints": _body_hints(resp.text),
    }


def probe_readonly(
    module: str,
    cookie_header: str,
    *,
    allow_redirects: bool = False,
) -> dict[str, Any]:
    """GET leve igual ao botao Testar (probe_cookie), com metadados extras. Nao grava arquivos."""
    import requests

    url = _MODULE_URLS.get(module)
    if not url:
        raise ValueError(f"modulo invalido: {module!r}")

    session = requests.Session()
    session.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(session, cookie_header)

    try:
        resp = session.get(
            url,
            headers={**GET_EXTRA_HEADERS},
            timeout=60,
            allow_redirects=allow_redirects,
        )
    except requests.RequestException as exc:
        return {
            "label": "GET_testar_producao",
            "module": module,
            "probe_url": _sanitize_location(url or ""),
            "method": "GET",
            "status": 0,
            "classification": "falha_rede",
            "error": type(exc).__name__,
            "location": "",
            "body_hints": (),
            "alive_legacy": False,
        }

    hdrs = {k: v for k, v in resp.headers.items()}
    location = hdrs.get("Location") or hdrs.get("location") or ""
    loc_safe = _sanitize_location(location)

    classification = classify_probe_response(resp.status_code, hdrs, resp.text, module=module)
    from src.session_keepalive import _is_dead

    legacy_dead = _is_dead(resp.status_code, hdrs, resp.text)

    return {
        "label": "GET_testar_producao",
        "module": module,
        "probe_url": _sanitize_location(url),
        "method": "GET",
        "allow_redirects": allow_redirects,
        "status": resp.status_code,
        "classification": classification,
        "location": loc_safe,
        "body_hints": _body_hints(resp.text),
        "alive_legacy": not legacy_dead,
    }


def compare_local_gets(
    module: str,
    raw_curl: str,
    cookie_header: str,
) -> tuple[CurlParseAudit, dict[str, Any], dict[str, Any] | None]:
    """Duas sondas GET read-only; segunda omitida se URL do cURL == URL do Testar (path)."""
    audit = audit_curl_blob(raw_curl, module=module)
    if not cookie_header:
        return audit, {}, None
    test_get = probe_readonly(module, cookie_header, allow_redirects=False)
    curl_get: dict[str, Any] | None = None
    curl_urls = list(audit.curl_urls)
    if curl_urls:
        captured = curl_urls[0]
        test_url = _MODULE_URLS.get(module) or ""
        if _url_path_key(captured) != _url_path_key(test_url):
            curl_get = probe_readonly_url(
                captured,
                cookie_header,
                module=module,
                label="GET_url_capturada",
            )
    return audit, test_get, curl_get


def read_clipboard_silent() -> str:
    """Le clipboard Windows; nao loga conteudo."""
    import subprocess

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError("nao foi possivel ler o clipboard (PowerShell)")
    text = proc.stdout or ""
    if not text.strip():
        raise RuntimeError("clipboard vazio")
    return text


def probe_via_session_api(
    remote_base: str,
    module: str,
    raw_or_cookie: str,
    token: str,
    *,
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Chama POST /session/<mod>/test (mesmo corpo do painel: campo cookie = cURL/header)."""
    import requests

    base = remote_base.rstrip("/")
    url = f"{base}/session/{module}/test"
    try:
        r = requests.post(
            url,
            params={"token": token},
            json={"cookie": raw_or_cookie},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return {
            "venue": "session_api",
            "http_status": 0,
            "error": type(exc).__name__,
            "api_body": {},
        }
    try:
        body = r.json()
    except ValueError:
        body = {"raw_snippet": (r.text or "")[:120]}
    return {
        "venue": "session_api",
        "http_status": r.status_code,
        "api_url": f"{base}/session/{module}/test?token=***",
        "api_body": body,
    }


def cookie_names_only(cookie_header: str) -> tuple[str, ...]:
    names: list[str] = []
    for part in cookie_header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        names.append(part.partition("=")[0].strip())
    return tuple(names)


def resolve_dns(host: str) -> tuple[str, ...]:
    import socket

    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addrs = sorted({item[4][0] for item in infos})
        return tuple(addrs)
    except OSError as exc:
        return (f"erro:{type(exc).__name__}",)


def build_fingerprint() -> dict[str, str]:
    """Identidade do codigo em execucao (nao prova sozinha o deploy)."""
    import hashlib
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    fp: dict[str, str] = {"app_root": str(root)}

    git_dir = root / ".git"
    if (git_dir / "HEAD").is_file():
        head = (git_dir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
        if head.startswith("ref:"):
            ref = head.split(":", 1)[1].strip()
            ref_path = git_dir / ref
            if ref_path.is_file():
                fp["git_commit"] = ref_path.read_text(encoding="utf-8").strip()[:12]
            fp["git_ref"] = ref
        else:
            fp["git_commit"] = head[:12]

    for rel in (
        "src/session_service.py",
        "src/session_keepalive.py",
        "src/siaa_http_client.py",
    ):
        p = root / rel
        if p.is_file():
            h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            fp[f"sha256_{rel.replace('/', '_')}"] = h

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "show", "requests"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        for line in (proc.stdout or "").splitlines():
            if line.startswith("Version:"):
                fp["requests_version"] = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass

    return fp


def upstream_get_evidence(
    module: str,
    cookie_header: str,
    *,
    allow_redirects: bool = False,
) -> dict[str, Any]:
    """GET identico ao probe_cookie, com evidencias sanitizadas (sem valores de cookie)."""
    import requests

    url = _MODULE_URLS.get(module)
    if not url:
        raise ValueError(f"modulo invalido: {module!r}")

    proxy_flags = {
        k: bool(os.environ.get(k))
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
    }

    session = requests.Session()
    session.trust_env = True
    session.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(session, cookie_header)

    header_names = sorted(
        {k for k in session.headers.keys()} | set(GET_EXTRA_HEADERS.keys())
    )
    jar_names = sorted({c.name for c in session.cookies})

    try:
        resp = session.get(
            url,
            headers={**GET_EXTRA_HEADERS},
            timeout=60,
            allow_redirects=allow_redirects,
        )
    except requests.RequestException as exc:
        return {
            "module": module,
            "method": "GET",
            "url": _sanitize_location(url),
            "allow_redirects": allow_redirects,
            "status": 0,
            "classification": "falha_rede",
            "error": type(exc).__name__,
            "request_header_names": header_names,
            "cookie_names_sent": jar_names,
            "proxy_env_set": proxy_flags,
        }

    hdrs = {k: v for k, v in resp.headers.items()}
    loc = _sanitize_location(hdrs.get("Location") or hdrs.get("location") or "")
    body = resp.text or ""
    title_m = re.search(r"<title[^>]*>([^<]{1,160})", body, re.IGNORECASE)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""

    return {
        "module": module,
        "method": "GET",
        "url": _sanitize_location(url),
        "allow_redirects": allow_redirects,
        "status": resp.status_code,
        "classification": classify_probe_response(
            resp.status_code, hdrs, body, module=module
        ),
        "location": loc,
        "body_hints": _body_hints(body),
        "content_type": (hdrs.get("Content-Type") or "")[:80],
        "server": (hdrs.get("Server") or "")[:60],
        "response_title": title[:120],
        "request_header_names": header_names,
        "cookie_names_sent": jar_names,
        "proxy_env_set": proxy_flags,
        "dns_siaa": resolve_dns("siaa.cruzeirodosul.edu.br"),
    }

