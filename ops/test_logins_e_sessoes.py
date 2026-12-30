import tempfile, unittest
from datetime import timedelta
from pathlib import Path
import logins_e_sessoes as ls
T = "2026-12-17T%02d:%02d:00.000Z"
def execucao(pub="financeiro", login="ok"):
    return {"id": "rn-0123456789", "estado": "concluida", "tipo": "automatica", "login": login, "credenciais_enviadas": True, "inicio": T % (15, 0), "criada_em": T % (15, 0), "fim": T % (15, 5), "duracao_ms": 300000, "modulos": {pub: {"publicacao": "ok"}}}
def evid(*acad):
    f = ls.t(T % (15, 0)); return {"academico": [(f + timedelta(minutes=k), c) for k, c in acad], "financeiro": []}
class Logins(unittest.TestCase):
    def um(self, ev, e=None): return ls.casos([], ev, [e or execucao()])
    def test_outro_modulo_sobrevive(self):
        c, = self.um(evid((-6, "disponivel"), (8, "disponivel"), (70, "disponivel"))); self.assertTrue(c["viva_na_primeira"]); self.assertIsNone(c["queda"]); self.assertEqual(c["viva_ate"], 65)
    def test_queda_logo_depois(self):
        c, = self.um(evid((-6, "disponivel"), (8, "sessao_expirada"))); self.assertFalse(c["viva_na_primeira"]); self.assertEqual(c["queda"], 3)
    def test_ja_estava_expirada_nao_conta(self): self.assertEqual(self.um(evid((-6, "sessao_expirada"), (8, "sessao_expirada"))), [])
    def test_modulo_publicado_nao_conta(self): self.assertEqual(self.um(evid((-6, "disponivel"), (8, "disponivel")), execucao("academico")), [])
    def test_login_que_falhou_nao_conta(self): self.assertEqual(self.um(evid((-6, "disponivel"), (8, "disponivel")), execucao(login="falhou")), [])
    def test_erro_do_siaa_nao_e_queda(self): self.assertIsNone(self.um(evid((-6, "disponivel"), (8, "indisponivel_siaa"), (12, "disponivel")))[0]["queda"])
    def test_senha_pelo_log(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "rn-01234567aa.log").write_text("t=1s acao senha senha_siaa", encoding="utf-8"); (Path(d) / "rn-89abcdef00.log").write_text("login concluido", encoding="utf-8")
            self.assertEqual(ls.senha_no_siaa([d]), {"rn-01234567": True, "rn-89abcdef": False})
if __name__ == "__main__": unittest.main()
