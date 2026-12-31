"""python -m unittest test_prova.<Classe>. Ensaio completo por HTTP em 127.0.0.1; as classes podem rodar em processos separados.

Conteudo, Sessao e Limpa sobem o SIAA simulado; as outras não usam rede.
"""
import hashlib, io, json, os, re, tempfile, time, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
import prova_paralela as pp, siaa_simulado as ss

# defeito: (resultado, motivos aceitos). Um defeito que não aparece aqui faz o teste falhar.
ESPERADO = {
    "comum": ("reprovada", {"mistura"}), "aba": ("reprovada", {"mistura"}), "aba_academico": ("reprovada", {"mistura", "divergente"}), "nome": ("reprovada", {"mistura"}),
    "duplica": ("reprovada", {"divergente"}), "valor": ("reprovada", {"divergente"}), "portador": ("reprovada", {"divergente", "associacao"}), "matricula": ("reprovada", {"mistura", "divergente", "associacao"}),
    "some": ("inconclusiva", {"incompleta"}), "login": ("inconclusiva", {"sessao_recusada"}), "acesso_negado": ("inconclusiva", {"sessao_recusada"}), "erro500": ("inconclusiva", {"erro_do_siaa"}),
    "renova_sessao_viva": ("inconclusiva", {"geracao_mudou"}), "renova_sessao_morta": ("inconclusiva", {"geracao_mudou", "sessao_recusada"}), "renovando": ("inconclusiva", {"renovacao_em_curso"}),
    "ping_limpa_tela": ("inconclusiva", {"aluno_nao_abriu", "incompleta"}), "ping_sem_efeito": ("aprovada", {None}), "pings_repetidos": ("inconclusiva", {"pings_no_meio"}), "lento": ("inconclusiva", {"lentidao"}),
    "instavel": ("inconclusiva", {"tela_instavel_a_sos"}), "iguais": ("inconclusiva", {"pessoas_parecidas_demais"}), "sem_selecao": ("inconclusiva", {"empresa_original_desconhecida"}), "seletor_fixo": ("inconclusiva", {"seletor_nao_confiavel"}),
    "nao_restaura": ("inconclusiva", {"empresa_nao_restaurada"}), "atrasado": ("inconclusiva", {"sem_resposta"}), "pingado": ("inconclusiva", {"sem_resposta"}), "sem_geracao": ("inconclusiva", {"geracao_desconhecida"}),
    "mesma_sessao": ("inconclusiva", {"modulos_com_a_mesma_sessao"}), "coluna": ("inconclusiva", {"tela_nao_reconhecida"}), "total": ("inconclusiva", {"tela_incompleta"})}

PAUSA = {"comando": ["ssh", "x"], "trava": "TRAVA_DA_FILA = None"}
def sha(f): return hashlib.sha256(open(f, "rb").read()).hexdigest()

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
        for d in ("instavel", "iguais", "sem_selecao", "seletor_fixo", "sem_geracao", "mesma_sessao", "coluna", "total"): self.assertFalse(self.R[d]["simultaneos"], d)

    def test_sem_devolver_a_empresa_nao_aprova(self):
        """Achado do Codex: 5 pares certos, cobertura completa e empresa trocada saíam como aprovada."""
        r = self.R["nao_restaura"]; self.assertEqual((r["pares_validos"], r["empresa_restaurada"]), (5, False)); self.assertNotEqual(r["_mundo"].estado("academico")["empresa"], "12")
        self.assertTrue(pp.conferir_autorizacao({**Regras.A, "plano": "completa", "fim": "18:00"}, Regras.AG, Regras.C, True, r))
    def test_sessao_trocada_nao_conta_como_devolvida(self):
        for d in ("renova_sessao_viva", "renovando", "seletor_fixo"): self.assertFalse(self.R[d]["empresa_restaurada"], d)

class Devolucao(unittest.TestCase):
    """Empresa original, fim da autorização e pedido sem resposta."""
    def test_volta_para_a_original(self):
        for o in ("12", "7", "24", "-1"):
            with self.subTest(o): r = ss.ensaiar("par", original=o); self.assertEqual((r["resultado"], r["empresa_restaurada"], r["_mundo"].estado("academico")["empresa"]), ("aprovada", True, o))
    def janela(self, seq):
        """A autorização acaba no meio: ``seq(n)`` diz quantos segundos restam na pergunta n."""
        n = iter(range(10 ** 6)); return ss.ensaiar("piloto", original="7", restante=lambda: seq(next(n)))
    def test_autorizacao_acaba_no_meio_do_bloco(self):
        r = self.janela(lambda n: 9999 if n < 220 else 149); self.assertEqual((r["resultado"], r["motivo"], r["empresa_restaurada"]), ("inconclusiva", "autorizacao_encerrada", True)); self.assertEqual(r["_mundo"].estado("academico")["empresa"], "7")
        self.assertGreater(sum(r["simultaneos"].values()), 0, "tinha de estar em um par")
    def test_autorizacao_some_e_nada_mais_e_pedido(self):
        """Arquivo apagado: nem a devolução é feita, e o resultado diz isso."""
        r = self.janela(lambda n: 9999 if n < 220 else 0); self.assertFalse(r["empresa_restaurada"]); self.assertLessEqual(len(r["_mundo"].log), 220)
    def test_sem_tempo_para_um_bloco_nao_comeca(self): r = self.janela(lambda n: pp.PING_MINIMO_S + pp.RESERVA_FIM_S - 1); self.assertEqual((r["motivo"], r["simultaneos"], r["empresa_restaurada"]), ("autorizacao_encerrada", {}, True))
    def test_pedido_sem_resposta_espera_antes_de_devolver(self):
        """O SIAA termina o pedido depois de desistirmos. Sem esperar, a troca atrasada desfaria a devolução."""
        dormiu = []; import time as t
        r = ss.ensaiar("par", "atrasado", dormir=lambda s: (dormiu.append(s), t.sleep(2))); self.assertEqual((r["motivo"], r["pedido_sem_resposta"], r["empresa_restaurada"], dormiu), ("sem_resposta", True, True, [pp.QUARENTENA_S])); self.assertEqual(r["_mundo"].estado("academico")["empresa"], "12")
    def test_pedido_sem_resposta_sem_tempo_de_esperar(self):
        """Restam só 200 s: não cabe esperar e devolver. Não tenta, e avisa."""
        t = [1e9]; antigo = pp.pi.Mensageiro.pedir
        def pede(s, *a, **k):
            r = antigo(s, *a, **k); t[0] = t[0] if r[0] == "ok" else 200; return r
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pede): r = ss.ensaiar("par", "atrasado", restante=lambda: t[0])
        self.assertEqual((r["motivo"], r["pedido_sem_resposta"], r["empresa_restaurada"]), ("sem_resposta", True, False))
    def test_um_par_ja_mostra_estado_comum(self):
        for d in ("comum", "aba", "aba_academico", "duplica", "valor"):
            with self.subTest(d): self.assertEqual(ss.ensaiar("par", d)["resultado"], "reprovada")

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
    A = {"plano": "piloto", "data": "2027-01-05", "inicio": "14:00", "fim": "15:00", "recuperacao_inicio": "14:00", "recuperacao_fim": "15:40", "commit": C, "alunos": "e" * 64, "pausa": "f" * 64, "autorizado_por": "responsavel", "pausar_fila_do_painel": True, "insights_api_sem_uso": True, "acompanhante_presente": True}
    def evidencia(self, plano="par", origem="real", commit=C, horas=2, ini=None, **k):
        """Registro como o da prova real, sem ter havido prova: só para testar a conferência."""
        g = pp.Registro(tela=lambda _: None); h = lambda m: (self.AG - timedelta(hours=horas) + timedelta(minutes=m)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); q = {"origem": origem, "commit": commit, "autorizacao": "d" * 64}; n = pp.PARES[plano]
        g({"etapa": "inicio", "plano": plano, **q, "hora": h(-5), **(ini or {})}); g.fechar({"etapa": "fim", "plano": plano, "resultado": "aprovada", "motivo": None, "pares_validos": n, "pares_previstos": n, "empresa_restaurada": True, "pedido_sem_resposta": False, "pausa": "mantida", **q, "hora": h(0), **k})
        return "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in g.linhas)
    def aut(self, limpo=True, anterior="", agora=None, **k):
        if anterior == "": anterior = self.evidencia()
        if "fim" in k and "recuperacao_fim" not in k: k["recuperacao_fim"] = (datetime.strptime(k["fim"], "%H:%M") + timedelta(minutes=40)).strftime("%H:%M")   # a janela de recuperação não pode ser o motivo da recusa
        return pp.conferir_autorizacao({**self.A, **k}, agora or self.AG, self.C, limpo, anterior)
    def test_autorizacao(self):
        self.assertEqual(self.aut(), [])
        for k in ({"data": "2027-01-04"}, {"fim": "14:20"}, {"commit": "b" * 40}, {"limpo": False}, {"autorizado_por": " "}, {"pausar_fila_do_painel": "sim"}, {"insights_api_sem_uso": False}, {"acompanhante_presente": False}, {"plano": "outro"}, {"alunos": "x"}, {"pausa": "x"}, {"extra": 1}):
            with self.subTest(k): self.assertTrue(self.aut(**k))
        for h, m in ((7, 30), (8, 59)): self.assertEqual(self.aut(plano="par", anterior=None, agora=self.AG.replace(hour=h, minute=m), inicio="05:00", fim="10:00", recuperacao_inicio="10:00"), ["horario proibido: abertura ou limpeza do servidor"])
    def test_janelas(self):
        """A janela de recuperação é explícita, começa durante a da prova e acaba de 30 a 60 min depois. Sem isso, a prova nem começa."""
        for k in ({"recuperacao_fim": "15:30"}, {"recuperacao_fim": "16:00"}, {"recuperacao_inicio": "15:00"}, {"recuperacao_inicio": "14:20"}, {"fim": "21:00", "recuperacao_fim": "22:00"}):
            with self.subTest(k): self.assertEqual(self.aut(**k), [])
        for k in ({"recuperacao_fim": "15:29"}, {"recuperacao_fim": "16:01"}, {"recuperacao_fim": "23:59"}, {"recuperacao_fim": "00:30"}, {"recuperacao_inicio": "13:59"}, {"recuperacao_inicio": "15:01"}, {"fim": "21:30", "recuperacao_fim": "22:10"}, {"recuperacao_fim": None}, {"recuperacao_fim": "25:00"}, {"recuperacao_inicio": "9:00"}, {"inicio": "15:00"}, {"inicio": "05:00", "fim": "06:00", "recuperacao_inicio": "05:00", "recuperacao_fim": "06:40"}):
            with self.subTest(k): self.assertTrue(pp.conferir_janelas({**self.A, **k})); self.assertTrue(self.aut(**k)); self.assertTrue(pp.conferir_recuperacao({**self.A, "plano": "par", **k}, self.AG, self.C, True))
        for falta in ("recuperacao_inicio", "recuperacao_fim"): self.assertEqual(pp.conferir_autorizacao({k: v for k, v in self.A.items() if k != falta}, self.AG, self.C, True), ["campos da autorizacao diferentes do esperado"])
    def test_cada_etapa_exige_a_anterior(self):
        E = self.evidencia; self.assertEqual(self.aut(plano="par", anterior=None), []); self.assertEqual(self.aut(plano="completa", fim="18:00", anterior=E("piloto")), [])
        for plano, ant in (("piloto", None), ("piloto", E(resultado="inconclusiva")), ("piloto", E(empresa_restaurada=False)), ("completa", E()), ("completa", E("piloto", empresa_restaurada=False)), ("completa", E("piloto", empresa_restaurada=None)), ("piloto", json.loads(E().splitlines()[-1]))):
            with self.subTest(plano=plano, ant=ant): self.assertTrue(self.aut(plano=plano, fim="18:00", anterior=ant))
    def test_janela_curta_nao_comeca(self): self.assertTrue(self.aut(fim="14:50")); self.assertTrue(self.aut(plano="completa", anterior=self.evidencia("piloto"), fim="15:30"))
    def test_evidencia_que_nao_serve(self):
        E = self.evidencia; bom = E(); L = bom.splitlines(True); casos = {"simulada": E(origem="simulada"), "sem origem": E(origem=None), "so o inicio real": E(origem="simulada", ini={"origem": "real"}), "outro commit": E(commit="b" * 40), "sem commit": E(commit=None),
            "velha": E(horas=24 * 8), "do futuro": E(horas=-1), "recente demais": E(horas=.5), "pares a menos": E("piloto", pares_validos=4), "com motivo": E(motivo="lentidao"), "pedido sem resposta": E(pedido_sem_resposta=True), "pausa perdida": E(pausa="banco_perdido"), "sem pausa": E(pausa="sem_pausa"),
            "vazia": "", "torta": "{", "lista": "[1]\n[2]", "so a ultima linha": L[-1], "sem a ultima": L[0], "duas provas": bom + bom, "simulada antes": E(origem="simulada") + bom, "editada": bom.replace('"pares_validos": 1', '"pares_validos": 1.0'), "linha a mais": L[0] + '{"etapa": "bloco"}\n' + L[1], "autorizacao diferente": E(ini={"autorizacao": "e" * 64})}
        self.assertEqual(pp.conferir_evidencia(bom, "par", self.C, self.AG), [])
        for nome, t in casos.items():
            with self.subTest(nome): self.assertTrue(pp.conferir_evidencia(t, "piloto" if nome == "pares a menos" else "par", self.C, self.AG))
    def test_ensaio_de_verdade_nunca_autoriza(self):
        """Revisão do Codex: o resultado de ``simulado par`` liberava o piloto real."""
        import os, tempfile
        with tempfile.TemporaryDirectory() as d: f = os.path.join(d, "r"); r = ss.ensaiar("par", registro=pp.Registro(f, lambda _: None)); t = open(f, encoding="utf-8").read()
        self.assertEqual((r["resultado"], r["origem"]), ("aprovada", "simulada"))
        e = pp.conferir_evidencia(t, "par", self.C, datetime.now(timezone.utc) + timedelta(hours=2)); self.assertIn("a etapa anterior foi simulada: so vale prova real", e); self.assertNotIn("registro anterior cortado ou alterado", e)
        self.assertTrue(self.aut(anterior={k: v for k, v in r.items() if k[0] != "_"}))
    def test_ensaio_nao_consegue_se_dizer_real(self):
        q = dict(origem="real", commit=self.C, autorizacao="d" * 64, pausa=pp.pf.Pausa([], "", 15)); v = pp.Vigia("http://127.0.0.1:9", "x"); p = ss.pessoas(2)
        for vigia, cliente, k in ((v, lambda *a: None, q), (object(), pp.Cliente, q), (v, pp.Cliente, {**q, "commit": None}), (v, pp.Cliente, {**q, "autorizacao": None}), (v, pp.Cliente, {**q, "origem": "outra"}), (v, pp.Cliente, {**q, "pausa": None}), (v, pp.Cliente, {**q, "pausa": mock.Mock()})): self.assertRaises(ValueError, pp.Prova, p, vigia, cliente, None, "par", **k)
        self.assertRaises(ValueError, ss.ensaiar, "par", **q); self.assertEqual(pp.Prova(p, v, pp.Cliente, None, "par", **q).quem, {k: x for k, x in q.items() if k != "pausa"}); self.assertEqual(pp.Prova(p, v, pp.Cliente, None, "par").quem["origem"], "simulada")
    def test_restante(self):
        r = lambda h, m, **k: pp.restante({**self.A, **k}, self.AG.replace(hour=h, minute=m)); self.assertEqual((r(14, 30), r(14, 59), r(15, 0), r(13, 59)), (1800, 60, 0, 0))
        self.assertEqual(r(21, 0, fim="23:30"), 3600); self.assertEqual(r(6, 0, inicio="05:00", fim="10:00"), 1800); self.assertEqual(r(7, 0, inicio="05:00", fim="10:00"), 0); self.assertEqual(pp.restante(self.A, self.AG + timedelta(days=1)), 0)
    def test_autorizacao_mudada_ou_apagada_encerra(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as t:
            f = os.path.join(t, "a"); open(f, "w").write(json.dumps(self.A)); p = pp.Permissao(pp.Arquivo(f), lambda: self.AG); self.assertEqual(p(), 1800)
            open(f, "w").write(json.dumps({**self.A, "fim": "20:00"})); self.assertEqual(p(), 0); open(f, "w").write(json.dumps(self.A)); self.assertEqual(p(), 1800); os.remove(f); self.assertEqual(p(), 0)
    def test_pessoas(self):
        self.assertEqual(pp.conferir_pessoas(ss.pessoas(2), "piloto"), []); self.assertEqual(pp.conferir_pessoas(ss.pessoas(4), "completa"), []); self.assertTrue(pp.conferir_pessoas(ss.pessoas(2), "completa"))
        p = ss.pessoas(2); p[0]["matriculas"].pop(); self.assertTrue(pp.conferir_pessoas(p, "piloto")); self.assertEqual(pp.conferir_pessoas(p, "par"), []); self.assertTrue(pp.conferir_pessoas(ss.pessoas(2), "par")); p = ss.pessoas(2); p[0]["nome"] = "x"; p[0]["matriculas"][0]["cpf"] = "1"; self.assertTrue(pp.conferir_pessoas(p, "piloto"))
    def test_real_sem_autorizacao_ou_terminal(self):
        with redirect_stdout(io.StringIO()): self.assertEqual(pp.main(["real"]), 2)
    def test_real_autorizado_mas_sem_pessoa_no_terminal(self):
        """Tudo em ordem, menos alguém digitando: nenhum objeto que fala com a rede chega a existir."""
        import os, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as t:
            f = lambda n, x: (p := os.path.join(t, n), open(p, "w").write(json.dumps(x)))[0]; P = ss.pessoas(2); P[0]["matriculas"].pop(); al = f("p", P); pa = f("f", PAUSA); args = ["--autorizacao", f("a", {**self.A, "plano": "par", "alunos": sha(al), "pausa": sha(pa)}), "--alunos", al, "--pausa", pa, "--registro", os.path.join(t, "r")]; o = io.StringIO()
            with mock.patch.object(pp, "conferir_autorizacao", return_value=[]), mock.patch.object(pp, "Vigia") as v, mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", io.StringIO("AUTORIZO PAR 2027-01-05\n")), redirect_stdout(o):
                self.assertEqual(pp.main(["conferir", *args]), 0); self.assertEqual(pp.main(["real", *args]), 2); v.assert_not_called(); self.assertFalse(os.path.exists(args[-1])); self.assertIn("Cancelado", o.getvalue())
    def test_autorizacao_serve_uma_vez(self):
        import os, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as t:
            f = lambda n, x: (p := os.path.join(t, n), open(p, "w").write(json.dumps(x)))[0]; P = ss.pessoas(2); P[0]["matriculas"].pop(); al = f("p", P); pa = f("f", PAUSA); aut = {**self.A, "plano": "par", "alunos": sha(al), "pausa": sha(pa)}; args = ["--autorizacao", f("a", aut), "--alunos", al, "--pausa", pa, "--registro", os.path.join(t, "r")]; o = io.StringIO(); term = io.StringIO("AUTORIZO PAR 2027-01-05\n" * 2); term.isatty = lambda: True; feitas = []
            class Falsa:
                def __init__(s, *a, **k): feitas.append(k)
                def interromper(s, *_): pass
                def rodar(s): return {"resultado": "aprovada"}
            ping = {"pings": {"academico": datetime.now(timezone.utc).isoformat()}}; conferiu = []
            PAUSA_OK = mock.Mock(return_value=None)
            with mock.patch.object(pp, "conferir_autorizacao", return_value=[]), mock.patch.object(pp.pf.Pausa, "abrir", PAUSA_OK), mock.patch.object(pp, "Prova", Falsa), mock.patch.object(pp.pf.Pausa, "soltar") as solta, mock.patch.object(pp, "esperar_pela_vez", return_value=None), mock.patch.object(pp.pi, "aquecer"), mock.patch.object(pp.Vigia, "foto", lambda _v: conferiu.append(time.monotonic()) or ping), mock.patch.object(pp, "Permissao", self.perm), mock.patch.object(pp.signal, "signal"), mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", term), redirect_stdout(o):
                self.assertEqual((pp.main(["real", *args]), pp.main(["real", *args]), pp.main(["conferir", *args])), (0, 2, 2))
            self.assertEqual(([k["origem"] for k in feitas], len(feitas[0]["autorizacao"])), (["real"], 64)); self.assertIn("ja usada", o.getvalue()); solta.assert_called_once(); self.assertLessEqual(feitas[0]["t0"], conferiu[0])   # a reconferência gasta tempo da prova
    class perm(pp.Permissao):
        def __init__(s, f): super().__init__(f, lambda: Regras.AG)
    def test_registro_recusa_dado(self):
        g = pp.Registro(tela=lambda _: None)
        for d in ({"motivo": "FULANA DE TAL"}, {"motivo": "91000012"}, {"motivo": "a@b.c"}, {"rgm": 1}, {"erros": {"academico": "https://x"}}, {"motivo": ["x"]}, {"commit": "FULANA"}, {"hora": "91000012"}, {"origem": "91000012"}):
            with self.subTest(d): self.assertRaises(ValueError, g, d)
        g({"motivo": "geracao_mudou", "academico": "p1"}); self.assertEqual(len(g.linhas), 1)
    def test_plano(self):
        ids = ["p1", "p2", "p3"]; c = pp.plano("completa", ids, "p4"); self.assertEqual((len(pp.plano("piloto", ["p1", "p2"])), len(c)), (5, 35)); self.assertRaises(ValueError, pp.plano, "completa", ids)
        aba = [p for p in c if p[0].startswith("aba")]; self.assertTrue(aba and all(p[1] == p[2] != p[3] for p in aba)); self.assertTrue({(p[1], p[2]) for p in c} >= {("p1", "p2"), ("p2", "p1")})

class Primeira(unittest.TestCase):
    """A primeira prova supervisionada (plano ``par``): um par, nada se repete, 85 pedidos mais a devolução, 10 minutos."""
    def test_orcamento_e_o_maximo_exato(self):
        ac, fin = 8, 6 + pp.PORTADORES; L = pp.LIMITES["par"]; self.assertEqual(L["pedidos"], 2 * 2 * (ac + fin) + ac + fin); self.assertEqual((L["pedidos"], L["pedidos"] + pp.DEVOLVER * pp.TENTATIVAS), (85, 91))
        r = ss.ensaiar("par"); self.assertEqual((r["resultado"], r["pedidos"], r["pedidos_da_devolucao"], len(r["_mundo"].log)), ("aprovada", 88, 3, 88))
    def test_estouro_do_orcamento_ainda_devolve(self):
        for n in (3, 40, 60, 84):
            with self.subTest(n), mock.patch.dict(pp.LIMITES["par"], pedidos=n): r = ss.ensaiar("par", original="7"); self.assertEqual((r["resultado"], r["motivo"], r["pedidos"], r["empresa_restaurada"], r["_mundo"].estado("academico")["empresa"]), ("inconclusiva", "teto_de_pedidos", n + 3, True, "7"))
    def test_nada_se_repete(self):
        r = ss.ensaiar("par", "ping_sem_efeito"); self.assertEqual((r["resultado"], r["motivo"], r["empresa_restaurada"]), ("inconclusiva", "pings_no_meio", True)); self.assertLessEqual(r["pedidos"], 88)
        with mock.patch.object(pp.dm, "falta_evidencia", return_value=[1]): r = ss.ensaiar("par")
        self.assertEqual((r["resultado"], r["motivo"], r["pedidos"], r["empresa_restaurada"]), ("inconclusiva", "sem_simultaneidade", 88, True))
    def test_ping_antes_do_par_impede_o_paralelo(self):
        r = ss.ensaiar("par", "ping_sem_efeito", depois=5); self.assertEqual((r["motivo"], r["simultaneos"], r["pedidos"], r["empresa_restaurada"]), ("pings_no_meio", {}, 37, True))
    def test_dez_minutos_com_tudo_dando_errado(self):
        """Consulta lenta até o limite, último pedido sem resposta e devolução no pior tempo: acaba em 600 s e com a empresa de volta."""
        t = [0.]; antigo = pp.pi.Mensageiro.pedir; estado = {"parou": False, "n": 0}
        def pede(s, metodo, url, *a, **k):
            if "/siaa_" not in url: t[0] += pp.FOTO_S / 4 if estado["parou"] else .5; return antigo(s, metodo, url, *a, **k)
            if not estado["parou"]:
                if t[0] < 202: t[0] += 6; return antigo(s, metodo, url, *a, **k)
                t[0] += pp.UM_PEDIDO_S; estado["parou"] = True; return "cortado", 0, ""
            t[0] += pp.UM_PEDIDO_S; estado["n"] += 1
            return ("cortado", 0, "") if estado["n"] == 3 else antigo(s, metodo, url, *a, **k)   # a primeira devolução cai no último pedido
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pede): r = ss.ensaiar("par", relogio=lambda: t[0], dormir=lambda s: t.__setitem__(0, t[0] + s))
        self.assertEqual((r["motivo"], r["empresa_restaurada"], r["pedidos_da_devolucao"]), ("sem_resposta", True, 6)); self.assertLessEqual(t[0], 600); self.assertGreater(t[0], 590)
    def test_resposta_pingada_e_cortada_e_a_empresa_volta(self):
        d = []; r = ss.ensaiar("par", "pingado", original="7", dormir=d.append); self.assertEqual((r["resultado"], r["motivo"], d, r["empresa_restaurada"], r["_mundo"].estado("academico")["empresa"]), ("inconclusiva", "sem_resposta", [180], True, "7")); self.assertLess(r["segundos"], 30)
    def test_reserva_paga_as_duas_tentativas(self):
        self.assertEqual(pp.RESERVA_FIM_S, 397); self.assertEqual(pp.RESERVA_FIM_S, pp.UM_PEDIDO_S + pp.QUARENTENA_S + 2 * pp.FOTO_S + pp.DEVOLVER * pp.TENTATIVAS * pp.UM_PEDIDO_S); self.assertEqual({x["reserva"] for x in pp.LIMITES.values()}, {397})
    def test_o_tempo_corre_desde_a_confirmacao(self):
        """O que passou entre a frase digitada e o primeiro pedido sai dos 600 s."""
        t = [1000.]; r = ss.ensaiar("par", relogio=lambda: t[0], t0=1000. - 204); self.assertEqual((r["motivo"], r["pedidos"], r["segundos"], r["empresa_restaurada"]), ("autorizacao_encerrada", 0, 204, True))
    def test_pedido_que_nao_encerra_nao_e_seguido_de_devolucao(self):
        n, antigo = [0], pp.pi.Mensageiro.pedir
        def pede(s, metodo, url, *a, **k):
            n[0] += "/siaa_" in url
            if n[0] == 5: raise pp.pi.NaoEncerrou
            return antigo(s, metodo, url, *a, **k)
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pede): r = ss.ensaiar("par")
        self.assertEqual((r["motivo"], r["empresa_restaurada"], r["pedidos_da_devolucao"], r["pedido_sem_resposta"]), ("pedido_nao_encerrou", False, 0, True))
    def test_depois_da_reserva_nenhuma_consulta_comeca(self):
        t = [0.]; antigo = pp.pi.Mensageiro.pedir; q = []
        def pede(s, metodo, url, *a, **k):
            if "/siaa_" in url: q.append(t[0]); t[0] += 9
            return antigo(s, metodo, url, *a, **k)
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pede): r = ss.ensaiar("par", relogio=lambda: t[0])
        self.assertEqual((r["motivo"], r["empresa_restaurada"]), ("autorizacao_encerrada", True)); self.assertLessEqual(q[-4], 203); self.assertLess(t[0], 260)
    def falha_na_devolucao(self, erro, vezes=1):
        """Erro no primeiro pedido da devolução."""
        dormiu, faltam, antigo = [], [vezes], pp.Leitura.tela_academica
        def tela(l):
            if l.p["id"] == "-" and faltam[0]: faltam[0] -= 1; l.cli.contador(); raise pp.Parar(erro)
            return antigo(l)
        with mock.patch.object(pp.Leitura, "tela_academica", tela): r = ss.ensaiar("par", original="7", dormir=dormiu.append)
        return r, dormiu
    def test_devolucao_tenta_de_novo(self):
        for erro, espera in (("erro_do_siaa", []), ("sem_conexao", []), ("sem_resposta", [])):   # um pedido atrasado da própria devolução só pode pôr a empresa original
            with self.subTest(erro): r, d = self.falha_na_devolucao(erro); self.assertEqual((r["empresa_restaurada"], d, r["_mundo"].estado("academico")["empresa"], r["pedidos_da_devolucao"]), (True, espera, "7", 4))
        r, _ = self.falha_na_devolucao("erro_do_siaa", 9); self.assertEqual((r["empresa_restaurada"], r["resultado"], r["motivo"]), (False, "inconclusiva", "empresa_nao_restaurada"))
        r, _ = self.falha_na_devolucao("sessao_recusada"); self.assertEqual((r["empresa_restaurada"], r["pedidos_da_devolucao"]), (False, 1))
    def test_session_api_fora_nao_impede_a_devolucao(self):
        antigo = pp.Vigia._le; n = iter(range(99))
        def le(v, c):
            if next(n) >= 9: raise pp.Parar("session_api_sem_resposta")   # duas fotos boas; a terceira falha com um cookie já lido
            return antigo(v, c)
        with mock.patch.object(pp.Vigia, "_le", le): r = ss.ensaiar("par", original="7")
        self.assertEqual((r["motivo"], r["empresa_restaurada"], r["_mundo"].estado("academico")["empresa"]), ("session_api_sem_resposta", True, "7"))
    def test_interromper(self):
        """Ctrl+C em vários pontos: nenhum pedido novo de consulta e a empresa volta."""
        for quando in (5, 20, 45, 70):
            with self.subTest(quando), redirect_stdout(io.StringIO()):
                antigo = pp.Prova._conta
                def conta(p):
                    if p.n == quando: p.interromper()
                    return antigo(p)
                with mock.patch.object(pp.Prova, "_conta", conta): r = ss.ensaiar("par", original="7")
                self.assertEqual((r["resultado"], r["motivo"], r["pedidos"], r["empresa_restaurada"], r["_mundo"].estado("academico")["empresa"]), ("inconclusiva", "interrompida_pela_pessoa", quando + 3, True, "7"))
    def test_corte_no_meio_de_um_pedido_espera_antes_de_devolver(self):
        antigo = pp.Leitura.ler; d = []
        def ler(l):
            if len(d) == 0 and l.p["id"] == "p2": raise KeyboardInterrupt
            return antigo(l)
        with mock.patch.object(pp.Leitura, "ler", ler): r = ss.ensaiar("par", dormir=d.append)
        self.assertEqual((r["motivo"], d, r["empresa_restaurada"]), ("interrompida_pela_pessoa", [180], True))
    def test_so_le_a_session_api(self):
        """Nenhum login, renovação ou escrita: na session-api, só GET em quatro endereços."""
        v = []; antigo = pp.pi.Mensageiro.pedir
        def pede(s, metodo, url, *a, **k): v.append((metodo, re.sub(r"^http://[^/]+|[?].*", "", url))); return antigo(s, metodo, url, *a, **k)
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pede): ss.ensaiar("par")
        self.assertEqual({x for x in v if not x[1].startswith("/siaa_")}, {("GET", x) for x in ("/session/academico", "/session/financeiro", "/history", "/renovacao/status")})
    def test_historico_tem_o_formato_da_session_api(self):
        """O campo da hora se chama ``ts``. O simulador usava outro nome e escondia que a prova real pararia no começo."""
        import ast
        arv = ast.parse((pp.RAIZ / "src" / "session_service.py").read_text(encoding="utf-8")); chaves = next(ast.literal_eval(n.value) for n in arv.body if isinstance(n, ast.Assign) and n.targets[0].id == "_HISTORY_KEYS")
        self.assertLessEqual(set(ss.Mundo(ss.pessoas(2)).hist[0]), set(chaves)); self.assertLessEqual({"ts", "module", "estado"}, set(chaves))
        m = ss.Mundo(ss.pessoas(2)); s = ss.servir(m); m.hist = [{"ts_utc": x.pop("ts"), **x} for x in m.hist]
        try: self.assertRaisesRegex(pp.Parar, "session_api_mudou", pp.Vigia(f"http://127.0.0.1:{s.server_port}", "x").foto)
        finally: s.shutdown(); s.server_close()
    def foto(self, idade, **k): return {"pings": {"academico": (datetime.now(timezone.utc) - timedelta(seconds=idade)).isoformat()}, "renovando": False, "ruins": set(), **k}
    def test_espera_o_ping_antes_de_confirmar(self):
        V = lambda *f: mock.Mock(foto=mock.Mock(side_effect=f)); q = dict(dizer=lambda _: None, dormir=lambda _: None)
        self.assertIsNone(pp.esperar_pela_vez(V(self.foto(200), self.foto(300), self.foto(4)), **q))
        for motivo, v in (("sem_ping", V(*[self.foto(200)] * 200)), ("renovacao_em_curso", V(self.foto(1, renovando=True))), ("modulo_sem_confirmacao", V(self.foto(1, ruins={"financeiro"}))), ("session_api_sem_resposta", V(pp.Parar("session_api_sem_resposta")))): self.assertEqual(pp.esperar_pela_vez(v, **q), motivo)
    def test_main_nao_gasta_a_autorizacao_a_toa(self):
        """Sem ping, com demora para digitar, com a janela curta ou com outros alunos: nada é consultado e a autorização continua valendo."""
        P = ss.pessoas(2); P[0]["matriculas"].pop()
        for nome, ping, idade, fim, troca in (("sem ping", "sem_ping", 1, "15:00", False), ("demorou", None, 90, "15:00", False), ("janela", None, 1, "14:39", False), ("alunos", None, 1, "15:00", True), ("fila ocupada", None, 1, "15:00", False)):
            with self.subTest(nome), tempfile.TemporaryDirectory() as t:
                f = lambda n, x: (p := os.path.join(t, n), open(p, "w").write(json.dumps(x)))[0]; al = f("p", P); pa = f("f", PAUSA); a = f("a", {**Regras.A, "plano": "par", "fim": fim, "alunos": sha(al), "pausa": sha(pa)})
                if troca: f("p", P[::-1])
                term = io.StringIO("AUTORIZO PAR 2027-01-05\n"); term.isatty = lambda: True
                with mock.patch.object(pp, "conferir_autorizacao", return_value=[]), mock.patch.object(pp, "conferir_pessoas", return_value=[]), mock.patch.object(pp, "Prova") as prova, mock.patch.object(pp.pf.Pausa, "abrir", return_value="fila_ocupada" if nome == "fila ocupada" else None), mock.patch.object(pp, "esperar_pela_vez", return_value=ping), mock.patch.object(pp.Vigia, "foto", return_value=self.foto(idade)), \
                     mock.patch.object(pp, "Permissao", Regras.perm), mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", term), redirect_stdout(io.StringIO()):
                    self.assertEqual(pp.main(["real", "--autorizacao", a, "--alunos", al, "--pausa", pa, "--registro", os.path.join(t, "r")]), 2)
                prova.assert_not_called(); self.assertFalse(os.path.exists(a + ".usada"))

class Recuperacao(unittest.TestCase):
    """``devolver``: janela própria, uma execução, orçamento e pausa dentro da autorização. Prova das 14:00 às 15:00; recuperação das 14:00 às 15:40."""
    def git(self, commit=Regras.C, sujo=""): return lambda *a: commit if a[0] == "rev-parse" else sujo
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.t = t.name; P = ss.pessoas(2); P[0]["matriculas"].pop()
        self.m = ss.Mundo(P, original="7"); s = ss.servir(self.m); self.addCleanup(s.server_close); self.addCleanup(s.shutdown); self.painel = ss.Painel(); self.addCleanup(self.painel.fechar)
        self.base = f"http://127.0.0.1:{s.server_port}"; self.a, self.pa, self.r = (os.path.join(self.t, x) for x in "afr"); open(self.pa, "w").write(json.dumps(PAUSA)); self.autoriza()
        g = pp.Registro(self.r, lambda _: None); g({"etapa": "inicio", "origem": "real", "autorizacao": sha(self.a)}); g({"etapa": "empresa", "original": "7", "sessao": pp._sessao(pp.Vigia(self.base, "x").foto())}); self.m.estado("academico")["empresa"] = "12"; self.m.conta = 0
    def autoriza(self, **k): open(self.a, "w").write(json.dumps({**Regras.A, "plano": "par", "pausa": sha(self.pa), **k}))
    def reg(self, **d): pp.Registro(self.r, lambda _: None)(d)
    def roda(self, hora="14:40:00", a=None, frase="DEVOLVER EMPRESA 2027-01-05", depois=None, ao_esperar=lambda: None, git=None, dia=5):
        """Roda pelo ``main``. ``depois``: hora em que a frase acaba de ser digitada. Guarda esperas, minutos das pausas e a tela."""
        h = [hora]; self.esperas, self.pausas, o, C = [], [], io.StringIO(), pp.Cliente
        agora = lambda: datetime.strptime(f"2027-01-{dia:02} {h[0]}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone(timedelta(hours=-3)))
        def digita(_): h[0] = depois or hora; return frase
        def dorme(s): self.esperas.append(s); ao_esperar()
        D = pp.devolver
        with mock.patch.object(pp, "BR", agora), mock.patch.object(pp, "_git", git or self.git()), mock.patch.object(pp, "ler_pausa", lambda _, minutos: self.pausas.append(minutos) or self.painel.pausa(minutos)), mock.patch.object(pp, "Cliente", lambda mod, ck, ev: C(mod, ck, ev, self.base)), mock.patch.object(pp, "devolver", lambda *x, **k: D(*x, dormir=dorme, **k)), \
             mock.patch.dict(os.environ, SIAA_SESSION_URL=self.base, SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.input", digita), redirect_stdout(o):
            try: rc = pp.main(["devolver", "--autorizacao", a or self.a, "--pausa", self.pa, "--registro", self.r])
            finally: self.tela = o.getvalue(); self.assertTrue(self.painel.livre(), "a fila tinha de ser liberada")
        return rc
    def empresa(self): return self.m.estado("academico")["empresa"]
    def intacto(self, pausas=0): self.assertEqual((self.m.conta, self.empresa(), len(self.pausas)), (0, "12", pausas)); self.assertFalse(os.path.exists(self.a + ".recuperada"))
    def test_devolve(self):
        self.assertEqual((self.roda(), self.empresa(), self.m.conta, self.pausas), (0, "7", 3, [15])); self.assertGreater(self.esperas[0], 205); self.assertLessEqual(self.esperas[0], 207); self.assertTrue(json.loads(open(self.r).read().splitlines()[-1])["empresa_restaurada"])
    def test_fora_da_janela(self):
        """O caso do Codex: a autorização da manhã deixava o ``devolver`` chegar à pausa às 11h. Nem a session-api é lida."""
        for hora in ("11:00:00", "13:59:59", "15:30:44", "15:40:00", "16:10:00", "21:00:00"):
            with self.subTest(hora), mock.patch.object(pp, "Vigia") as v: self.assertEqual(self.roda(hora), 2); self.intacto(); v.assert_not_called(); self.assertIn("RECUPERACAO NAO AUTORIZADA", self.tela)
        self.assertEqual(self.roda(dia=6), 2); self.intacto()
    def test_outra_autorizacao_das_9h30(self):
        self.autoriza(inicio="09:30", fim="10:10", recuperacao_inicio="09:30", recuperacao_fim="10:50")
        L = open(self.r).read().splitlines(); L[0] = json.dumps({**json.loads(L[0]), "autorizacao": sha(self.a)}); open(self.r, "w").write("\n".join(L) + "\n")
        self.assertEqual(self.roda("11:00:00"), 2); self.intacto(); self.assertEqual(self.roda("10:50:00"), 2); self.intacto(); self.assertEqual((self.roda("10:12:00"), self.empresa()), (0, "7"))
    def test_prova_que_acaba_no_fim_da_janela(self):
        """Fim da prova às 15:00: a recuperação vale antes, na hora e depois, até caber inteira pela última vez."""
        for hora in ("14:00:00", "14:59:59", "15:00:00", "15:30:43"):
            with self.subTest(hora): self.assertEqual(pp.conferir_recuperacao({**Regras.A, "plano": "par"}, datetime.fromisoformat(f"2027-01-05T{hora}-03:00"), Regras.C, True), [])
        self.assertEqual((self.roda("15:30:43"), self.empresa()), (0, "7")); self.assertAlmostEqual(self.pausas[0] * 60, 557)
    def test_a_pausa_acaba_junto_com_a_janela(self): self.assertEqual(self.roda("15:28:00"), 0); self.assertEqual(self.pausas, [12])
    def test_o_pior_caso_cabe(self):
        """Conectar, confirmar, esperar, conferir a sessão, três pedidos no limite e a espera final, dentro da pausa mais curta permitida."""
        f = pp.pf; gasto = f.ABRIR_S + f.VALIDADE_S + 207 + pp.FOTO_S + 3 * (f.VALIDADE_S + pp.UM_PEDIDO_S) + f.VALIDADE_S + 180; self.assertLessEqual(gasto + f.ABRIR_S, pp.RECUPERA_S); self.assertLess(pp.RECUPERA_S, 60 * pp.RECUPERA_DEPOIS_MIN[0])
    def test_demorou_para_digitar(self): self.assertEqual(self.roda("15:20:00", depois="15:31:00"), 2); self.intacto()
    def test_codigo_diferente(self):
        for g in (self.git("b" * 40), self.git(sujo=" M x")): self.assertEqual(self.roda(git=g), 2); self.intacto()
    def test_uma_execucao(self):
        """Uma vez só, mesmo que a primeira tenha falhado, com a marca apagada ou com a autorização copiada para outro nome."""
        self.m.defeito = "nao_restaura"; self.m.acabou = lambda: True; self.assertEqual(self.roda(), 1); n = self.m.conta; self.m.defeito = None; self.assertLessEqual(n, 3); self.assertIn("Nao ha segunda", self.tela)
        copia = self.a + "2"; open(copia, "wb").write(open(self.a, "rb").read()); self.assertEqual((self.roda(), self.roda(a=copia)), (2, 2)); os.remove(self.a + ".recuperada"); self.assertEqual(self.roda(), 2); self.assertEqual((self.m.conta, self.pausas), (n, [])); self.assertIn("ja foi usada", self.tela)
    def test_so_a_marca_ja_impede(self): open(self.a + ".recuperada", "w").close(); self.assertEqual((self.roda(), self.m.conta, self.pausas), (2, 0, []))
    def test_dois_terminais(self):
        """O outro terminal marca enquanto este digita: a fila é pausada e solta, sem nenhum pedido."""
        A = pp.pf.Pausa.abrir
        def abre(p): x = A(p); open(self.a + ".recuperada", "w").close(); return x
        with mock.patch.object(pp.pf.Pausa, "abrir", abre): self.assertEqual((self.roda(), self.m.conta), (2, 0))
    def test_antes_da_pausa_nada_se_gasta(self):
        """Fila ocupada, frase errada, session-api fora ou renovação em curso: pode tentar de novo na janela."""
        s = self.painel.pega(); self.assertTrue(s)
        with mock.patch.object(self.painel, "livre", return_value=True): self.assertEqual(self.roda(), 1); self.intacto(1)
        s.close(); self.assertEqual(self.roda(frase="nao"), 2); self.intacto()
        for f in (mock.Mock(side_effect=pp.Parar("session_api_sem_resposta")), mock.Mock(return_value={"renovando": True})):
            with mock.patch.object(pp.Vigia, "foto", f): self.assertEqual(self.roda(), 1); self.intacto()
        self.assertEqual((self.roda(), self.empresa()), (0, "7"))
    def test_sessao_trocada(self): self.m.publica("academico"); self.assertEqual((self.roda(), self.m.conta, self.pausas), (0, 0, []))
    def test_registro_de_outra_ou_ja_devolvida(self):
        self.reg(etapa="fim", empresa_restaurada=True); self.assertEqual(self.roda(), 0); self.intacto(); open(self.r, "w").write('{"etapa": "inicio", "origem": "real", "autorizacao": "' + "0" * 64 + '"}\n'); self.assertEqual(self.roda(), 2); self.intacto()
    def test_autorizacao_retirada_durante_a_espera(self):
        """Apagar ou mudar o arquivo durante os 207 s cancela antes do primeiro pedido."""
        self.assertEqual(self.roda(ao_esperar=lambda: open(self.a, "a").write(" ")), 1); self.assertEqual((self.m.conta, self.empresa()), (0, "12"))
    def test_autorizacao_retirada_entre_pedidos(self):
        self.m.gatilho = lambda n: self.m.conta == 1 and open(self.a, "a").write(" "); self.assertEqual(self.roda(), 1); self.assertEqual(self.m.conta, 1); self.assertEqual(json.loads(open(self.r).read().splitlines()[-1])["motivo"], "autorizacao_encerrada")
    def test_ctrl_c(self):
        """Na espera, solta a fila na hora. No meio de um pedido, segura mais 3 min. Nos dois casos, a execução foi gasta."""
        def para(): raise KeyboardInterrupt
        self.assertRaises(KeyboardInterrupt, self.roda, ao_esperar=para); self.assertEqual((self.m.conta, len(self.esperas)), (0, 1)); self.assertEqual(self.roda(), 2)
    def test_ctrl_c_no_meio_de_um_pedido(self):
        P = pp.pi.Mensageiro.pedir
        def pedir(s, metodo, url, *x, **k):
            if "siaa_" in url: raise KeyboardInterrupt
            return P(s, metodo, url, *x, **k)
        with mock.patch.object(pp.pi.Mensageiro, "pedir", pedir): self.assertRaises(KeyboardInterrupt, self.roda)
        self.assertEqual([round(x) for x in self.esperas], [207, 180])

class Arquivos(unittest.TestCase):
    """Auditoria do Codex: o que foi conferido pela impressão tem de ser exatamente o que é usado."""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.t = t.name; P = ss.pessoas(2); P[0]["matriculas"].pop(); self.P = P
        self.al, self.pa = self.grava("p", P), self.grava("f", PAUSA); self.ant = self.grava("ant", {})
        self.a = self.grava("a", {**Regras.A, "plano": "par", "alunos": sha(self.al), "pausa": sha(self.pa)}); self.r = os.path.join(self.t, "r")
    def grava(self, n, x): f = os.path.join(self.t, n); open(f, "w").write(json.dumps(x)); return f
    OUTROS = {"p": [{"id": "p1", "matriculas": [{"rgm": "9999999", "inst": "18", "empresa": "12"}]}], "f": {"comando": ["outro"], "trava": ""}, "a": {"plano": "completa"}, "ant": [1], "r": {"etapa": "inicio"}}
    def real(self, ao_esperar=lambda: None, ao_digitar=lambda: None):
        """Roda ``main real`` até a pausa e a prova, que são falsas. Devolve (código, tela, pausas abertas, provas criadas)."""
        P, abertas, o, args = [], [], io.StringIO(), ["--autorizacao", self.a, "--alunos", self.al, "--pausa", self.pa, "--anterior", self.ant, "--registro", self.r]
        class Falsa:
            def __init__(s, ps, *a, pausa=None, **k): P.append((ps, pausa.comando))
            def interromper(s, *_): pass
            def rodar(s): return {"resultado": "aprovada"}
        def digita(_): ao_digitar(); return "AUTORIZO PAR 2027-01-05"
        term = mock.Mock(isatty=lambda: True); foto = {"pings": {"academico": datetime.now(timezone.utc).isoformat()}}
        with mock.patch.object(pp, "conferir_autorizacao", return_value=[]), mock.patch.object(pp, "fora_do_repositorio", return_value=True), mock.patch.object(pp, "_git", return_value=""), mock.patch.object(pp, "Prova", Falsa), \
             mock.patch.object(pp.pf.Pausa, "abrir", lambda s: abertas.append(s.comando)), mock.patch.object(pp.pf.Pausa, "soltar"), mock.patch.object(pp, "esperar_pela_vez", lambda _: ao_esperar()), mock.patch.object(pp.pi, "aquecer"), mock.patch.object(pp.Vigia, "foto", return_value=foto), \
             mock.patch.object(pp, "Permissao", Regras.perm), mock.patch.object(pp.signal, "signal"), mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), mock.patch("sys.stdin", term), mock.patch("builtins.input", digita), redirect_stdout(o):
            return pp.main(["real", *args]), o.getvalue(), abertas, P
    def test_sem_alteracao_roda(self): rc, _, ab, P = self.real(); self.assertEqual((rc, ab, P), (0, [PAUSA["comando"]], [(self.P, PAUSA["comando"])]))
    def test_alterado_ou_apagado_na_espera(self):
        """Primeiro caso do Codex. Vale para a espera do ping e para a espera da frase."""
        for n in ("p", "f", "a", "ant"):
            f = os.path.join(self.t, n); bom = open(f, "rb").read()
            for como in (lambda: self.grava(n, self.OUTROS[n]), lambda: os.remove(f), lambda: open(f, "ab").write(b" ")):
                for quando in ("ao_esperar", "ao_digitar"):
                    with self.subTest(n, quando=quando):
                        rc, tela, ab, P = self.real(**{quando: lambda: como() and None}); self.assertEqual((rc, ab, P), (2, [], [])); self.assertIn("mudou", tela); self.assertFalse(os.path.exists(self.a + ".usada"))
                    open(f, "wb").write(bom)
    def test_alterado_entre_duas_leituras(self):
        """Segundo caso do Codex: o arquivo muda logo depois de lido. Cada um só é lido uma vez para validar; a releitura vê a diferença e cancela."""
        antigo = Path.read_bytes
        for n in ("p", "f", "a", "ant"):
            f = os.path.join(self.t, n); bom = open(f, "rb").read(); lidas = []
            def le(p):
                b = antigo(p)
                if p.name == n and n not in lidas: self.grava(n, self.OUTROS[n])
                lidas.append(p.name); return b
            with self.subTest(n), mock.patch.object(Path, "read_bytes", le), mock.patch.object(Path, "read_text", side_effect=AssertionError("leitura fora de Arquivo")): self.assertEqual(self.real()[::2], (2, []))
            open(f, "wb").write(bom)
    def test_impressao_e_conteudo_saem_dos_mesmos_bytes(self):
        """O arquivo começa com outra matrícula e recebe o conteúdo autorizado logo depois de lido: a impressão tem de ser a do que foi lido."""
        self.grava("p", self.OUTROS["p"]); antigo, n = Path.read_bytes, []
        def le(p): b = antigo(p); n.append(1); self.grava("p", self.P); return b
        with mock.patch.object(Path, "read_bytes", le): x = pp.Arquivo(self.al); self.assertEqual((x.json(), len(n)), (self.OUTROS["p"], 1))
        self.assertEqual(x.sha, hashlib.sha256(json.dumps(self.OUTROS["p"]).encode()).hexdigest()); self.assertNotEqual(x.sha, sha(self.al)); self.assertTrue(x.mudou())
    def test_so_usa_os_objetos_validados(self):
        """Mesmo que a releitura final não visse nada, a prova e a pausa recebem o conteúdo cuja impressão foi conferida."""
        def troca(): self.grava("p", self.OUTROS["p"]); self.grava("f", self.OUTROS["f"])
        with mock.patch.object(pp, "algum_mudou", return_value=False): rc, _, ab, P = self.real(ao_digitar=troca)
        self.assertEqual((rc, ab, P), (0, [PAUSA["comando"]], [(self.P, PAUSA["comando"])]))
    def recupera(self, ao_digitar=lambda: None):
        self.a = self.grava("a", {**Regras.A, "plano": "par", "pausa": sha(self.pa)}); o, abertas = io.StringIO(), []
        if os.path.exists(self.r): os.remove(self.r)
        g = pp.Registro(self.r, lambda _: None); g({"etapa": "inicio", "origem": "real", "autorizacao": sha(self.a)}); g({"etapa": "empresa", "original": "7", "sessao": "a" * 64})
        def digita(_): ao_digitar(); return "DEVOLVER EMPRESA 2027-01-05"
        with mock.patch.object(pp.pf.Pausa, "abrir", lambda s: abertas.append(s.comando) or "fila_ocupada"), mock.patch.object(pp, "BR", lambda: Regras.AG), mock.patch.object(pp, "_git", lambda *a: Regras.C if a[0] == "rev-parse" else ""), mock.patch.object(pp, "_sem_o_que_devolver", return_value=None), mock.patch.object(pp, "_devolver") as v, mock.patch.dict(os.environ, SIAA_SESSION_URL="http://127.0.0.1:9", SIAA_SESSION_TOKEN="x"), \
             mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.input", digita), redirect_stdout(o): rc = pp.main(["devolver", "--autorizacao", self.a, "--pausa", self.pa, "--registro", self.r])
        v.assert_not_called(); return rc, o.getvalue(), abertas
    def test_recuperacao(self):
        self.assertEqual(self.recupera()[::2], (1, [PAUSA["comando"]]))
        for n in ("f", "a", "r"):
            bom = open(self.pa, "rb").read()
            for como in (lambda: self.grava(n, self.OUTROS[n]), lambda: os.remove(os.path.join(self.t, n))):
                with self.subTest(n): rc, tela, ab = self.recupera(como); self.assertEqual((rc, ab), (2, [])); self.assertIn("mudou", tela)
                open(self.pa, "wb").write(bom)
    def test_recuperacao_alterada_entre_duas_leituras(self):
        antigo = Path.read_bytes
        for n in ("f", "a", "r"):
            lidas = []; bom = open(self.pa, "rb").read()
            def le(p):
                b = antigo(p)
                if p.name == n and not lidas: lidas.append(n); self.grava(n, self.OUTROS[n])
                return b
            with self.subTest(n), mock.patch.object(Path, "read_bytes", le): self.assertEqual(self.recupera()[::2], (2, []))
            open(self.pa, "wb").write(bom)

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
