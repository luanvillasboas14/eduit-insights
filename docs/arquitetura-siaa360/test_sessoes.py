"""python -m unittest test_sessoes. Dados fictícios; os testes com threads usam um SIAA de brincadeira que guarda um aluno por via."""
import random, threading, time, unittest
from sessoes_prototipo import *

class R:
    def __init__(s): s.t = 0.0
    def __call__(s): return s.t
def dois(por_modulo=False, **k): r = R(); return r, Gestor([Sessao("a", "c1", "s1"), Sessao("b", "c2", "s2")], r, por_modulo, **k)
def motivo(t, f, *a):
    with t.assertRaises(Recusa) as e: f(*a)
    return e.exception.motivo

class Reservas(unittest.TestCase):
    def test_exclusiva_e_distribuida(self):
        _, g = dois(); x, y = g.reservar(MODULOS, "1"), g.reservar(MODULOS, "2"); self.assertEqual({x.sessao, y.sessao}, {"a", "b"}); self.assertIsNone(g.reservar(["academico"], "3")); g.liberar(x); self.assertEqual(g.reservar(["academico"], "3").sessao, x.sessao)
    def test_por_modulo(self):
        _, g = dois(True); v = [g.reservar([m], str(i)) for i, m in enumerate(MODULOS * 2)]; self.assertEqual(len({(r.sessao, r.modulos) for r in v}), 4); self.assertIsNone(g.reservar(["financeiro"], "5"))
    def test_reserva_dos_dois_modulos_exclui_as_vias(self): _, g = dois(True); g.reservar(MODULOS, "1", preferida="a"); self.assertIsNone(g.reservar(["financeiro"], "2", preferida="a"))
    def test_liberar_velha_nao_solta_a_nova(self):
        r, g = dois(); x = g.reservar(MODULOS, "1", 10, "a"); r.t = 11; y = g.reservar(MODULOS, "2", 90, "a"); self.assertFalse(g.liberar(x)); g.entregar(y); self.assertEqual(motivo(self, g.entregar, x), "reserva_vencida")
    def test_pedido_tem_de_caber_no_prazo(self): r, g = dois(); x = g.reservar(MODULOS, "1", 60); g.respondeu(x, g.pode_pedir(x, 40)); r.t = 25; self.assertEqual(motivo(self, g.pode_pedir, x, 40), "nao_cabe_no_prazo")
    def test_sem_confirmacao_recente_nao_comeca(self): r, g = dois(); r.t = VALIDADE_S + 1; self.assertIsNone(g.reservar(MODULOS, "1")); g.confirmar("b", "academico", 1); self.assertEqual(g.reservar(["academico"], "1").sessao, "b")

class Geracoes(unittest.TestCase):
    def test_renovou_no_meio(self):
        r, g = dois(); x = g.reservar(MODULOS, "1", 200, "a"); n = g.pedir_renovacao("a", MODULOS); self.assertFalse(g.comecar_renovacao(n)); r.t = DRENAGEM_S; self.assertTrue(g.comecar_renovacao(n)); self.assertEqual(motivo(self, g.entregar, x), "geracao_mudou")
    def test_quem_termina_na_drenagem_entrega(self):
        r, g = dois(); x = g.reservar(MODULOS, "1", 90, "a"); n = g.pedir_renovacao("a", MODULOS); self.assertIsNone(g.reservar(MODULOS, "2", preferida="a")); r.t = 5; g.entregar(x); g.liberar(x); self.assertTrue(g.comecar_renovacao(n))
    def test_noticia_velha_nao_derruba_sessao_nova(self):
        r, g = dois(); n = g.pedir_renovacao("a", ["academico"]); g.comecar_renovacao(n); g.concluir_renovacao(n, ["academico"]); self.assertFalse(g.expirou("a", "academico", 1)); self.assertEqual(g.estado()["a"]["academico"], "pode_iniciar")
    def test_keepalive_nao_muda_geracao(self): r, g = dois(); x = g.reservar(MODULOS, "1"); g.confirmar(x.sessao, "academico", 1); g.entregar(x)
    def test_conclusao_tardia_nao_publica(self):
        r, g = dois(); g.expirou("a", "academico", 1); n = g.pedir_renovacao("a"); g.comecar_renovacao(n); r.t = PRAZO_RENOVACAO_S + 1; self.assertEqual(motivo(self, g.concluir_renovacao, n, ["academico"]), "renovacao_encerrada"); self.assertEqual(g.estado()["a"]["academico"], "indisponivel")

class DuranteAReserva(unittest.TestCase):
    """A sessão muda de estado com a reserva em uso. O primeiro caso é a reprodução do Codex."""
    def nada_passa(self, g, r, quero):
        for f, a in ((g.pode_pedir, (r, 5)), (g.entregar, (r,))):
            with self.subTest(f.__name__): self.assertEqual(motivo(self, f, *a), quero)
    def test_expirou(self): _, g = dois(); r = g.reservar(["academico"], "1", preferida="a"); g.expirou("a", "academico", 1); self.nada_passa(g, r, "sessao_expirada")
    def test_expirou_um_dos_dois_modulos(self): _, g = dois(); r = g.reservar(MODULOS, "1", preferida="a"); g.expirou("a", "financeiro", 1); self.nada_passa(g, r, "sessao_expirada")
    def test_expirou_o_outro_modulo_nao_atinge(self): _, g = dois(True); r = g.reservar(["academico"], "1", preferida="a"); g.expirou("a", "financeiro", 1); g.respondeu(r, g.pode_pedir(r, 5)); g.entregar(r)
    def test_caiu_e_voltou_com_a_mesma_geracao(self):
        """O SIAA já recusou e voltou a aceitar a mesma sessão. Quem lia na recusa não entrega; quem chega depois, sim."""
        t, g = dois(); r = g.reservar(["academico"], "1", preferida="a"); g.expirou("a", "academico", 1); t.t = 5; g.confirmar("a", "academico", 1); self.nada_passa(g, r, "sessao_expirada"); g.liberar(r); self.assertTrue(g.reservar(["academico"], "2", preferida="a"))
    def test_ping_anterior_a_queda_nao_revive(self): t, g = dois(); t.t = 10; g.expirou("a", "academico", 1); t.t = 12; self.assertFalse(g.confirmar("a", "academico", 1, comecou=8)); self.assertEqual(g.estado()["a"]["academico"], "indisponivel"); self.assertTrue(g.confirmar("a", "academico", 1, comecou=11))
    def test_servidor_fora_e_de_volta(self):
        _, g = dois(); r = g.reservar(MODULOS, "1", preferida="a"); g.servidor("a", True); self.nada_passa(g, r, "sessao_fora"); g.servidor("a", False); self.nada_passa(g, r, "sessao_expirada")
    def test_confirmacao_vencida(self):
        t, g = dois(); r = g.reservar(MODULOS, "1", 5000, "a"); t.t = VALIDADE_S + 1; self.nada_passa(g, r, "sem_confirmacao")
    def test_resposta_boa_confirma(self): t, g = dois(); r = g.reservar(["academico"], "1", 5000, "a"); t.t = 900; g.respondeu(r, g.pode_pedir(r, 30)); t.t = 1800; g.respondeu(r, g.pode_pedir(r, 30)); g.entregar(r)
    def test_drenagem_so_aceita_pedido_que_termina_antes_dela(self):
        t, g = dois(); r = g.reservar(MODULOS, "1", 300, "a"); g.pedir_renovacao("a", MODULOS); g.respondeu(r, g.pode_pedir(r, 10)); t.t = 22; self.assertEqual(motivo(self, g.pode_pedir, r, 10), "em_manutencao"); g.entregar(r)
    def test_conta_bloqueada_nao_corta_leitura_viva(self): _, g = dois(); r = g.reservar(MODULOS, "1", preferida="a"); g.bloqueadas.add("c1"); g.respondeu(r, g.pode_pedir(r, 5)); g.entregar(r)
    def test_corrida_nunca_entrega_depois_da_mudanca(self):
        """Threads mudam o estado enquanto outra tenta entregar: toda entrega aceita aconteceu antes da mudança."""
        for muda in (lambda g: g.expirou("a", "academico", 1), lambda g: g.servidor("a", True), lambda g: g.comecar_renovacao(g.pedir_renovacao("a", MODULOS)) or None):
            for i in range(60):
                g = Gestor([Sessao("a", "c1")], time.monotonic); r = g.reservar(MODULOS, "1"); mudou = threading.Event(); ruim = []; b = threading.Barrier(2)
                def le():
                    b.wait()
                    while True:
                        antes = mudou.is_set()
                        try: g.entregar(r)
                        except Recusa: return
                        if antes: ruim.append(1); return
                x = threading.Thread(target=le); x.start(); b.wait(); g_antes = DRENAGEM_S; time.sleep(random.uniform(0, .0005))
                import sessoes_prototipo as sp; sp.DRENAGEM_S = 0
                try: muda(g)
                finally: sp.DRENAGEM_S = g_antes
                mudou.set(); x.join(5); self.assertFalse(x.is_alive()); self.assertEqual(ruim, [])

class Quarentena(unittest.TestCase):
    """Pedido sem resposta: o SIAA pode terminá-lo depois. A via espera antes de aceitar outra pessoa."""
    def test_liberar_com_pedido_em_aberto(self):
        t, g = dois(); r = g.reservar(["academico"], "1", 60, "a"); g.pode_pedir(r, 30); t.t = 30; self.assertEqual(motivo(self, g.entregar, r), "pedido_em_aberto"); g.liberar(r)
        self.assertIsNone(g.reservar(["academico"], "2", preferida="a")); self.assertEqual(g.reservar(MODULOS, "2").sessao, "b"); t.t = 30 + QUARENTENA_S; self.assertTrue(g.reservar(["academico"], "3", preferida="a"))
    def test_confirmacao_repetida_nao_encerra_o_pedido_seguinte(self):
        """Revisão do Codex: pedir, responder, pedir, repetir a primeira resposta, liberar. A via tem de esperar."""
        t, g = dois(); r = g.reservar(MODULOS, "1", 90, "a"); a = g.pode_pedir(r, 10); self.assertTrue(g.respondeu(r, a)); b = g.pode_pedir(r, 10)
        self.assertFalse(g.respondeu(r, a)); self.assertEqual(motivo(self, g.entregar, r), "pedido_em_aberto"); g.liberar(r); self.assertFalse(g.respondeu(r, b)); self.assertIsNone(g.reservar(MODULOS, "2", preferida="a"))
    def test_resposta_de_outra_reserva(self):
        _, g = dois(); x, y = g.reservar(MODULOS, "1"), g.reservar(MODULOS, "2"); a, b = g.pode_pedir(x, 10), g.pode_pedir(y, 10); self.assertFalse(g.respondeu(x, b)); self.assertTrue(g.respondeu(x, a)); g.entregar(x); self.assertEqual(motivo(self, g.entregar, y), "pedido_em_aberto")
    def test_consumidor_sumiu_com_pedido_em_aberto(self):
        """Ninguém libera: ao vencer a reserva, a via entra em quarentena sozinha."""
        t, g = dois(); r = g.reservar(["academico"], "1", 60, "a"); g.pode_pedir(r, 30); t.t = 61; self.assertIsNone(g.reservar(["academico"], "2", preferida="a")); t.t = 30 + QUARENTENA_S + 1; self.assertTrue(g.reservar(["academico"], "2", preferida="a"))
    def test_consumidor_sumiu_sem_pedido(self): t, g = dois(); g.reservar(["academico"], "1", 60, "a"); t.t = 61; self.assertTrue(g.reservar(["academico"], "2", preferida="a"))
    def test_por_modulo_so_o_modulo_espera(self): t, g = dois(True); r = g.reservar(["academico"], "1", 60, "a"); g.pode_pedir(r, 30); g.liberar(r); self.assertIsNone(g.reservar(["academico"], "2", preferida="a")); self.assertTrue(g.reservar(["financeiro"], "2", preferida="a"))
    def test_renovacao_nao_encerra(self):
        """A publicação nova pode ter o mesmo JSESSIONID (portal ainda aberto): o pedido atrasado ainda a atingiria."""
        t, g = dois(); r = g.reservar(MODULOS, "1", 60, "a"); g.pode_pedir(r, 30); g.liberar(r); n = g.pedir_renovacao("a", MODULOS); self.assertTrue(g.comecar_renovacao(n)); g.concluir_renovacao(n, MODULOS); self.assertIsNone(g.reservar(MODULOS, "2", preferida="a"))
    def test_dois_pedidos_ao_mesmo_tempo_na_reserva(self): _, g = dois(); r = g.reservar(MODULOS, "1"); g.pode_pedir(r, 5); self.assertEqual(motivo(self, g.pode_pedir, r, 5), "pedido_em_aberto")
    def test_atraso_do_servidor(self):
        """O servidor termina o pedido 90 s depois do limite local. Com quarentena, a pessoa 2 só entra depois disso."""
        for quarentena, lido in ((0, "pessoa 1"), (QUARENTENA_S, "pessoa 2")):
            import sessoes_prototipo as sp; antes = sp.QUARENTENA_S; sp.QUARENTENA_S = quarentena
            try:
                t, g = dois(); s = {}; r = g.reservar(["academico"], "1", 60, "a"); g.pode_pedir(r, 30); t.t = 30; g.liberar(r); efeito = 120; y = None
                while not y: t.t += 1; (s.update(aluno="pessoa 1") if t.t == efeito else None); y = g.reservar(["academico"], "2", 200, "a")
                s["aluno"] = "pessoa 2"
                while t.t < 125: t.t += 1; (s.update(aluno="pessoa 1") if t.t == efeito else None)
                self.assertEqual(s["aluno"], lido)
            finally: sp.QUARENTENA_S = antes

class Falhas(unittest.TestCase):
    def test_uma_sessao_expira_a_outra_atende(self):
        for m in MODULOS:
            _, g = dois(); g.expirou("a", m, 1); self.assertEqual(g.reservar(MODULOS, "1").sessao, "b"); n = g.pedir_renovacao("a"); self.assertEqual(n.modulos, (m,)); self.assertTrue(g.comecar_renovacao(n)); g.concluir_renovacao(n, [m]); self.assertEqual(g.reservar(MODULOS, "2").sessao, "a")
    def test_publicacao_parcial(self): _, g = dois(); [g.expirou("a", m, 1) for m in MODULOS]; n = g.pedir_renovacao("a"); g.comecar_renovacao(n); g.concluir_renovacao(n, ["financeiro"]); self.assertEqual(g.estado()["a"], {"academico": "indisponivel", "financeiro": "pode_iniciar"}); self.assertEqual(g.pedir_renovacao("a").modulos, ("academico",))
    def test_credencial_recusada_para_so_a_conta(self):
        _, g = dois(); g.expirou("a", "academico", 1); n = g.pedir_renovacao("a"); g.comecar_renovacao(n); g.concluir_renovacao(n, credencial_recusada=True); self.assertEqual(motivo(self, g.pedir_renovacao, "a"), "conta_bloqueada")
        self.assertEqual(g.estado()["a"]["financeiro"], "pode_iniciar"); g.expirou("b", "academico", 1); g.pedir_renovacao("b"); g.liberar_conta("c1"); self.assertTrue(g.pedir_renovacao("a"))
    def test_servidor_fora(self): _, g = dois(); g.servidor("a", True); self.assertEqual(g.reservar(MODULOS, "1").sessao, "b"); self.assertEqual(motivo(self, g.pedir_renovacao, "a", ["academico"]), "sessao_fora")
    def test_uma_renovacao_por_servidor(self):
        g = Gestor([Sessao("a", "c1"), Sessao("b", "c2")], R()); g.pedir_renovacao("a", MODULOS); self.assertEqual(motivo(self, g.pedir_renovacao, "b", MODULOS), "servidor_ja_renovando"); _, h = dois(); h.pedir_renovacao("a", MODULOS); h.pedir_renovacao("b", MODULOS)
    def test_renovacao_que_sumiu_libera_a_vez(self): r, g = dois(); n = g.pedir_renovacao("a", MODULOS); g.comecar_renovacao(n); r.t = PRAZO_RENOVACAO_S + 1; self.assertTrue(g.pedir_renovacao("a", MODULOS))

class MesmaConta(unittest.TestCase):
    def test_recusada_por_padrao(self): self.assertRaises(ValueError, Gestor, [Sessao("a", "c1"), Sessao("b", "c1", "s2")], R())
    def ensaio(self): r = R(); return r, Gestor([Sessao("a", "c1", "s1"), Sessao("b", "c1", "s2")], r, mesma_conta_experimental=True)
    def test_limite_e_da_conta(self):
        r, g = self.ensaio()
        for i in range(LIMITE_CONTA): n = g.pedir_renovacao("ab"[i % 2], MODULOS); self.assertEqual(motivo(self, g.pedir_renovacao, "ba"[i % 2], MODULOS), "conta_ja_renovando"); g.comecar_renovacao(n); g.concluir_renovacao(n, MODULOS)
        self.assertEqual({motivo(self, g.pedir_renovacao, s, MODULOS) for s in "ab"}, {"limite_da_conta"})
    def test_bloqueio_para_as_duas(self): r, g = self.ensaio(); n = g.pedir_renovacao("a", MODULOS); g.comecar_renovacao(n); g.concluir_renovacao(n, credencial_recusada=True); self.assertEqual(motivo(self, g.pedir_renovacao, "b", MODULOS), "conta_bloqueada")

class Siaa:
    """Um aluno por (sessão, módulo), como o real. Não sabe de reservas."""
    def __init__(s): s.v = {}
    def abre(s, via, p): time.sleep(random.uniform(0, .002)); s.v[via] = p
    def le(s, via): time.sleep(random.uniform(0, .002)); return s.v.get(via)
def carga(por_modulo, conferir=True, trava=True, lento=0.0, segundos=1.2, linhas=12):
    """Consultas de pessoas fictícias enquanto sessões expiram e renovam. Devolve (certas, erradas entregues, descartadas)."""
    g = Gestor([Sessao("a", "c1", "s1"), Sessao("b", "c2", "s2")], time.monotonic, por_modulo); siaa = Siaa(); fim = time.monotonic() + segundos; n = {"certas": 0, "erradas": 0, "descartadas": 0}; t = threading.Lock(); limite = .02 + lento
    def soma(k):
        with t: n[k] += 1
    def consulta(i):
        r = random.Random(i); k = 0
        while time.monotonic() < fim:
            k += 1; pessoa = (i, k); mods = [r.choice(MODULOS)] if por_modulo else MODULOS
            v = g.reservar(mods, str(i), .06) if trava else Reserva(0, r.choice("ab"), tuple(mods), (), 0, "")
            if not v: time.sleep(.001); continue
            try:
                visto = []
                for m in mods:
                    for f in (lambda: siaa.abre((v.sessao, m), pessoa), lambda: visto.append(siaa.le((v.sessao, m))), lambda: visto.append(siaa.le((v.sessao, m)))):
                        num = g.pode_pedir(v, limite) if trava and conferir else None
                        if lento and r.random() < .15: time.sleep(r.uniform(0, lento))
                        f()
                        if num: g.respondeu(v, num); g.respondeu(v, num)   # confirmação sempre em dobro
                if trava: g.entregar(v)
                soma("certas" if all(x == pessoa for x in visto) else "erradas")
            except Recusa: soma("descartadas")
            finally:
                if trava: g.liberar(v)
    def falhas():
        r = random.Random(99)
        while time.monotonic() < fim:
            time.sleep(.03); s = r.choice("ab"); m = r.choice(MODULOS); g.execucoes = {c: [] for c in g.execucoes}   # sem o limite, para renovar muitas vezes
            g.expirou(s, m, g.S[s].modulos[m].geracao)
            try: x = g.pedir_renovacao(s)
            except Recusa: continue
            for _ in range(200):
                if g.comecar_renovacao(x): break
                time.sleep(.001)
            siaa.abre((s, m), ("executor", 0)); g.concluir_renovacao(x, MODULOS)
    T = [threading.Thread(target=consulta, args=(i,)) for i in range(linhas)] + [threading.Thread(target=falhas)] * bool(trava); [x.start() for x in T]; [x.join() for x in T]; return n
class Concorrencia(unittest.TestCase):
    def test_sem_mistura_com_renovacoes(self):
        for p in (False, True):
            with self.subTest(p): n = carga(p); self.assertEqual(n["erradas"], 0, n); self.assertGreater(n["certas"], 60, n)
    def test_o_ensaio_enxerga_mistura(self): self.assertGreater(carga(True, trava=False)["erradas"], 0)
    def test_pedido_lento_so_e_seguro_com_a_conferencia_de_prazo(self):
        """Pedidos que às vezes demoram mais que a reserva. Conferindo o prazo antes de cada um, nada se mistura."""
        n = carga(True, lento=.03); self.assertEqual(n["erradas"], 0, n); self.assertGreater(n["certas"], 20, n)
class PedidoAtrasado(unittest.TestCase):
    def cena(self, conferir):
        """1 pega a via; o pedido dele demora além do prazo; 2 pega a via, abre a pessoa 2; chega o pedido de 1. O que 2 lê?"""
        r, g = dois(); s = {}; x = g.reservar(["academico"], "1", 60, "a"); r.t = 50
        try:
            if conferir: g.pode_pedir(x, 30)
            atrasado = lambda: s.update(aluno="pessoa 1")
        except Recusa: atrasado = lambda: None
        r.t = 61; y = g.reservar(["academico"], "2", 60, "a"); s["aluno"] = "pessoa 2"; atrasado(); lido = s["aluno"]; g.entregar(y); return lido
    def test_sem_conferir_entrega_a_pessoa_errada(self): self.assertEqual(self.cena(False), "pessoa 1")
    def test_conferindo_nao(self): self.assertEqual(self.cena(True), "pessoa 2")
class Comparacao(unittest.TestCase):
    def test_nenhuma_consulta_se_perde_e_nenhuma_via_dobra(self):
        import comparar as c
        for a, (ss, pm) in c.ARQ.items():
            for cen in ("ruim", "conta", "servidor"):
                with self.subTest(a=a, cen=cen):
                    d = c.Dia(a, cen, 60, 3); pico = [0]; anda = d.anda
                    def olha():
                        anda(); vias = [(v.sessao, m) for v, _ in d.andando.values() for m in v.modulos]; self.assertEqual(len(vias), len(set(vias))); pico[0] = max(pico[0], len(d.andando))
                    d.anda = olha; d.rodar(); abertas = {id(x[2]) for x in d.fila} | {id(x[2]) for _, x in d.andando.values()}
                    self.assertEqual(len(d.feitas) + len(abertas), len(d.todas)); self.assertLessEqual(pico[0], len(ss) * (2 if pm else 1)); self.assertLessEqual(max(map(len, d.g.execucoes.values())), c.HORAS * 3)
if __name__ == "__main__": unittest.main()
