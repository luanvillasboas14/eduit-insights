"""Coletor de sessao do SIAA via navegador persistente (Playwright).

Mantem um navegador logado no SIAA dentro do servidor e extrai os cookies
de sessao (incluindo HttpOnly, que document.cookie nao acessa), gravando-os
nos arquivos lidos por src/siaa_http_client.py.

Modos (CLI):
    python -m src.session_collector validate
        Abre o navegador, navega ao SIAA e aguarda o login interativo
        (Entra ID + MFA). Use para a validacao da Fase 0 e para o primeiro
        login no servidor (via noVNC). O perfil fica salvo em user_data_dir.

    python -m src.session_collector collect
        Extrai os cookies uma vez do perfil ja logado e grava nos arquivos.

    python -m src.session_collector watch [--interval SEGUNDOS]
        Loop: renova os cookies periodicamente e avisa quando a sessao cair
        (necessario refazer o login/MFA via 'validate').

O diretorio do perfil persistente e definido por SIAA_PROFILE_DIR
(padrao: <raiz>/.siaa_profile).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

from src.env_loader import get_project_root, load_project_env
from src import session_store

load_project_env()

log = logging.getLogger("eduit_insights.session_collector")

_PROJECT_ROOT = get_project_root()

# URLs por modulo (alinhadas com src/siaa_http_client.py)
ACADEMICO_URL = (
    "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/"
    "consulta/wacdcon18/consultaAcademico.jsf"
)
FINANCEIRO_URL = (
    "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wteseve02/"
    "consultaTesouraria.jsf"
)
SIAA_DOMAIN_FRAGMENT = "cruzeirodosul.edu.br"

# Heuristica de "nao logado": redirecionado para o login da Microsoft.
_LOGIN_HOST_FRAGMENTS = (
    "login.microsoftonline.com",
    "login.microsoft.com",
    "login.live.com",
    "adfs",
)


def _profile_dir() -> Path:
    raw = os.environ.get("SIAA_PROFILE_DIR", "").strip()
    return Path(raw) if raw else (_PROJECT_ROOT / ".siaa_profile")


def _require_playwright():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401

        return sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright nao esta instalado. Rode:\n"
            "    pip install playwright\n"
            "    playwright install chromium"
        ) from exc


def _is_logged_in(url: str) -> bool:
    low = (url or "").lower()
    if any(frag in low for frag in _LOGIN_HOST_FRAGMENTS):
        return False
    return "siaa.cruzeirodosul.edu.br" in low and "/secure/" in low


def _launch_args() -> list[str]:
    return [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
    ]


def _preferred_channel() -> str:
    """Canal do navegador. Edge real ('msedge') passa melhor nas politicas
    de Conditional Access que o Chromium generico. Sobrescrevivel via
    SIAA_BROWSER_CHANNEL (ex.: 'msedge', 'chrome', '' para Chromium bundled).
    """
    val = os.environ.get("SIAA_BROWSER_CHANNEL", None)
    if val is None:
        return "msedge"
    return val.strip()


def _open_persistent_context(p, profile: Path, *, headless: bool):
    """Abre o contexto persistente tentando o canal preferido (Edge real)
    e caindo para o Chromium empacotado se o canal nao estiver disponivel.
    """
    channel = _preferred_channel()
    kwargs = dict(headless=headless, args=_launch_args())
    if channel:
        try:
            return p.chromium.launch_persistent_context(
                str(profile), channel=channel, **kwargs
            )
        except Exception as exc:  # canal indisponivel -> fallback
            log.warning(
                "[Collector] Canal '%s' indisponivel (%s); usando Chromium empacotado.",
                channel, exc,
            )
    return p.chromium.launch_persistent_context(str(profile), **kwargs)


def _cookies_to_header(cookies: list[dict[str, Any]]) -> dict[str, str]:
    """Filtra cookies do dominio SIAA e separa por modulo."""
    siaa_cookies = [
        c for c in cookies
        if SIAA_DOMAIN_FRAGMENT in (c.get("domain") or "")
    ]
    return session_store.split_cookies_by_module(siaa_cookies)


def collect_once(*, headless: bool = True, timeout_ms: int = 60000) -> dict[str, Any]:
    """Abre o perfil persistente, garante navegacao nos dois modulos e grava cookies.

    Retorna um dict com o resultado (logado, modulos salvos, tamanhos).
    Nao faz login: requer perfil ja autenticado (use 'validate' antes).
    """
    sync_playwright = _require_playwright()
    profile = _profile_dir()
    profile.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {"logged_in": False, "saved": [], "module_lens": {}}

    with sync_playwright() as p:
        ctx = _open_persistent_context(p, profile, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            logged_in = False
            for url in (ACADEMICO_URL, FINANCEIRO_URL):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    page.wait_for_timeout(1500)
                    if _is_logged_in(page.url):
                        logged_in = True
                    else:
                        log.warning("[Collector] Modulo nao logado em %s -> %s", url, page.url)
                except Exception as exc:
                    log.warning("[Collector] Falha ao navegar %s: %s", url, exc)

            result["logged_in"] = logged_in

            headers = _cookies_to_header(ctx.cookies())
            for module, header in headers.items():
                if header:
                    session_store.save_module_cookies(module, header)
                    result["saved"].append(module)
                    result["module_lens"][module] = len(header)
                    log.info("[Collector] Cookies %s salvos (%d chars)", module, len(header))
                else:
                    log.warning("[Collector] Nenhum cookie coletado para modulo %s", module)
        finally:
            ctx.close()

    return result


def validate_login(*, headless: bool = False, wait_seconds: int = 300) -> dict[str, Any]:
    """Fase 0: abre o navegador e aguarda o login interativo (Entra + MFA).

    Em servidor headless, rode sob Xvfb e acesse via noVNC para completar o MFA.
    Retorna {"logged_in": bool, "final_url": str}.
    """
    sync_playwright = _require_playwright()
    profile = _profile_dir()
    profile.mkdir(parents=True, exist_ok=True)

    print(f"[...] Abrindo navegador (perfil: {profile})")
    print("[...] Faca login no SIAA (Entra ID + MFA). Aguardando ate concluir...")

    with sync_playwright() as p:
        ctx = _open_persistent_context(p, profile, headless=headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(ACADEMICO_URL, wait_until="domcontentloaded", timeout=60000)

            deadline = time.time() + wait_seconds
            logged_in = False
            while time.time() < deadline:
                if _is_logged_in(page.url):
                    logged_in = True
                    break
                page.wait_for_timeout(2000)

            final_url = page.url
            if logged_in:
                print(f"[OK] Login detectado. Sessao ativa em: {final_url}")
                headers = _cookies_to_header(ctx.cookies())
                for module, header in headers.items():
                    if header:
                        session_store.save_module_cookies(module, header)
                        print(f"[OK] Cookies {module} salvos ({len(header)} chars)")
            else:
                print(f"[AVISO] Login nao detectado dentro de {wait_seconds}s. URL atual: {final_url}")

            return {"logged_in": logged_in, "final_url": final_url}
        finally:
            ctx.close()


def watch(*, interval_seconds: int = 300, headless: bool = True) -> None:
    """Loop de renovacao: coleta cookies a cada intervalo e avisa se a sessao cair."""
    print(f"[OK] Coletor de sessao SIAA iniciado (intervalo: {interval_seconds}s)")
    while True:
        try:
            res = collect_once(headless=headless)
            if res["logged_in"]:
                print(f"[OK] Sessao renovada. Modulos salvos: {res['saved']}")
            else:
                print(
                    "[AVISO] Sessao do SIAA caiu. Refaca o login com:\n"
                    "        python -m src.session_collector validate"
                )
        except Exception as exc:
            print(f"[ERRO] Falha na coleta: {exc}", file=sys.stderr)
        time.sleep(interval_seconds)


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )
    parser = argparse.ArgumentParser(description="Coletor de sessao SIAA (Playwright)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Login interativo (Fase 0 / primeiro login)")
    p_val.add_argument("--headless", action="store_true", help="Forca modo headless")
    p_val.add_argument("--wait", type=int, default=300, help="Segundos aguardando o login")

    sub.add_parser("collect", help="Coleta cookies uma vez do perfil ja logado")

    p_watch = sub.add_parser("watch", help="Loop de renovacao periodica")
    p_watch.add_argument("--interval", type=int, default=300, help="Intervalo em segundos")

    args = parser.parse_args(argv)

    if args.command == "validate":
        res = validate_login(headless=args.headless, wait_seconds=args.wait)
        return 0 if res["logged_in"] else 1

    if args.command == "collect":
        res = collect_once()
        print(res)
        return 0 if res["logged_in"] else 1

    if args.command == "watch":
        watch(interval_seconds=args.interval)
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
