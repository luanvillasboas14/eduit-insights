"""Guardião da conta adicional. Não roda na principal, não usa Docker e não vê nada fora do próprio contêiner.

É o pai do renovador e segura a trava do servidor junto com ele: a trava só fica livre quando o guardião confirma que não sobrou nenhum
processo da renovação, nem os que mudaram de sessão ou de pai. Aos 750 s de posse ele grava ``suspensa.<conta>``, mata tudo, inclusive o navegador
deste contêiner, confere e só então solta. A conta não volta a renovar até uma pessoa rodar ``python -m canvas_remote.conta liberar``.

- **Guardião morto:** renovador e prova morrem com ele. ``posse.json`` continua lá, e a principal não começa enquanto existir. O próximo
  guardião mata o que sobrou, suspende a conta se havia renovação no meio, e só então apaga a posse.
- **Tudo congelado:** a trava continua presa e a principal espera, com incidente. Ao voltar, o relógio do servidor já contou o tempo parado.
- **Falha do disco das travas:** sem conseguir gravar a suspensão ou apagar a posse, não solta.

``python -m canvas_remote.guardiao``             com o renovador
``python -m canvas_remote.guardiao prova 480``   prova iniciada por uma pessoa
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from canvas_remote import conta

MARCA = "SIAA_GUARDIAO_MARCA"
PASSO_S, FALHA_S, ENCERRAR_S, REINICIO_S = 0.25, 10.0, 6.0, 30.0
_PDEATHSIG, _SUBREAPER = 1, 36


def _log(texto: str) -> None:
    print(f"guardiao {texto}", flush=True)


def _prctl(opcao: int, valor: int) -> None:
    import ctypes

    if ctypes.CDLL(None, use_errno=True).prctl(opcao, valor, 0, 0, 0) != 0:
        raise OSError("prctl recusado")


def morrer_com_o_pai(variavel: str) -> None:
    """SIGKILL neste processo quando quem o criou morrer. Sem a variável, nada muda."""
    pai = os.environ.get(variavel, "")
    if not pai:
        return
    _prctl(_PDEATHSIG, signal.SIGKILL)
    if os.getppid() != int(pai):   # morreu antes de o pedido valer
        os._exit(1)


def _processos() -> dict[int, tuple[int, str]]:
    """{pid: (pai, início)}, sem os que já morreram."""
    o = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                x = Path(f"/proc/{d}/stat").read_text(errors="replace").rpartition(")")[2].split()
            except OSError:
                continue
            if x[0] not in "ZX":
                o[int(d)] = (int(x[1]), x[19])
    return o


def _le(pid: int, nome: str) -> list[bytes]:
    try:
        return Path(f"/proc/{pid}/{nome}").read_bytes().split(b"\0")
    except OSError:
        return []


def restantes(raiz: int | None, marca: str, fora: set[int] = frozenset(), navegador: bool = False) -> set[int]:
    """Processos vivos da renovação: descendentes do guardião, os que levam a marca dele e, se pedido, o navegador do contêiner."""
    ps = _processos()
    achados, novos = set(), {raiz} if raiz else set()
    while novos:
        novos = {p for p, (pai, _) in ps.items() if pai in novos} - achados
        achados |= novos
    alvo = f"{MARCA}={marca}".encode()
    achados |= {p for p in ps if marca and alvo in _le(p, "environ")}
    if navegador:
        achados |= {p for p in ps if any(a.startswith(b"--remote-debugging-port=") for a in _le(p, "cmdline"))}
    return achados - set(fora) - {os.getpid()}


def matar(listar, limite: float = float("inf"), recolher=lambda: None) -> bool:
    """SIGKILL até duas listas vazias seguidas. Falso se ainda sobrou alguém no limite."""
    fim, vazias, aviso = time.monotonic() + limite, 0, time.monotonic() + 10
    while True:
        vivos = listar()
        vazias = 0 if vivos else vazias + 1
        if vazias == 2:
            return True
        for p in vivos:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        recolher()
        if time.monotonic() >= fim:
            return False
        if time.monotonic() >= aviso:
            _log(f"CRITICO {len(vivos)} processo(s) nao morrem; a trava continua presa")
            aviso += 60
        time.sleep(0.02)


class Guarda:
    """O lado do renovador (ou da prova manual): a trava compartilhada com o guardião e a limpeza no fim de cada ciclo."""

    def __init__(self, fd: int, marca: str, pid: int):
        self.fd, self.marca, self.pid = fd, marca, pid

    def limpar(self) -> bool:
        return matar(lambda: restantes(self.pid, self.marca, {self.pid}), 5.0)

    def dono(self) -> list:
        return identidade(self.pid)


def do_ambiente() -> Guarda | None:
    try:
        return Guarda(int(os.environ["SIAA_GUARDIAO_FD"]), os.environ[MARCA], int(os.environ["SIAA_GUARDIAO_PID"]))
    except (KeyError, ValueError):
        return None


def identidade(pid: int) -> list:
    return [os.uname().nodename, pid, _processos().get(pid, (0, ""))[1]]


class Guardiao:
    def __init__(self, diretorio: Path, conta_id: str, comando: list[str], unica: bool = False, limite: float = conta.GUARDIAO_S, relogio=conta.agora_do_servidor):
        self.t, self.comando, self.unica, self.limite, self.relogio = conta.Travas(diretorio, conta_id), comando, unica, limite, relogio
        self.marca, self.parar, self.fd, self.filho, self.rc = uuid.uuid4().hex, False, None, None, None

    def vencido(self, desde: float | None) -> bool:
        return desde is not None and self.relogio() - desde >= self.limite

    def _recolher(self) -> None:
        """Recolhe o renovador e os órfãos que vieram parar aqui."""
        while True:
            try:
                pid, estado = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            if self.filho is not None and pid == self.filho.pid:
                self.rc = self.filho.returncode = os.waitstatus_to_exitcode(estado)

    def _ate_conseguir(self, acao, nome: str) -> None:
        """Repete até o disco aceitar. Enquanto isso a trava e a posse ficam onde estão."""
        avisou = False
        while True:
            try:
                return acao()
            except OSError as exc:
                if not avisou:
                    _log(f"CRITICO {nome} falha={type(exc).__name__}; a trava continua presa")
                    avisou = True
                time.sleep(1.0)

    def _encerrar(self, marca: str, motivo: str | None, raiz: int | None) -> None:
        """Mata, confere e solta. Com ``motivo``, a conta fica suspensa e o navegador também sai: ele poderia terminar um login já enviado."""
        if motivo:
            try:
                self.t.suspender(motivo)   # antes de matar: quem voltar já encontra o aviso
            except OSError:
                pass                       # repetido abaixo, antes de soltar
        matar(lambda: restantes(raiz, marca, navegador=bool(motivo)), recolher=self._recolher)
        if motivo:
            self._ate_conseguir(lambda: self.t.suspender(motivo), "gravar a suspensao")
            _log(f"CRITICO conta suspensa motivo={motivo}; exige liberacao de uma pessoa")
        self._ate_conseguir(self.t.apagar_posse, "apagar a posse")
        conta.destravar(self.fd)

    def _abrir(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.fd = os.open(self.t.trava, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC)

    def limpar_anterior(self) -> bool:
        """Posse deixada por um guardião que morreu. Falso = ainda não dá para começar."""
        p = self.t.posse()
        if p is None:
            return True
        if p.get("conta") != self.t.conta:
            return False
        dono = p.get("guardiao") or []
        if len(dono) == 3 and dono[0] == os.uname().nodename and dono[1] != os.getpid() and _processos().get(dono[1], (0, ""))[1] == dono[2]:
            return False   # outro guardião vivo neste contêiner
        matar(lambda: restantes(None, str(p.get("marca") or "")), 5.0)
        if not conta.travar(self.fd):
            return False   # alguém ainda segura a trava: não morreu tudo
        _log("posse deixada por uma interrupcao; limpando")
        self._encerrar(str(p.get("marca") or ""), "interrompida" if p.get("fase") == "renovando" else None, None)
        return True

    def vigiar(self) -> None:
        """Acompanha um filho até ele acabar ou passar do limite."""
        self.rc = None
        env = {**os.environ, MARCA: self.marca, "SIAA_GUARDIAO_FD": str(self.fd), "SIAA_GUARDIAO_PID": str(os.getpid())}
        self.filho = subprocess.Popen(self.comando, env=env, pass_fds=(self.fd,), stdin=subprocess.DEVNULL)
        desde, fase, falha, saida = None, None, None, None
        while True:
            self._recolher()
            try:
                if not self.t.mesma(self.fd):
                    raise OSError("a pasta das travas foi trocada")
                p = self.t.posse()
                minha = p if p and p.get("marca") == self.marca else None
                desde, fase, falha = (float(minha["desde"]), minha.get("fase"), None) if minha else (None, None, None)
            except (OSError, ValueError, KeyError, TypeError):   # guarda o último valor lido
                falha = self.relogio() if falha is None else falha
            if self.vencido(desde):
                return self._encerrar(self.marca, "passou do limite", os.getpid())
            if falha is not None and self.relogio() - falha >= FALHA_S:
                return self._encerrar(self.marca, "travas ilegiveis", os.getpid())
            if self.rc is not None:
                return self._encerrar(self.marca, "interrompida" if fase == "renovando" else None, os.getpid())
            if self.parar:
                if saida is None:
                    saida = time.monotonic() + ENCERRAR_S
                    os.kill(self.filho.pid, signal.SIGTERM)
                elif time.monotonic() >= saida:
                    return self._encerrar(self.marca, "interrompida" if fase == "renovando" else None, os.getpid())
            time.sleep(PASSO_S)

    def _dormir(self, s: float) -> None:
        fim = time.monotonic() + s
        while not self.parar and time.monotonic() < fim:
            time.sleep(0.2)

    def rodar(self) -> int:
        aviso = None
        while not self.parar:
            try:
                self._abrir()
                pode = "" if self.limpar_anterior() else "aguardando outra renovacao"
                pode = "conta suspensa: exige liberacao de uma pessoa" if self.t.suspensa() else pode
            except (OSError, ValueError) as exc:
                pode = f"travas indisponiveis falha={type(exc).__name__}"
            if pode:
                if pode != aviso:
                    _log(pode)
                    aviso = pode
                if self.unica:
                    return 3
                self._dormir(5.0)
                continue
            aviso = None
            self.vigiar()
            _log(f"filho encerrou rc={self.rc}")
            if self.unica or self.rc in (0, 2):
                return self.rc if self.rc is not None else 1
            self._dormir(REINICIO_S)
        return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] != "prova":
        print("uso: python -m canvas_remote.guardiao [prova ARGUMENTOS]")
        return 2
    comando = [sys.executable, "-m", "canvas_remote.prova_sessao", *args[1:]] if args else [sys.executable, "-m", "canvas_remote.renovador"]
    if not conta.adicional() or not conta._env("SIAA_VEZ_DIR"):   # principal, ou servidor sem outra conta: como sempre foi
        os.execv(comando[0], comando)
    motivo = conta.recusa()
    if motivo:
        _log(f"recusa {motivo}")
        return 2
    _prctl(_SUBREAPER, 1)
    g = Guardiao(Path(conta._env("SIAA_VEZ_DIR")), conta._env("SIAA_CONTA_ID"), comando, bool(args))
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: setattr(g, "parar", True))
    return g.rodar()


if __name__ == "__main__":
    raise SystemExit(main())
