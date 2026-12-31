"""python -m unittest test_modelo_transicoes. Só o modelo e arquivos temporários: sem rede, sem SIAA. Os nomes C01, C02... são as linhas da matriz em MATRIZ-DE-CENARIOS.md."""
import copy, itertools, json, multiprocessing as mp, tempfile, unittest
from pathlib import Path
from unittest import mock
import modelo_transicoes as m

class Memoria:
    """As mesmas regras, sem disco."""
    def __init__(self, e=None): self.e = e or m.novo("principal", "complementar")
    def __call__(self, op, *a, dia=0): return m.OPERACOES[op](self.e, *a, dia=dia)
def com_geracoes(s, n=2):
    for i in range(1, n + 1): t = s("sondar")[1]["trabalho"]; assert s("publicar", t, f"p{i}", f"i{i}")[0] == 200; s("concluir", t, "ok")
    return s
N = m.NEGATIVA

class Cenarios(unittest.TestCase):
    def setUp(self): self.s = com_geracoes(Memoria())      # g1 na revisão 1, g2 na revisão 2
    def pede(self, op, *a, da=None, cod=200, **k): c, r = self.s(op, *a, **k); self.assertEqual((c, r.get("resultado", da)), (cod, da), r); return r
    def rev(self): f = self.s("ver")[1]; return f["revisao"], f["revisao_liberacao"], f["revisao_suspensao"]
    def nova(self, i): t = self.s("sondar")[1]["trabalho"]; self.pede("publicar", t, f"p{i}", "x", da="publicada"); return t
    def test_C01_suspender_liberar_publicar(self): self.pede("suspender", "s", da="suspensao_aplicada"); self.assertEqual(self.rev(), (3, None, 3)); self.pede("liberar", "l", 3, da="liberada"); self.assertEqual(self.rev(), (4, 4, None)); self.nova(3); self.assertEqual(self.rev(), (5, 4, None))
    def test_C02_negativa_nova_ja_suspenso(self):
        """A correção do Codex: a segunda negativa conta, e quem ia liberar vendo a primeira não consegue."""
        self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.pede("avisar", "g1", N, da="ja_suspenso"); self.assertEqual(self.rev(), (4, None, 4)); self.pede("liberar", "l", 3, da="estado_mudou", cod=409); self.assertEqual(self.rev(), (4, None, 4)); self.pede("liberar", "l2", 4, da="liberada")
    def test_C03_repeticao_nao_conta(self):
        a = self.pede("avisar", "g2", N, da="suspensao_aplicada")
        for _ in range(3): b = self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.assertTrue(b["repetida"]); self.assertEqual({k: b[k] for k in a}, a)
        self.assertEqual(self.rev(), (3, None, 3))
    def test_C04_negativa_antes_da_liberacao(self): self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.pede("liberar", "l", 2, da="estado_mudou", cod=409); self.assertEqual(self.rev(), (3, None, 3))
    def test_C05_liberacao_antes_da_negativa(self): self.pede("liberar", "l", 2, da="liberada"); self.pede("avisar", "g2", N, da="sem_efeito_liberacao_posterior"); self.assertEqual(self.rev(), (3, 3, None)); self.assertEqual(self.s("sessao")[0], 409)
    def test_C06_negativa_da_geracao_publicada_depois_da_liberacao(self): self.pede("liberar", "l", 2, da="liberada"); self.nova(3); self.pede("avisar", "g3", N, da="suspensao_aplicada"); self.assertEqual(self.rev(), (5, 3, 5))
    def test_C07_geracao_antiga_sem_liberacao(self): self.pede("avisar", "g1", N, da="suspensao_aplicada"); self.assertEqual(self.s("sessao")[0], 409)
    def test_C08_mesma_negativa_depois_da_liberacao(self): self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.pede("liberar", "l", 3, da="liberada"); r = self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.assertEqual((r["revisao"], r["estado_atual"]["revisao_liberacao"], self.rev()), (3, 4, (4, 4, None)))
    def test_C09_aviso_comum(self):
        self.pede("avisar", "g1", m.COMUM, da="sem_efeito_geracao_antiga"); self.assertEqual(self.rev()[0], 2); self.pede("avisar", "g2", m.COMUM, da="expirada_aplicada"); self.assertEqual(self.rev()[0], 3); self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.assertEqual(self.rev(), (4, None, 4))
    def test_C10_geracao_desconhecida(self): self.pede("avisar", "g9", N, da="geracao_desconhecida"); self.assertEqual(self.rev(), (2, None, None))
    def test_C11_publicacao_e_suspensao(self):
        t = self.s("sondar")[1]["trabalho"]; self.pede("avisar", "g2", N, da="suspensao_aplicada"); self.pede("publicar", t, "p3", "x", da="modulo_suspenso", cod=409); self.assertEqual(self.s("sessao")[0], 409)
        self.pede("liberar", "l", 3, da="liberada"); self.pede("publicar", t, "p3b", "x", da="publicacao_atrasada", cod=409); self.assertEqual(self.s("ver")[1]["estado"], "expirada")      # coleta iniciada antes da liberação
    def test_C12_publicacao_atrasada(self): a, b = (self.s("sondar")[1]["trabalho"] for _ in "ab"); self.pede("publicar", b, "pb", "x", da="publicada"); self.pede("publicar", a, "pa", "x", da="publicacao_atrasada", cod=409); self.pede("publicar", b, "pc", "x", da="publicacao_atrasada", cod=409); self.assertEqual(self.s("ver")[1]["geracao"], "g4")
    def test_C13_publicacao_repetida(self): a = self.s("publicar", "t2", "p2", "i2")[1]; self.assertTrue(a["repetida"]); self.assertEqual((a["revisao"], self.rev()[0]), (2, 2))
    def test_C14_mesmo_id_outro_conteudo(self):
        self.pede("publicar", "t2", "p2", "outra", da="pedido_conflitante", cod=409); self.pede("suspender", "x", da="suspensao_aplicada"); self.pede("liberar", "x", 3, da="pedido_conflitante", cod=409); self.pede("liberar", "l", 2, da="estado_mudou", cod=409); self.pede("liberar", "l", 3, da="pedido_conflitante", cod=409); self.assertEqual(self.rev(), (3, None, 3))
    def test_C15_liberacao_repetida_depois_de_nova_suspensao(self):
        """A resposta antiga volta, mas não libera de novo, e traz o estado de agora."""
        self.pede("suspender", "s", da="suspensao_aplicada"); self.pede("liberar", "l", 3, da="liberada"); self.pede("suspender", "s2", da="suspensao_aplicada"); r = self.pede("liberar", "l", 3, da="liberada"); self.assertEqual((r["revisao"], r["repetida"], r["estado_atual"]["estado"]), (4, True, "suspensa")); self.assertEqual(self.rev(), (5, 4, 5))
    def test_C16_liberacao_sem_suspensao(self): self.pede("liberar", "l", 2, da="liberada"); self.assertEqual((self.rev(), self.s("ver")[1]["estado"], self.s("sessao")[0]), ((3, 3, None), "expirada", 409))
    def test_C17_inicio_nao_confirmado(self):
        """Suspende mesmo depois de publicar, e mesmo que uma pessoa tenha liberado no meio: fala do navegador do executor."""
        t = self.nova(3); self.pede("concluir", t, "inicio_nao_confirmado", da="suspensao_aplicada"); self.assertEqual(self.rev(), (4, None, 4)); self.pede("concluir", t, "inicio_nao_confirmado", da="suspensao_aplicada"); self.pede("concluir", t, "ok", da="pedido_conflitante", cod=409); self.assertEqual(self.rev()[0], 4)
        self.setUp(); t = self.nova(3); self.pede("liberar", "l", 3, da="liberada"); self.pede("concluir", t, "sem_permissao", da="suspensao_aplicada")
    def test_C18_duas_falhas(self):
        f = lambda x: self.pede("concluir", self.s("sondar")[1]["trabalho"], "prazo", da=x); f("concluida"); f("suspensao_aplicada"); self.pede("liberar", "l", 3, da="liberada"); f("concluida"); velho = self.s("sondar")[1]["trabalho"]; self.pede("liberar", "l2", 4, da="liberada"); self.pede("concluir", velho, "prazo", da="concluida"); f("concluida"); f("suspensao_aplicada")
    def test_C19_revisao_vista_invalida(self):
        for v in (None, "2", True, 1.0): self.pede("liberar", "l", v, da="pedido_invalido", cod=400)
        for i, v in enumerate((0, 1, 3, 99)): self.pede("liberar", f"l{i}", v, da="estado_mudou", cod=409)
        self.pede("avisar", "g2", "outro", da="pedido_invalido", cod=400); self.assertEqual(self.rev(), (2, None, None))
    def test_C20_guarda_30_dias(self):
        """g1 deixou de ser a atual no dia 0. Até o dia 30, a negativa dela suspende; depois, é desconhecida. A atual nunca sai."""
        for dia, r in ((30, "suspensao_aplicada"), (31, "geracao_desconhecida")): self.setUp(); self.s("limpar", dia=dia); self.pede("avisar", "g1", N, da=r)
        self.setUp(); self.s("limpar", dia=900); self.pede("avisar", "g2", N, da="suspensao_aplicada")
        self.setUp(); t = self.s("sondar", dia=100)[1]["trabalho"]; self.pede("publicar", t, "p3", "x", da="publicada", dia=100); self.s("limpar", dia=130); self.pede("avisar", "g2", N, da="suspensao_aplicada")      # conta de quando saiu, não da publicação
    def test_C21_repeticao_depois_da_limpeza_e_segura(self):
        self.pede("suspender", "s", da="suspensao_aplicada"); self.pede("liberar", "l", 3, da="liberada"); self.s("limpar", dia=60); antes = self.rev()
        self.pede("liberar", "l", 3, da="estado_mudou", cod=409); self.pede("publicar", "t1", "p1", "i1", da="publicacao_atrasada", cod=409); self.pede("avisar", "g1", N, da="geracao_desconhecida"); self.assertEqual(self.rev(), antes)

class Ordens(unittest.TestCase):
    """Todas as ordens possíveis dos eventos, com cada um repetido logo depois. O esperado é calculado à parte, só pela história."""
    PASSOS = {"neg_g1": ("avisar", "g1", N), "neg_g2": ("avisar", "g2", N), "comum_g2": ("avisar", "g2", m.COMUM), "suspende": ("suspender", "s"), "ve": None, "libera": None, "inicia": None, "publica": None, "neg_g3": ("avisar", "g3", N), "grave": None}
    ANTES = {"libera": "ve", "publica": "inicia", "grave": "inicia"}
    def percorre(self, nomes):
        self.ordens = 0; ini = com_geracoes(Memoria()).e; self._anda(ini, tuple(nomes), {"publicada_na": {"g1": 0, "g2": 1}, "n": 1, "liberada_na": None, "suspenso": False, "visto": None, "inicio": None})
    def _anda(self, e, faltam, h):
        if not faltam: self.ordens += 1; return
        for x in faltam:
            if self.ANTES.get(x) in faltam: continue
            s = Memoria(copy.deepcopy(e)); g = dict(h, publicada_na=dict(h["publicada_na"]), n=h["n"] + 1); self._passo(s, x, g); self._anda(s.e, tuple(y for y in faltam if y != x), g)
    def _passo(self, s, x, h):
        antes = s("ver")[1]; depois_da_ultima = lambda n: h["liberada_na"] is None or n > h["liberada_na"]
        if x == "ve": h["visto"] = antes["revisao"]; h["mudou"] = False; return
        if x == "inicia": h["inicio"] = h["n"]; h["trab"] = s("sondar")[1].get("trabalho"); return
        if x in ("publica", "grave") and h["trab"] is None: return      # estava suspenso: não houve coleta
        op = {"libera": ("liberar", "l", h["visto"]), "publica": ("publicar", h.get("trab"), "p3", "i3"), "grave": ("concluir", h.get("trab"), "sem_permissao")}.get(x) or self.PASSOS[x]
        negativa = x in ("suspende", "grave") or x.startswith("neg_") and (p := h["publicada_na"].get(op[1])) is not None and depois_da_ultima(p)
        libera = x == "libera" and not h["mudou"]; publica = x == "publica" and not h["suspenso"] and depois_da_ultima(h["inicio"]) and not h.get("acabou"); comum = x == "comum_g2" and antes["estado"] == "publicada" and antes["geracao"] == "g2"
        c, r = s(*op); f = s("ver")[1]; mudou = negativa or libera or publica or comum
        self.assertEqual(f["revisao"], antes["revisao"] + mudou, (x, r)); self.assertEqual(f == antes, not mudou, "a mesma revisão tem de ser a mesma foto")
        if negativa: h["suspenso"] = True; self.assertEqual((f["revisao_suspensao"], r["resultado"]), (f["revisao"], "ja_suspenso" if antes["estado"] == "suspensa" else "suspensao_aplicada"))
        if libera: h["suspenso"] = False; h["liberada_na"] = h["n"]
        if publica: h["publicada_na"]["g3"] = h["n"]
        if x == "grave": h["acabou"] = True
        if mudou: h["mudou"] = True
        self.assertEqual(f["estado"] == "suspensa", h["suspenso"], (x, r)); self.assertEqual(f["revisao_liberacao"], f["revisao"] if libera else antes["revisao_liberacao"])
        entregue = s("sessao"); self.assertEqual(entregue[0] == 200, f["pode_tentar"])
        if entregue[0] == 200: self.assertFalse(h["suspenso"]); self.assertTrue(depois_da_ultima(h["publicada_na"][f["geracao"]]), "sessão de antes da liberação")
        c2, r2 = s(*op); self.assertEqual((c2, r2["resultado"], s("ver")[1]), (c, r["resultado"], f), "repetir não pode mudar nada")
    def test_todas_as_ordens(self):
        for nomes, n in ((("neg_g1", "neg_g2", "suspende", "ve", "libera", "comum_g2"), 360), (("neg_g1", "neg_g2", "ve", "libera", "inicia", "publica", "neg_g3", "suspende"), 10080), (("neg_g1", "ve", "libera", "inicia", "publica", "grave", "comum_g2"), 840)):
            with self.subTest(nomes): self.percorre(nomes); self.assertEqual(self.ordens, n)
    def errado(self, **k):
        with mock.patch.multiple(m, **k), mock.patch.dict(m.OPERACOES, {n: f for n, f in k.items() if n in m.OPERACOES}): self.assertRaises(AssertionError, self.percorre, ("neg_g1", "neg_g2", "ve", "libera"))
    def test_a_regra_do_adendo_falha(self):
        """``ja_suspenso`` sem subir a revisão: a conferência percebe. E a liberação de uma negativa não vista passaria."""
        certo = m._suspende
        def velho(e, motivo, origem): return "ja_suspenso" if e["revisao_suspensao"] is not None else certo(e, motivo, origem)
        self.errado(_suspende=velho)
        with mock.patch.object(m, "_suspende", velho): s = com_geracoes(Memoria()); s("avisar", "g2", N); s("avisar", "g1", N); self.assertEqual(s("liberar", "l", 3)[0], 200)
        s = com_geracoes(Memoria()); s("avisar", "g2", N); s("avisar", "g1", N); self.assertEqual(s("liberar", "l", 3)[0], 409)
    def test_outras_regras_erradas_falham(self):
        def sem_comparar(e, i, v, dia=0): return liberar(e, i, e["revisao"], dia)
        liberar = m.liberar; self.errado(liberar=sem_comparar); self.errado(_antes_da_liberacao=lambda e, r: False); self.errado(_repetida=lambda e, o, codigo=200: (codigo, {**o, "x": m._sobe(e)}))

class Disco(unittest.TestCase):
    def setUp(self): t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.t = t.name; m.Servico(self.t).criar()
    def novo(self, **k): return m.Servico(self.t, **k)      # sempre outro objeto: é o reinício
    HISTORIA = (("sondar",), ("publicar", "t1", "p1", "i1"), ("concluir", "t1", "ok"), ("sondar",), ("publicar", "t2", "p2", "i2"), ("avisar", "g2", m.COMUM), ("avisar", "g2", N), ("avisar", "g1", N), ("liberar", "l0", 4), ("liberar", "l1", 5), ("avisar", "g2", N), ("sondar",), ("publicar", "t3", "p3", "i3"), ("suspender", "s1"))
    def test_D01_reinicio_depois_de_cada_mudanca(self):
        s = Memoria()
        for op in self.HISTORIA: self.assertEqual(self.novo()(*op), s(*op)); self.assertEqual(self.novo().le(), s.e)
    def test_D02_queda_em_cada_ponto_da_gravacao(self):
        """O processo morre antes, no meio ou depois de gravar. O arquivo fica inteiro; repetir o pedido dá um efeito só."""
        for ponto in ("antes", "no_meio", "antes_de_trocar", "depois_de_trocar"):
            with self.subTest(ponto), tempfile.TemporaryDirectory() as t:
                m.Servico(t).criar(); s = Memoria()
                for op in self.HISTORIA:
                    antes = m.Servico(t).le()
                    try: m.Servico(t, queda=ponto)(*op)
                    except m.Queda: pass
                    agora = m.Servico(t).le(); certo = Memoria(copy.deepcopy(s.e)); certo(*op); self.assertIn(agora, (antes, certo.e))
                    if op[0] == "sondar" and ponto == "depois_de_trocar": s(*op); continue      # sondar não se repete: outra chamada seria outra coleta
                    m.Servico(t)(*op); s(*op); self.assertEqual(m.Servico(t).le(), s.e)
    def test_D03_ilegivel(self):
        """Ausente, vazio, cortado, alterado ou de outra conta: 503 em tudo, e nada é gravado por cima."""
        s = self.novo(); com_geracoes(s); bom = s.f.read_bytes(); outra = m.Servico(self.t, conta="outra"); outra.criar()
        for nome, b in (("vazio", b""), ("cortado", bom[:-9]), ("alterado", bom.replace(b'"revisao": 2', b'"revisao": 1')), ("lista", b"[]"), ("outra conta", outra.f.read_bytes()), ("ausente", None)):
            with self.subTest(nome):
                s.f.unlink() if b is None else s.f.write_bytes(b)
                for op in (("ver",), ("sessao",), ("sondar",), ("avisar", "g2", N), ("suspender", "s"), ("liberar", "l", 2), ("limpar",)): self.assertEqual(self.novo()(*op), (503, {"resultado": "estado_ilegivel"}))
                self.assertEqual(s.f.read_bytes() if s.f.exists() else None, b); s.f.write_bytes(bom)
        self.assertRaises(FileExistsError, s.criar)
    def test_D04_conta_e_modulo_isolados(self):
        a = com_geracoes(self.novo()); outros = [m.Servico(self.t, *x) for x in (("principal", "outro"), ("adicional", "complementar"))]; [o.criar() for o in outros]; antes = [o.f.read_bytes() for o in outros]
        self.assertEqual(outros[0]("avisar", "g2", N)[1]["resultado"], "geracao_desconhecida"); a("avisar", "g2", N); a("liberar", "l", 3); self.assertEqual([o.f.read_bytes() for o in outros], antes)
        self.assertEqual(outros[1]("liberar", "l", 0)[1]["resultado"], "liberada")      # o mesmo pedido_id em outra conta é outro pedido

def _corre(pasta, op, porta, saida):
    s = m.Servico(pasta); porta.wait(); saida.put((op[0], *s(*op)))
class Processos(unittest.TestCase):
    """Dois processos de verdade disputando o mesmo arquivo."""
    def disputa(self, *ops, vezes=6):
        for _ in range(vezes):
            with tempfile.TemporaryDirectory() as t:
                s = m.Servico(t); s.criar(); com_geracoes(s); s("sondar"); porta, saida = mp.Barrier(len(ops)), mp.Queue(); ps = [mp.Process(target=_corre, args=(t, op, porta, saida)) for op in ops]; [p.start() for p in ps]; r = {}
                for _ in ps: n, c, x = saida.get(timeout=30); r.setdefault(n, []).append((c, x))
                [p.join() for p in ps]; yield s("ver")[1], r, s
    def test_P01_publicacao_e_negativa(self):
        for f, r, s in self.disputa(("publicar", "t3", "p3", "x"), ("avisar", "g2", N)): self.assertEqual((f["estado"], s("sessao")[0]), ("suspensa", 409)); self.assertIn(r["publicar"][0][1]["resultado"], ("publicada", "modulo_suspenso"))
    def test_P02_liberacao_e_negativa(self):
        """Uma das duas ganha, nunca as duas."""
        for f, r, _ in self.disputa(("liberar", "l", 2), ("avisar", "g2", N)): self.assertIn((r["liberar"][0][0], r["avisar"][0][1]["resultado"], f["estado"], f["revisao"]), ((200, "sem_efeito_liberacao_posterior", "expirada", 3), (409, "suspensao_aplicada", "suspensa", 3)))
    def test_P03_avisos_iguais(self):
        for f, r, _ in self.disputa(*[("avisar", "g2", N)] * 3, vezes=4): self.assertEqual((f["revisao"], sum(bool(x.get("repetida")) for _, x in r["avisar"])), (3, 2))
    def test_P04_duas_liberacoes(self):
        for f, r, _ in self.disputa(("liberar", "l1", 2), ("liberar", "l2", 2), vezes=4): self.assertEqual((f["revisao"], sorted(c for c, _ in r["liberar"])), (3, [200, 409]))

class Consumo(unittest.TestCase):
    def setUp(self): self.s = com_geracoes(Memoria()); self.c = m.Consumidor(); self.assertTrue(self.c.recebe(*self.s("ver"))); self.assertTrue(self.c.pode_ler())
    def test_K01_incompleta_ou_desconhecida(self):
        f = self.s("ver")[1]; ruins = [{k: v for k, v in f.items() if k != falta} for falta in f] + [{**f, **x} for x in ({"estado": "nova"}, {"estado": None}, {"pode_tentar": "sim"}, {"pode_tentar": False}, {"revisao": "2"}, {"revisao": True}, {"revisao": None}, {"revisao_liberacao": 9}, {"revisao_suspensao": 2}, {"estado": "suspensa", "pode_tentar": False}, {"geracao": None}, {"geracao": None, "publicada_em": None}, {"conta": "outra"}, {"modulo": "outro"})] + [None, [], "x", {}]
        for r in ruins:
            with self.subTest(r): c = m.Consumidor(); c.recebe(200, f); self.assertFalse(c.recebe(200, r)); self.assertFalse(c.pode_ler())
        for cod in (404, 500, 503): c = m.Consumidor(); c.recebe(200, f); self.assertFalse(c.recebe(cod, f)); self.assertFalse(c.pode_ler())
    def test_K02_nada_disso_desbloqueia(self):
        self.c.negado("g2")
        for x in ((503, {}), (200, {}), (200, {"revisao_liberacao": 99}), (200, {**self.s("ver")[1], "estado": "nova", "revisao": 99, "revisao_liberacao": 99})): self.c.recebe(*x); self.c.resposta_do_aviso(*x); self.assertEqual((self.c.bloqueio, self.c.pendente), (2, "g2"))
        self.c.recebe(*self.s("ver")); self.assertFalse(self.c.pode_ler())
    def test_K03_resposta_fora_de_ordem(self): velha = self.s("ver"); self.s("avisar", "g2", N); self.c.recebe(*self.s("ver")); self.assertFalse(self.c.recebe(*velha)); self.assertFalse(self.c.pode_ler())
    def test_K04_mesma_revisao_com_outra_foto(self): self.assertFalse(self.c.recebe(200, {**self.s("ver")[1], "geracao": "g1"}))
    def test_K05_negativa_suspende_e_so_a_liberacao_desbloqueia(self):
        self.c.negado("g2"); self.c.resposta_do_aviso(*self.s("avisar", "g2", N)); self.assertEqual((self.c.bloqueio, self.c.pendente), (3, None)); self.s("avisar", "g1", N); self.s("liberar", "l", 4); self.c.recebe(*self.s("ver")); self.assertIsNone(self.c.bloqueio); self.assertFalse(self.c.pode_ler())
        t = self.s("sondar")[1]["trabalho"]; self.s("publicar", t, "p3", "x"); self.c.recebe(*self.s("ver")); self.assertTrue(self.c.pode_ler())
    def test_K06_aviso_que_nunca_chegou(self): self.c.negado("g2"); self.s("liberar", "l", 2); self.c.recebe(*self.s("ver")); self.assertIsNone(self.c.bloqueio); self.assertEqual(self.s("avisar", "g2", N)[1]["resultado"], "sem_efeito_liberacao_posterior")
    def test_K07_resposta_perdida_e_liberacao_no_meio(self): self.c.negado("g2"); self.s("avisar", "g2", N); self.s("liberar", "l", 3); self.c.resposta_do_aviso(*self.s("avisar", "g2", N)); self.assertEqual((self.c.bloqueio, self.c.maior), (None, 4)); self.assertFalse(self.c.pode_ler())
    def test_K08_geracao_desconhecida_continua_bloqueado(self): self.c.negado("g2"); self.c.resposta_do_aviso(*self.s("avisar", "g7", N)); self.assertEqual((self.c.bloqueio, self.c.pendente), (2, None)); self.assertFalse(self.c.pode_ler())
if __name__ == "__main__": unittest.main()
