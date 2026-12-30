"""Guardião da conta adicional com processos de verdade. Só Linux, sem navegador, sem rede e sem conta. ``python -m unittest test_guardiao``"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from canvas_remote import conta, guardiao as gd

# O guardião, com limite e esperas escolhidos pelo teste.
PAI = """
import sys, signal
from pathlib import Path
from canvas_remote import guardiao as g
g.REINICIO_S = 0.3; g.FALHA_S = 1.0; g._prctl(g._SUBREAPER, 1)
d, filho, modo, limite = sys.argv[1:]
G = g.Guardiao(Path(d), "conta2", [sys.executable, filho, modo, d], limite=float(limite))
signal.signal(signal.SIGTERM, lambda *_: setattr(G, "parar", True))
raise SystemExit(G.rodar())
"""
# O renovador: pega a vez, abre a prova, e a prova deixa filhos que fogem de sessão, de pai e de ambiente.
FILHO = """
import os, signal, subprocess, sys, time
from pathlib import Path
from canvas_remote import conta, guardiao as g, renovador as rv
modo, d = sys.argv[1], Path(sys.argv[2])
g.morrer_com_o_pai("SIAA_GUARDIAO_PID")
def anota(nome, pid):
    with open(d.parent / "pids", "a") as f: f.write(f"{nome} {pid}\\n")
v = conta.vez_do_ambiente(lambda m: print(m, flush=True))
parar = []; signal.signal(signal.SIGTERM, lambda *_: parar.append(1))
anota("renovador", os.getpid())
if modo == "real":
    class Api:
        n = 0
        def sondar(s, _i, livre): s.n += 1; return {"acao": "renovar", "execucao_id": "rn-" + "a" * 32} if livre and s.n == 1 else {"acao": "nenhuma"}
        def progresso(s, *_): return "ok"
        def concluir(s, _i, corpo): (d.parent / "concluiu").write_text(corpo["estado"]); return "ok"
    codigo = "import json,os,sys;from pathlib import Path;from canvas_remote import guardiao as g,conta;g.morrer_com_o_pai('SIAA_VEZ_PAI');conta.conferir_limite();Path(sys.argv[1]).write_text(json.dumps([(Path(os.environ['SIAA_VEZ_DIR'])/'posse.json').read_text(),os.environ['SIAA_VEZ_LIMITE']]))"
    rv.comando_prova = lambda *_a, **_k: [sys.executable, "-c", codigo, str(d.parent / "prova")]
    rv.url_api = lambda: "https://api.ficticia.test"
    r = rv.Renovador(rv.Dependencias(api=Api(), diretorio=d.parent / "r", executor_id="b" * 32, trava_livre=lambda: True, vez=v)); r.ciclo(); r.ciclo(); raise SystemExit(0)
while not v.pedir(): time.sleep(.05)
if modo.startswith("faltam"): v._inicio = conta.agora_do_servidor() - float(modo.split("=")[1])
if modo == "ocioso": v._posse("vez")
else:
    v.comecar()
    prova = '''
import os, signal, subprocess, sys, time
from canvas_remote import guardiao as g
g.morrer_com_o_pai("SIAA_VEZ_PAI"); signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGINT, signal.SIG_IGN)
dorme = [sys.executable, "-c", "import signal,time;signal.signal(15,signal.SIG_IGN);time.sleep(90)"]
def foge(nome, env):
    if os.fork() == 0:
        os.setsid(); p = subprocess.Popen(dorme, env=env)
        open(sys.argv[1], "a").write(f"{nome} {p.pid}\\\\n"); os._exit(0)
foge("fugiu", None); foge("sem_marca", {"PATH": os.environ["PATH"]})
open(sys.argv[1], "a").write(f"prova {os.getpid()}\\\\n"); time.sleep(90)
'''
    p = rv._iniciar_padrao([sys.executable, "-c", prova, str(d.parent / "pids")], {**os.environ, "SIAA_VEZ_PAI": str(os.getpid())}, v.fd)
while not parar: time.sleep(.05)
if modo != "ocioso": p.kill(); p.wait()
v.terminar()
"""


def vivo(pid: int) -> bool:
    return pid in gd._processos()


@unittest.skipUnless(sys.platform == "linux", "o guardião só existe no Linux")
class Real(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.raiz = Path(t.name)
        self.d = self.raiz / "vez"
        self.d.mkdir()
        (self.d / "principal.visto").touch()
        (self.raiz / "filho.py").write_text(FILHO)
        self.principal = conta.Vez(self.d, True, incidentes=self.raiz / "incidente.json")
        self.addCleanup(self.principal.fechar)
        self.navegador = self.sobe([sys.executable, "-c", "import time;time.sleep(90)", "--remote-debugging-port=1"])

    def sobe(self, comando, **env):
        p = subprocess.Popen(comando, env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), **env}, stdout=open(self.raiz / "saida", "a"), stderr=subprocess.STDOUT)

        def fim():
            for q in [p.pid, *self.pids().values()]:
                try:
                    os.kill(q, signal.SIGKILL)
                except OSError:
                    pass
            p.wait()
        self.addCleanup(fim)
        return p

    def guardiao(self, modo="renova", limite=750.0):
        return self.sobe([sys.executable, "-c", PAI, str(self.d), str(self.raiz / "filho.py"), modo, str(limite)], SIAA_VEZ_DIR=str(self.d), SIAA_CONTA_ID="conta2")

    def pids(self):
        f = self.raiz / "pids"
        return {n: int(p) for n, p in (x.split() for x in f.read_text().splitlines())} if f.exists() else {}

    def espera(self, condicao, s=15.0, nome=""):
        fim = time.monotonic() + s
        while time.monotonic() < fim:
            if x := condicao():
                return x
            time.sleep(0.01)
        self.fail(f"nao aconteceu: {nome}\n{(self.raiz / 'saida').read_text()[-1500:]}")

    def rodando(self, *nomes):
        nomes = nomes or ("renovador", "prova", "fugiu", "sem_marca")
        self.espera(lambda: set(nomes) <= set(self.pids()), nome="processos no ar")
        return self.pids()

    def tenta(self):
        """Uma tentativa da principal, sem esperar o ciclo de 25 s."""
        antes, conta.ESPERA_CICLO_S = conta.ESPERA_CICLO_S, 0
        try:
            return self.principal.pedir()
        finally:
            conta.ESPERA_CICLO_S = antes

    def principal_so_entra_com_todos_mortos(self, pids, s=15.0):
        """Tenta sem parar; no instante em que entra, ninguém da renovação pode estar vivo."""
        self.espera(self.tenta, s, "principal entrar")
        self.assertEqual([n for n, p in pids.items() if vivo(p)], [])

    @property
    def suspensa(self):
        f = self.d / "suspensa.conta2"
        return json.loads(f.read_text())["motivo"] if f.exists() else None

    def test_749_e_750(self):
        """Posse com 749 s: segue. Ao completar 750 s: encerrada."""
        g = self.guardiao("faltam=749")
        pids = self.rodando()
        posse = json.loads((self.d / "posse.json").read_text())
        fim = posse["desde"] + 750
        while conta.agora_do_servidor() < fim - 0.05:
            self.assertIsNone(self.suspensa)
            self.assertFalse(self.tenta())
            time.sleep(0.01)
        self.principal_so_entra_com_todos_mortos(pids, 5)
        self.assertLess(conta.agora_do_servidor() - fim, 3)
        self.assertEqual(self.suspensa, "passou do limite")
        self.assertIsNotNone(self.navegador.poll() or self.navegador.wait(2))
        self.assertIsNone(g.poll())

    def test_limite_puro(self):
        t = [0.0]
        g = gd.Guardiao(self.d, "conta2", [], relogio=lambda: t[0])
        for s, corta in ((0, False), (749, False), (749.99, False), (750, True), (781, True)):
            t[0] = 100.0 + s
            self.assertEqual((g.vencido(100.0), g.vencido(None)), (corta, False))

    def test_congelados_sao_encerrados(self):
        self.guardiao(limite=3)
        pids = self.rodando()
        [os.kill(p, signal.SIGSTOP) for p in pids.values()]
        self.assertFalse(self.tenta())
        self.principal_so_entra_com_todos_mortos(pids)
        self.assertEqual(self.suspensa, "passou do limite")

    def test_tudo_congelado_e_retomado(self):
        """Como um contêiner congelado: passa do limite sem ninguém agir. A principal não entra; ao voltar, tudo é encerrado antes."""
        g = self.guardiao(limite=2.5)
        pids = self.rodando()
        todos = [g.pid, *pids.values()]
        [os.kill(p, signal.SIGSTOP) for p in todos]
        fim = time.monotonic() + 4
        while time.monotonic() < fim:
            self.assertFalse(self.tenta())
            time.sleep(0.05)
        self.assertIsNone(self.suspensa)
        [os.kill(p, signal.SIGCONT) for p in todos]
        self.principal_so_entra_com_todos_mortos(pids)
        self.assertEqual(self.suspensa, "passou do limite")

    def test_guardiao_morto(self):
        """Renovador e prova morrem com ele. O que fugiu continua vivo: a trava cai, mas a principal não entra até o próximo guardião conferir."""
        g = self.guardiao()
        pids = self.rodando()
        g.kill()
        g.wait()
        self.espera(lambda: not vivo(pids["renovador"]) and not vivo(pids["prova"]), nome="renovador e prova morrerem")
        self.assertTrue(vivo(pids["fugiu"]))
        for _ in range(20):
            self.assertFalse(self.tenta())
        fd = os.open(self.d / "renovacao.lock", os.O_RDWR)
        self.assertTrue(conta.travar(fd))   # a trava, sozinha, já não protegeria
        os.close(fd)
        os.kill(pids["sem_marca"], signal.SIGKILL)   # sem marca e sem pai: ver o limite em DECISAO-ESPERA.md
        self.guardiao()
        self.principal_so_entra_com_todos_mortos(pids)
        self.assertEqual(self.suspensa, "interrompida")

    def test_renovador_morto_no_meio(self):
        self.guardiao()
        pids = self.rodando()
        os.kill(pids["renovador"], signal.SIGKILL)
        self.principal_so_entra_com_todos_mortos(pids)
        self.assertEqual(self.suspensa, "interrompida")

    def test_renovador_morto_sem_renovacao_volta_sozinho(self):
        self.guardiao("ocioso")
        a = self.rodando("renovador")["renovador"]
        self.espera(lambda: (self.d / "posse.json").exists(), nome="posse")
        os.kill(a, signal.SIGKILL)
        self.espera(lambda: self.pids()["renovador"] != a, nome="outro renovador")
        self.assertIsNone(self.suspensa)

    def test_reinicio_do_servidor(self):
        """Posse de outro contêiner, com a trava solta pelo sistema."""
        for fase, espera in (("renovando", "interrompida"), ("vez", None)):
            with self.subTest(fase):
                conta.Travas(self.d, "conta2").gravar_posse(desde=1.0, fase=fase, marca="f" * 32, guardiao=["outro", 7, "1"])
                self.assertFalse(self.tenta())
                g = self.guardiao("ocioso")
                self.espera(lambda: self.suspensa == espera and (fase == "renovando" or "renovador" in self.pids()), nome="limpeza")
                if fase == "renovando":
                    self.espera(self.tenta, nome="principal")
                    self.principal.terminar()
                    time.sleep(0.5)
                    self.assertEqual(self.pids(), {})   # suspensa: nem o renovador sobe
                g.terminate()
                g.wait(10)
                (self.d / "suspensa.conta2").unlink(missing_ok=True)

    def test_encerramento_ordenado_nao_suspende(self):
        for modo in ("ocioso", "renova"):
            with self.subTest(modo):
                (self.raiz / "pids").unlink(missing_ok=True)
                g = self.guardiao(modo)
                pids = self.rodando(*(("renovador",) if modo == "ocioso" else ()))
                self.espera(lambda: (self.d / "posse.json").exists(), nome="posse")
                g.terminate()
                self.assertEqual(g.wait(gd.ENCERRAR_S + 2), 0)
                self.assertEqual(([n for n, p in pids.items() if vivo(p)], self.suspensa, (self.d / "posse.json").exists()), ([], None, False))
                self.assertTrue(self.tenta())
                self.principal.terminar()

    def test_disco_das_travas_some(self):
        """Sem conseguir gravar a suspensão, mata tudo mas não solta. Quando o disco volta, conclui."""
        self.guardiao()
        pids = self.rodando()
        fd = os.open(self.d / "renovacao.lock", os.O_RDWR)
        self.addCleanup(os.close, fd)
        self.d.rename(self.raiz / "sumiu")
        self.espera(lambda: not any(vivo(p) for p in pids.values()), nome="todos morrerem")
        for _ in range(10):
            self.assertFalse(conta.travar(fd))
            time.sleep(0.05)
        (self.raiz / "sumiu").rename(self.d)
        self.principal_so_entra_com_todos_mortos(pids)
        self.assertEqual(self.suspensa, "travas ilegiveis")

    def test_renovador_de_verdade(self):
        """O ``Renovador`` do executor, com API e prova de mentira: posse durante a prova, credencial liberada e tudo solto no fim."""
        self.assertEqual(self.guardiao("real").wait(20), 0)
        posse, limite = json.loads((self.raiz / "prova").read_text())
        posse = json.loads(posse)
        self.assertEqual((posse["fase"], posse["conta"], posse["desde"] + 750), ("renovando", "conta2", float(limite)))
        self.assertTrue((self.raiz / "concluiu").exists())
        self.assertEqual((self.suspensa, (self.d / "posse.json").exists()), (None, False))
        self.assertTrue(self.tenta())

    def test_dois_guardioes(self):
        """Prova manual com o serviço no ar: o segundo não mexe no que o primeiro está fazendo."""
        self.guardiao()
        pids = self.rodando()
        r = subprocess.run([sys.executable, "-c", PAI.replace("limite=float(limite)", "unica=True, limite=float(limite)"), str(self.d), str(self.raiz / "filho.py"), "renova", "750"], env={**os.environ, "SIAA_VEZ_DIR": str(self.d), "SIAA_CONTA_ID": "conta2"}, timeout=20, capture_output=True, text=True)
        self.assertEqual((r.returncode, all(vivo(p) for p in pids.values()), self.suspensa), (3, True, None), r.stderr)


if __name__ == "__main__":
    unittest.main()
