"""Sonda de keep-alive: descobre se a sessao do SIAA rotaciona cookies e se
um GET leve mantem a sessao viva. NAO imprime valores de cookie (so nomes).

Uso: python keepalive_probe.py
"""
from __future__ import annotations

import requests

from src.env_loader import load_project_env
from src.siaa_http_client import (
    ENDPOINT, FIN_BASE, BROWSER_BASE_HEADERS, GET_EXTRA_HEADERS, _load_cookie_header,
)

load_project_env()


def seed_jar(session: requests.Session, header: str) -> None:
    for part in header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        session.cookies.set(name.strip(), value.strip(), domain=".cruzeirodosul.edu.br")


def probe(module: str, url: str) -> None:
    header = _load_cookie_header(module=module)
    before = {p.split("=")[0].strip() for p in header.split(";") if "=" in p}
    s = requests.Session()
    s.headers.update(BROWSER_BASE_HEADERS)
    seed_jar(s, header)
    r = s.get(url, headers={**GET_EXTRA_HEADERS}, timeout=60, allow_redirects=False)
    set_cookie = r.headers.get("Set-Cookie", "")
    rotated = sorted({c.split("=")[0].strip() for c in set_cookie.split(",") if "=" in c} & before)
    new_names = sorted({c.name for c in s.cookies} - before)
    print(f"\n=== {module} ===")
    print(f"  URL: {url}")
    print(f"  status={r.status_code}  location={r.headers.get('Location','-')[:80]}")
    print(f"  Set-Cookie presente: {'sim' if set_cookie else 'nao'}")
    print(f"  cookies rotacionados (nomes): {rotated or '-'}")
    print(f"  cookies novos (nomes): {new_names or '-'}")
    print(f"  total cookies no jar agora: {len(s.cookies)}")


if __name__ == "__main__":
    probe("academico", ENDPOINT)
    probe("financeiro", FIN_BASE + "index.jsf")
