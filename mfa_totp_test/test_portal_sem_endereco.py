"""Portal SIAA autenticado sem a URL lida (07/12/2026, rn-51a21e23).

Fato: o "Renovar agora" do Acadêmico parou em 33 s com ``tela_desconhecida`` antes de qualquer
credencial. A tela era o SIAA autenticado deixado pela prova p65: aba "Consulta Alunos - Caf"
ativa e DevTools aberto na Rede. Na captura preservada (sanitizada: URL e login cobertos) o
reconhecedor implantado acha sessão e módulos, mas não o endereço ("siaa"/"cruzeirodosul").
Com a barra de endereço de uma captura real recolocada, a mesma tela vira ``siaa_autenticado``.

A correção aceita como endereço a moldura do portal, e só com tudo junto: marca "Cruzeiro do
Sul", "sair", "Início" e uma aba de consulta, sem nenhum marcador do login Microsoft.

Captura: ``login_linux/siaa_caf_devtools_url_coberta.png`` (real, sanitizada; o login do usuário
também foi coberto, ficou só "(sair)"). Tesseract real, sem navegador e sem SIAA.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import cv2
import numpy as np

from canvas_remote import login_gate as lg
from canvas_remote.canvas_actions import View
from remoteapp_ocr import OcrLine, OcrPage
from siaa_login_states import classify_login_state

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
_CAPTURA = _FIX / "login_linux" / "siaa_caf_devtools_url_coberta.png"
# Regiões da captura real (1919×879).
_SAIR = (1160, 168, 1215, 190)
_ABAS = (333, 216, 785, 244)


def _captura() -> np.ndarray:
    bgr = cv2.imread(str(_CAPTURA))
    assert bgr is not None, _CAPTURA
    return bgr


def _apagar(bgr: np.ndarray, caixa) -> np.ndarray:
    x0, y0, x1, y1 = caixa
    bgr = bgr.copy()
    bgr[y0:y1, x0:x1] = 255
    return bgr


def _estado(bgr: np.ndarray):
    h, w = bgr.shape[:2]
    return classify_login_state(lg._ocr_page(View(None, float(w), float(h), w, h, bgr, 0, 0)))


def _page(*lines: str) -> OcrPage:
    return OcrPage(
        tuple(OcrLine(text=t, center_x=100, center_y=20 + i * 30, width=800, height=600) for i, t in enumerate(lines)),
        800,
        600,
    )


class CapturaRealTest(unittest.TestCase):
    def test_portal_com_devtools_e_url_coberta_e_autenticado(self) -> None:
        st = _estado(_captura())
        self.assertEqual(st.state_id, "siaa_autenticado")
        self.assertFalse(st.ambiguous)

    def test_sem_sair_continua_desconhecida(self) -> None:
        self.assertEqual(_estado(_apagar(_captura(), _SAIR)).state_id, "desconhecida")

    def test_sem_as_abas_continua_desconhecida(self) -> None:
        self.assertEqual(_estado(_apagar(_captura(), _ABAS)).state_id, "desconhecida")

    def test_recorte_das_abas_sem_marca_continua_desconhecida(self) -> None:
        bgr = cv2.imread(str(_FIX / "formulario_linux" / "recusa_academico_aba_inscricoes.png"))
        self.assertIsNotNone(bgr)
        self.assertEqual(_estado(bgr).state_id, "desconhecida")


class NaoAmpliaTest(unittest.TestCase):
    MOLDURA = ("Cruzeiro do Sul Virtual", "(sair)", "Inicio  Consulta Academica")

    def test_moldura_completa_sem_url(self) -> None:
        self.assertEqual(classify_login_state(_page(*self.MOLDURA, "Financeiro")).state_id, "siaa_autenticado")

    def test_marca_com_login_microsoft_nao_e_portal(self) -> None:
        for marcador in ("Entrar", "Microsoft", "conta", "senha"):
            with self.subTest(marcador=marcador):
                st = classify_login_state(_page(*self.MOLDURA, "Financeiro", marcador))
                self.assertNotEqual(st.state_id, "siaa_autenticado")

    def test_falta_uma_peca_da_moldura(self) -> None:
        for falta in range(len(self.MOLDURA)):
            linhas = [l for i, l in enumerate(self.MOLDURA) if i != falta]
            with self.subTest(falta=self.MOLDURA[falta]):
                st = classify_login_state(_page(*linhas, "Financeiro"))
                self.assertNotEqual(st.state_id, "siaa_autenticado")

    def test_marca_isolada(self) -> None:
        self.assertNotEqual(classify_login_state(_page("Cruzeiro do Sul Educacional")).state_id, "siaa_autenticado")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
