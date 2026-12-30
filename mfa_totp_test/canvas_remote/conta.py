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
import threading
import time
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


ESPERA_CICLO_S = 25.0    # por ciclo; com os 30 s entre ciclos, a API ouve a principal a cada 55 s (o alerta é aos 180 s)
# Depois disto a principal segue sem a trava: quem a segura passou do próprio prazo. O adicional nunca usa a extensão (compose.conta.yml),
# então o máximo dele é 660 + 60 s de prazo, 14 s para encerrar a prova e o relato final.
ESPERA_MAX_S = 780.0
INCERTO_S = 100.0        # a API pode ter atribuído sem a resposta chegar; ela devolve a mesma atribuição por 90 s


class Vez:
    """Uma renovação por vez no mesmo servidor, com preferência para a principal.

    ``renovacao.lock`` é de quem está renovando, e fica preso do pedido de trabalho até o fim. ``principal.quer`` é da principal enquanto
    espera: nenhum adicional começa. A espera acontece ANTES de pedir trabalho à API, então nenhum prazo dela corre e nenhuma tentativa
    é gasta. As travas são do sistema e a prova herda a dela: somem sozinhas quando o renovador E a prova terminam ou morrem.

    ``principal.visto`` mostra que a principal participa. Sem esse arquivo o adicional não renova: não haveria exclusividade.
    Em outra VPS, ``SIAA_VEZ_DIR`` vazio: não há o que coordenar.
    """

    def __init__(self, diretorio: Path, da_principal: bool, avisar=lambda _m: None, relogio=time.monotonic, parar=None):
        self.dir, self.da_principal, self.avisar, self.relogio = Path(diretorio), da_principal, avisar, relogio
        self.parar = parar or threading.Event()
        self.fd = self._quer = self._desde = self._incerto = None
        self._avisos: set[str] = set()

    def _avisar(self, texto: str) -> None:
        if texto not in self._avisos:
            self._avisos.add(texto)
            self.avisar(texto)

    def _pegar(self, nome: str):
        """O descritor, ou None se é de outro. Sobe OSError se a pasta não serve."""
        from canvas_remote.trava_executor import adquirir

        try:
            fd = adquirir(self.dir / nome, "vez ocupada")
        except RuntimeError:
            return None
        os.set_inheritable(fd, False)
        return fd

    def _largar(self, fd) -> None:
        from canvas_remote.trava_executor import liberar

        if fd is not None:
            liberar(fd)

    def pedir(self) -> bool:
        """Antes de pedir trabalho. Falso = apresentar-se à API como ocupado."""
        if self.fd is not None:   # resposta incerta no ciclo anterior
            return True
        try:
            return self._pedir_principal() if self.da_principal else self._pedir_adicional()
        except OSError as exc:
            self._avisar(f"vez indisponivel falha={type(exc).__name__}")
            return self.da_principal

    def _pedir_adicional(self) -> bool:
        if not (self.dir / "principal.visto").exists():
            self._avisar("vez sem a principal: adicional nao renova")
            return False
        self.fd = self._pegar("renovacao.lock")
        if self.fd is None:
            return False
        quer = self._pegar("principal.quer")   # conferido já com a trava: a principal avisa primeiro e só depois tenta pegá-la
        if quer is None:
            self._largar(self.fd)
            self.fd = None
            return False
        self._largar(quer)
        return True

    def _pedir_principal(self) -> bool:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "principal.visto").touch()
        inicio = self.relogio()
        while True:
            if self._quer is None:
                self._quer = self._pegar("principal.quer")   # um adicional conferindo a segura por um instante: tenta de novo
            self.fd = self._pegar("renovacao.lock")
            if self.fd is not None:
                self._largar(self._quer)
                self._quer = self._desde = None
                return True
            agora = self.relogio()
            self._desde = agora if self._desde is None else self._desde
            if agora - self._desde >= ESPERA_MAX_S:
                self._avisar("vez vencida: a principal segue sem esperar")
                return True
            if agora - inicio >= ESPERA_CICLO_S or self.parar.wait(0.5 if self._quer else 0.05):
                return False

    def terminar(self, incerto: bool = False) -> None:
        """Fim do ciclo. ``incerto``: a API não respondeu; segura um pouco, porque ela pode ter atribuído."""
        if not incerto:
            self._incerto = None
        if self.fd is None:
            return
        agora = self.relogio()
        if incerto:
            self._incerto = agora if self._incerto is None else self._incerto
            if agora - self._incerto < INCERTO_S:
                return
        self._largar(self.fd)
        self.fd = None

    def fechar(self) -> None:
        self.terminar()
        self._largar(self._quer)
        self._quer = None


def vez_do_ambiente(avisar=lambda _m: None) -> Vez | None:
    d = _env("SIAA_VEZ_DIR")
    return Vez(Path(d), not adicional(), avisar) if d else None


@contextmanager
def vez_da_prova():
    """Prova iniciada por uma pessoa: também não corre junto com a renovação de outra conta. A do renovador já tem a vez."""
    vez = None if _env("SIAA_VEZ_HERDADA") == "1" else vez_do_ambiente()
    if vez is None:
        yield
        return
    if vez.da_principal:
        try:
            vez.fd, livre = vez._pegar("renovacao.lock"), False
        except OSError:
            livre = True
        livre = livre or vez.fd is not None
    else:
        livre = vez.pedir()
    if not livre:
        raise RuntimeError("outra conta renovando neste servidor")
    try:
        yield
    finally:
        vez.terminar()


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
