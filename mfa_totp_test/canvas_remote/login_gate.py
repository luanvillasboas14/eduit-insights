"""Diagnóstico do link direto /webclient/avd/. Não preenche credencial e não coleta.

A URL do cliente identifica a aba. O conteúdo remoto e a conta esperada vêm
da configuração e do OCR do canvas. O clique por HWND do login nativo não é usado.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from remoteapp_ocr import OcrPage

_CLIENT_HOST = "windows.cloud.microsoft"
_AVD_MARK = "/webclient/avd/"
_MICROSOFT_HOSTS = frozenset(
    {
        "login.microsoftonline.com",
        "login.microsoft.com",
        "login.live.com",
    }
)
_OFFICE_STATES = frozenset(
    {
        "entrar_office365",
        "escolha_conta",
        "insira_senha",
        "aprovar_entrada",
        "tempo_limite_push",
        "forma_de_entrar",
        "aprovar_solicitacao",
        "verifique_identidade",
        "falha_verificacao_conta",
        "inserir_codigo",
    }
)


def page_layer(url: str) -> str:
    """Camada pela URL da aba do Chrome. Não olha o conteúdo do canvas."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower()
    path = (parts.path or "").lower()
    if host in _MICROSOFT_HOSTS:
        return "autenticacao_microsoft"
    if host == _CLIENT_HOST and _AVD_MARK in path:
        return "sessao_avd"
    if host == _CLIENT_HOST:
        return "conexao_recurso"
    return "fora_do_cliente"


def canvas_phase(url: str, state_id: str) -> str:
    """Junta a URL externa com o estado OCR já classificado."""
    layer = page_layer(url)
    if layer != "sessao_avd":
        return layer
    if state_id == "siaa_autenticado":
        return "siaa_autenticado"
    if state_id in _OFFICE_STATES:
        return "login_office_siaa"
    return "sessao_avd_indefinida"


def direct_entry(url: str) -> bool:
    """Link direto do recurso. Ignora a query e recusa URL com conta embutida."""
    parts = urlsplit((url or "").strip())
    host = (parts.hostname or "").lower()
    path = (parts.path or "").lower()
    if parts.scheme != "https" or host != _CLIENT_HOST or _AVD_MARK not in path:
        return False
    return "@" not in (url or "")


def entry_match(open_url: str, configured: str) -> str:
    """Compara só host e caminho. Não devolve nem registra a URL."""
    if not (configured or "").strip():
        return "ausente"
    if not direct_entry(configured):
        return "invalida"
    if not direct_entry(open_url):
        return "aba_diferente"
    opened = urlsplit(open_url)
    wanted = urlsplit(configured)
    same_host = (opened.hostname or "").lower() == (wanted.hostname or "").lower()
    same_path = (opened.path or "").rstrip("/").lower() == (wanted.path or "").rstrip("/").lower()
    if same_host and same_path:
        return "reutilizada"
    return "aba_diferente"


_CHAVES_ENTRADA = ("SIAA_AVD_URL", "SIAA_LOGIN_ACCOUNT")


def _chaves_do_arquivo(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError:
        return found
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key in _CHAVES_ENTRADA:
            found[key] = value.strip().strip('"').strip("'")
    return found


def resolver_entrada(
    ambiente: Mapping[str, str] | None = None,
    arquivo: Path | None = None,
) -> tuple[str, str]:
    """Chave presente no processo prevalece, mesmo vazia. Ausente vem do arquivo."""
    origem = os.environ if ambiente is None else ambiente
    if arquivo is None:
        from src.env_loader import get_env_file

        arquivo = get_env_file()
    lidos: dict[str, str] | None = None

    def valor(key: str) -> str:
        nonlocal lidos
        if key in origem:
            return str(origem.get(key) or "").strip()
        if lidos is None:
            lidos = _chaves_do_arquivo(Path(arquivo))
        return str(lidos.get(key, "") or "").strip()

    return valor("SIAA_AVD_URL"), valor("SIAA_LOGIN_ACCOUNT")


def configured_entry() -> str:
    return resolver_entrada()[0]


def configured_account() -> str:
    return resolver_entrada()[1]


def account_status(blob: str, expected: str) -> str:
    """confirmada, nao_visivel, divergente ou ausente. Não devolve o endereço."""
    from senha_field_account import (
        account_emails_equal,
        extract_email_addresses_from_ocr,
    )

    expected = (expected or "").strip()
    if "@" not in expected:
        return "ausente"
    text = blob or ""
    tokens = extract_email_addresses_from_ocr(text)
    if any(account_emails_equal(expected, token) for token in tokens):
        return "confirmada"
    if account_emails_equal(expected, text):
        return "confirmada"
    if tokens:
        return "divergente"
    return "nao_visivel"


def credential_target(
    phase: str,
    state_id: str,
    url: str,
    *,
    ambiguous: bool,
    canvas_present: bool = False,
    entry_matches: bool = False,
    account_confirmed: bool = False,
) -> str | None:
    """Nome do segredo permitido. A URL do cliente, sozinha, não autoriza."""
    if (
        ambiguous
        or not canvas_present
        or not entry_matches
        or not account_confirmed
        or page_layer(url) != "sessao_avd"
        or phase != "login_office_siaa"
    ):
        return None
    if state_id == "insira_senha":
        return "senha_siaa"
    if state_id == "inserir_codigo":
        return "totp"
    return None


def _ocr_page(view) -> OcrPage:
    from canvas_remote.canvas_actions import read_region

    lines = read_region(view, (0, 0, view.shot_w - 2, view.shot_h - 2), psm=6)
    return OcrPage(tuple(lines), view.shot_w, view.shot_h)


def readiness_line() -> str:
    """Configuração e cofres, sem valores."""
    entry = configured_entry()
    account = configured_account()
    if not entry:
        link = "ausente"
    elif direct_entry(entry):
        link = "sim"
    else:
        link = "invalido"
    conta = "sim" if "@" in account else "nao"
    return f"link={link} conta={conta} {_store_line()}"


def _store_line() -> str:
    from login_password_store import has_stored_password
    from protected_store import has_stored_secret

    senha = "sim" if has_stored_password() else "nao"
    totp = "sim" if has_stored_secret() else "nao"
    return f"cofre senha={senha} totp={totp}"


def diagnose(cdp_url: str) -> int:
    """Identifica a fase na aba já aberta. Não navega, não preenche e não coleta."""
    from canvas_remote.canvas_actions import connect_avd, refresh
    from siaa_login_states import classify_login_state

    configured = configured_entry()
    expected = configured_account()
    pw = None
    try:
        pw, page = connect_avd(cdp_url)
        url = page.url or ""
        match = entry_match(url, configured)
        canvas_present = False
        state_id = "canvas_ausente"
        ambiguous = True
        blob = ""
        try:
            view = refresh(page)
            canvas_present = True
            ocr = _ocr_page(view)
            result = classify_login_state(ocr)
            state_id = result.state_id
            ambiguous = result.ambiguous
            blob = ocr.blob
        except RuntimeError:
            canvas_present = False
        if canvas_present:
            phase = canvas_phase(url, state_id)
        elif page_layer(url) == "sessao_avd":
            phase = "conexao_recurso"
        else:
            phase = page_layer(url)
        conta = account_status(blob, expected)
        target = credential_target(
            phase,
            state_id,
            url,
            ambiguous=ambiguous,
            canvas_present=canvas_present,
            entry_matches=match == "reutilizada",
            account_confirmed=conta == "confirmada",
        )
        print(
            f"fase {phase} estado {state_id} "
            f"ambiguo={'sim' if ambiguous else 'nao'} "
            f"entrada {match} canvas={'sim' if canvas_present else 'nao'} "
            f"conta {conta} credencial {target or 'nenhum'} coleta nao",
            flush=True,
        )
        print(_store_line(), flush=True)
        print("parado sem preencher credencial", flush=True)
        return 0
    finally:
        if pw is not None:
            pw.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Identifica a fase do link direto AVD, sem preencher e sem coletar."
    )
    parser.add_argument("--cdp", default="http://127.0.0.1:9222")
    args = parser.parse_args(argv)
    try:
        return diagnose(args.cdp.rstrip("/"))
    except RuntimeError as exc:
        print(f"etapa_interrompida {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
