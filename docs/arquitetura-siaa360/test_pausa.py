"""Perda da pausa da fila, de ponta a ponta: prova, SIAA simulado, ponta remota em outro processo e um painel que disputa a mesma trava.

``python -m unittest test_pausa.<Classe>``; as classes podem rodar ao mesmo tempo.
"""
import json, os, subprocess, sys, tempfile, textwrap, threading, time, unittest
from pathlib import Path
from unittest import mock
import pausa_fila as pf, prova_paralela as pp, siaa_simulado as ss

def dorme(s): time.sleep(min(s, .3))
class Caso:
    """Um ensaio do plano ``par`` em que ``falha`` acontece quando o pedido ``no`` está em andamento."""
    def __init__(self, falha=None, no=None, graca=3, minutos=15, painel=True, **k):
        self.hora = None; self.P = P = ss.Painel()
        def preparar(m):
            self.m = P.mundo = m; self.pausa = P.pausa(minutos, graca=graca); assert self.pausa.abrir() is None
            def gatilho(n):
                if n == no: self.hora = time.monotonic(); falha(self)
            m.gatilho = gatilho
            if painel: P.consultar_sempre()
            return self.pausa
        k.setdefault("dormir", dorme); k.setdefault("original", "7"); self.linhas = []
        try: self.r = ss.ensaiar("par", preparar=preparar, registro=pp.Registro(tela=self.linhas.append), **k); self.usos, self.presa = list(P.usos), not P.livre()
        finally: self.pausa.soltar(); P.fechar()
    def depois(self, folga=0.): return [q for q in self.m.quando if q > self.hora + folga]
    def banco(self): self.P.sinal("caiu"); time.sleep(.1); self.P.passou("caiu")
    def ssh(self): self.pausa.lig.p.kill()
    def ate_expirar(self):
        while not self.pausa.causa and time.monotonic() < self.hora + 15: time.sleep(.05)
    def mudo(self): self.P.sinal("mudo")

class Base(unittest.TestCase):
    def confere(self, c, causa, volta=True):
        r = c.r; self.assertEqual((r["resultado"], r["motivo"], r["empresa_restaurada"]), ("inconclusiva", "pausa_perdida", volta), r); self.assertIn(r["pausa"], causa if isinstance(causa, tuple) else (causa,))
        self.assertLessEqual(r["pedidos"], 91); self.assertLess(r["segundos"], 600)
        for q in c.m.quando:   # nenhum pedido da prova começa com o painel dentro da fila
            self.assertFalse([u for u in c.P.usos if u[0] <= q < u[1]], "pedido durante a consulta do painel")
        if volta: self.assertEqual(c.m.estado("academico")["empresa"], "7")

class Consulta(Base):
    """A pausa cai com a prova lendo a sós (20) e com os dois módulos em andamento (45)."""
    def test_sem_falha(self):
        c = Caso(); self.assertEqual((c.r["resultado"], c.r["pausa"], c.r["pedidos"], c.usos, c.presa), ("aprovada", "mantida", 88, [], True))
    def test_banco_cai(self):
        """O caso do Codex: a trava some e a prova seguia até o fim como aprovada."""
        for no in (20, 45):
            with self.subTest(no): c = Caso(Caso.banco, no); self.confere(c, "banco_perdido"); self.assertEqual(len(c.P.usos), 1); self.assertLessEqual(len(c.m.quando), no + 2 + 3); self.assertEqual(c.r["pedidos_da_devolucao"], 3)
    def test_a_perda_para_sozinha_sem_nenhum_estrago_visivel(self):
        """Ninguém entra na fila e as telas seguem certas: só a conferência da pausa pode parar. Antes, eram 88 pedidos e aprovada."""
        for no in (10, 45):
            with self.subTest(no):
                c = Caso(Caso.banco, no, painel=False); self.confere(c, "banco_perdido"); self.assertLessEqual(c.r["pedidos"] - c.r["pedidos_da_devolucao"], no + 1)
    def test_ssh_cai(self):
        for no in (20, 45):
            with self.subTest(no): c = Caso(Caso.ssh, no); self.confere(c, ("conexao_encerrada", "envio_falhou")); self.assertLessEqual(len(c.m.quando), no + 2 + 3); self.assertGreater(c.depois(.5)[0] - c.hora, 1.5, "a trava antiga ainda valia")
    def test_ponta_remota_emudece(self):
        def f(c): c.mudo(); threading.Timer(6.5, c.P.passou, ("mudo",)).start()
        c = Caso(f, 45); self.confere(c, "sem_confirmacao"); self.assertLessEqual(len(c.m.quando), 45 + 2 + 3)
    def test_ultimo_pedido_da_consulta(self):
        """A pausa cai durante a última resposta: tudo certo na tela, e ainda assim não aprova."""
        c = Caso(Caso.banco, 85, painel=False); self.confere(c, "banco_perdido"); self.assertEqual(c.r["pares_validos"], 1)
    def test_defeito_visto_sem_pausa_nao_reprova(self):
        """Sem exclusividade, a diferença pode ter vindo da outra consulta."""
        c = Caso(lambda c: (c.banco(), setattr(c.m, "defeito", "nome")), 45); self.confere(c, "banco_perdido")
        self.assertEqual(json.loads(next(x for x in c.linhas if '"perdida"' in x))["causa"], "banco_perdido")

class Volta(Base):
    """A pausa cai durante a devolução, ou não volta."""
    def test_cai_durante_a_devolucao(self):
        for no in (86, 87, 88):
            with self.subTest(no): c = Caso(Caso.banco, no); self.confere(c, "banco_perdido"); self.assertEqual((c.r["pedidos"], c.r["pedidos_da_devolucao"]), (no + 3, no - 85 + 3)); self.assertEqual(len(c.P.usos), 1)
    def test_cai_no_ultimo_pedido_da_devolucao(self):
        """A tela confirma a empresa, mas a exclusividade já tinha acabado: devolve de novo, com a pausa retomada."""
        c = Caso(Caso.banco, 88, painel=False); self.confere(c, "banco_perdido"); self.assertEqual(c.r["pedidos_da_devolucao"], 6)
    def test_ssh_cai_durante_a_devolucao(self): c = Caso(Caso.ssh, 87); self.confere(c, ("conexao_encerrada", "envio_falhou")); self.assertEqual(c.r["pedidos_da_devolucao"], 5)
    def test_nao_devolve_enquanto_a_fila_estiver_ocupada(self):
        """O painel fica com a fila até o fim dos 600 s: nenhum pedido a mais, e a empresa fica para o ``devolver``."""
        for no in (45, 87):
            with self.subTest(no):
                extra = [0.]; dono = []
                def f(c): c.banco(); dono.append(c.P.pega()); assert dono[-1]
                c = Caso(f, no, painel=False, relogio=lambda: time.monotonic() + extra[0], dormir=lambda s: extra.__setitem__(0, extra[0] + s)); dono[-1].close()
                self.confere(c, "banco_perdido", volta=False); self.assertEqual(c.depois(.5), []); self.assertGreater(c.r["segundos"], 400)
    def test_cai_na_espera_de_um_pedido_sem_resposta(self):
        c = []
        def dormir(s):
            if s == pp.QUARENTENA_S and not c: c.append(1); caso[0].sinal("caiu"); time.sleep(.1); caso[0].passou("caiu")
            dorme(s)
        caso = []; antigo = ss.Painel.__init__
        def ini(p, *a): antigo(p, *a); caso.append(p)
        with mock.patch.object(ss.Painel, "__init__", ini): x = Caso(defeito="atrasado", dormir=dormir)
        self.confere(x, "banco_perdido"); self.assertTrue(x.r["pedido_sem_resposta"]); self.assertEqual(len(x.P.usos), 1)
    def test_pausa_acabando(self):
        """O tempo da pausa entra no orçamento: a consulta para antes, com a reserva da devolução inteira."""
        n = iter(range(10 ** 6))
        with mock.patch.object(pf.Pausa, "restante", lambda p: 900 if next(n) < 30 else 396): c = Caso()
        self.assertEqual((c.r["resultado"], c.r["motivo"], c.r["pausa"], c.r["pedidos"], c.r["empresa_restaurada"], c.usos), ("inconclusiva", "pausa_no_fim", "mantida", 33, True, []))
    def test_pausa_expira_do_outro_lado(self):
        with mock.patch.object(pf.Pausa, "restante", lambda p: 900): c = Caso(Caso.ate_expirar, 10, minutos=(pf.ABRIR_S + 8) / 60)
        self.confere(c, "expirada", volta=False); self.assertEqual(c.depois(5), [])   # o tempo da pausa acabou: retomar não dá outro

class Ponta(unittest.TestCase):
    """A pausa sozinha, com a ponta remota de verdade em outro processo."""
    def setUp(self): self.P = ss.Painel(); self.addCleanup(self.P.fechar)
    def abre(self, **k): p = self.P.pausa(**k); self.addCleanup(p.soltar); self.assertIsNone(p.abrir()); return p
    def solta_em(self, limite):
        i = time.monotonic()
        while not self.P.livre(): self.assertLess(time.monotonic() - i, limite); time.sleep(.02)
        return time.monotonic() - i
    def test_a_graca_cobre_o_pedido_em_andamento(self): self.assertGreaterEqual(pf.GRACA_S, pf.VALIDADE_S + pp.UM_PEDIDO_S + 5); self.assertGreaterEqual(60 * pp.PAUSA_MIN - pf.ABRIR_S, 600 + pp.QUARENTENA_S + 60)
    def test_segura_e_solta(self): p = self.abre(); self.assertFalse(self.P.livre()); self.assertTrue(p.confirmar()); p.soltar(); self.assertTrue(self.P.livre()); self.assertFalse(p.confirmar())
    def test_ocupada(self):
        s = self.P.pega(); p = self.P.pausa(); self.assertEqual(p.abrir(), "fila_ocupada"); s.close(); self.assertIsNone(p.abrir()); p.soltar()
    def test_comando_que_falha(self):
        for c in (["nao-existe-este-programa"], [sys.executable, "-c", "raise SystemExit(255)"]):
            with self.subTest(c): self.assertEqual(pf.Pausa(c, "", 15).abrir(), "pausa_falhou")
        self.assertEqual(pf.Pausa([sys.executable, "-c", pf.CARREGAR], "def TRAVA_DA_FILA(): raise OSError", 15).abrir(), "pausa_falhou")
    def test_perdida_nao_volta_sozinha(self):
        p = self.abre(); self.P.sinal("caiu"); time.sleep(.2); self.assertFalse(p.confirmar()); self.P.passou("caiu"); time.sleep(.3); self.assertFalse(p.confirmar()); self.assertEqual(p.causa, "banco_perdido"); self.assertIsNone(p.abrir()); self.assertTrue(p.confirmar())
    def test_queda_da_conexao_segura_so_durante_a_graca(self):
        """A ponta remota perde a entrada e a saída (BrokenPipeError ao responder) e ainda segura a trava pelo tempo combinado."""
        p = self.abre(graca=2); p.lig.p.kill(); t = self.solta_em(6); self.assertGreater(t, .8); self.assertFalse(p.confirmar())
    def test_sinal_de_vida_para(self):
        """Este programa congela: sem sinais, a ponta remota avisa e solta."""
        p = self.abre(graca=2); p.lig._manda = lambda x: None; t = self.solta_em(6); self.assertGreater(t, .8); self.assertFalse(p.confirmar()); self.assertIn(p.causa, ("sem_sinal", "sem_confirmacao"))
    def test_broken_pipe_ao_mandar_o_sinal(self):
        """O outro lado fecha a entrada, mas a conexão parece aberta."""
        falso = "import sys,os,time;n=int(sys.stdin.readline());sys.stdin.read(n);print('PAUSADA',flush=True);print(sys.stdin.readline(),flush=True);print(sys.stdin.readline(),flush=True);os.close(0);time.sleep(30)"
        p = pf.Pausa([sys.executable, "-c", falso], "", 15); self.addCleanup(p.soltar); self.assertIsNone(p.abrir()); i = time.monotonic()
        while not p.causa and time.monotonic() - i < 8: time.sleep(.05)
        self.assertEqual(p.causa, "envio_falhou"); self.assertFalse(p.confirmar())
    def test_retomar_nao_renova_os_15_minutos(self):
        """O teto conta da primeira abertura, com quantas retomadas houver; a ponta remota recebe só o que sobrou."""
        t = [1000.]; seg = []; antigo = pf._Ligacao.__init__
        def ini(l, comando, codigo, segundos): seg.append(segundos); self.assertIn(f"fim = agora() + {segundos};", codigo); antigo(l, comando, codigo, segundos)
        with mock.patch.object(pf, "relogio", lambda: t[0]), mock.patch.object(pf._Ligacao, "__init__", ini):
            p = self.P.pausa(15, graca=3); self.addCleanup(p.soltar); self.assertIsNone(p.abrir()); self.assertEqual(p.restante(), 880)
            for passou in (300, 400, 170): t[0] += passou; self.assertIsNone(p.abrir()); self.assertEqual(p.restante(), 900 - (t[0] - 1000) - pf.ABRIR_S)
            self.assertEqual(seg, [880, 580, 180, 10]); t[0] += 10; self.assertEqual(p.abrir(), "pausa_no_fim"); self.assertEqual(len(seg), 4); self.assertTrue(self.P.livre())
    def test_ponta_remota_solta_no_prazo_da_primeira(self):
        """Em tempo real: 4 s de pausa, retomada aos 2 s. A trava fica livre no prazo da primeira, não 4 s depois da segunda."""
        i = time.monotonic(); p = self.abre(minutos=(pf.ABRIR_S + 4) / 60); time.sleep(2); self.assertIsNone(p.abrir()); self.solta_em(6); self.assertLess(time.monotonic() - i, 4 + 2); self.assertFalse(p.confirmar())
    def test_confirmacao_velha_nao_serve(self):
        """O banco cai logo depois de uma confirmação: a pergunta seguinte já diz que não."""
        p = self.abre(); self.assertTrue(p.confirmar()); self.P.sinal("caiu"); time.sleep(.05); self.assertFalse(p.confirmar())

class Janela(unittest.TestCase):
    def test_programa_encerrado_no_meio(self):
        """Fechar a janela mata a prova: nenhum pedido a mais chega ao SIAA, e a fila continua presa enquanto o último pedido pode estar em andamento."""
        P = ss.pessoas(2); P[0]["matriculas"].pop(); m = ss.Mundo(P, original="7"); s = ss.servir(m); painel = ss.Painel(m); self.addCleanup(painel.fechar)
        filho = textwrap.dedent(f"""
            import sys; sys.path.insert(0, {str(Path(__file__).parent)!r})
            import pausa_fila as pf, prova_paralela as pp
            if __name__ == "__main__":
                base = "http://127.0.0.1:{s.server_port}"; p = pf.Pausa([sys.executable, "-c", {ss.SSH!r}, pf.CARREGAR], {painel.trava!r}, 15, graca=3); assert p.abrir() is None
                pp.Prova({P!r}, pp.Vigia(base, "x"), lambda mod, ck, ev: pp.Cliente(mod, ck, ev, base), pp.Registro(sys.argv[1]), "par", esperar_ping=False, pausa=p).rodar()
            """)
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "filho.py"); Path(f).write_text(filho, encoding="utf-8"); x = subprocess.Popen([sys.executable, f, os.path.join(t, "r")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            i = time.monotonic()
            while len(m.quando) < 45: self.assertLess(time.monotonic() - i, 40); self.assertIsNone(x.poll()); time.sleep(.01)
            x.kill(); x.wait(); morreu = time.monotonic(); painel.consultar_sempre(dura=.1); time.sleep(.5); n = len(m.quando); self.assertFalse(painel.usos)
            while not painel.usos: self.assertLess(time.monotonic() - morreu, 8); time.sleep(.02)
            self.assertGreater(painel.usos[0][0] - morreu, 1.5); self.assertEqual(len(m.quando), n); s.shutdown(); s.server_close()
if __name__ == "__main__": unittest.main()
