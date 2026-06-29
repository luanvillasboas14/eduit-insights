"""
browser_cookie_importer.py — importa cookies do SIAA a partir do navegador local.

Reutiliza sessão já autenticada no Microsoft Edge ou Google Chrome.
NÃO realiza login, NÃO usa automação de autenticação.

Estratégia (em ordem de tentativa):
  1. browser-cookie3 (biblioteca opcional, se instalada)
  2. SQLite manual + DPAPI (ctypes, sem dep. extra) + AES-256-GCM (cryptography)

Uso via run.py:
    python run.py import-cookies
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
from base64 import b64decode
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("eduit_insights.cookie_importer")

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
COOKIES_DIR = _PROJECT_ROOT / "cookies"
COOKIES_ACADEMICO = COOKIES_DIR / "academico.txt"
COOKIES_FINANCEIRO = COOKIES_DIR / "financeiro.txt"

SIAA_DOMAIN = "siaa.cruzeirodosul.edu.br"

_LOCALAPPDATA = Path(
    os.environ.get("LOCALAPPDATA")
    or os.path.expandvars("%LOCALAPPDATA%")
    or r"C:\Users\Default\AppData\Local"
)

BROWSERS: list[dict[str, Any]] = [
    {
        "name": "Microsoft Edge",
        "user_data": _LOCALAPPDATA / "Microsoft" / "Edge" / "User Data",
        "browsercookie_fn": "edge",
    },
    {
        "name": "Google Chrome",
        "user_data": _LOCALAPPDATA / "Google" / "Chrome" / "User Data",
        "browsercookie_fn": "chrome",
    },
]

_PROFILES = ["Default", "Profile 1", "Profile 2", "Profile 3"]


# ---------------------------------------------------------------------------
# DPAPI via ctypes — sem dependência externa
# ---------------------------------------------------------------------------

def _dpapi_decrypt(data: bytes) -> bytes:
    """Decripta bytes usando Windows DPAPI (CryptUnprotectData via ctypes)."""
    import ctypes
    import ctypes.wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", ctypes.wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    buf = (ctypes.c_ubyte * len(data))(*data)
    blob_in = _BLOB(len(data), buf)
    blob_out = _BLOB()

    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    )
    if not ok:
        raise OSError(f"CryptUnprotectData falhou (código {ctypes.GetLastError()})")

    decrypted = bytes(blob_out.pbData[: blob_out.cbData])
    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    return decrypted


# ---------------------------------------------------------------------------
# Master key AES (lida do Local State do navegador)
# ---------------------------------------------------------------------------

def _get_master_key(local_state_path: Path) -> Optional[bytes]:
    """
    Lê e decripta o master key AES-256 do arquivo Local State.
    Necessário para decriptar cookies v10/v20 (Chrome 80+, Edge 80+).
    Retorna None se não encontrar ou falhar.
    """
    if not local_state_path.exists():
        return None
    try:
        raw = json.loads(local_state_path.read_text(encoding="utf-8", errors="replace"))
        b64_key = (raw.get("os_crypt") or {}).get("encrypted_key", "")
        if not b64_key:
            return None
        encrypted_key = b64decode(b64_key)
        if encrypted_key[:5] != b"DPAPI":
            log.debug("Prefixo DPAPI não encontrado em Local State")
            return None
        return _dpapi_decrypt(encrypted_key[5:])
    except Exception as exc:
        log.debug("Falha ao ler master key de %s: %s", local_state_path, exc)
        return None


# ---------------------------------------------------------------------------
# Decriptação de cookie individual
# ---------------------------------------------------------------------------

def _decrypt_cookie_value(encrypted_value: bytes, master_key: Optional[bytes]) -> Optional[str]:
    """
    Decripta o campo encrypted_value do banco SQLite do navegador.

    Formatos suportados:
      v10 / v20 — AES-256-GCM com master key (Chrome 80+, Edge 80+)
      legacy    — DPAPI direto (navegadores mais antigos)
    """
    if not encrypted_value:
        return None

    prefix = encrypted_value[:3]

    # ── AES-256-GCM (v10 / v20) ─────────────────────────────────────────────
    if prefix in (b"v10", b"v20"):
        if not master_key:
            log.debug("Cookie v10/v20 encontrado mas master key indisponível")
            return None
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            nonce = encrypted_value[3:15]           # 12 bytes
            ciphertext_tag = encrypted_value[15:]   # ciphertext + GCM tag (16 bytes)
            plaintext = AESGCM(master_key).decrypt(nonce, ciphertext_tag, None)
            return plaintext.decode("utf-8", errors="replace")
        except ImportError:
            log.debug("'cryptography' não instalado — não é possível decriptar cookies v10/v20")
            return None
        except Exception as exc:
            log.debug("Falha AES-GCM: %s", exc)
            return None

    # ── DPAPI legado ─────────────────────────────────────────────────────────
    try:
        return _dpapi_decrypt(encrypted_value).decode("utf-8", errors="replace")
    except Exception as exc:
        log.debug("Falha DPAPI legado: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Leitura do banco SQLite (com cópia temporária para contornar lock)
# ---------------------------------------------------------------------------

def _read_sqlite_cookies(profile_path: Path, master_key: Optional[bytes]) -> list[dict[str, str]]:
    """
    Lê cookies do domínio SIAA do banco SQLite do perfil do navegador.

    Copia o banco para um arquivo temporário antes de abrir (navegador pode
    estar com o arquivo bloqueado).

    Retorna lista de dicts: {host_key, path, name, value}.
    """
    # Chrome/Edge 96+ moveu o banco para Network/Cookies
    for relative in ("Network/Cookies", "Cookies"):
        cookies_db = profile_path / relative
        if cookies_db.exists():
            break
    else:
        return []

    tmp_path: Optional[Path] = None
    results: list[dict[str, str]] = []

    try:
        with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        shutil.copy2(cookies_db, tmp_path)

        conn = sqlite3.connect(str(tmp_path))
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT host_key, path, name, value, encrypted_value "
                "FROM cookies WHERE host_key LIKE ?",
                (f"%{SIAA_DOMAIN}%",),
            ).fetchall()
        finally:
            conn.close()

        for row in rows:
            value: str = row["value"] or ""
            if not value:
                encrypted = row["encrypted_value"]
                if encrypted:
                    value = _decrypt_cookie_value(bytes(encrypted), master_key) or ""
            if value and row["name"]:
                results.append({
                    "host_key": row["host_key"],
                    "path": row["path"] or "/",
                    "name": row["name"],
                    "value": value,
                })

    except Exception as exc:
        log.debug("Falha ao ler %s: %s", cookies_db, exc)
    finally:
        if tmp_path:
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return results


# ---------------------------------------------------------------------------
# Tentativa via browser-cookie3 (opcional)
# ---------------------------------------------------------------------------

def _try_browsercookie(fn_name: str) -> Optional[list[dict[str, str]]]:
    """
    Tenta importar cookies via biblioteca browser-cookie3 (módulo browser_cookie3).
    Retorna lista de cookies ou None se falhar.

    Chrome 127+ usa app-bound encryption e lança RequiresAdminError sem privilégios
    de administrador — nesse caso cai automaticamente para o fallback SQLite+DPAPI.
    """
    try:
        import browser_cookie3  # type: ignore[import]
        fn = getattr(browser_cookie3, fn_name, None)
        if fn is None:
            return None
        cj = fn(domain_name=SIAA_DOMAIN)
        results = [
            {
                "host_key": getattr(c, "domain", ""),
                "path": getattr(c, "path", "/"),
                "name": c.name,
                "value": c.value or "",
            }
            for c in cj
            if SIAA_DOMAIN in getattr(c, "domain", "") and c.name and c.value
        ]
        return results or None
    except Exception as exc:
        exc_name = type(exc).__name__
        if "RequiresAdmin" in exc_name or "admin" in str(exc).lower():
            log.debug(
                "browser_cookie3 (%s): acesso negado (app-bound encryption). "
                "Tentando fallback SQLite+DPAPI...",
                fn_name,
            )
        else:
            log.debug("browser_cookie3 (%s): %s — %s", fn_name, exc_name, exc)
        return None


# ---------------------------------------------------------------------------
# Separação por módulo acadêmico / financeiro
# ---------------------------------------------------------------------------

def _split_by_module(
    cookies: list[dict[str, str]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """
    Separa cookies em académico e financeiro conforme o path.

    Regras:
      path  /siaa_academico[/...] → apenas acadêmico
      path  /siaa_financeiro[/...] → apenas financeiro
      path  / (raiz)              → ambos (cookies de sessão genéricos)
    """
    acad: list[tuple[str, str]] = []
    fin: list[tuple[str, str]] = []
    seen_acad: set[str] = set()
    seen_fin: set[str] = set()

    for c in cookies:
        name = c["name"]
        value = c["value"]
        path = (c.get("path") or "/").rstrip("/") or "/"

        to_acad = path == "/" or path.startswith("/siaa_academico")
        to_fin = path == "/" or path.startswith("/siaa_financeiro")

        if to_acad and name not in seen_acad:
            acad.append((name, value))
            seen_acad.add(name)
        if to_fin and name not in seen_fin:
            fin.append((name, value))
            seen_fin.add(name)

    return acad, fin


def _build_cookie_header(pairs: list[tuple[str, str]]) -> str:
    return "; ".join(f"{n}={v}" for n, v in pairs)


# ---------------------------------------------------------------------------
# Função pública principal
# ---------------------------------------------------------------------------

def import_cookies() -> dict[str, Any]:
    """
    Detecta Edge/Chrome, extrai cookies do SIAA e salva em cookies/.

    Não imprime valores de cookies no terminal.
    Retorna dict com resultado da operação.
    """
    COOKIES_DIR.mkdir(parents=True, exist_ok=True)

    best_acad: list[tuple[str, str]] = []
    best_fin: list[tuple[str, str]] = []
    used_browser = ""
    used_profile = ""
    method_used = ""

    for browser in BROWSERS:
        user_data: Path = browser["user_data"]
        if not user_data.exists():
            log.debug("Pasta não encontrada: %s", user_data)
            continue

        print(f"[...] Verificando {browser['name']}...")

        # ── Tentativa 1: browser-cookie3 ────────────────────────────────────
        cookies = _try_browsercookie(browser["browsercookie_fn"])
        if cookies:
            acad, fin = _split_by_module(cookies)
            if acad or fin:
                best_acad, best_fin = acad, fin
                used_browser = browser["name"]
                used_profile = "Default"
                method_used = "browser-cookie3"
                print(
                    f"[OK] {browser['name']}: "
                    f"{len(acad)} cookie(s) acadêmico, {len(fin)} financeiro "
                    f"(browser-cookie3)"
                )
                break
            else:
                log.debug("browser_cookie3: nenhum cookie SIAA encontrado em %s", browser["name"])

        # ── Tentativa 2: SQLite manual por perfil ───────────────────────────
        local_state = user_data / "Local State"
        master_key = _get_master_key(local_state)
        if master_key:
            log.debug("Master key AES obtida de %s", local_state)
        else:
            log.debug("Master key não disponível — tentará DPAPI legado")

        for profile_name in _PROFILES:
            profile_path = user_data / profile_name
            if not profile_path.exists():
                continue

            cookies = _read_sqlite_cookies(profile_path, master_key)
            if not cookies:
                continue

            acad, fin = _split_by_module(cookies)
            total_new = len(acad) + len(fin)
            total_best = len(best_acad) + len(best_fin)

            if total_new > total_best:
                best_acad, best_fin = acad, fin
                used_browser = browser["name"]
                used_profile = profile_name
                method_used = "SQLite+DPAPI"
                print(
                    f"[OK] {browser['name']} / {profile_name}: "
                    f"{len(acad)} cookie(s) acadêmico, {len(fin)} financeiro"
                )

        if best_acad or best_fin:
            break  # primeiro browser com resultado vence

    # ── Sem resultado ────────────────────────────────────────────────────────
    if not best_acad and not best_fin:
        msg = (
            "Nenhum cookie do SIAA encontrado nos navegadores locais.\n\n"
            "Possíveis causas:\n"
            "  • Você não está logado no SIAA no Edge ou Chrome\n"
            "  • O navegador usa criptografia app-bound (Chrome 127+) que bloqueia acesso externo\n"
            "  • A biblioteca 'cryptography' não está instalada\n\n"
            "Alternativas:\n"
            "  1. Acesse http://127.0.0.1:5055/siaa-session com o servidor rodando\n"
            "     e execute o snippet no console do navegador\n"
            "  2. Copie o cabeçalho Cookie pelo DevTools (F12 → Network → qualquer\n"
            "     request SIAA → cabeçalho Cookie) e cole em:\n"
            "       cookies/academico.txt\n"
            "       cookies/financeiro.txt"
        )
        return {"ok": False, "error": msg}

    # ── Salva arquivos ───────────────────────────────────────────────────────
    saved: list[str] = []

    if best_acad:
        COOKIES_ACADEMICO.write_text(_build_cookie_header(best_acad), encoding="utf-8")
        rel = str(COOKIES_ACADEMICO.relative_to(_PROJECT_ROOT))
        saved.append(rel)
        print(f"[OK] Salvo: {rel}  ({len(best_acad)} cookie(s))")
    else:
        print("[AVISO] Nenhum cookie acadêmico encontrado — academico.txt não atualizado")

    if best_fin:
        COOKIES_FINANCEIRO.write_text(_build_cookie_header(best_fin), encoding="utf-8")
        rel = str(COOKIES_FINANCEIRO.relative_to(_PROJECT_ROOT))
        saved.append(rel)
        print(f"[OK] Salvo: {rel}  ({len(best_fin)} cookie(s))")
    else:
        print("[AVISO] Nenhum cookie financeiro encontrado — financeiro.txt não atualizado")

    return {
        "ok": True,
        "browser": used_browser,
        "profile": used_profile,
        "method": method_used,
        "academico_count": len(best_acad),
        "financeiro_count": len(best_fin),
        "saved": saved,
    }
