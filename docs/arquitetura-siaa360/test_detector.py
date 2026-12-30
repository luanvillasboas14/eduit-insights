"""python -m unittest test_detector. Pessoas fictícias; cada teste injeta um defeito e exige o veredito certo."""
import random, unittest
import detector_mistura as d
K = d.nova_chave()
def tit(n, i, **k): return {"rgm": f"9000{n}", "inst": "18", "empresa": "12", "portador": "1 - BANCO FICTICIO", "tela": "vencidos", "numero": f"{n}-{i}", "vencimento": f"0{i}/12/2026", "valor": 100 * n + i, **k}
def ped(op, i, f, ok=True): return {"op": op, "inicio": i, "fim": f, "ok": ok}
def pessoa(n, modulo="financeiro", **k):
    return {"pessoa": n, "modulo": modulo, "campos": [("rgm", f"9000{n}"), ("nome", f"FICTICIA {n}"), ("situacao", "Cursando")], "titulos": [tit(n, i) for i in (1, 2, 3)], "pedidos": [], **k}
A, B = pessoa(1), pessoa(2)
def com(t, base=A): return {**base, "titulos": t}
def j(leitura, antes=A, depois=None, outros=(B,), faltam=()): return d.julgar(leitura, antes, depois or antes, list(outros), K, faltam)
T = A["titulos"]

class Mistura(unittest.TestCase):
    def test_leitura_certa_em_qualquer_ordem(self): self.assertEqual(j(A), "igual"); self.assertEqual(j(com(T[::-1])), "igual")
    def test_troca_e_volta(self):
        """A -> B -> A: identidade certa nas duas pontas e títulos de B no meio."""
        self.assertEqual(j(com(B["titulos"])), "mistura")
    def test_um_titulo_alheio(self): self.assertEqual(j(com(T + B["titulos"][:1])), "mistura")
    def test_titulo_alheio_com_o_vinculo_da_pessoa_certa(self):
        """O programa anota a matrícula pedida; o título alheio chega com o rótulo de A e ainda assim é visto."""
        self.assertEqual(j(com(T[:2] + [{**B["titulos"][0], "rgm": T[0]["rgm"]}])), "mistura")
    def test_campo_alheio(self): self.assertEqual(j({**A, "campos": A["campos"][:1] + [("nome", "FICTICIA 2")]}), "mistura")
    def test_mistura_vence_mudanca_no_siaa(self): self.assertEqual(j(com(B["titulos"]), depois=com(T[:2])), "mistura")
    def test_terceira_pessoa(self): self.assertEqual(j(com([tit(7, 1)])), "divergente")
    def test_titulo_comum_as_duas_pessoas_repetido_pela_mistura(self):
        """A e B têm um título igual. A leitura de A volta com dois: o segundo só pode ser o de B."""
        comum = tit(9, 9); a, b = com([*T, comum]), com([*B["titulos"], comum], B)
        self.assertEqual(j(com([*T, comum, comum]), a, outros=[b]), "mistura")

class Multiplicidade(unittest.TestCase):
    def test_copia_a_mais(self): self.assertEqual(j(com([T[0], T[0]]), com(T[:1])), "divergente")
    def test_copia_a_menos(self): self.assertEqual(j(com(T[:1]), com([T[0], T[0]])), "incompleta")
    def test_parcelas_iguais_de_verdade(self): self.assertEqual(j(com([T[0], T[0], T[1]]), com([T[0], T[1], T[0]])), "igual")
    def test_campo_repetido(self):
        x = {**A, "campos": A["campos"] + [("situacao", "Cursando")]}; self.assertEqual(j(x), "mistura"); self.assertEqual(j(x, x), "igual"); self.assertEqual(j(A, x), "incompleta")
    def test_ausencia(self): self.assertEqual(j(com(T[:2])), "incompleta")
    def test_lista_vazia(self): self.assertEqual(j(com([])), "incompleta")
    def test_troca_de_valores_entre_dois_titulos(self):
        x = [{**T[0], "valor": T[1]["valor"]}, {**T[1], "valor": T[0]["valor"]}, T[2]]; self.assertEqual(j(com(x)), "divergente")
    def test_titulo_na_tela_errada(self): self.assertEqual(j(com([{**T[0], "tela": "pagos"}, *T[1:]])), "divergente")

class Associacao(unittest.TestCase):
    """Duas matrículas da mesma pessoa, em empresas e instituições diferentes."""
    M1, M2 = T, [tit(1, i, rgm="90011", inst="24", empresa="7", numero=f"p{i}", valor=900 + i) for i in (1, 2)]
    REF = com(M1 + M2)
    def test_certa(self): self.assertEqual(j(self.REF, self.REF), "igual")
    def test_titulos_trocados_entre_as_matriculas(self):
        x = [{**T[0], "rgm": "90011", "inst": "24", "empresa": "7"}, *self.M1[1:], {**self.M2[0], "rgm": T[0]["rgm"], "inst": "18", "empresa": "12"}, self.M2[1]]
        self.assertEqual(j(com(x), self.REF), "associacao")
    def test_cada_campo_do_vinculo(self):
        for k, v in (("rgm", "90011"), ("inst", "24"), ("empresa", "7"), ("portador", "49 - ASSESSORIA FICTICIA")):
            with self.subTest(k): self.assertEqual(j(com([{**T[0], k: v}, *T[1:]])), "associacao")
    def test_parcelas_iguais_em_matriculas_diferentes(self):
        """Mesmo número, vencimento e valor nas duas matrículas: ler as duas da mesma matrícula é erro de associação."""
        gemea = {**T[0], "rgm": "90011", "empresa": "7"}; ref = com([T[0], gemea])
        self.assertEqual(j(ref, ref), "igual"); self.assertEqual(j(com([T[0], T[0]]), ref), "associacao")
    def test_portadores_trocados(self):
        ref = com([T[0], {**T[1], "portador": "49 - X"}]); self.assertEqual(j(com([{**T[0], "portador": "49 - X"}, T[1]]), ref), "associacao")
    def test_titulo_sem_vinculo_e_recusado(self):
        for k in d.DO_VINCULO + d.DO_TITULO:
            with self.subTest(k): self.assertRaises(ValueError, j, com([{x: v for x, v in T[0].items() if x != k}]))

class Referencias(unittest.TestCase):
    def test_pagamento_durante_a_prova(self): self.assertEqual(j(A, depois=com(T[:2])), "mudou_no_siaa")
    def test_portador_mudou_durante_a_prova(self): self.assertEqual(j(A, depois=com([{**T[0], "portador": "49 - X"}, *T[1:]])), "mudou_no_siaa")
    def test_pessoas_iguais(self): self.assertEqual(j(A, outros=[{**A, "pessoa": 2}]), "nao_discrimina")
    def test_financeiro_igual_com_nome_diferente(self):
        """A tela de títulos não traz o nome. Nome diferente não ajuda a ver a troca."""
        self.assertEqual(j(A, outros=[com(T, B)]), "nao_discrimina")
        ac = lambda x: {**x, "modulo": "academico", "titulos": []}; self.assertEqual(j(ac(A), ac(A), outros=[ac(B)]), "igual")
    def test_um_parecido_entre_varios(self): self.assertEqual(j(A, outros=[B, com(T, pessoa(3))]), "nao_discrimina")
    def test_sem_outra_pessoa_nao_julga(self): self.assertRaises(ValueError, j, A, outros=[])
    def test_referencia_trocada_e_erro(self): self.assertRaises(ValueError, j, A, B)
    def test_telas_cegas(self): self.assertEqual(d.telas_cegas(A, B, K), ["a_vencer", "pagos"])
    def test_valor_comum_nao_e_mistura(self): self.assertIn(("situacao", "Cursando"), B["campos"]); self.assertEqual(j(A), "igual")

class Simultaneidade(unittest.TestCase):
    r = staticmethod(lambda *p: {"pedidos": list(p)}); SL = [("selecao", "leitura")]
    def n(self, x, y): return dict(d.simultaneidade(self.r(x), self.r(y)))
    def test_critica(self): self.assertEqual(self.n(ped("selecao", 0, 2), ped("leitura", 1, 3)), {("selecao", "leitura"): 1})
    def test_acessorio_nao_conta(self): self.assertEqual(self.n(ped("acessorio", 0, 2), ped("leitura", 0, 2)), {})
    def test_falha_nao_conta(self): self.assertEqual(self.n(ped("selecao", 0, 2), ped("leitura", 0, 2, False)), {})
    def test_encostar_nao_conta(self): self.assertEqual(self.n(ped("selecao", 0, 1), ped("leitura", 1, 2)), {}); self.assertEqual(self.n(ped("selecao", 0, 1), ped("leitura", .95, 2)), {})
    def test_curto_dentro_do_longo(self): self.assertEqual(self.n(ped("selecao", 0, 9), ped("leitura", 4, 4.1)), {("selecao", "leitura"): 1})
    def test_defeito_antigo_so_a_abertura_coincide(self):
        """Antes, um pedido qualquer sobreposto validava o par, mesmo com seleção e leitura em sequência."""
        a = self.r(ped("acessorio", 0, 1), ped("selecao", 1, 2), ped("leitura", 2, 3)); b = self.r(ped("acessorio", 0, 1), ped("selecao", 5, 6), ped("leitura", 6, 7))
        f = d.falta_evidencia(a, b, self.SL); self.assertEqual(f, self.SL); self.assertEqual(j(A, faltam=f), "sem_sobreposicao")
    def test_a_combinacao_errada_nao_serve(self):
        a, b = self.r(ped("leitura", 0, 1)), self.r(ped("leitura", 0, 1)); self.assertEqual(d.falta_evidencia(a, b, self.SL), self.SL); self.assertEqual(d.falta_evidencia(a, b, [("leitura", "leitura")]), [])
    def test_prova_sem_exigencia_e_erro(self):
        for e in ([], [("acessorio", "leitura")]): self.assertRaises(ValueError, d.falta_evidencia, self.r(), self.r(), e)
    def test_divergencia_vence_falta_de_sobreposicao(self): self.assertEqual(j(com(B["titulos"]), faltam=self.SL), "mistura")

class Registro(unittest.TestCase):
    def test_marca_nao_tem_dado(self):
        m = d.impressao(A, K); self.assertTrue(all(len(x) == 64 for x in m)); self.assertFalse(set(m) & set(d.impressao(A, d.nova_chave())))
    def test_campos_nao_se_confundem(self): self.assertNotEqual(d._marca(K, "m", "a", "bc"), d._marca(K, "m", "ab", "c")); self.assertNotEqual(d._marca(K, "m", "a\x1fb"), d._marca(K, "m", "a", "b"))
    def test_resumo(self):
        x = d.resumo(["igual"] * 20 + ["sem_sobreposicao"] * 5); self.assertEqual((x["validos"], x["parar"], round(x["teto_95"], 2)), (20, False, .14)); self.assertIsNone(d.resumo([])["teto_95"])
        for v in set(d.VEREDITOS) - set(d.CONTINUAM):
            with self.subTest(v): r = d.resumo(["igual"] * 99 + [v]); self.assertTrue(r["parar"]); self.assertIsNone(r["teto_95"])
        self.assertRaises(ValueError, d.resumo, ["qualquer"])
    def test_sorteios(self):
        """6 mil leituras com seis defeitos sorteados: todos vistos, nenhuma leitura certa acusada."""
        r = random.Random(1); P = [pessoa(i) for i in range(1, 9)]
        for _ in range(6000):
            a, b = r.sample(P, 2); t = [dict(x) for x in a["titulos"]]; k = r.randrange(3); caso = r.randrange(7)
            if r.random() < .5: t.append(dict(t[0])); a = com([dict(x) for x in t], a)   # metade das pessoas tem parcelas iguais
            certo = "igual"
            if caso == 1: t[k] = dict(r.choice(b["titulos"])); certo = "mistura"
            if caso == 2: t.append(dict(t[k])); certo = "divergente"
            if caso == 3: del t[k]; certo = "incompleta"
            if caso == 4: t[k]["empresa"] = "7"; certo = "associacao"
            if caso == 5: t[k]["portador"] = "49 - X"; certo = "associacao"
            if caso == 6: t[k]["valor"], t[(k + 1) % 3]["valor"] = t[(k + 1) % 3]["valor"], t[k]["valor"]; certo = "divergente"
            r.shuffle(t); self.assertEqual(j(com(t, a), a, outros=P), certo)
if __name__ == "__main__": unittest.main()
