"""Opção de uma thread no Tesseract: desligada por padrão e sem sobrescrever o ambiente."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from tesseract_paths import limitar_threads


class ThreadsTest(unittest.TestCase):
    def _omp(self, **env):
        with patch.dict(os.environ, env):
            for k in ("SIAA_OCR_UMA_THREAD", "OMP_THREAD_LIMIT"):
                if k not in env:
                    os.environ.pop(k, None)
            limitar_threads()
            return os.environ.get("OMP_THREAD_LIMIT")

    def test_desligada_nao_muda_nada(self) -> None:
        for env in ({}, {"SIAA_OCR_UMA_THREAD": ""}, {"SIAA_OCR_UMA_THREAD": "0"}):
            self.assertIsNone(self._omp(**env))

    def test_ligada_limita_e_respeita_valor_existente(self) -> None:
        self.assertEqual(self._omp(SIAA_OCR_UMA_THREAD="1"), "1")
        self.assertEqual(self._omp(SIAA_OCR_UMA_THREAD="1", OMP_THREAD_LIMIT="2"), "2")


if __name__ == "__main__":
    unittest.main()
