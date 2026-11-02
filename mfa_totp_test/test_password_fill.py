"""Classificação visual do campo de senha remoto, sem valor e sem DOM."""

from __future__ import annotations

import unittest

import cv2
import numpy as np

from canvas_remote.password_fill import classify_fill


class PasswordFillTest(unittest.TestCase):
    def test_pontos_alinhados_sao_preenchimento_mascarado(self) -> None:
        gray = np.full((80, 420), 255, np.uint8)
        for index in range(8):
            cv2.circle(gray, (40 + index * 16, 40), 4, 0, -1)
        status, _center = classify_fill(gray)
        self.assertEqual(status, "mascarado")

    def test_sublinhado_sem_pontos_esta_vazio(self) -> None:
        gray = np.full((80, 420), 255, np.uint8)
        gray[50, 40:280] = 0
        status, center = classify_fill(gray)
        self.assertEqual(status, "vazio")
        self.assertIsNotNone(center)

    def test_ruido_e_incerto(self) -> None:
        gray = np.full((80, 420), 255, np.uint8)
        gray[20, 30] = 0
        gray[60, 300] = 0
        status, center = classify_fill(gray)
        self.assertEqual(status, "incerto")
        self.assertIsNone(center)
