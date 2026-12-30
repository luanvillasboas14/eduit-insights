"""python -m unittest test_politica"""
import random, unittest
import politica_fila as pf
from politica_fila import P0, P1, P2, P3, P4, Config
def p(i, classe, criada=0, modulo="acad", sessao=None): return {"id": i, "classe": classe, "criada": criada, "modulo": modulo, "sessao": sessao}
def x(sessao="principal", modulo="acad", classe=P1): return {"sessao": sessao, "modulo": modulo, "classe": classe}
def quem(r): return r and r[0]["id"]
DUAS = Config(sessoes=("a", "b"))
class Politica(unittest.TestCase):
    def test_uma_operacao_por_via(self):
        self.assertIsNone(pf.escolher([p(1, P1, modulo="fin")], [x()], 0, Config()))
        m = Config(por_modulo=True); self.assertEqual(quem(pf.escolher([p(1, P1), p(2, P1, 1, "fin")], [x()], 5, m)), 2)
    def test_ordem(self): self.assertEqual(quem(pf.escolher([p(1, P4), p(2, P2, 1), p(3, P1, 2)], [], 3, Config())), 3)
    def test_campanha_velha_nao_passa_na_frente(self):
        c = [p(i, P3, 0) for i in range(300)] + [p(999, P1, 900)]
        self.assertEqual(quem(pf.escolher(c, [], 1000, Config(), socorros={P3: 990})), 999)
    def test_ninguem_espera_para_sempre(self):
        """Atendimento sem parar por 1 h: o lote ainda anda, e no máximo uma vez por minuto."""
        espera, soc, feitos = [p(-1 - i, P4) for i in range(100)], {}, 0
        for t in range(0, 3600, 10):
            espera.append(p(t, P1, t)); e = pf.escolher(espera, [], t, Config(), socorros=soc); espera.remove(e[0])
            if e[2]: soc[e[0]["classe"]] = t; feitos += 1
        self.assertTrue(55 <= feitos <= 60, feitos)
    def test_reserva_guarda_uma_via(self):
        self.assertIsNone(pf.escolher([p(1, P4)], [x("a", classe=P4)], 0, DUAS)); self.assertEqual(pf.escolher([p(1, P1)], [x("a", classe=P4)], 0, DUAS)[1], "b")
    def test_renovacao_fecha_so_a_sessao_dela(self):
        r = p(1, P0, 0, "*", "a"); self.assertIsNone(pf.escolher([r], [x("a")], 0, DUAS)); self.assertEqual(quem(pf.escolher([r], [], 0, DUAS)), 1)
        self.assertEqual(pf.escolher([p(2, P1)], [x("a", "*", P0)], 0, DUAS)[1], "b"); self.assertIsNone(pf.escolher([p(2, P1)], [x("principal", "*", P0)], 0, Config()))
    def test_sessao_caida_fica_de_fora(self):
        self.assertEqual(pf.escolher([p(1, P1)], [], 0, DUAS, fora={"a"})[1], "b"); self.assertIsNone(pf.escolher([p(1, P1)], [], 0, DUAS, fora={"a", "b"}))
    def test_teto_guarda_parte_para_o_atendimento(self):
        c = Config(teto_min=10); i = [(0, "principal")] * 7
        self.assertIsNone(pf.escolher([p(1, P2)], [], 30, c, inicios=i)); self.assertEqual(quem(pf.escolher([p(1, P1)], [], 30, c, inicios=i)), 1)
        self.assertIsNone(pf.escolher([p(1, P1)], [], 30, c, inicios=i + [(0, "principal")] * 3)); self.assertIsNotNone(pf.escolher([p(1, P1)], [], 61, c, inicios=i * 2))
    def test_pausa_de_lotes(self): self.assertIsNone(pf.escolher([p(1, P4), p(2, P3)], [], 9999, Config(pausar_lotes=True)))
    def test_sorteios_nunca_dividem_uma_via(self):
        rnd = random.Random(3)
        for _ in range(4000):
            c = Config(sessoes=tuple("abcd"[:rnd.randint(1, 4)]), por_modulo=rnd.random() < .5); ex = []; es = []
            for i in range(9):
                k = rnd.choice((0, 1, 1, 2, 3, 4)); es.append(p(i, k, rnd.randint(0, 300), "*" if k == 0 else rnd.choice(("acad", "fin", "*")), rnd.choice(c.sessoes) if k == 0 or rnd.random() < .3 else None))
            while (e := pf.escolher(es, ex, 300, c)): es.remove(e[0]); ex.append({**e[0], "sessao": e[1]})
            for i, y in enumerate(ex):
                for z in ex[i + 1:]: self.assertFalse(pf.choca(c, y, z), (y, z))
                if y["classe"] == P0: self.assertEqual([z for z in ex if z["sessao"] == y["sessao"]], [y])
    def test_consulta_inteira_ocupa_os_dois_modulos(self):
        c = Config(por_modulo=True); self.assertIsNone(pf.escolher([p(1, P1)], [x(modulo="*")], 0, c)); self.assertIsNone(pf.escolher([p(1, P1, modulo="*")], [x(modulo="fin")], 0, c))
    def test_renovacao_marcada_para_depois_nao_para_o_atendimento(self): self.assertEqual(quem(pf.escolher([{**p(1, P0, 0, "*", "principal"), "naoantes": 500}, p(2, P1)], [], 0, Config())), 2)
    def test_renovacao_sem_sessao_e_erro(self): self.assertRaises(ValueError, pf.escolher, [p(1, P0)], [], 0, Config())
    def test_renovacao_em_uma_nao_desliga_o_socorro_da_outra(self): self.assertEqual(pf.escolher([p(1, P0, 0, "*", "a"), p(2, P4), p(3, P1, 190)], [x("a")], 200, DUAS)[0]["id"], 2)
    def test_socorro_respeita_a_reserva(self): self.assertIsNone(pf.escolher([p(1, P4)], [x("a", classe=P4)], 999, DUAS))
    def test_p2_nao_fica_atras_de_trezentos_lotes(self):
        es, soc = [p(i, P4) for i in range(300)] + [p(900, P2, 50)], {}
        for t in range(200, 1000, 10):
            es.append(p(1000 + t, P1, t)); e = pf.escolher(es, [], t, Config(), socorros=soc); es.remove(e[0])
            if e[2]: soc[e[0]["classe"]] = t
            if e[0]["id"] == 900: return self.assertLessEqual(t, 260)
        self.fail("P2 parado")
    def test_sessao_menos_carregada(self): self.assertEqual(pf.escolher([p(1, P1), p(2, P1, 0, "fin", "a")], [x("a", "fin")], 0, Config(sessoes=("a", "b"), por_modulo=True))[1], "b")
class Reuso(unittest.TestCase):
    V = {"atendimento": 120, "cobranca": 0}
    def d(self, chave="k", fin="atendimento", **k): return {"chave": chave, "finalidade": fin, "classe": P3, **k}
    def test_divide_so_a_mesma_chave(self):
        self.assertEqual(pf.aproveitar(self.d(), [self.d()], [], 0, self.V)[0], "andamento"); self.assertIsNone(pf.aproveitar(self.d("outra"), [self.d()], [], 0, self.V))
    def test_validade_incompleta_e_novo(self):
        f = lambda **k: [{"chave": "k", "fim": 0, "completa": True, **k}]
        self.assertEqual(pf.aproveitar(self.d(), [], f(), 120, self.V)[0], "pronto")
        for a in ((self.d(), f(), 121), (self.d(), f(completa=False), 1), (self.d(fin="cobranca"), f(), 1), (self.d(novo=True), f(), 1)): self.assertIsNone(pf.aproveitar(a[0], [], a[1], a[2], self.V))
    def test_atendente_puxa_a_leitura_da_campanha(self): self.assertEqual((pf.promover(self.d(), P1)["classe"], pf.promover({"classe": P1}, P4)["classe"]), (P1, P1))
    def test_reinicio(self):
        i = [{"estado": "feito", "aluga_ate": 0, "tentativas": 1}, {"estado": "executando", "aluga_ate": 5, "tentativas": 1}, {"estado": "executando", "aluga_ate": 5, "tentativas": 3}, {"estado": "executando", "aluga_ate": 99, "tentativas": 1}]
        self.assertEqual([y["estado"] for y in pf.retomar_lote(i, 10)], ["feito", "aguardando", "falhou", "executando"])
class Simulador(unittest.TestCase):
    def test_capacidade_nunca_passa_do_limite_fisico(self):
        """Nenhuma via atende mais segundos de trabalho do que o relógio tem."""
        import simulador as s
        for arq in ("1", "1 modulos", "2"):
            q = s.capacidade(arq, "global"); fin = sum(g - 1.3 for g in s.GLOBAL) / 8; todo = 1.3 + fin + 2.6 + 3.5 / 2
            self.assertLess(q, 3600 / (fin if "modulos" in arq else todo) * int(arq[0]), arq)
if __name__ == "__main__": unittest.main()
