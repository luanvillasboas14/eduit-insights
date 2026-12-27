import json, tempfile, unittest
from datetime import timedelta
from pathlib import Path
import indicadores_aberturas as ia

def ex(i, h, estado="concluida", tipo="automatica", mods=ia.MODS, dur=300, cred=True, dia="2026-12-28"):
    a = ia.t(f"{dia}T{h}:00-03:00"); z = lambda x: x.astimezone(ia.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); ok = estado == "concluida"
    return {"id": "rn-" + f"{i:032x}", "criada_em": z(a), "fim": z(a + timedelta(seconds=dur)), "registrado_em": z(a + timedelta(seconds=dur)), "tipo": tipo, "estado": estado,
            "erro": None if ok else "coleta_falhou", "duracao_ms": dur * 1000, "credenciais_enviadas": cred, "modulos_solicitados": list(mods),
            "modulos": {m: {"coleta": "ok", "publicacao": "ok" if ok else "nao_executada", "sessao_validada": ok} for m in mods}}
def sondas(ini, fim, estado, mod, passo=6, dia="2026-12-28"):
    a, f = (ia.t(f"{dia}T{h}:00-03:00") for h in (ini, fim)); o = []
    while a < f: o.append(f"{a.astimezone(ia.timezone.utc):%Y-%m-%dT%H:%M:%SZ}\t{mod}\t200\t{estado}\t0\t-\tx"); a += timedelta(minutes=passo)
    return o
class T(unittest.TestCase):
    def rodar(self, sond, execs, logs={}, **k):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "keepalive_history.tsv").write_text("\n".join(sond), encoding="utf-8")
            (d / "renovacao_execucoes.jsonl").write_text("\0\0\0\n" + "\n".join(map(json.dumps, execs)), encoding="utf-8")
            for i, x in logs.items(): (d / f"rn-{i:032x}.log").write_text(x, encoding="utf-8")
            (d / "copia").mkdir(); (d / "copia" / "keepalive_history.tsv").write_text("\n".join(sond), encoding="utf-8")
            R = ia.analisar([d], ia.t(ia.CORTE), **k); ia.relatorio(R, ia.t(ia.CORTE)); return R
    def dois(self, *a): return [l for m in ia.MODS for l in sondas(*a, m)]
    def test_abertura_boa(self):
        r = self.rodar(self.dois("07:30", "07:31", "sessao_expirada") + self.dois("07:40", "23:51", "disponivel"), [ex(1, "07:30")])[0]
        self.assertEqual((r["grupo"], r["abertura"], r["recuperacao"], r["as_0830"], r["autenticacoes"]), ("depois", "1ª tentativa", "-", True, 1))
        self.assertEqual(r["academico"]["min_indisp"], 5); self.assertEqual(r["academico"]["pronto"], "07:35")
    def test_recupera_sozinho_ou_com_pessoa(self):
        s = self.dois("07:30", "07:45", "sessao_expirada") + self.dois("07:50", "23:51", "disponivel")
        for tipo, esp in (("automatica", "sem pessoa"), ("manual", "com pessoa")):
            r = self.rodar(s, [ex(1, "07:30", "falhou"), ex(2, "07:44", tipo=tipo)])[0]
            self.assertEqual((r["abertura"], r["recuperacao"], r["autenticacoes"]), ("falhou na 1ª", esp, 2))
        self.assertEqual(self.rodar(s, [ex(1, "07:30", "falhou"), ex(2, "07:44")], intervencoes=["2026-12-28"])[0]["recuperacao"], "com pessoa")
    def test_nao_recupera(self):
        r = self.rodar(self.dois("07:30", "23:51", "sessao_expirada"), [ex(1, "07:30", "falhou")])[0]
        self.assertEqual((r["recuperacao"], r["as_0830"], r["min_algum_indisp"]), ("não recuperou no dia", False, 981))
    def test_so_um_modulo(self):
        s = sondas("07:36", "23:51", "disponivel", "academico") + sondas("07:30", "23:51", "sessao_expirada", "financeiro")
        r = self.rodar(s, [ex(1, "07:30", mods=("academico",))])[0]
        self.assertEqual((r["abertura"], r["academico"]["as_0830"], r["financeiro"]["as_0830"], r["as_0830"]), ("1ª incompleta", True, False, False))
    def test_sem_sonda_e_sem_dado_nunca_disponivel(self):
        r = self.rodar(self.dois("07:30", "08:00", "disponivel") + self.dois("23:00", "23:51", "disponivel"), [])[0]
        self.assertIsNone(r["as_0830"]); self.assertGreater(r["academico"]["min_sem_dado"], 800); self.assertEqual(r["academico"]["min_indisp"], 0)
    def test_vespera_nao_conta_como_pronto(self):
        s = self.dois("23:00", "23:51", "disponivel") + [l for m in ia.MODS for l in sondas("07:30", "12:00", "sessao_expirada", m, dia="2026-12-29")]
        r = self.rodar(s, [])[1]
        self.assertIsNone(r["academico"]["pronto"]); self.assertEqual(r["abertura"], "sem tentativa automática"); self.assertFalse(r["completo"])
    def test_log(self):
        log = "\n".join(["instrumentacao credencial ativa", "2026-12-28T10:30:40 t=9.0s intencao credencial senha local", "x t=20s fim ocr canvas duracao=1.5s",
                         "x t=30s acao reconectar unica", "t=80.0s login concluido", "etapa academico_menu 40.0s ok", "rede_limpa leitura fase=buscar n=1 t=0.0s dur=4.0s linhas=1",
                         "diagnostico", "x t=30s acao reconectar unica", "etapa academico_menu 40.0s ok"])
        r = self.rodar(self.dois("07:36", "23:51", "disponivel"), [ex(1, "07:30")], {1: log})[0]
        self.assertEqual((r["reconexoes"], r["ocr"], r["rede"], dict(r["envios"])), (1, [1.5], [4.0], {"senha local": 1}))
        self.assertEqual(r["etapas"], [{"login": 80.0, "academico_menu": 40.0}])
    def test_causas(self):
        for fim, esp in (("t=1s parado desconectado persistente", "desconexão do Windows App"), ("diagnostico\nparado coleta nao concluida\netapa_interrompida academico_busca RuntimeError x", "coleta parou em academico_busca"),
                         ("playwright._impl._errors.TimeoutError: y", "exceção TimeoutError")):
            r = self.rodar(self.dois("07:30", "23:51", "sessao_expirada"), [ex(1, "07:30", "falhou")], {1: fim})[0]
            self.assertEqual(r["causas"], [("07:30", esp)])
    def test_domingo_e_limite_de_sete(self):
        s = [l for d in range(1, 13) for m in ia.MODS for l in sondas("07:30", "23:51", "disponivel", m, dia=f"2027-01-{d:02d}")]
        R = self.rodar(s, []); self.assertEqual(len(R), 7); self.assertNotIn("2027-01-03", [r["dia"] for r in R])
if __name__ == "__main__": unittest.main()
