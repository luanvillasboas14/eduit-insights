"""Uma execução do executor. A trava fica no diretório de estado."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def caminho_trava(estado: Path | None = None) -> Path:
    raiz = estado
    if raiz is None:
        bruto = os.environ.get("SIAA_STATE_DIR", "/estado").strip() or "/estado"
        raiz = Path(bruto)
    return raiz / "executor.lock"


def adquirir(caminho: Path):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(caminho), os.O_CREAT | os.O_RDWR)
    if sys.platform == "win32":
        os.lseek(fd, 0, os.SEEK_SET)
        if os.fstat(fd).st_size < 1:
            os.write(fd, b" ")
        os.lseek(fd, 0, os.SEEK_SET)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise RuntimeError("executor ja ativo") from None
    os.set_inheritable(fd, True)
    return fd


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "--" or len(args) < 2:
        print("uso: python -m canvas_remote.trava_executor -- comando", flush=True)
        return 2
    try:
        adquirir(caminho_trava())
    except RuntimeError:
        print("executor ja ativo", flush=True)
        return 3
    comando = args[1:]
    os.execvp(comando[0], comando)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
