"""Prontidão do executor depois de subir: só leitura, libera no limite, desligada por padrão."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import prontidao_executor as pe
from canvas_remote import renovador as rv

BOA = {"faltas": [], "pagina": ["catalogo", 400, 12]}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.t, self.log, self.pedidos_ocr = Path(t.name), 0.0, [], []

    def nova(self, leituras):
        """``leituras``: uma por ciclo; a última se repete."""
        fila = list(leituras)

        def observar(com_ocr):
            self.pedidos_ocr.append(com_ocr)
            return fila.pop(0) if len(fila) > 1 else fila[0]

        return pe.Prontidao(self.dir, self.log.append, agora=lambda: self.t, observar=observar)

    def ate_liberar(self, p, passo=30.0, api=True):
        while not p.pronto():
            p.api_respondeu = api
            self.t += passo
            self.assertLess(self.t, 2000)
        return self.t


class MaquinaTest(Base):
    def test_tudo_certo_libera_no_tempo_minimo_e_nao_em_5_min(self):
        p = self.nova([BOA])
        self.assertEqual(self.ate_liberar(p), 150)
        self.assertEqual(json.loads((self.dir / "prontidao.json").read_text())["resultado"], "pronto")
        self.assertEqual(self.pedidos_ocr[:3], [True, False, False])  # OCR certo não se repete

    def test_pagina_lenta_adia(self):
        self.assertEqual(self.ate_liberar(self.nova([{"faltas": [], "pagina": None}] * 5 + [BOA])), 210)

    def test_pagina_que_muda_precisa_estabilizar(self):
        outra = {"faltas": [], "pagina": ["autenticacao_microsoft", 90, 3]}
        self.assertEqual(self.ate_liberar(self.nova([BOA, outra] * 3 + [BOA])), 240)

    def registro(self):
        return json.loads((self.dir / "prontidao.json").read_text())

    def test_falta_contornavel_libera_no_limite_e_registra(self):
        """Página ausente ou instável a renovação reabre sozinha; OCR lento ainda lê certo."""
        outra = {"faltas": [], "pagina": ["desconectada", 90, 3]}
        for leituras in ([{"faltas": [], "pagina": None}], [{"faltas": ["ocr:ocr_lento"], "pagina": ["catalogo", 9, 1]}],
                         [{"faltas": ["ocr:ocr_lento"], "pagina": None}], [BOA, outra] * 20):
            with self.subTest(leituras=leituras[0]):
                self.t = 0.0
                self.assertEqual(self.ate_liberar(self.nova(leituras)), 300)
                self.assertEqual(self.registro()["resultado"], "liberado_no_limite")
                self.assertTrue(self.registro()["faltam"])

    def test_falha_essencial_nao_libera_no_limite_e_recupera_sozinha(self):
        for falta in ("preparacao:segredo_ausente", "navegador:cdp_sem_resposta", "ocr:ocr_nao_leu",
                      "ocr:erro_OSError", "checagem:sem_resposta", "checagem:ilegivel"):
            for pagina in (None, ["catalogo", 400, 12]):  # sozinha ou junto com a página
                with self.subTest(falta=falta, pagina=pagina):
                    self.t = 0.0
                    ruim = {"faltas": [falta], "pagina": pagina}
                    p = self.nova([ruim] * 40 + [BOA])
                    for _ in range(40):
                        self.assertFalse(p.pronto())
                        p.api_respondeu = True
                        self.t += 30
                    self.assertEqual(self.registro()["resultado"], "aguardando_essencial")
                    self.assertIn(falta, self.registro()["faltam"])
                    self.assertTrue(p.pronto())  # já no primeiro ciclo depois do conserto

    def test_api_fora_espera_e_libera_quando_volta(self):
        p = self.nova([BOA])
        for _ in range(40):
            self.assertFalse(p.pronto())
            self.t += 30
        self.assertEqual(self.registro()["faltam"], ["api:sem_resposta"])
        p.api_respondeu = True
        self.assertTrue(p.pronto())
        self.assertEqual(self.registro()["resultado"], "pronto")

    def test_ocr_volta_a_ser_testado_enquanto_falha(self):
        p = self.nova([{"faltas": ["ocr:ocr_nao_leu"], "pagina": ["catalogo", 400, 12]}] * 12 + [BOA])
        self.ate_liberar(p)
        self.assertEqual(self.pedidos_ocr, [True] * 13)

    def test_liberada_nao_volta(self):
        p = self.nova([BOA])
        self.ate_liberar(p)
        n = len(self.pedidos_ocr)
        self.assertTrue(p.pronto())
        self.assertEqual(len(self.pedidos_ocr), n)


class ObservarTest(unittest.TestCase):
    def test_checagem_que_quebra_e_ainda_nao_pronto(self):
        def quebra():
            raise OSError("x")

        d = pe.observar(True, (("navegador", quebra), ("ocr", lambda: "ocr_lento")), quebra)
        self.assertEqual(d, {"faltas": ["navegador:erro_OSError", "ocr:ocr_lento"], "pagina": None})

    def test_processo_travado_ou_saida_invalida(self):
        def trava(*_a, **_k):
            raise subprocess.TimeoutExpired("x", 1)

        self.assertEqual(pe.observar_em_processo(rodar=trava)["faltas"], ["checagem:sem_resposta"])
        for s in ("", "lixo", '{"a": 1}'):
            d = pe.observar_em_processo(rodar=lambda *a, s=s, **k: SimpleNamespace(stdout=s))
            self.assertEqual(d["faltas"], ["checagem:ilegivel"])

    def test_processo_real_responde_sem_navegador(self):
        with patch.dict(os.environ, {"SIAA_SECRET_DIR": "inexistente", "SIAA_AVD_URL": "", "SIAA_LOGIN_ACCOUNT": ""}):
            d = pe.observar_em_processo(com_ocr=False)
        self.assertIsNone(d["pagina"])
        self.assertTrue(any(f.startswith("preparacao:") for f in d["faltas"]), d)

    def test_ocr_de_verdade_le_o_texto(self):
        self.assertEqual(pe.checar_ocr(), "")
        relogio = iter((0.0, 99.0))
        self.assertEqual(pe.checar_ocr(lambda: next(relogio)), "ocr_lento")

    def test_so_leitura(self):
        texto = Path(pe.__file__).read_text(encoding="utf-8").split('"""', 2)[2]
        self.assertIsNone(re.search(r"\.click\(|\.type\(|keyboard|mouse|goto|reload|bring_to_front|load_password|load_secret", texto))


class RenovadorTest(Base):
    def renovador(self, pront):
        sondas = []

        class Api:
            def sondar(self, _id, livre):
                sondas.append(livre)
                return {"acao": "nenhuma"}

        return rv.Renovador(rv.Dependencias(api=Api(), diretorio=self.dir, executor_id="a" * 32,
                                            trava_livre=lambda: True, prontidao=pront)), sondas

    def test_enquanto_sobe_a_api_ve_o_executor_e_nao_atribui(self):
        r, sondas = self.renovador(self.nova([BOA]))
        resultados = []
        for _ in range(7):
            resultados.append(r.ciclo())
            self.t += 30
        self.assertEqual(resultados, ["preparando"] * 5 + ["nenhuma"] * 2)
        self.assertEqual(sondas, [False] * 5 + [True] * 2)

    def test_falha_essencial_nao_pede_trabalho_ate_se_resolver(self):
        """Depois do limite a API segue vendo a trava ocupada: nenhuma tentativa é atribuída nem gasta."""
        r, sondas = self.renovador(self.nova([{"faltas": ["navegador:cdp_sem_resposta"], "pagina": None}] * 20 + [BOA]))
        resultados = []
        for _ in range(24):
            resultados.append(r.ciclo())
            self.t += 30
        self.assertEqual(resultados[:20], ["preparando"] * 20)
        self.assertEqual(resultados[-1], "nenhuma")
        self.assertEqual(sondas.index(True), resultados.index("nenhuma"))

    def test_desligada_aceita_logo(self):
        r, sondas = self.renovador(None)
        self.assertEqual((r.ciclo(), sondas), ("nenhuma", [True]))
        with patch.dict(os.environ):
            os.environ.pop(pe.ATIVA_ENV, None)
            self.assertFalse(pe.ligada())

    def test_interrompida_pelo_reinicio_e_relatada_antes_da_prontidao(self):
        r, _s = self.renovador(self.nova([BOA]))
        with patch.object(r, "resolver_pendente", return_value=False):
            self.assertEqual(r.ciclo(), "pendente")


if __name__ == "__main__":
    unittest.main()
