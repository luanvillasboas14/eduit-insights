import json, tempfile, unittest
from pathlib import Path
import ciclo_vida_sessoes as c, indicadores_aberturas as ia
from test_indicadores_aberturas import ex, sondas

class T(unittest.TestCase):
    def rodar(self, sond, execs):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "keepalive_history.tsv").write_text("\n".join(sond), encoding="utf-8")
            (d / "renovacao_execucoes.jsonl").write_text("\n".join(map(json.dumps, execs)), encoding="utf-8")
            R, ev, e = c.carregar([d]); c.relatorio(R); return {m: [r for r in R if r["modulo"] == m] for m in c.MODS}, ev, e
    def test_queda_e_o_meio_entre_a_boa_e_a_expirada(self):
        s = sondas("07:36", "10:00", "disponivel", "academico") + sondas("10:00", "10:30", "sessao_expirada", "academico") + sondas("07:36", "23:51", "disponivel", "financeiro")
        R, _, _ = self.rodar(s, [ex(1, "07:30")]); a, f = R["academico"][0], R["financeiro"][0]
        self.assertEqual((a["fim"], a["queda"].strftime("%H:%M"), a["recuperada_por"]), ("queda_no_expediente", "09:57", None))
        self.assertAlmostEqual(a["duracao_h"], (9 * 60 + 57 - 455) / 60, places=2); self.assertEqual((f["fim"], f["queda"]), ("fim_dos_dados", None))
    def test_noite_nao_e_queda_do_expediente(self):
        s = [l for m in c.MODS for l in sondas("07:36", "23:51", "disponivel", m) + sondas("07:30", "07:31", "sessao_expirada", m, dia="2026-12-29")]
        self.assertEqual({r["fim"] for x in self.rodar(s, [ex(1, "07:30")])[0].values() for r in x}, {"expirou_na_noite"})
    def test_erro_externo_nunca_e_expiracao(self):
        s = [l for m in c.MODS for l in sondas("07:36", "10:00", "disponivel", m) + sondas("10:00", "10:30", "indisponivel_siaa", m) + sondas("10:30", "23:51", "disponivel", m)]
        r = self.rodar(s, [ex(1, "07:30")])[0]["academico"][0]
        self.assertEqual((r["fim"], r["externas"]), ("fim_dos_dados", 5))
    def test_mesma_sessao_que_volta_sem_publicacao(self):
        s = sondas("07:36", "10:00", "disponivel", "academico") + sondas("10:00", "10:12", "sessao_expirada", "academico") + sondas("10:12", "23:51", "disponivel", "academico") + sondas("07:36", "23:51", "disponivel", "financeiro")
        r = self.rodar(s, [ex(1, "07:30")])[0]["academico"][0]
        self.assertEqual((r["recuperada_por"], round(r["recuperou_min"])), ("mesma sessão", 12))
    def test_kaplan_meier_respeita_censura(self):
        k = c.km([(1, True), (2, False), (3, True), (4, False)])
        self.assertEqual([(x, round(S, 3)) for x, S in k], [(1, .75), (3, .375)]); self.assertEqual(c.km_quantil(k, .5), 3); self.assertIsNone(c.km_quantil(k, .9)); self.assertEqual(c.km_em(k, .5), 1.0)
    def test_mesmo_ping_em_duas_fontes_conta_uma_vez(self):
        a = ia.t("2026-12-28T10:00:00Z"); self.assertEqual(len(c.sem_repeticao([(a, "disponivel"), (a.replace(second=1), "disponivel"), (a.replace(minute=5), "disponivel")])), 2)
if __name__ == "__main__": unittest.main()
