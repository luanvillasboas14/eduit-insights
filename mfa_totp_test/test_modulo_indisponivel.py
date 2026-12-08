"""Reconhecimento explícito de "Funcionalidade indisponível" (07/12/2026, rn-385482d9).

Fato observado: depois de um único Buscar, a Rede do Acadêmico tinha uma só XHR
``consultaAcademico.jsf`` 200 (1,1 kB) e a coleta parou como ``quantidade_1``. Uma observação
somente leitura mostrou na aba Consulta Acadêmica "Funcionalidade indisponível no momento. Ao
persistir, realizar o logoff e logon no SIAA."

O que este diagnóstico separa, sem usar a quantidade de requisições como prova da causa:
- módulo indisponível: aviso lido na página → ``ModuloIndisponivel`` / ``modulo_indisponivel``;
- sessão expirada: login/access_denied na página → ``SessionExpired`` (como antes);
- falha de leitura da Rede: sem aviso na página → a parada da Rede de sempre (``rede limpa …``).

Captura: ``rede_linux/modulo_indisponivel_academico.png`` (real, sanitizada; ver LEIAME). Tesseract
real, sem navegador, sem cookie e sem clique.
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote import renovador as rv
from canvas_remote.canvas_actions import RunLog, View
from test_rede_limpa_academico_financeiro import ACAD, _FIX, _Gravados, _Relogio, _view
from test_renovacao_seletiva_executor import _Fluxo

import cv2

_CAPTURA = _FIX / "rede_linux" / "modulo_indisponivel_academico.png"
# Mensagem da página na captura real (x 340–1440, y 255–305).
_MENSAGEM = (340, 252, 1440, 308)


def _captura() -> np.ndarray:
    bgr = cv2.imread(str(_CAPTURA))
    assert bgr is not None, _CAPTURA
    return bgr


def _sem_mensagem() -> np.ndarray:
    bgr = _captura()
    x0, y0, x1, y1 = _MENSAGEM
    bgr[y0:y1, x0:x1] = 255  # a página fica em branco; a Rede continua igual
    return bgr


class ClassificarAvisoTest(unittest.TestCase):
    def test_classes(self) -> None:
        self.assertEqual(cf.classificar_aviso("funcionalidade indisponivel no momento."), "modulo_indisponivel")
        self.assertEqual(cf.classificar_aviso("funcionalidade indisponlvel no momento"), "modulo_indisponivel")
        self.assertEqual(cf.classificar_aviso("access_denied"), "sessao_expirada")
        self.assertEqual(cf.classificar_aviso("inicio consulta academica buscar"), "sem_aviso")
        self.assertEqual(cf.classificar_aviso(""), "sem_aviso")

    def test_sessao_expirada_tem_precedencia(self) -> None:
        self.assertEqual(cf.classificar_aviso("funcionalidade indisponivel faca o login"), "sessao_expirada")

    def test_indisponivel_nao_e_sessao_expirada(self) -> None:
        """O aviso pede "logoff e logon" mas não é tela de login: _raise_if_expired não dispara."""
        with patch.object(cf, "read_region", return_value=[]), \
                patch.object(cf, "_texto_da_pagina",
                             return_value="funcionalidade indisponivel no momento. ao persistir realizar o logoff e logon no siaa."):
            cf._raise_if_expired(_view(_captura()))  # não levanta


class CapturaRealTest(unittest.TestCase):
    def test_captura_real_e_modulo_indisponivel(self) -> None:
        self.assertEqual(cf.aviso_da_pagina(_view(_captura())), "modulo_indisponivel")

    def test_sem_a_mensagem_nao_ha_aviso(self) -> None:
        self.assertEqual(cf.aviso_da_pagina(_view(_sem_mensagem())), "sem_aviso")


class ParadaDoBuscarTest(unittest.TestCase):
    def _aguardar(self, bgr: np.ndarray, **patches):
        relogio = _Relogio()
        gravados = _Gravados()
        log = RunLog()
        saida = io.StringIO()
        extras = [patch.object(cf, k, v) for k, v in patches.items()]
        with redirect_stdout(saida), patch.object(cf, "refresh", return_value=_view(bgr)), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio), \
                patch.object(cf, "_gravar_diagnostico", side_effect=gravados):
            for p in extras:
                p.start()
            try:
                return rl.aguardar_requisicao_nova(None, ACAD, log, None), gravados, log
            except RuntimeError as exc:
                return exc, gravados, log
            finally:
                for p in extras:
                    p.stop()

    def _nota(self, log: RunLog) -> str:
        notas = [d for d in log.diagnostics if " pagina=" in d]
        self.assertEqual(len(notas), 1, log.diagnostics)
        return notas[0]

    def test_captura_real_para_como_modulo_indisponivel(self) -> None:
        exc, gravados, log = self._aguardar(_captura())
        self.assertIsInstance(exc, cf.ModuloIndisponivel)
        self.assertNotIsInstance(exc, cf.SessionExpired)
        nota = self._nota(log)
        self.assertIn("pagina=modulo_indisponivel", nota)
        # A quantidade lida é só observação: fica registrada, mas a causa vem da página.
        self.assertRegex(nota, r"requisicoes=\d+ estado=\S+")
        self.assertFalse(any("resultado=" in d for d in log.diagnostics), log.diagnostics)
        self.assertTrue(all("modulo_indisponivel" in n for n, _ in gravados.itens), gravados.itens)

    def test_mesma_rede_sem_aviso_e_falha_da_rede(self) -> None:
        """Mesma lista (uma XHR), página sem aviso: a parada continua sendo a da Rede."""
        exc, _g, log = self._aguardar(_sem_mensagem())
        self.assertNotIsInstance(exc, (cf.ModuloIndisponivel, cf.SessionExpired))
        self.assertTrue(str(exc).startswith("rede limpa "), str(exc))
        self.assertIn("pagina=sem_aviso", self._nota(log))

    def test_sessao_expirada_na_pagina(self) -> None:
        exc, _g, log = self._aguardar(_sem_mensagem(), aviso_da_pagina=lambda _v: "sessao_expirada")
        self.assertIsInstance(exc, cf.SessionExpired)
        self.assertIn("pagina=sessao_expirada", self._nota(log))

    def test_leitura_da_pagina_falha_nao_muda_a_decisao(self) -> None:
        def quebra(_v):
            raise OSError("tesseract")

        exc, _g, log = self._aguardar(_sem_mensagem(), aviso_da_pagina=quebra)
        self.assertTrue(str(exc).startswith("rede limpa "), str(exc))
        self.assertIn("pagina=ilegivel_OSError", self._nota(log))

    def test_nota_nao_contem_texto_da_tela(self) -> None:
        _exc, _g, log = self._aguardar(_captura())
        nota = self._nota(log)
        for proibido in ("funcionalidade", "logoff", "siaa", "consultaacademico"):
            self.assertNotIn(proibido, nota.lower())


class SaidaDaColetaTest(_Fluxo):
    LOGIN = ["t=1.0s login remoto", "t=90.0s login concluido", "t=90.1s coleta e consultas"]

    def _resultado(self):
        linhas = self.LOGIN + self.saida.splitlines() + ["t=200.0s parado coleta nao concluida"]
        return rv.resultado_da_prova(linhas, 1, modulos=("academico",))

    def test_modulo_indisponivel_tem_classe_e_etapa(self) -> None:
        rc = self.rodar(("academico",), falha_coleta={"academico": cf.ModuloIndisponivel("modulo indisponivel")})
        self.assertEqual(rc, 1)
        self.assertIn("diagnostico modulo_indisponivel", self.saida)
        self.assertRegex(self.saida, r"(?m)^etapa_interrompida \S+ modulo_indisponivel$")
        self.assertIn("| modulo_indisponivel |", self.saida)
        self.assertNotIn("diagnostico sessao expirada", self.saida)
        r = self._resultado()
        self.assertEqual((r.estado, r.erro), ("falhou", "coleta_falhou"))
        self.assertNotEqual(r.etapa_afetada, "coleta:desconhecida")
        self.assertEqual(r.etapa_afetada, "coleta:" + rv.etapa_interrompida(self.saida.splitlines()))

    def test_sessao_expirada_mantem_linha_e_ganha_etapa(self) -> None:
        """rn-dd1c339b (05/12): a etapa vinha `coleta:desconhecida`."""
        rc = self.rodar(("academico",), falha_coleta={"academico": cf.SessionExpired("sessao expirada")})
        self.assertEqual(rc, 1)
        self.assertIn("diagnostico sessao expirada", self.saida)
        self.assertRegex(self.saida, r"(?m)^etapa_interrompida \S+ sessao_expirada$")
        r = self._resultado()
        self.assertEqual((r.estado, r.erro), ("falhou", "coleta_falhou"))
        self.assertNotEqual(r.etapa_afetada, "coleta:desconhecida")
        self.assertEqual(r.etapa_afetada, "coleta:" + rv.etapa_interrompida(self.saida.splitlines()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
