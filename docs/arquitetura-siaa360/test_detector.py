"""python -m unittest test_detector. Pessoas fictícias; cada teste injeta um defeito e exige o veredito certo."""
import random, unittest
import detector_mistura as d
K = d.nova_chave()
def pessoa(n, modulo="financeiro", **k):
    return {"pessoa": n, "modulo": modulo, "campos": {"rgm": f"9000{n}", "nome": f"FICTICIA {n}", "situacao": "Cursando"}, "titulos": [(f"{n}-{i}", f"0{i}/12/2026", 100 * n + i) for i in (1, 2, 3)], "pedidos": [(0, 1, True)], **k}
A, B = pessoa(1), pessoa(2)
def j(leitura, antes=A, depois=A, outros=(B,), sim=3): return d.julgar(leitura, antes, depois, list(outros), K, sim)
class Detector(unittest.TestCase):
    def test_leitura_certa(self): self.assertEqual(j(A), "igual")
    def test_troca_e_volta(self):
        """A -> B -> A: identidade certa nas duas pontas e títulos de B no meio."""
        self.assertEqual(j({**A, "titulos": B["titulos"]}), "mistura")
    def test_um_titulo_alheio_no_meio(self): self.assertEqual(j({**A, "titulos": A["titulos"] + B["titulos"][:1]}), "mistura")
    def test_um_campo_alheio(self): self.assertEqual(j({**A, "campos": {**A["campos"], "nome": B["campos"]["nome"]}}), "mistura")
    def test_mistura_vence_mudanca_no_siaa(self): self.assertEqual(j({**A, "titulos": B["titulos"]}, depois={**A, "titulos": A["titulos"][:2]}), "mistura")
    def test_terceira_pessoa(self): self.assertEqual(j({**A, "titulos": [("7-1", "01/01/2027", 7)]}), "divergente")
    def test_lista_vazia_nao_e_aprovacao(self): self.assertEqual(j({**A, "titulos": []}), "incompleta")
    def test_pagamento_durante_a_prova(self): self.assertEqual(j(A, depois={**A, "titulos": A["titulos"][:2]}), "mudou_no_siaa")
    def test_sem_simultaneidade_nao_conta(self): self.assertEqual(j(A, sim=0), "sem_sobreposicao")
    def test_pessoas_iguais_nao_servem(self): self.assertEqual(j(A, outros=[{**A, "pessoa": 2}]), "nao_discrimina")
    def test_referencia_trocada_e_erro(self): self.assertRaises(ValueError, j, A, antes=B)
    def test_valor_comum_aos_dois_nao_e_mistura(self): self.assertEqual(j(A), "igual"); self.assertEqual(A["campos"]["situacao"], B["campos"]["situacao"])
    def test_sobreposicao(self):
        r = lambda *p: {"pedidos": p}
        self.assertEqual([d.sobrepostos(r((0, 2, True)), r(x)) for x in ((1, 3, True), (2, 3, True), (1, 3, False))], [1, 0, 0])
    def test_registro_nao_tem_dado(self):
        m = d.impressao(A, K); self.assertTrue(all(len(x) == 64 for x in m)); self.assertFalse(m & d.impressao(A, d.nova_chave()))
    def test_sorteios(self):
        """5 mil leituras: toda injeção de dado alheio é vista e nenhuma leitura certa é acusada."""
        r = random.Random(1); P = [pessoa(i) for i in range(1, 9)]
        for _ in range(5000):
            a, b = r.sample(P, 2); suja = r.random() < .5; t = list(a["titulos"])
            if suja: t[r.randrange(3)] = r.choice(b["titulos"])
            r.shuffle(t); self.assertEqual(j({**a, "titulos": t}, a, a, P), "mistura" if suja else "igual")
    def test_resumo(self):
        x = d.resumo(["igual"] * 20 + ["sem_sobreposicao"] * 5); self.assertEqual((x["validos"], x["parar"], round(x["teto_95"], 2)), (20, False, .14))
        self.assertTrue(d.resumo(["igual"] * 99 + ["mistura"])["parar"]); self.assertTrue(d.resumo(["divergente"])["parar"]); self.assertIsNone(d.resumo([])["teto_95"])
        self.assertFalse(d.resumo(["igual"] * 9 + ["incompleta"])["parar"]); self.assertTrue(d.resumo(["incompleta"] * 2)["parar"]); self.assertEqual(d.resumo(["incompleta"])["validos"], 0)
if __name__ == "__main__": unittest.main()
