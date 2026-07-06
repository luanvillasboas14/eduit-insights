"""Recebe a sessao do SIAA pela area de transferencia e grava nos arquivos de cookie.

O coletor remoto (PowerShell, dentro do ambiente do SIAA) le os cookies via
depuracao do Edge e copia para a area de transferencia um JSON no formato:

    {"academico": "<cookie header>", "financeiro": "<cookie header>"}

Como o acesso remoto compartilha a area de transferencia com a maquina local,
este script (rodando na maquina local) detecta esse JSON e grava em
cookies/academico.txt e cookies/financeiro.txt - os arquivos que o app le.

Uso:
    python sync_sessao.py            # le uma vez da area de transferencia
    python sync_sessao.py --watch    # fica observando e grava sempre que mudar
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time

from src.env_loader import load_project_env
from src import session_store

load_project_env()


def read_clipboard() -> str:
    """Le a area de transferencia do Windows via PowerShell."""
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            stderr=subprocess.DEVNULL,
        )
        return out.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def parse_payload(raw: str) -> dict | None:
    raw = (raw or "").strip()
    if not raw.startswith("{"):
        return None
    try:
        data = json.loads(raw)
    except Exception:
        return None
    if isinstance(data, dict) and ("academico" in data or "financeiro" in data):
        return data
    return None


def ingest(data: dict) -> list[str]:
    saved: list[str] = []
    for module in ("academico", "financeiro"):
        header = (data.get(module) or "").strip()
        if header and "JSESSIONID" in header:
            session_store.save_module_cookies(module, header)
            saved.append(f"{module} ({len(header)} chars)")
        elif header:
            print(f"[AVISO] {module}: sem JSESSIONID, ignorado (faca login no SIAA antes de coletar)")
    return saved


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Recebe a sessao do SIAA pela area de transferencia")
    p.add_argument("--watch", action="store_true", help="Fica observando a area de transferencia")
    p.add_argument("--interval", type=int, default=3, help="Intervalo do modo watch (segundos)")
    args = p.parse_args(argv)

    if not args.watch:
        data = parse_payload(read_clipboard())
        if not data:
            print("[ERRO] A area de transferencia nao contem a sessao do SIAA.")
            print("       Rode o coletor no PowerShell remoto primeiro e copie de novo.")
            return 1
        saved = ingest(data)
        print("[OK] Cookies gravados: " + (", ".join(saved) if saved else "nenhum"))
        return 0 if saved else 1

    print("[OK] Observando a area de transferencia (Ctrl+C para parar)...")
    last = ""
    while True:
        raw = read_clipboard()
        if raw and raw != last:
            data = parse_payload(raw)
            if data:
                saved = ingest(data)
                if saved:
                    print(f"[OK] {time.strftime('%H:%M:%S')} sessao atualizada: {', '.join(saved)}")
                last = raw
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
