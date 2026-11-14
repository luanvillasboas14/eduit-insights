"""Uma execução do executor. A trava fica no diretório de estado."""

from __future__ import annotations

import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


def diretorio_estado(estado: Path | None = None) -> Path:
    if estado is not None:
        return estado
    bruto = os.environ.get("SIAA_STATE_DIR", "").strip()
    if bruto:
        return Path(bruto)
    if sys.platform == "win32":
        return Path(tempfile.gettempdir()) / "eduit-prova-lock"
    return Path("/estado")


def caminho_trava(estado: Path | None = None) -> Path:
    return diretorio_estado(estado) / "executor.lock"


def caminho_prova(estado: Path | None = None) -> Path:
    return diretorio_estado(estado) / "prova.lock"


def adquirir(caminho: Path, mensagem: str = "executor ja ativo"):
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
        raise RuntimeError(mensagem) from None
    os.set_inheritable(fd, True)
    return fd


def liberar(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    os.close(fd)


@contextmanager
def prova_exclusiva(estado: Path | None = None):
    """Trava da prova, separada da trava do serviço. Solta ao sair, também na falha."""
    fd = adquirir(caminho_prova(estado), "prova ja ativa")
    os.set_inheritable(fd, False)
    try:
        yield
    finally:
        liberar(fd)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "--" or len(args) < 2:
        print("uso: python -m canvas_remote.trava_executor -- comando", flush=True)
        return 2
    try:
        fd = adquirir(caminho_trava())
    except RuntimeError:
        print("executor ja ativo", flush=True)
        return 3
    # O fd continua herdável só para o processo que recebe o exec (o supervisor). Ele precisa
    # saber o número para fechá-lo nos filhos: um filho órfão com o fd manteria o flock vivo.
    os.environ["SIAA_LOCK_FD"] = str(fd)
    comando = args[1:]
    os.execvp(comando[0], comando)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
