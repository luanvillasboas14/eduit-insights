"""Medição de OCR: desligada não muda nada; ligada soma por etapa e componente, sem texto lido."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import metricas_ocr as m
from canvas_remote.canvas_actions import RunLog, View, read_ocr


class _Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 1.0
        return self.t


def _vista():
    bgr = np.full((60, 300, 3), 255, np.uint8)
    cv2.putText(bgr, "segredo123", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    return View(None, 300.0, 60.0, 300, 60, bgr, 0, 0, capture_id=1)


class TestMetricas(unittest.TestCase):
    def tearDown(self):
        with patch.dict(os.environ, {"SIAA_METRICAS_OCR": ""}):
            m.iniciar()

    def test_desligado_por_padrao_e_sem_efeito(self):
        for valor in ("", "0", "sim"):
            with patch.dict(os.environ, {"SIAA_METRICAS_OCR": valor}):
                self.assertIsNone(m.iniciar())
        self.assertIs(m.ponto("ocr"), m.ponto("captura"))
        linhas = []
        with RunLog().stage("x"):
            pass
        m.relatar(linhas.append)
        self.assertEqual(linhas, [])

    def test_soma_por_etapa_componente_e_cache(self):
        with patch.dict(os.environ, {"SIAA_METRICAS_OCR": "1"}):
            m.iniciar()

        def minha_leitura(view):
            return read_ocr(view, (0, 0, 300, 60), psm=7)

        v = _vista()
        with RunLog().stage("academico_busca"):
            a = minha_leitura(v)
            b = minha_leitura(v)
        self.assertIs(a, b)
        linhas = []
        m.relatar(linhas.append)
        texto = "\n".join(linhas)
        self.assertIn("metricas etapa=academico_busca", texto)
        self.assertIn("componente=minha_leitura n=1 ", texto)
        self.assertIn("cache=1", texto)
        self.assertNotIn("segredo", texto.lower())

    def test_etapa_aninhada_volta_para_a_anterior(self):
        med = m.Medidor(_Relogio())
        with patch.object(m, "_medidor", med):
            ant = m.entrar_etapa("login")
            ant2 = m.entrar_etapa("dentro")
            m.sair_etapa("dentro", ant2, 2.0)
            self.assertEqual(med.etapa, "login")
            m.sair_etapa("login", ant, 5.0)
            self.assertEqual(med.etapa, "fora_de_etapa")

    def test_excecao_na_leitura_ainda_mede_e_propaga(self):
        med = m.Medidor(_Relogio())
        with patch.object(m, "_medidor", med):
            with self.assertRaises(ValueError):
                with m.ponto("ocr", "c"):
                    raise ValueError
        self.assertEqual(len(med.dados), 1)

    def test_renovador_ignora_as_linhas_de_metricas(self):
        from canvas_remote import renovador as r

        for linha in ("metricas etapa=academico_copia ocr=1.0s resto=0.0s total=1.0s cache=0",
                      "metricas_ocr etapa=login componente=ler_lista n=2 total=3.0s max=2.0s"):
            for nome in ("_CREDENCIAL", "_INTENCAO", "_COLETA", "_CONSULTA", "_PUBLICACAO"):
                self.assertIsNone(getattr(r, nome).search(linha), nome)


if __name__ == "__main__":
    unittest.main()
