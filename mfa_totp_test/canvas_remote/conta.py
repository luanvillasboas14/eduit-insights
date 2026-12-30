"""Executor de uma conta adicional. Sem as variáveis abaixo, tudo funciona como o executor único de sempre.

- ``SIAA_EXECUTOR_ADICIONAL=1`` vem fixo do ``compose.conta.yml``. O executor principal nunca o recebe.
- ``SIAA_CONTA_ID``: nome curto da conta (``conta2``). Nunca o e-mail.
- ``SIAA_CONTA_ATIVA=1``: sem isto o contêiner fica dormente: não abre navegador, não chama a API e não lê senha.

O adicional só sai do estado dormente se provar que NÃO é a conta principal: ``/segredos/conta_esperada`` tem a impressão da conta dele e
``/segredos/contas_proibidas`` as impressões das outras (ao menos a principal). Falta de qualquer um = dormente. A impressão é o sha256
do endereço em minúsculas; serve para comparar, não para esconder.

``python -m canvas_remote.conta``            confere; código 0 = pode abrir, 10 = dormente
``python -m canvas_remote.conta impressao``  lê a conta da entrada padrão e mostra só a impressão
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

PRINCIPAL = "principal"
DORMENTE = 10
_ID = re.compile(r"[a-z][a-z0-9-]{1,30}")
_IMPRESSAO = re.compile(r"[0-9a-f]{64}")


def _env(nome: str) -> str:
    return os.environ.get(nome, "").strip()


def adicional() -> bool:
    return _env("SIAA_EXECUTOR_ADICIONAL") == "1" or _env("SIAA_CONTA_ID") not in ("", PRINCIPAL)


def impressao(conta: str) -> str:
    return hashlib.sha256(conta.strip().lower().encode("utf-8")).hexdigest()


def _segredo(nome: str) -> str:
    from secret_files import diretorio_segredos, ler_texto

    raiz = diretorio_segredos()
    if raiz is None:
        return ""
    try:
        return ler_texto(raiz, nome)
    except (OSError, UnicodeError):
        return ""


def destino_publicacao() -> str:
    """API desta conta, só do arquivo ``destino_publicacao``. Vazio se faltar ou se for a da principal ou a do laboratório."""
    from urllib.parse import urlsplit

    from canvas_remote import prova_sessao as p

    url = _segredo("destino_publicacao")
    if not p._destino_https_exato(url):
        return ""
    outros = {(urlsplit(u).hostname or "").lower() for u in (p._URL_PRODUCAO_PUBLICACAO, p._LAB_PUBLISH_URL)}
    return "" if (urlsplit(url).hostname or "").lower() in outros else url


def recusa() -> str:
    """Motivo para esta conta não ser usada. Vazio quando pode. Nunca contém a conta."""
    if not adicional():
        return ""
    if not _ID.fullmatch(_env("SIAA_CONTA_ID")) or _env("SIAA_CONTA_ID") == PRINCIPAL:
        return "conta adicional sem identificacao"
    if _env("SIAA_CONTA_ATIVA") != "1":
        return "conta adicional desativada"
    from canvas_remote.login_gate import resolver_entrada

    _link, conta = resolver_entrada()
    if "@" not in conta:
        return "conta adicional sem endereco"
    esta = impressao(conta)
    if _segredo("conta_esperada") != esta:
        return "conta adicional diferente da esperada"
    proibidas = _segredo("contas_proibidas").split()
    if not proibidas or not all(_IMPRESSAO.fullmatch(x) for x in proibidas):
        return "conta adicional sem lista de contas proibidas"
    if esta in proibidas:
        return "conta adicional igual a uma conta proibida"
    if not destino_publicacao():
        return "conta adicional sem destino proprio"
    return ""


class Vez:
    """Uma renovação por vez no mesmo servidor, com preferência para a principal.

    A principal nunca espera: só avisa, segurando ``principal.lock`` durante a renovação. O adicional não pede trabalho enquanto a
    principal ou outro adicional renova. As travas são do sistema: somem sozinhas se o contêiner morrer. Em outra VPS, sem
    ``SIAA_VEZ_DIR``, não há o que coordenar.
    """

    def __init__(self, diretorio: Path, da_principal: bool, avisar=lambda _m: None):
        self.dir, self.da_principal, self.avisar, self._avisou = Path(diretorio), da_principal, avisar, False

    def _pegar(self, nome: str):
        from canvas_remote.trava_executor import adquirir

        fd = adquirir(self.dir / nome, "vez ocupada")
        os.set_inheritable(fd, False)
        return fd

    @contextmanager
    def _segurar(self, nome: str):
        """True se a trava é nossa; None se o diretório não serve."""
        from canvas_remote.trava_executor import liberar

        fd = None
        try:
            fd = self._pegar(nome)
            situacao = True
        except RuntimeError:
            situacao = False
        except OSError as exc:
            situacao = None
            if not self._avisou:
                self._avisou = True
                self.avisar(f"vez indisponivel falha={type(exc).__name__}")
        try:
            yield situacao
        finally:
            if fd is not None:
                liberar(fd)

    @contextmanager
    def pedir_trabalho(self):
        """Durante o ciclo inteiro do adicional. Falso = apresentar-se à API como ocupado."""
        if self.da_principal:
            yield True
            return
        with self._segurar("adicional.lock") as minha:
            if not minha:
                yield False
                return
            with self._segurar("principal.lock") as livre:
                pode = bool(livre)
            yield pode

    @contextmanager
    def renovando(self):
        """Durante a execução. A principal segue mesmo sem conseguir avisar."""
        if not self.da_principal:
            yield
            return
        with self._segurar("principal.lock"):
            yield


def vez_do_ambiente(avisar=lambda _m: None) -> Vez | None:
    d = _env("SIAA_VEZ_DIR")
    return Vez(Path(d), not adicional(), avisar) if d else None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["impressao"]:
        conta = sys.stdin.read()
        if "@" not in conta:
            print("conta invalida")
            return 2
        print(impressao(conta))
        return 0
    motivo = recusa()
    if motivo:
        print(f"dormente: {motivo}", flush=True)
        return DORMENTE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
