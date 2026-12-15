"""Sanitização das capturas de parada na tela de logon do Windows (FSLogix).

A captura preservada da parada de 27/11 22:59 UTC (rn-ea35641e) trazia o nome exibido do
usuário, que `_ocultar_captura` não cobria. A fixture `logon_windows_fslogix.png` é essa captura
real com o nome já coberto; aqui um nome fictício é desenhado no mesmo lugar e precisa sumir.
Quando a sanitização não é segura, só o diagnóstico textual é gravado.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytesseract

from canvas_remote import login_actions as la
from tesseract_paths import configure_pytesseract

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "login_linux"
_NOME_FICTICIO = "Maria Exemplo Teste"


def _bgr(nome: str):
    imagem = cv2.imread(str(_FIXTURES / nome))
    if imagem is None:
        raise FileNotFoundError(_FIXTURES / nome)
    return imagem


def _png(bgr) -> bytes:
    ok, dados = cv2.imencode(".png", bgr)
    assert ok
    return dados.tobytes()


def _texto(png: bytes) -> str:
    configure_pytesseract()
    imagem = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    return pytesseract.image_to_string(imagem)


def _logon_com_nome(x_centro: int = 960, y_base: int = 466):
    bgr = _bgr("logon_windows_fslogix.png").copy()
    fonte, escala, espessura = cv2.FONT_HERSHEY_SIMPLEX, 1.1, 2
    (largura, _altura), _ = cv2.getTextSize(_NOME_FICTICIO, fonte, escala, espessura)
    cv2.putText(bgr, _NOME_FICTICIO, (x_centro - largura // 2, y_base), fonte, escala,
                (255, 255, 255), espessura, cv2.LINE_AA)
    return bgr


class NomeNoLogonTest(unittest.TestCase):
    def test_nome_ficticio_e_legivel_antes(self):
        self.assertIn("Maria", _texto(_png(_logon_com_nome())))

    def test_nome_some_e_status_continua(self):
        saida = la._ocultar_captura(_png(_logon_com_nome()))
        texto = _texto(saida)
        for parte in _NOME_FICTICIO.split():
            self.assertNotIn(parte, texto)
        self.assertIn("FSLogix", texto)

    def test_nome_mais_alto_tambem_sai(self):
        saida = la._ocultar_captura(_png(_logon_com_nome(y_base=200)))
        self.assertNotIn("Maria", _texto(saida))

    def test_texto_restante_vira_captura_insegura(self):
        with patch.object(pytesseract, "image_to_string", return_value="Nome Restante"):
            with self.assertRaises(la.CapturaInsegura):
                la._ocultar_captura(_png(_logon_com_nome()))


class RegioesTest(unittest.TestCase):
    def test_sem_status_de_logon_nao_ha_regiao(self):
        linhas = [("Entrar com Office365", 900, 550, 1020, 565)]
        self.assertIsNone(la.regioes_do_nome_logon(linhas, 1919, 879))

    def test_faixa_acima_do_status(self):
        linhas = [("Aguarde o(a) FSLogix Apps Services", 766, 580, 1155, 605)]
        cobrir, conferir = la.regioes_do_nome_logon(linhas, 1919, 879)
        self.assertLess(cobrir[3], 580)
        self.assertLessEqual(cobrir[1], 455)
        self.assertLessEqual(conferir[0], cobrir[0])
        self.assertGreaterEqual(conferir[2], cobrir[2])


class TelasQueNaoSaoLogonTest(unittest.TestCase):
    def test_capturas_reais_nao_mudam_de_tamanho_nem_falham(self):
        for nome in ("entrar_office365.png", "escolha_conta.png", "janela_restaurada_aviso_restaurar.png"):
            with self.subTest(nome=nome):
                bgr = _bgr(nome)
                saida = la._ocultar_captura(_png(bgr))
                imagem = cv2.imdecode(np.frombuffer(saida, dtype=np.uint8), cv2.IMREAD_COLOR)
                self.assertEqual(imagem.shape, bgr.shape)

    def test_imagem_ilegivel_e_insegura(self):
        with self.assertRaises(la.CapturaInsegura):
            la._ocultar_captura(b"nao e png")


class SoTextoQuandoInseguraTest(unittest.TestCase):
    def test_registrar_parada_preserva_so_o_texto(self):
        chamadas, marcas = [], []
        with patch.object(la, "_guardar_parada", side_effect=la.CapturaInsegura("x")), patch(
            "canvas_remote.paradas.preservar", side_effect=lambda png, texto, origem: chamadas.append((png, texto)) or "n"
        ):
            la._registrar_parada(object(), marcas.append, "diagnostico motivo")
        self.assertEqual(len(chamadas), 1)
        png, texto = chamadas[0]
        self.assertIsNone(png)
        self.assertIn("captura=omitida sanitizacao insegura", texto)
        self.assertIn("captura omitida sanitizacao insegura", marcas)

    def test_diagnostico_da_decisao_sem_imagem(self):
        """Revisão do #80: sem sanitização garantida (imagem que não decodifica), só o texto."""
        chamadas = []
        vista = type("V", (), {"bgr": _logon_com_nome()})()
        desfecho = la.Outcome("parado", "motivo", 0, capture_id=3, vista=vista)
        with patch.object(la, "sanitizar_diagnostico", side_effect=la.CapturaInsegura("x")), patch(
            "canvas_remote.paradas.preservar", side_effect=lambda png, texto, origem: chamadas.append((png, texto))
        ):
            self.assertFalse(la._guardar_diagnostico(desfecho))
        self.assertIsNone(chamadas[0][0])
        self.assertIn("omitida", chamadas[0][1])

    def test_diagnostico_da_decisao_com_ocr_falho_fica_estrutural(self):
        """Revisão do #80: o OCR falhar não expõe nada — a pixelação não depende dele."""
        chamadas = []
        vista = type("V", (), {"bgr": _logon_com_nome()})()
        desfecho = la.Outcome("parado", "motivo", 0, capture_id=3, vista=vista)
        with patch.object(la, "_ocultar_captura", side_effect=la.CapturaInsegura("x")), patch(
            "canvas_remote.paradas.preservar", side_effect=lambda png, texto, origem: chamadas.append((png, texto))
        ):
            self.assertTrue(la._guardar_diagnostico(desfecho))
        self.assertIsNotNone(chamadas[0][0])
        self.assertIn("sanitizacao=estrutural", chamadas[0][1])


if __name__ == "__main__":
    unittest.main()
