"""ops/relatorio_final_72h.py: offline, com cópias sintéticas."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_spec = importlib.util.spec_from_file_location("relatorio_final_72h",
                                               Path(__file__).resolve().parents[1] / "ops" / "relatorio_final_72h.py")
rf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rf)

CORTE = datetime(2026, 12, 17, 11, 51, 25, tzinfo=timezone.utc)
z = rf.iso


class RelatorioTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.d = Path(self._tmp.name)
        (self.d / "obs").mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def montar(self, pings, obs, api, execs=None) -> dict:
        (self.d / "obs" / "pings.tsv").write_text("".join(f"{z(t)}\t{m}\t{h}\t{e}\n" for t, m, h, e in pings))
        (self.d / "obs" / "eventos.jsonl").write_text("".join(json.dumps(x) + "\n" for x in obs) + "lixo\n")
        (self.d / "api.jsonl").write_text("".join(json.dumps(x) + "\n" for x in api))
        ex = None
        if execs is not None:
            ex = self.d / "ex.jsonl"
            ex.write_text("".join(json.dumps(x) + "\n" for x in execs))
        return rf.consolidar(self.d / "obs", self.d / "api.jsonl", ex, CORTE)

    def serie(self, ini, n, m="academico", passo=400, est="disponivel"):
        return [(ini + timedelta(seconds=passo * i), m, "200", est) for i in range(n)]

    def test_corte_duplicados_e_lacuna_noturna(self) -> None:
        antes = self.serie(CORTE - timedelta(hours=1), 5)
        noite = self.serie(datetime(2026, 12, 17, 2, 30, tzinfo=timezone.utc), 2) + \
            self.serie(datetime(2026, 12, 17, 10, 31, tzinfo=timezone.utc), 1)
        depois = self.serie(CORTE + timedelta(minutes=10), 4)
        r = self.montar(antes + [antes[0]] + noite + depois, [], [])
        p = r["pings"]
        self.assertEqual(p["duplicados"], 1)
        self.assertEqual(p["http"]["academico"]["depois"]["200"], 4)
        self.assertEqual(len(p["lacunas_diurnas"]), 2)          # 10:31→10:51 e 11:18→12:01: diurnas
        self.assertTrue(any(x["noturna"] for x in p["lacunas"]))
        self.assertEqual(r["linhas_ilegiveis"]["observador"], 1)

    def test_sessoes_e_queda(self) -> None:
        s = self.serie(CORTE, 3) + [(CORTE + timedelta(seconds=1200), "academico", "302", "sessao_expirada")] + \
            self.serie(CORTE + timedelta(seconds=1700), 2)
        r = self.montar(s, [], [])
        ses = r["sessoes"]["academico"]
        self.assertEqual((len(ses), ses[0]["estado_queda"], ses[0]["duracao_min"]), (2, "sessao_expirada", 13.3))
        self.assertTrue(ses[1]["aberta"])

    def test_campos_90_cruzados(self) -> None:
        s = self.serie(CORTE, 3)
        api = [{"em": z(t + timedelta(seconds=3)), "modulo": "academico", "classe": "disponivel",
                "ping_marca": "jsf", "get_marca": None, "queda_sinal": None} for t, *_ in s[:2]]
        api.append({"em": z(s[2][0] + timedelta(seconds=2)), "modulo": "academico", "classe": "sessao_expirada",
                    "queda_sinal": "redirecionamento_login", "ping_marca": None})
        api.append({"em": z(CORTE - timedelta(days=5)), "modulo": "academico", "ping_marca": "jsf"})  # fora da janela
        r = self.montar(s, [], api)
        c = r["campos_90"]
        self.assertEqual((c["eventos_na_janela"], c["eventos_com_campos"]), (3, 3))
        self.assertEqual(c["pings_casados"]["depois"], 3)
        self.assertEqual(c["campos_preenchidos"]["ping_marca"], 2)
        self.assertEqual([q["queda_sinal"] for q in c["quedas"]], ["redirecionamento_login"])

    def test_ping_sem_evento_depois_dos_campos(self) -> None:
        s = self.serie(CORTE, 3)
        api = [{"em": z(s[0][0]), "modulo": "academico", "ping_marca": "jsf"}]
        c = self.montar(s, [], api)["campos_90"]
        self.assertEqual((c["pings_casados"]["depois"], c["pings_sem_evento_desde_campos"]["depois"]), (1, 2))

    def test_execucoes_deduplicadas_e_periodo(self) -> None:
        base = {"tipo": "execucao", "id": "rn-aaaaaaaa1234", "tipo_execucao": "automatica", "estado": "pendente",
                "criada_em": z(CORTE - timedelta(hours=3))}
        repetidas = [dict(base, obs_em=z(CORTE - timedelta(hours=3, seconds=-i))) for i in range(50)]
        fim = dict(base, estado="concluida", resultado="completo", fim=z(CORTE - timedelta(hours=2)),
                   obs_em=z(CORTE - timedelta(hours=2)))
        nova = {"tipo": "execucao", "id": "rn-bbbbbbbb5678", "tipo_execucao": "manual", "estado": "concluida",
                "inicio": z(CORTE + timedelta(minutes=1)), "obs_em": z(CORTE + timedelta(minutes=8))}
        r = self.montar([], repetidas + [fim, nova], [], execs=[{"id": "rn-aaaaaaaa1234"}, {"id": "rn-cccccccc9999"}])
        e = r["execucoes"]
        self.assertEqual((e["eventos_brutos"], e["eventos_unicos"], e["repeticoes_descartadas"]), (52, 3, 49))
        self.assertEqual([(x["id"], x["periodo"], x["estado"]) for x in e["execucoes"]],
                         [("rn-aaaaaaaa", "antes", "concluida"), ("rn-bbbbbbbb", "depois", "concluida")])
        self.assertEqual(e["so_na_api"], ["rn-cccccccc"])
        self.assertNotIn("rn-aaaaaaaa1234", rf.texto(r))   # ids só truncados

    def test_cli_grava_na_saida(self) -> None:
        self.montar(self.serie(CORTE, 2), [], [])
        out = self.d / "saida"
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            rc = rf.main(["--observador", str(self.d / "obs"), "--eventos", str(self.d / "api.jsonl"),
                          "--saida", str(out)])
        self.assertEqual(rc, 0)
        self.assertTrue((out / "RELATORIO-FINAL-72H.txt").exists() and (out / "relatorio-final-72h.json").exists())


if __name__ == "__main__":
    unittest.main()


class JanelaOperacionalTest(RelatorioTest):
    """Seção 6: 08:30–22:30 BRT (11:30–01:30 UTC), quarta 16/12/2026."""

    def test_prontidao_disponibilidade_e_recuperacao(self) -> None:
        a = datetime(2026, 12, 16, 11, 30, tzinfo=timezone.utc)   # 08:30 BRT
        pings = []
        # Acadêmico: expirado desde 08:00 até 09:00 BRT; depois disponível; cai às 15:00 e volta às 15:10.
        for k in range(0, 14 * 60 + 1, 5):
            t = a - timedelta(minutes=30) + timedelta(minutes=k)
            ruim = t < a + timedelta(minutes=30) or a + timedelta(hours=6, minutes=30) <= t < a + timedelta(hours=6, minutes=40)
            pings.append((t, "academico", "302" if ruim else "200", "sessao_expirada" if ruim else "disponivel"))
            pings.append((t, "financeiro", "200", "disponivel"))
        execs = [
            {"id": "rn-1", "tipo": "manual", "fim": z(a + timedelta(minutes=28)),
             "modulos": {"academico": {"publicacao": "ok"}}},
            {"id": "rn-2", "tipo": "automatica", "fim": z(a + timedelta(hours=6, minutes=36)),
             "modulos": {"academico": {"publicacao": "ok"}}},
        ]
        r = self.montar(pings, [], [], execs)["janela_operacional"]
        ac, fi = r["academico"], r["financeiro"]
        dia = next(d for d in ac["dias"] if d["dia"] == "2026-12-16")
        self.assertFalse(dia["pronto_0830"])
        self.assertEqual(dia["min_ate_disponivel"], 30.0)
        # último ping 22:00 vale até 22:15 (LACUNA_S); 22:15–22:30 é desconhecido
        self.assertAlmostEqual(dia["disponibilidade"], 1 - 40 / 825, places=3)
        self.assertEqual(ac["quedas_na_janela"], 1)
        self.assertEqual(ac["recuperacao_por"], {"automatica": 1})
        self.assertEqual(ac["sem_intervencao_humana"], "1/1")
        self.assertEqual(ac["min_recuperacao_mediana"], 10.0)
        dia_f = next(d for d in fi["dias"] if d["dia"] == "2026-12-16")
        self.assertTrue(dia_f["pronto_0830"])
        self.assertEqual(dia_f["disponibilidade"], 1.0)

    def test_lacuna_vira_desconhecido_e_domingo_fica_fora(self) -> None:
        dom = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)   # domingo
        seg = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)   # segunda 08:00 BRT
        pings = self.serie(dom, 3) + self.serie(seg, 3) + self.serie(seg + timedelta(hours=3), 3)
        r = self.montar(pings, [], [])["janela_operacional"]["academico"]
        self.assertEqual([d["dia"] for d in r["dias"]], ["2026-12-21"])
        d = r["dias"][0]
        self.assertTrue(d["fim_parcial"])
        self.assertLess(d["cobertura"], 0.2)
        self.assertEqual(d["disponibilidade"], 1.0)

    def test_volta_sem_execucao_e_sem_publicacao(self) -> None:
        a = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)
        pings = self.serie(a, 3) + [(a + timedelta(seconds=1200), "academico", "302", "sessao_expirada")] + \
            self.serie(a + timedelta(seconds=1600), 3)
        r = self.montar(pings, [], [], [])["janela_operacional"]["academico"]
        self.assertEqual(r["recuperacao_por"], {"sem_publicacao": 1})
        self.assertEqual(r["sem_intervencao_humana"], "1/1")
