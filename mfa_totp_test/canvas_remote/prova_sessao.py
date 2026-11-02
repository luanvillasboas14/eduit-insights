"""Prova desde o Chrome fechado. Reusa o launcher, o login e a coleta.

Fechar o Chrome encerra o CDP: a porta deixa de responder e o executor
não reaproveita uma conexão antiga. playwright.stop() só solta o cliente.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from pathlib import Path

CDP_URL = "http://127.0.0.1:9222"
LAUNCHER = Path(__file__).resolve().parents[1] / "abrir_chrome_cdp_inspect.ps1"
_LOGIN_BUDGET = 180.0


def cdp_available(url: str = CDP_URL, *, opener=None) -> bool:
    """Falso quando o Chrome fechou e a porta de depuração caiu."""
    target = url.rstrip("/") + "/json/version"
    try:
        if opener is not None:
            opener(target)
        else:
            with urllib.request.urlopen(target, timeout=2):
                return True
        return True
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def ensure_browser(
    *,
    probe,
    launch,
    deadline: float,
    sleep=time.sleep,
    now=time.monotonic,
) -> str:
    """Não conecta antes do CDP. Se a porta caiu, abre o perfil dedicado."""
    if probe():
        return "ja_ativo"
    launch()
    while now() < deadline:
        if probe():
            return "iniciado"
        sleep(0.4)
    raise RuntimeError("cdp indisponivel")


def run_proof(
    *,
    probe,
    launch,
    login,
    collect,
    timeout_sec: float = 360.0,
    now=time.monotonic,
    sleep=time.sleep,
    mark=None,
) -> int:
    """Login validado e, só se ele concluir, a coleta validada."""
    started = now()
    deadline = started + timeout_sec

    def note(message: str) -> None:
        if mark is not None:
            mark(message)

    try:
        opened = ensure_browser(
            probe=probe, launch=launch, deadline=deadline, sleep=sleep, now=now
        )
    except RuntimeError as exc:
        note(f"parado {exc}")
        return 1
    note(f"chrome {opened}")
    remaining = max(0.0, deadline - now())
    if remaining <= 0:
        note("parado tempo esgotado")
        return 1
    login_code = login(min(_LOGIN_BUDGET, remaining))
    if login_code != 0:
        note("parado login nao concluido")
        return login_code
    note("login concluido")
    remaining = max(0.0, deadline - now())
    if remaining <= 0:
        note("parado tempo esgotado antes da coleta")
        return 1
    code = collect(remaining)
    note("coleta concluida" if code == 0 else "parado coleta nao concluida")
    return code


def main(argv: list[str] | None = None) -> int:
    import subprocess

    from canvas_remote.collect_flow import run as collect_run
    from canvas_remote.login_actions import execute

    args = list(argv or [])
    timeout_sec = float(args[0]) if args else 360.0
    started = time.perf_counter()

    def mark(message: str) -> None:
        print(f"t={time.perf_counter() - started:.1f}s {message}", flush=True)

    def launch() -> None:
        mark("abrindo chrome dedicado")
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(LAUNCHER),
            ],
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("launcher do chrome falhou")

    def login(timeout_sec: float) -> int:
        mark("login remoto")
        return execute(CDP_URL, timeout_sec=timeout_sec)

    def collect(timeout_sec: float) -> int:
        mark("coleta e consultas")
        return collect_run(CDP_URL, timeout_sec=timeout_sec)

    try:
        return run_proof(
            probe=cdp_available,
            launch=launch,
            login=login,
            collect=collect,
            timeout_sec=timeout_sec,
            mark=mark,
        )
    except RuntimeError as exc:
        mark(f"parado {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
