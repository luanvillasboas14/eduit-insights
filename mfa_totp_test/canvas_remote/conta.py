"""Executor de uma conta adicional. Sem as variáveis abaixo, tudo funciona como o executor único de sempre.

- ``SIAA_EXECUTOR_ADICIONAL=1`` vem fixo do ``compose.conta.yml``. O executor principal nunca o recebe.
- ``SIAA_CONTA_ID``: nome curto da conta (``conta2``). Nunca o e-mail.
- ``SIAA_CONTA_ATIVA=1``: sem isto o contêiner fica dormente: não abre navegador, não chama a API e não lê senha.

O adicional só sai do estado dormente se provar que NÃO é a conta principal: ``/segredos/conta_esperada`` tem a impressão da conta dele e
``/segredos/contas_proibidas`` as impressões das outras (ao menos a principal). Falta de qualquer um = dormente. A impressão é o sha256
do endereço em minúsculas; serve para comparar, não para esconder.

``python -m canvas_remote.conta``            confere; código 0 = pode abrir, 10 = dormente
``python -m canvas_remote.conta impressao``  lê a conta da entrada padrão e mostra só a impressão
``python -m canvas_remote.conta liberar conta2``  tira a suspensão que o guardião deixou; só uma pessoa roda
"""
from __future__ import annotations

import hashlib
import json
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
GUARDIAO_S = 750.0       # posse máxima da adicional; depois disto o guardião encerra tudo e suspende a conta
FIM_DA_PROVA_S = 60.0    # parte da posse guardada para encerrar a prova e relatar
# Depois disto a principal registra incidente crítico. Ela NÃO segue sem a trava: continua esperando até ter exclusividade comprovada.
ESPERA_MAX_S = 780.0
REAVISO_S = 600.0
INCERTO_S = 100.0        # a API pode ter atribuído sem a resposta chegar; ela devolve a mesma atribuição por 90 s


def agora_do_servidor() -> float:
    """Relógio único do servidor: igual em todos os contêineres, e conta também o tempo em que tudo ficou parado."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic()


def travar(fd: int) -> bool:
    """Trava um arquivo já aberto. Só no Linux, onde o guardião existe."""
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def destravar(fd: int) -> None:
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)


def _existe(caminho: Path) -> bool:
    """``Path.exists`` esconde algumas falhas do disco; aqui elas sobem."""
    try:
        os.stat(caminho)
    except FileNotFoundError:
        return False
    return True


def _gravar(caminho: Path, dados: dict) -> None:
    tmp = caminho.with_name(f".{caminho.name}.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, caminho)


class Travas:
    """Os arquivos da pasta comum. ``posse.json`` existe do momento em que uma adicional pega a trava até provar que não sobrou processo."""

    def __init__(self, diretorio: Path, conta_id: str = PRINCIPAL):
        self.dir, self.conta = Path(diretorio), conta_id
        self.trava, self._posse = self.dir / "renovacao.lock", self.dir / "posse.json"
        self.aviso = self.dir / f"suspensa.{conta_id}"

    def posse(self) -> dict | None:
        """None só se o arquivo não existe. Ilegível sobe erro: na dúvida, há posse."""
        try:
            p = json.loads(self._posse.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if not _existe(self.dir):
                raise OSError("pasta das travas ausente") from None
            return None
        if not isinstance(p, dict):
            raise ValueError("posse ilegivel")
        return p

    def gravar_posse(self, **dados) -> None:
        _gravar(self._posse, {"conta": self.conta, **dados})

    def apagar_posse(self) -> None:
        self._posse.unlink(missing_ok=True)

    def suspensa(self) -> bool:
        return _existe(self.aviso)

    def suspender(self, motivo: str) -> None:
        if not self.suspensa():
            _gravar(self.aviso, {"motivo": motivo, "quando": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})

    def mesma(self, fd: int) -> bool:
        """O arquivo travado é o que está na pasta. Pasta recriada = cada um travaria o seu."""
        a, b = os.fstat(fd), os.stat(self.trava)
        return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


class Vez:
    """Uma renovação por vez no mesmo servidor, com preferência para a principal. **Ninguém começa sem a trava**, em nenhum caso.

    ``renovacao.lock`` é de quem está renovando, e fica preso do pedido de trabalho até o fim. ``principal.quer`` é da principal enquanto
    espera: nenhum adicional começa. A espera acontece ANTES de pedir trabalho à API, então nenhum prazo dela corre e nenhuma tentativa
    é gasta. O adicional divide a trava com o guardião (``guardiao.py``) e, além dela, deixa ``posse.json``: a principal só começa com a
    trava na mão E sem posse de ninguém. Aos 780 s, ou se a pasta falhar, ela registra incidente crítico e continua esperando.

    ``principal.visto`` mostra que a principal participa. Sem esse arquivo o adicional não renova: não haveria exclusividade.
    Em outra VPS, ``SIAA_VEZ_DIR`` vazio: não há o que coordenar.
    """

    def __init__(self, diretorio: Path, da_principal: bool, avisar=lambda _m: None, relogio=agora_do_servidor, parar=None,
                 conta_id: str = "", guarda=None, incidentes: Path | None = None, recusa: str = ""):
        self.dir, self.da_principal, self.avisar, self.relogio = Path(diretorio), da_principal, avisar, relogio
        self.t = Travas(self.dir, conta_id or (PRINCIPAL if da_principal else "adicional"))
        self.guarda, self.incidentes, self.recusa = guarda, incidentes, recusa
        self.parar = parar or threading.Event()
        self.fd = self._quer = self._desde = self._incerto = self._inicio = self._critico = None
        self._retida = False
        self._avisos: set[str] = set()

    def _avisar(self, texto: str) -> None:
        if texto not in self._avisos:
            self._avisos.add(texto)
            self.avisar(texto)

    def _incidente(self, motivo: str) -> None:
        """Registro persistente e aviso no log, repetido a cada 10 min. Falha ao gravar não libera nada."""
        agora = self.relogio()
        if self._critico is not None and agora - self._critico < REAVISO_S:
            return
        self._critico = agora
        self.avisar(f"CRITICO renovacao da principal bloqueada motivo={motivo}")
        if self.incidentes is None:
            return
        try:
            try:
                antes = json.loads(self.incidentes.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                antes = {}
            hora = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            self.incidentes.parent.mkdir(parents=True, exist_ok=True)
            _gravar(self.incidentes, {"aberto": True, "motivo": motivo, "inicio": antes["inicio"] if antes.get("aberto") else hora, "visto": hora})
        except (OSError, KeyError, AttributeError) as exc:
            self.avisar(f"incidente nao gravado falha={type(exc).__name__}")

    def _resolvido(self) -> None:
        if self.incidentes is None and self._critico is None:
            return
        self._critico = None
        self._avisos.clear()
        try:
            d = json.loads(self.incidentes.read_text(encoding="utf-8")) if self.incidentes else {}
            if d.get("aberto"):
                _gravar(self.incidentes, {**d, "aberto": False, "fim": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
                self.avisar("exclusividade obtida: incidente encerrado")
        except (OSError, ValueError, AttributeError):
            pass

    def _pegar(self, nome: str):
        """O descritor, ou None se é de outro. Sobe OSError se a pasta não serve."""
        from canvas_remote.trava_executor import adquirir

        if nome == "renovacao.lock" and self.guarda is not None:
            fd = self.guarda.fd if travar(self.guarda.fd) else None
        else:
            try:
                fd = adquirir(self.dir / nome, "vez ocupada")
            except RuntimeError:
                return None
            os.set_inheritable(fd, False)
        if fd is not None and nome == "renovacao.lock":
            try:
                if not self.t.mesma(fd):
                    raise OSError("a pasta das travas foi trocada")
            except OSError:
                self._largar(fd)
                raise
        return fd

    def _largar(self, fd) -> None:
        from canvas_remote.trava_executor import liberar

        if fd is None:
            return
        if self.guarda is not None and fd == self.guarda.fd:
            destravar(fd)   # o descritor é do guardião: solta sem fechar
        else:
            liberar(fd)

    def pedir(self) -> bool:
        """Antes de pedir trabalho. Falso = apresentar-se à API como ocupado. Verdadeiro só com a trava na mão."""
        if self._retida:
            self.terminar()
            return False
        if self.fd is not None:   # resposta incerta no ciclo anterior
            return True
        try:
            pegou = self._pedir_principal() if self.da_principal else self._pedir_adicional()
        except (OSError, ValueError) as exc:
            self._avisar(f"vez indisponivel falha={type(exc).__name__}")
            if self.da_principal:
                self._incidente("travas_indisponiveis")
            return False
        return pegou and self.fd is not None

    def _pedir_adicional(self) -> bool:
        if self.recusa:
            self._avisar(self.recusa)
            return False
        if self.t.suspensa():
            self._avisar("conta suspensa: exige liberacao de uma pessoa")
            return False
        if not _existe(self.dir / "principal.visto"):
            self._avisar("vez sem a principal: adicional nao renova")
            return False
        fd = self._pegar("renovacao.lock")
        if fd is None:
            return False
        try:
            quer = self._pegar("principal.quer")   # conferido já com a trava: a principal avisa primeiro e só depois tenta pegá-la
            livre = quer is not None and self.t.posse() is None
            self._largar(quer)
            if livre:
                self._inicio = self.relogio()
                self._posse("vez")
        except (OSError, ValueError):
            self._largar(fd)
            raise
        if not livre:
            self._largar(fd)
            return False
        self.fd = fd
        return True

    def _posse(self, fase: str) -> None:
        g = self.guarda
        self.t.gravar_posse(desde=self._inicio, fase=fase, marca=g.marca if g else "", guardiao=g.dono() if g else [])

    def _pedir_principal(self) -> bool:
        inicio = self.relogio()
        self._desde = inicio if self._desde is None else self._desde
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "principal.visto").touch()
        while True:
            if self._quer is None:
                self._quer = self._pegar("principal.quer")   # um adicional conferindo a segura por um instante: tenta de novo
            fd = self._pegar("renovacao.lock")
            if fd is not None:
                try:
                    livre = self.t.posse() is None   # a trava pode ter caído com processos da adicional ainda vivos
                except (OSError, ValueError):
                    self._largar(fd)
                    raise
                if livre:
                    self.fd = fd
                    self._largar(self._quer)
                    self._quer = self._desde = None
                    self._resolvido()
                    return True
                self._largar(fd)
            agora = self.relogio()
            if agora - self._desde >= ESPERA_MAX_S:
                self._incidente("exclusividade_nao_obtida")
            if agora - inicio >= ESPERA_CICLO_S or self.parar.wait(0.5 if self._quer else 0.05):
                return False

    def comecar(self) -> None:
        """Logo antes de a prova existir. Daqui em diante, uma interrupção suspende a conta adicional."""
        if self.fd is None:
            raise RuntimeError("renovacao sem a trava")
        if not self.da_principal:
            self._posse("renovando")

    def limite(self) -> float | None:
        """Hora do servidor em que a adicional perde a vez. None na principal."""
        return None if self.da_principal or self._inicio is None else self._inicio + GUARDIAO_S

    def prazo(self, normal: float) -> float:
        """Prazo da prova. O da principal não muda; o da adicional acaba antes do guardião."""
        return normal if self.limite() is None else min(normal, self.limite() - self.relogio() - FIM_DA_PROVA_S)

    def terminar(self, incerto: bool = False) -> None:
        """Fim do ciclo. ``incerto``: a API não respondeu e pode ter atribuído. A principal segura um pouco; a adicional solta,
        porque nenhuma prova existe e, se a API repetir a atribuição, ela recomeça com o prazo inteiro."""
        if not incerto:
            self._incerto = None
        if self.fd is None:
            return
        if incerto and self.da_principal:
            agora = self.relogio()
            self._incerto = agora if self._incerto is None else self._incerto
            if agora - self._incerto < INCERTO_S:
                return
        if not self.da_principal:
            try:
                if self.guarda is not None and not self.guarda.limpar():
                    raise OSError("processos da prova ainda vivos")
                self.t.apagar_posse()
            except OSError:
                self._retida = True   # não solta; se não resolver, o guardião encerra aos 750 s
                self._avisar("CRITICO vez retida: nao foi possivel comprovar o fim da renovacao")
                return
        self._largar(self.fd)
        self.fd = self._inicio = None
        self._retida = False

    def fechar(self) -> None:
        self.terminar()
        self._largar(self._quer)
        self._quer = None


def vez_do_ambiente(avisar=lambda _m: None) -> Vez | None:
    d = _env("SIAA_VEZ_DIR")
    if not d:
        return None
    if not adicional():
        from canvas_remote.renovador import diretorio_renovacao

        return Vez(Path(d), True, avisar, incidentes=diretorio_renovacao() / "incidente_vez.json")
    from canvas_remote.guardiao import do_ambiente

    g = do_ambiente()
    return Vez(Path(d), False, avisar, conta_id=_env("SIAA_CONTA_ID"), guarda=g, recusa="" if g else "adicional sem guardiao: nao renova")


def conferir_limite() -> None:
    """Antes de cada credencial. Só vale na conta adicional: quem volta de uma parada encontra o prazo vencido ou o aviso, e não envia nada."""
    limite = _env("SIAA_VEZ_LIMITE")
    if not limite:
        return
    try:
        pode = agora_do_servidor() < float(limite) and not Travas(Path(_env("SIAA_VEZ_DIR")), _env("SIAA_CONTA_ID")).suspensa()
    except (OSError, ValueError):
        pode = False
    if not pode:
        raise RuntimeError("conta adicional sem a vez")


@contextmanager
def vez_da_prova():
    """Prova iniciada por uma pessoa: também não corre junto com a renovação de outra conta. A do renovador já tem a vez."""
    vez = None if _env("SIAA_VEZ_HERDADA") == "1" else vez_do_ambiente()
    if vez is None:
        yield
        return
    livre = False
    if vez.da_principal:
        try:
            vez.fd = vez._pegar("renovacao.lock")
            livre = vez.fd is not None and vez.t.posse() is None
        except (OSError, ValueError):
            pass
    else:
        livre = vez.pedir()
    if not livre:
        vez.terminar()
        raise RuntimeError(vez.recusa or "outra conta renovando neste servidor")
    try:
        vez.comecar()
        if vez.limite() is not None:
            os.environ["SIAA_VEZ_LIMITE"] = repr(vez.limite())
        yield
    finally:
        os.environ.pop("SIAA_VEZ_LIMITE", None)
        vez.terminar()


def liberar_conta(conta_id: str, encerrado: bool) -> int:
    """Ação de uma pessoa, depois de entender a interrupção. Nunca com a trava presa."""
    from canvas_remote.trava_executor import adquirir, liberar

    if not _env("SIAA_VEZ_DIR") or not _ID.fullmatch(conta_id) or conta_id == PRINCIPAL:
        print("uso: conta liberar CONTA [--conteiner-encerrado], com SIAA_VEZ_DIR")
        return 2
    t = Travas(Path(_env("SIAA_VEZ_DIR")), conta_id)
    try:
        fd = adquirir(t.trava)
    except RuntimeError:
        print("recusado: ha uma renovacao com a trava")
        return 1
    try:
        try:
            p = t.posse()
        except ValueError:
            p = {"conta": conta_id}   # ilegível: só com a confirmação abaixo
        if p is not None and p.get("conta") != conta_id:
            print("recusado: a posse e de outra conta")
            return 1
        if p is not None and not encerrado:
            print("recusado: a conta deixou processos sem conferir. Encerre o conteiner dela e repita com --conteiner-encerrado")
            return 1
        t.apagar_posse()
        t.aviso.unlink(missing_ok=True)
    finally:
        liberar(fd)
    print(f"{conta_id} liberada")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["impressao"]:
        conta = sys.stdin.read()
        if "@" not in conta:
            print("conta invalida")
            return 2
        print(impressao(conta))
        return 0
    if args[:1] == ["liberar"] and len(args) in (2, 3) and args[2:] in ([], ["--conteiner-encerrado"]):
        return liberar_conta(args[1], len(args) == 3)
    if args:
        print("uso: conta | conta impressao | conta liberar CONTA [--conteiner-encerrado]")
        return 2
    motivo = recusa()
    if motivo:
        print(f"dormente: {motivo}", flush=True)
        return DORMENTE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
