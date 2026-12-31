"""Prazo absoluto de verdade, contra um servidor local que responde devagar. ``python -m unittest test_pedido_isolado.<Classe>``"""
import os, signal, socket, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock  # noqa: F401
import pedido_isolado as pi, prova_paralela as pp

FOLGA = 1.0   # criar e matar processo em máquina ocupada
class Servidor:
    """``modo``: corpo, cabecalho, chunked, mudo, enxurrada (não para de mandar) ou normal. Anota quando cada conexão foi cortada."""
    def __init__(self, modo):
        self.modo, self.pedidos, self.fechou = modo, [], []; self.s = socket.create_server(("127.0.0.1", 0)); self.url = f"http://127.0.0.1:{self.s.getsockname()[1]}/x"; threading.Thread(target=self.aceita, daemon=True).start()
    def aceita(self):
        while True:
            try: c, _ = self.s.accept()
            except OSError: return
            threading.Thread(target=self.atende, args=(c,), daemon=True).start()
    def atende(self, c):
        try:
            while d := c.recv(65536):
                self.pedidos.append((time.monotonic(), d.split(b" ")[0].decode())); m = self.modo
                if m == "normal": c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"); continue
                if m == "mudo": continue
                if m == "corpo": c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n"); [(c.sendall(b"x"), time.sleep(.1)) for _ in range(8)]; continue   # 0,8 s, cada pedaço em 0,1 s
                c.sendall(b"HTTP/1.1 200 OK\r\n" + (b"Transfer-Encoding: chunked\r\n\r\n" if m == "chunked" else b"\r\n" if m == "enxurrada" else b""))
                while True: c.sendall({"cabecalho": b"X", "chunked": b"1\r\nx\r\n", "enxurrada": b"x" * 65536}[m]); time.sleep(0 if m == "enxurrada" else .05)
        except OSError: pass
        self.fechou.append(time.monotonic())
    def fim(self): self.s.close()

class Prazo(unittest.TestCase):
    @classmethod
    def setUpClass(cls): pi.aquecer(6)
    def servidor(self, modo): s = Servidor(modo); self.addCleanup(s.fim); return s
    def pede(self, s, prazo=.4, tempo=(.1, .3)):
        m = pi.Mensageiro({}); i = time.monotonic(); r = m.pedir("GET", s.url, tempo=tempo, prazo=prazo); return m, r, time.monotonic() - i
    def test_o_timeout_do_requests_nao_basta(self):
        """O defeito da revisão: (0.1, 0.3) aceita uma resposta de 0,8 s."""
        import requests
        s = self.servidor("corpo"); i = time.monotonic(); self.assertEqual(requests.get(s.url, timeout=(.1, .3)).status_code, 200); self.assertGreater(time.monotonic() - i, .6)
    def test_corta_no_prazo(self):
        for modo in ("corpo", "cabecalho", "chunked", "mudo", "enxurrada"):
            with self.subTest(modo):
                s = self.servidor(modo); m, r, d = self.pede(s, tempo=(5, 5)); self.assertEqual(r, ("cortado", 0, "")); self.assertGreaterEqual(d, .39); self.assertLess(d, .4 + FOLGA); self.assertEqual(m.caixa, [])
    def test_nada_continua_depois_do_corte(self):
        """O processo morreu, a conexão caiu e nenhum pedido novo saiu dele."""
        s = self.servidor("cabecalho"); m = pi.Mensageiro({}); ps = []; antigo = pi._Processo.matar
        def matar(p): antigo(p); ps.append(p.p.exitcode)
        with unittest.mock.patch.object(pi._Processo, "matar", matar): m.pedir("GET", s.url, tempo=(5, 5), prazo=.4)
        self.assertEqual(len(ps), 1); self.assertIsNotNone(ps[0]); fim = time.monotonic(); time.sleep(.6); self.assertEqual(len(s.pedidos), 1); self.assertEqual(len(s.fechou), 1); self.assertLess(s.fechou[0], fim + .3)
    def test_normal_reaproveita_a_conexao(self):
        s = self.servidor("normal"); m, r, _ = self.pede(s, 5, (5, 5)); p = m.caixa[0]; self.assertEqual(r, ("ok", 200, "ok")); self.assertEqual(m.pedir("GET", s.url)[0], "ok"); self.assertIs(m.caixa[0], p); self.assertEqual(s.fechou, [])
    def test_outro_uso_nao_herda_nada(self):
        s = self.servidor("normal"); m, _, _ = self.pede(s, 5, (5, 5)); del m; m = pi.Mensageiro({"A": "b"}); self.assertEqual(m.pedir("GET", s.url)[0], "ok")
    def test_recusado_e_sem_rota(self):
        s = Servidor("mudo"); s.fim(); _, r, d = self.pede(s, 5, (1, 1)); self.assertIn(r[0], ("erro", "nao_enviado")); self.assertLess(d, 5)
    def test_interrompido_no_meio_mata_o_processo(self):
        s = self.servidor("mudo"); m = pi.Mensageiro({})
        class Tubo:
            def __init__(t, x): t.x = x
            def recv(t): time.sleep(.2); raise KeyboardInterrupt
            def __getattr__(t, n): return getattr(t.x, n)
        self.assertEqual(self.pede(self.servidor("normal"), 5)[1][0], "ok"); p = pi._Processo(); p.pronto = p.tubo.recv() == "pronto"; p.tubo = Tubo(p.tubo); m.caixa.append(p)
        p.tubo.x.send(("abrir", {})); self.assertRaises(KeyboardInterrupt, m.pedir, "GET", s.url); self.assertFalse(p.p.is_alive() if p.p._popen else True)
    def test_o_processo_tem_prazo_proprio(self):
        """Mesmo que este programa pare de contar, o processo sai sozinho."""
        s = self.servidor("cabecalho"); p = pi._Processo(); p.tubo.recv(); p.tubo.send(("abrir", {})); p.tubo.send(("pedir", "GET", s.url, {}, None, (5, 5), .4)); p.p.join(2); self.assertEqual(p.p.exitcode, 9)
    def test_programa_morto_leva_o_pedido(self):
        """O programa é morto à força no meio de um pedido: a conexão cai logo, sem ninguém para continuar."""
        s = self.servidor("mudo"); cod = f"import pedido_isolado as pi\nif __name__ == '__main__': pi.Mensageiro({{}}).pedir('GET', {s.url!r}, tempo=(60, 60), prazo=60)\n"
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "x.py"; f.write_text(cod); q = subprocess.Popen([sys.executable, str(f)], env={**os.environ, "PYTHONPATH": str(Path(pi.__file__).parent)})
            fim = time.monotonic() + 20
            while not s.pedidos and time.monotonic() < fim: time.sleep(.05)
            q.kill(); q.wait(); i = time.monotonic()
            while not s.fechou and time.monotonic() < i + 5: time.sleep(.05)
            self.assertTrue(s.fechou); self.assertLess(s.fechou[0] - i, 2); time.sleep(.3)
    @unittest.skipIf(os.name == "nt", "SIGSTOP só no Linux")
    def test_processo_congelado(self):
        s = self.servidor("normal"); m, _, _ = self.pede(s, 5, (5, 5)); os.kill(m.caixa[0].p.pid, signal.SIGSTOP); i = time.monotonic(); self.assertEqual(m.pedir("GET", s.url, prazo=.4)[0], "cortado"); self.assertLess(time.monotonic() - i, .4 + FOLGA)
class NaProva(unittest.TestCase):
    """O mesmo, pelos objetos que a prova usa."""
    def test_cliente(self):
        s = Servidor("cabecalho"); c = pp.Cliente("academico", "JSESSIONID=x", threading.Event(), s.url[:-2]); c.prazo = .4; pi.aquecer(1); i = time.monotonic()
        with self.assertRaisesRegex(pp.Parar, "sem_resposta"): c.pede("leitura", "GET", c.c.ENDPOINT)
        self.assertLess(time.monotonic() - i, .4 + FOLGA); s.fim()
    def test_vigia_divide_um_prazo_entre_os_quatro_pedidos(self):
        s = Servidor("corpo"); v = pp.Vigia(s.url[:-2], "x"); pi.aquecer(1); i = time.monotonic()
        with unittest.mock.patch.object(pp, "LEITURA_S", .5): self.assertRaisesRegex(pp.Parar, "session_api_sem_resposta", v.foto)
        self.assertLess(time.monotonic() - i, .5 + FOLGA); s.fim()
    def test_prazo_nunca_passa_do_declarado(self): self.assertEqual((pp.PEDIDO_S + pi.ENCERRAR_S, pp.LEITURA_S + pi.ENCERRAR_S), (pp.UM_PEDIDO_S, pp.FOTO_S))

if __name__ == "__main__": unittest.main()
