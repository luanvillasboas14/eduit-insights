"""python -m unittest test_prova.<Classe>. Ensaio completo por HTTP em 127.0.0.1; as classes podem rodar em processos separados.

Conteudo, Sessao e Limpa sobem o SIAA simulado; as outras não usam rede.
"""
import io, json, re, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import prova_paralela as pp, siaa_simulado as ss

# defeito: (resultado, motivos aceitos). Um defeito que não aparece aqui faz o teste falhar.
ESPERADO = {
    "comum": ("reprovada", {"mistura"}), "aba": ("reprovada", {"mistura"}), "aba_academico": ("reprovada", {"mistura", "divergente"}), "nome": ("reprovada", {"mistura"}),
    "duplica": ("reprovada", {"divergente"}), "valor": ("reprovada", {"divergente"}), "portador": ("reprovada", {"divergente", "associacao"}), "matricula": ("reprovada", {"mistura", "divergente", "associacao"}),
    "some": ("inconclusiva", {"incompleta"}), "login": ("inconclusiva", {"sessao_recusada"}), "acesso_negado": ("inconclusiva", {"sessao_recusada"}), "erro500": ("inconclusiva", {"erro_do_siaa"}),
    "renova_sessao_viva": ("inconclusiva", {"geracao_mudou"}), "renova_sessao_morta": ("inconclusiva", {"geracao_mudou", "sessao_recusada"}), "renovando": ("inconclusiva", {"renovacao_em_curso"}),
    "ping_limpa_tela": ("inconclusiva", {"aluno_nao_abriu", "incompleta"}), "ping_sem_efeito": ("aprovada", {None}), "pings_repetidos": ("inconclusiva", {"pings_no_meio"}), "lento": ("inconclusiva", {"lentidao"}),
    "instavel": ("inconclusiva", {"tela_instavel_a_sos"}), "iguais": ("inconclusiva", {"pessoas_parecidas_demais"}), "sem_geracao": ("inconclusiva", {"geracao_desconhecida"}),
    "mesma_sessao": ("inconclusiva", {"modulos_com_a_mesma_sessao"}), "coluna": ("inconclusiva", {"tela_nao_reconhecida"}), "total": ("inconclusiva", {"tela_incompleta"})}

class Conteudo(unittest.TestCase):
    """Dado errado, faltando ou a mais, e falhas de resposta."""
    CASOS = ("comum", "aba", "aba_academico", "nome", "duplica", "valor", "portador", "matricula", "some", "login", "acesso_negado", "erro500")
    @classmethod
    def setUpClass(c):
        with ThreadPoolExecutor(6) as ex: c.R = dict(zip(c.CASOS, ex.map(lambda d: ss.ensaiar("piloto", d), c.CASOS)))
    def test_resultado(self):
        for d in self.CASOS:
            res, mot = ESPERADO[d]
            with self.subTest(d): self.assertEqual(self.R[d]["resultado"], res, self.R[d]["motivo"]); self.assertIn(self.R[d]["motivo"], mot)
    def test_para_na_hora(self):
        """Depois da resposta que trouxe o problema, nenhum lado começa outro pedido (fora a volta do seletor de empresa)."""
        for d in self.CASOS:
            if d == "aba_academico" or d not in self.R: continue
            u = self.R[d]["_prova"].ultimo; ruim = min((l for l in u.values() if l.diferente or not l.r["pedidos"][-1]["ok"]), key=lambda l: l.r["pedidos"][-1]["fim"]); fim = ruim.r["pedidos"][-1]["fim"]
            for l in u.values():
                with self.subTest(d): self.assertLess(max(p["inicio"] for p in l.r["pedidos"]), fim + .03)
    def test_restaura_so_com_sessao_boa(self):
        for d, r in self.R.items():
            if r["motivo"] in (None, "mistura", "divergente", "incompleta"):
                with self.subTest(d): self.assertTrue(r["empresa_restaurada"]); self.assertEqual(r["_mundo"].estado("academico")["empresa"], "12")

class Sessao(unittest.TestCase):
    """Renovação, keepalive, lentidão e condições que impedem a prova de começar."""
    CASOS = tuple(d for d in ESPERADO if d not in Conteudo.CASOS); setUpClass = classmethod(Conteudo.setUpClass.__func__); test_resultado = Conteudo.test_resultado
    def test_todos_os_defeitos_tem_esperado(self): self.assertEqual(set(ESPERADO), set(ss.DEFEITOS))
    def test_ping_sem_efeito_descarta_o_bloco_e_refaz(self):
        r = self.R["ping_sem_efeito"]; self.assertEqual((r["_prova"].descartados, r["pares_validos"]), (1, 5))
    def test_sem_simultaneo_antes_das_checagens(self):
        """Tela instável, pessoas parecidas ou geração desconhecida: a prova acaba sem nenhum pedido em paralelo."""
        for d in ("instavel", "iguais", "sem_geracao", "mesma_sessao", "coluna", "total"): self.assertFalse(self.R[d]["simultaneos"], d)

class Limpa(unittest.TestCase):
    def test_completa_e_registro_sem_dado(self):
        o = io.StringIO()
        with redirect_stdout(o): r = ss.ensaiar("completa", registro=pp.Registro())
        self.assertEqual((r["resultado"], r["motivo"], r["pares_validos"], r["teto_95"]), ("aprovada", None, 35, .082)); self.assertTrue(r["empresa_restaurada"])
        self.assertTrue(all(r["simultaneos"][k] >= 7 for k in ("selecao_x_selecao", "selecao_x_leitura", "leitura_x_selecao")))
        self.assertLess(r["pedidos"], pp.LIMITES["completa"]["pedidos"] * .85); print("\ncompleta:", r["pedidos"], "pedidos,", r["segundos"], "s no ensaio")
        w, t = r["_mundo"], o.getvalue(); proibido = list(w.M) + ["FICTICIA", "PESSOA", "COBRADORA", "CURSO"] + list(w.cookie.values()) + list(w.geracao.values()) + ["127.0.0.1", "rgm", "77,00"]
        self.assertEqual([x for x in proibido if x in t], []); self.assertGreater(len(t.splitlines()), 40)
        # alternância: cada pessoa passou pelos dois módulos e as empresas mudaram
        pares = [l for l in map(json.loads, t.splitlines()) if l["etapa"] == "par"]
        for m in pp.MODULOS: self.assertEqual({p[m] for p in pares}, {"p1", "p2", "p3", "p4"})
        self.assertEqual({(m, v) for m, v, _ in w.log}, {("academico", "GET"), ("academico", "POST"), ("financeiro", "GET"), ("financeiro", "POST")})

class Regras(unittest.TestCase):
    AG = datetime(2027, 1, 5, 14, 30, tzinfo=timezone(timedelta(hours=-3))); C = "a" * 40
    A = {"plano": "piloto", "data": "2027-01-05", "inicio": "14:00", "fim": "15:00", "commit": C, "autorizado_por": "responsavel", "fila_do_painel_pausada": True, "insights_api_sem_uso": True, "acompanhante_presente": True}
    def aut(self, limpo=True, piloto=None, agora=None, **k): return pp.conferir_autorizacao({**self.A, **k}, agora or self.AG, self.C, limpo, piloto)
    def test_autorizacao(self):
        self.assertEqual(self.aut(), [])
        for k in ({"data": "2027-01-04"}, {"fim": "14:20"}, {"commit": "b" * 40}, {"limpo": False}, {"autorizado_por": " "}, {"fila_do_painel_pausada": "sim"}, {"insights_api_sem_uso": False}, {"acompanhante_presente": False}, {"plano": "outro"}, {"extra": 1}):
            with self.subTest(k): self.assertTrue(self.aut(**k))
        for h, m in ((7, 30), (8, 59), (23, 0)): self.assertTrue(self.aut(agora=self.AG.replace(hour=h, minute=m), inicio="00:00", fim="23:59"))
    def test_completa_exige_piloto(self):
        self.assertTrue(self.aut(plano="completa")); self.assertTrue(self.aut(plano="completa", piloto={"plano": "piloto", "resultado": "inconclusiva"})); self.assertEqual(self.aut(plano="completa", piloto={"plano": "piloto", "resultado": "aprovada"}), [])
    def test_pessoas(self):
        self.assertEqual(pp.conferir_pessoas(ss.pessoas(2), "piloto"), []); self.assertEqual(pp.conferir_pessoas(ss.pessoas(4), "completa"), []); self.assertTrue(pp.conferir_pessoas(ss.pessoas(2), "completa"))
        p = ss.pessoas(2); p[0]["matriculas"].pop(); self.assertTrue(pp.conferir_pessoas(p, "piloto")); p = ss.pessoas(2); p[0]["nome"] = "x"; p[0]["matriculas"][0]["cpf"] = "1"; self.assertTrue(pp.conferir_pessoas(p, "piloto"))
    def test_real_sem_autorizacao_ou_terminal(self):
        with redirect_stdout(io.StringIO()): self.assertEqual(pp.main(["real"]), 2)
    def test_real_autorizado_mas_sem_pessoa_no_terminal(self):
        """Tudo em ordem, menos alguém digitando: nenhum objeto que fala com a rede chega a existir."""
        import os, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as t:
            f = lambda n, x: (p := os.path.join(t, n), open(p, "w").write(json.dumps(x)))[0]; args = ["--autorizacao", f("a", self.A), "--alunos", f("p", ss.pessoas(2)), "--registro", os.path.join(t, "r")]; o = io.StringIO()
            with mock.patch.object(pp, "conferir_autorizacao", return_value=[]), mock.patch.object(pp, "Vigia") as v, mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", io.StringIO("AUTORIZO PILOTO 2027-01-05\n")), redirect_stdout(o):
                self.assertEqual(pp.main(["conferir", *args]), 0); self.assertEqual(pp.main(["real", *args]), 2); v.assert_not_called(); self.assertFalse(os.path.exists(args[-1])); self.assertIn("Cancelado", o.getvalue())
    def test_registro_recusa_dado(self):
        g = pp.Registro(tela=lambda _: None)
        for d in ({"motivo": "FULANA DE TAL"}, {"motivo": "91000012"}, {"motivo": "a@b.c"}, {"rgm": 1}, {"erros": {"academico": "https://x"}}, {"motivo": ["x"]}):
            with self.subTest(d): self.assertRaises(ValueError, g, d)
        g({"motivo": "geracao_mudou", "academico": "p1"}); self.assertEqual(len(g.linhas), 1)
    def test_plano(self):
        ids = ["p1", "p2", "p3"]; c = pp.plano("completa", ids, "p4"); self.assertEqual((len(pp.plano("piloto", ["p1", "p2"])), len(c)), (5, 35)); self.assertRaises(ValueError, pp.plano, "completa", ids)
        aba = [p for p in c if p[0].startswith("aba")]; self.assertTrue(aba and all(p[1] == p[2] != p[3] for p in aba)); self.assertTrue({(p[1], p[2]) for p in c} >= {("p1", "p2"), ("p2", "p1")})

class Janela(unittest.TestCase):
    """O bloco começa logo depois de um ping dos dois módulos e não começa par que o próximo ping alcançaria."""
    def prova(self, idades):
        t = [0.]; ag = datetime(2027, 1, 5, tzinfo=timezone.utc); seq = iter(idades)
        class V:
            def foto(s): i = next(seq); return {"pings": {m: (ag + timedelta(seconds=t[0] - x)).isoformat() for m, x in zip(pp.MODULOS, i)}, "renovando": False}
        return pp.Prova(ss.pessoas(2), V(), None, None, relogio=lambda: t[0], dormir=lambda s: t.__setitem__(0, t[0] + s), agora=lambda: ag + timedelta(seconds=t[0]))
    def test_espera_os_dois(self): p = self.prova([(10, 200), (400, 400), (20, 30)]); p._janela(); self.assertEqual(p.rel(), 10)
    def test_desiste(self): self.assertRaises(pp.Parar, self.prova(iter(lambda: (500, 500), 0))._janela)
    def test_nao_comeca_par_perto_do_ping(self):
        p = self.prova([(100, 100), (215, 100)]); self.assertFalse(p._acabando(p.vigia.foto())); self.assertTrue(p._acabando(p.vigia.foto()))

class Telas(unittest.TestCase):
    def test_quadro_preso_e_viewstate_ficam_fora(self):
        t = pp.Tela('<input name="javax.faces.ViewState" value="SEGREDO"/><script>var a="S"</script><div id="x:dataTabletot"><table><tr data-ri="0"><td>OUTRO</td></tr></table></div><p>fica</p>')
        self.assertEqual((t.itens, t.linhas), ([("texto", "fica")], []))
    def test_linhas_repetidas_contam(self): self.assertEqual(len(pp.Tela('<table>' + '<tr data-ri="0"><td>1</td></tr>' * 2 + '</table>').linhas), 2)
    def test_html_torto(self): self.assertEqual(pp.Tela('<div><tr data-ri="0"><td>a<br>b</td></div><p>c').itens, [("linha", "a b"), ("texto", "c")])
    def test_total_declarado(self):
        h = '<table><tr><th>Nr Título</th><th>Vencimento</th><th>Total</th></tr></table><table>%s</table><script>scrollLimit:2</script>'; ln = '<tr data-ri="0"><td>1/6</td><td>01/01/2027</td><td>5,00</td></tr>'
        self.assertEqual(len(pp.titulos_da_tela(pp.Tela(h % (ln * 2)), h % (ln * 2), "vencidos", {})), 2)
        with self.assertRaises(pp.Parar) as e: pp.titulos_da_tela(pp.Tela(h % ln), h % ln, "vencidos", {})
        self.assertEqual(e.exception.motivo, "tela_incompleta")
if __name__ == "__main__": unittest.main()
