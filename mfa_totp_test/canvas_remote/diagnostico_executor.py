"""Confere o executor sem credenciais e sem login."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

_DEPENDENCIAS = ("tesseract", "xclip")
_NAVEGADORES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")


def faltando(encontrados: set[str], navegador: str | None) -> list[str]:
    ausentes = [nome for nome in _DEPENDENCIAS if nome not in encontrados]
    if navegador is None:
        ausentes.append("navegador")
    return ausentes


def caminho_navegador() -> str | None:
    import glob

    for nome in _NAVEGADORES:
        achado = shutil.which(nome)
        if achado:
            return achado
    achados: list[str] = []
    for base in ("/ms-playwright", "/root/.cache/ms-playwright"):
        achados.extend(glob.glob(base + "/chromium-*/chrome-linux64/chrome"))
        achados.extend(glob.glob(base + "/chromium-*/chrome-linux/chrome"))
    return achados[0] if achados else None


def conferir() -> list[str]:
    encontrados = {nome for nome in _DEPENDENCIAS if shutil.which(nome)}
    return faltando(encontrados, caminho_navegador())


def host_da_pagina(url: str) -> str:
    return (urlsplit(url or "").hostname or "").lower()


def capturar(cdp_url: str, destino: Path) -> tuple[str, int, int]:
    """Grava a tela inicial. Não lê segredos e não navega de novo."""
    from playwright.sync_api import sync_playwright

    destino.parent.mkdir(parents=True, exist_ok=True)
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.connect_over_cdp(cdp_url)
        pagina = None
        reserva = None
        for ctx in browser.contexts:
            for candidata in ctx.pages:
                if reserva is None:
                    reserva = candidata
                if host_da_pagina(candidata.url) == "windows.cloud.microsoft":
                    pagina = candidata
                    break
            if pagina is not None:
                break
        if pagina is None:
            pagina = reserva
        if pagina is None:
            raise RuntimeError("pagina inicial ausente")
        imagem = pagina.screenshot(type="png")
        destino.write_bytes(imagem)
        largura, altura = (0, 0)
        if imagem[:8] == b"\x89PNG\r\n\x1a\n" and len(imagem) >= 24:
            import struct

            largura, altura = struct.unpack(">II", imagem[16:24])
        return host_da_pagina(pagina.url), largura, altura
    finally:
        pw.stop()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    ausentes = conferir()
    print("dependencias", "ok" if not ausentes else "ausentes", flush=True)
    if ausentes:
        print("faltando", " ".join(ausentes), flush=True)
    if "--somente-dependencias" in args:
        return 0 if not ausentes else 2
    if ausentes:
        return 2
    from canvas_remote.prova_sessao import CDP_URL, cdp_available, comando_navegador, script_linux

    if not cdp_available(CDP_URL):
        import subprocess

        from canvas_remote.prova_sessao import LAUNCHER

        concluido = subprocess.run(comando_navegador(sys.platform, LAUNCHER, script_linux()), check=False)
        if concluido.returncode != 0 or not cdp_available(CDP_URL):
            print("cdp=nao", flush=True)
            return 3
        print("navegador=iniciado", flush=True)
    else:
        print("navegador=ja_ativo", flush=True)
    print("cdp=sim", flush=True)
    estado = Path(os_estado())
    destino = estado / "tela-inicial.png"
    try:
        host, largura, altura = capturar(CDP_URL, destino)
    except Exception:
        print("captura=nao", flush=True)
        return 4
    print("host", host or "ausente", flush=True)
    print("viewport", largura, altura, flush=True)
    print("captura", destino.name, flush=True)
    return 0


def os_estado() -> str:
    import os

    return os.environ.get("SIAA_STATE_DIR", "/estado").strip() or "/estado"


if __name__ == "__main__":
    raise SystemExit(main())
