"""Edge remoto em branco: espera própria, desligada por padrão, sem clique e sem credencial."""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import edge_em_branco as eb
from canvas_remote import login_actions as la
from test_carregamento_remoto import _BRANCO, _CARREGANDO, _DESCONECTADO, _FRASE, _Leitor, _obs, _Relogio

_FIX = Path(la.__file__).resolve().parent / "fixtures"
BRANCO, DESC = _obs("desconhecida", "branco"), _obs("desconhecida", "outra coisa")
OFFICE = _obs("entrar_office365")


def vista(bgr):
    return SimpleNamespace(bgr=bgr)


def esperar(roteiro, *, prazo=480.0, ligado=True, ajustar=None):
    rel, marcas = _Relogio(), []
    ler = _Leitor(rel, roteiro)
    with patch.object(la.time, "monotonic", rel.monotonic), patch.object(la.time, "sleep", rel.sleep):
        try:
            obs, erro = la._wait_known_remote(ler, rel.t + prazo, marcas.append, ajustar=ajustar,
                                              em_branco=(lambda o: o.blob == "branco") if ligado else None), None
        except RuntimeError as exc:
            obs, erro = None, str(exc)
    return obs, erro, marcas, rel.t - ler.inicio


class ReconhecimentoTest(unittest.TestCase):
    def test_captura_real_em_branco(self):
        self.assertTrue(eb.em_branco(vista(cv2.imread(str(_BRANCO)))))

    def test_nenhuma_outra_captura_real_e_em_branco(self):
        n = 0
        for p in _FIX.rglob("*.png"):
            img = cv2.imread(str(p))
            if p == _BRANCO or img is None:
                continue
            n += 1
            self.assertFalse(eb.em_branco(vista(img)), p.name)
        self.assertGreater(n, 20)
        for p in (_CARREGANDO, _DESCONECTADO):
            self.assertFalse(eb.em_branco(vista(cv2.imread(str(p)))), p.name)

    def test_uma_linha_de_texto_preto_ou_sem_imagem(self):
        base = np.full((879, 1919, 3), 242, np.uint8)
        self.assertTrue(eb.em_branco(vista(base)))
        texto = base.copy()
        cv2.putText(texto, "Nao e possivel acessar esta pagina", (600, 420), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (40, 40, 40), 2)
        for img in (texto, np.zeros_like(base), base[:300], None):
            self.assertFalse(eb.em_branco(vista(img)))

    def test_desconexao_ou_dialogo_local_nao_e_carregamento(self):
        obs = SimpleNamespace(vista=vista(np.full((879, 1919, 3), 242, np.uint8)))
        from canvas_remote import windows_app_estado as wae

        with patch.dict(os.environ, {eb.ATIVA_ENV: "1"}), patch.object(wae, "ler", return_value={}):
            for estado in wae.ESTADOS:
                with patch.object(wae, "classificar", return_value=estado):
                    self.assertEqual(la._leitor_em_branco(None)(obs), estado == "sessao_ativa", estado)

    def test_desligada_por_padrao(self):
        with patch.dict(os.environ):
            os.environ.pop(eb.ATIVA_ENV, None)
            self.assertIsNone(la._leitor_em_branco(None))

    def test_erro_explicito(self):
        for t in ("hmmm... nao e possivel acessar esta pagina", "err_connection_timed_out", "esta pagina esta com um problema"):
            self.assertTrue(eb.erro_da_pagina(t), t)
        for t in ("", "erro", "pagina", _FRASE, "senha incorreta"):
            self.assertFalse(eb.erro_da_pagina(t), t)


class EsperaTest(unittest.TestCase):
    def test_desligada_para_em_20s_como_hoje(self):
        _obs_, erro, _m, dt = esperar([(45, BRANCO), (1e9, OFFICE)], ligado=False)
        self.assertTrue(erro.startswith("diagnostico tempo_limite="), erro)
        self.assertTrue(20 <= dt < 22, dt)

    def test_carrega_aos_45s(self):
        obs, erro, marcas, _ = esperar([(45, BRANCO), (1e9, OFFICE)])
        self.assertIsNone(erro)
        self.assertIs(obs, OFFICE)
        self.assertEqual(sum("edge_em_branco limite=60s" in m for m in marcas), 1)

    def test_para_no_limite_com_diagnostico_proprio(self):
        _o, erro, marcas, dt = esperar([(1e9, BRANCO)])
        self.assertTrue(erro.startswith("diagnostico edge_em_branco limite"), erro)
        self.assertTrue(60 <= dt < 62, dt)
        from canvas_remote import renovador

        linhas = [marcas[-1], "parado login nao concluido"]
        self.assertEqual(renovador._erro_de_login(linhas, renovador._paradas(linhas)), "tela_desconhecida")

    def test_tela_desconhecida_com_conteudo_continua_em_20s(self):
        _o, erro, marcas, dt = esperar([(1e9, DESC)])
        self.assertTrue(erro.startswith("diagnostico tempo_limite="), erro)
        self.assertTrue(20 <= dt < 22, dt)
        self.assertFalse(any("edge_em_branco" in m for m in marcas))

    def test_desconectado_e_tela_conhecida_saem_na_hora(self):
        for nome in ("desconectado", "senha", "siaa_autenticado"):
            fim = _obs(nome)
            obs, erro, _m, dt = esperar([(5, BRANCO), (1e9, fim)])
            self.assertIs(obs, fim)
            self.assertLess(dt, 7)

    def test_alternar_branco_e_desconhecida_nao_renova_o_limite(self):
        roteiro = [(i * 5.0, BRANCO if i % 2 else DESC) for i in range(1, 200)]
        _o, erro, _m, dt = esperar(roteiro)
        self.assertIn("edge_em_branco limite", erro)
        self.assertLess(dt, 70)

    def test_respeita_prazo_e_reserva_e_nunca_para_antes_dos_20s(self):
        for prazo in (30, 100, 110, 120, 131, 150, 180):
            _o, erro, _m, dt = esperar([(1e9, BRANCO)], prazo=float(prazo))
            self.assertGreaterEqual(dt, 20, prazo)
            self.assertLessEqual(dt, max(21.5, min(62, prazo - la._RESERVA_LOGIN_REMOTO + 1.5)), prazo)
        obs, erro, _m, dt = esperar([(1e9, BRANCO)], prazo=10.0)
        self.assertEqual((obs, erro), (None, None))
        self.assertLessEqual(dt, 11)

    def test_nenhum_ajuste_com_a_tela_em_branco(self):
        chamados = []
        esperar([(40, BRANCO), (1e9, OFFICE)], ajustar=lambda o: chamados.append(o.blob) and False)
        self.assertNotIn("branco", chamados)

    def test_modulo_sem_acao_nem_credencial(self):
        texto = Path(eb.__file__).read_text(encoding="utf-8").split('"""', 2)[2]
        self.assertIsNone(re.search(r"click|type_|keyboard|mouse|password|secret|goto|reload", texto))


if __name__ == "__main__":
    unittest.main()
