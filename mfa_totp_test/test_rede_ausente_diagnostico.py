"""Diagnóstico sanitizado quando a Rede não é encontrada (complemento do PR #71).

Captura real sanitizada ``rede_financeiro_aba_rede_nao_lida.png``. O localizador ``_rede`` é forçado a
falhar; o diagnóstico ancora na fileira de tipos da Rede (não no rótulo), recorta só o painel do
DevTools abaixo da barra de endereço, passa pela sanitização do login e grava pela retenção de
``paradas``. Sem garantia de sanitização, grava só os dados técnicos. Falha de gravação nunca troca
o erro original da parada. Tesseract real, sem navegador.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View
from canvas_remote.login_actions import CapturaInsegura

_CAPTURA = (Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
            / "rede_financeiro_aba_rede_nao_lida.png")
_FIN = cf._MODULES[1]


def _view(bgr=None) -> View:
    if bgr is None:
        bgr = cv2.imread(str(_CAPTURA))
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=7)


class _Gravador:
    def __init__(self, efeito=None, nome="20261210T000000Z-1-rede-ausente-financeiro"):
        self.chamadas, self.efeito, self.nome = [], efeito, nome

    def __call__(self, png, texto, *, origem):
        self.chamadas.append((png, texto, origem))
        if self.efeito:
            raise self.efeito
        return self.nome


def _sem_rede(view):
    raise AssertionError("o diagnóstico não pode chamar o localizador que falhou")


class DiagnosticoRedeAusenteTest(unittest.TestCase):
    def test_recorte_do_devtools_sanitizado_sem_usar_o_localizador(self) -> None:
        g, log = _Gravador(), RunLog()
        with patch.object(cf, "_rede", _sem_rede):
            rl.diagnostico_rede_ausente(_view(), _FIN, log, "lista_ilegivel", preservar=g)
        png, texto, origem = g.chamadas[0]
        self.assertEqual(origem, "rede-ausente-financeiro")
        self.assertIsNotNone(png)
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        h, w = img.shape[:2]
        self.assertEqual(h, 838 - int(838 * rl._TOPO_SEM_URL))  # começa abaixo da barra de endereço
        self.assertTrue(400 < w < 480, w)                       # só o DevTools (a página fica de fora)
        self.assertIn("motivo=lista_ilegivel", texto)
        self.assertIn("localizador=rede_ausente", texto)
        self.assertIn("fileira_tipos=", texto)
        self.assertNotIn("sem_imagem", texto)
        self.assertNotIn("consultatesouraria", texto.lower())   # nunca o texto lido
        self.assertTrue(any("gravado" in d and "imagem=sim" in d for d in log.diagnostics))

    def test_parada_completa_grava_e_mantem_o_erro_original(self) -> None:
        g, log = _Gravador(), RunLog()
        original = rl.diagnostico_rede_ausente
        with patch.object(cf, "_rede", lambda view: None), \
                patch.object(rl, "diagnostico_rede_ausente",
                             lambda v, s, l, m: original(v, s, l, m, preservar=g)):
            with self.assertRaisesRegex(RuntimeError, "^rede limpa lista ilegivel$"):
                rl._parar_com_recorte(_view(), _FIN, log, "lista_ilegivel", linhas_depois=1)
        self.assertEqual(len(g.chamadas), 1)
        self.assertIn("recorte da lista indisponivel rede_ausente", log.diagnostics)

    def test_falha_de_gravacao_nao_esconde_o_erro_original(self) -> None:
        for efeito in (OSError("disco cheio"), PermissionError("negado")):
            with self.subTest(efeito=type(efeito).__name__):
                g, log = _Gravador(efeito=efeito), RunLog()
                original = rl.diagnostico_rede_ausente
                with patch.object(cf, "_rede", lambda view: None), \
                        patch.object(rl, "diagnostico_rede_ausente",
                                     lambda v, s, l, m: original(v, s, l, m, preservar=g)):
                    with self.assertRaisesRegex(RuntimeError, "^rede limpa lista ilegivel$"):
                        rl._parar_com_recorte(_view(), _FIN, log, "lista_ilegivel")
                self.assertIn(f"diagnostico rede_ausente nao gravado {type(efeito).__name__}", log.diagnostics)

    def test_gravador_que_devolve_none(self) -> None:
        g, log = _Gravador(nome=None), RunLog()
        rl.diagnostico_rede_ausente(_view(), _FIN, log, "lista_ilegivel", preservar=g)
        self.assertIn("diagnostico rede_ausente nao gravado", log.diagnostics)

    def test_sanitizacao_nao_garantida_grava_so_texto(self) -> None:
        def recusa(png):
            raise CapturaInsegura("texto restante na faixa do nome")
        g, log = _Gravador(), RunLog()
        rl.diagnostico_rede_ausente(_view(), _FIN, log, "lista_ilegivel", preservar=g, ocultar=recusa)
        png, texto, _o = g.chamadas[0]
        self.assertIsNone(png)
        self.assertIn("sem_imagem=sanitizacao_nao_garantida", texto)
        self.assertTrue(any("imagem=nao" in d for d in log.diagnostics))

    def test_detalhes_visiveis_grava_so_texto(self) -> None:
        g, log = _Gravador(), RunLog()
        with patch.object(rl, "detalhes_visiveis", lambda textos: True):
            rl.diagnostico_rede_ausente(_view(), _FIN, log, "lista_ilegivel", preservar=g)
        png, texto, _o = g.chamadas[0]
        self.assertIsNone(png)
        self.assertIn("sem_imagem=detalhes_visiveis", texto)

    def test_sem_devtools_grava_so_texto(self) -> None:
        bgr = cv2.imread(str(_CAPTURA))
        bgr[:, 1448:] = 255
        g, log = _Gravador(), RunLog()
        rl.diagnostico_rede_ausente(_view(bgr), _FIN, log, "lista_ilegivel", preservar=g)
        png, texto, _o = g.chamadas[0]
        self.assertIsNone(png)
        self.assertIn("sem_imagem=fileira_de_tipos_ausente", texto)

    def test_gravacao_real_com_a_retencao_de_paradas(self) -> None:
        with tempfile.TemporaryDirectory() as pasta, patch.dict(os.environ, {"SIAA_STATE_DIR": pasta}):
            log = RunLog()
            rl.diagnostico_rede_ausente(_view(), _FIN, log, "lista_ilegivel")
            gravados = sorted(p.name for p in (Path(pasta) / "diagnostics" / "paradas").iterdir())
        self.assertEqual(len(gravados), 2, gravados)
        self.assertTrue(gravados[0].endswith("-rede-ausente-financeiro.png"))
        self.assertTrue(gravados[1].endswith("-rede-ausente-financeiro.txt"))


if __name__ == "__main__":
    unittest.main()
