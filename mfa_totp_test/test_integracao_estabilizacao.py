"""Candidato integrado de estabilização (08/12/2026): #63 + #64 + #65 + #66 + #67.

Liga o formulário carregado (#65) à reabertura única (#64): se, depois do único clique no
"Limpar" da página, o "Buscar" não volta e a página mostra "Funcionalidade indisponível"
(visto no ciclo controlado de 07/12, 18:22, com a sessão do módulo morta), ``_garantir_buscar``
levanta ``ModuloIndisponivel`` e ``_coletar_modulo`` fecha e reabre a aba uma vez.

Capturas reais: ``formulario_linux`` (formulário e botão "Limpar") e
``rede_linux/modulo_indisponivel_academico.png`` (aviso). Tesseract real; cliques, relógio e
navegação simulados. Sem navegador, sem SIAA.
"""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

import cv2

from canvas_remote import canvas_actions as ca
from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog
from test_formulario_carregado import ACAD, _FIX, _so_limpar, _vazio, _view


def _indisponivel():
    bgr = cv2.imread(str(_FIX / "rede_linux" / "modulo_indisponivel_academico.png"))
    assert bgr is not None
    return bgr


class _Garantir(unittest.TestCase):
    def rodar(self, telas):
        fila = [_view(t) for t in telas]
        self.cliques = []

        def proxima(_page):
            return fila.pop(0) if len(fila) > 1 else fila[0]

        self.log = RunLog()
        with patch.object(cf, "refresh", side_effect=proxima), patch.object(ca, "refresh", side_effect=proxima), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, *a, **k: self.cliques.append((x, y))), \
                patch.object(cf, "ESPERA_BUSCAR_APOS_LIMPAR_S", 0.5):
            try:
                cf._garantir_buscar(None, ACAD, self.log, time.perf_counter() + 60)
                return None
            except Exception as exc:  # noqa: BLE001
                return exc


class LimparLevaAoAvisoTest(_Garantir):
    def test_aviso_depois_do_limpar_vira_modulo_indisponivel(self) -> None:
        erro = self.rodar([_so_limpar(), _indisponivel()])
        self.assertIsInstance(erro, cf.ModuloIndisponivel)
        self.assertEqual(len(self.cliques), 1)
        notas = [d for d in self.log.diagnostics if d.startswith("formulario ")]
        self.assertEqual(notas[-1], "formulario modulo=academico resultado=buscar_nao_reapareceu pagina=modulo_indisponivel")

    def test_sem_aviso_continua_formulario_carregado(self) -> None:
        erro = self.rodar([_so_limpar()])
        self.assertNotIsInstance(erro, cf.ModuloIndisponivel)
        self.assertEqual(str(erro), "formulario carregado")

    def test_leitura_do_aviso_falha_mantem_a_parada(self) -> None:
        def quebra(_v):
            raise OSError("tesseract")

        with patch.object(cf, "aviso_da_pagina", side_effect=quebra):
            erro = self.rodar([_so_limpar()])
        self.assertEqual(str(erro), "formulario carregado")
        self.assertIn("pagina=ilegivel_OSError", self.log.diagnostics[-1])


class ReaberturaDepoisDoFormularioTest(unittest.TestCase):
    def test_uma_reabertura_e_mesmo_prazo(self) -> None:
        ordem: list[str] = []
        prazos: set[float] = set()
        formularios = iter([cf.ModuloIndisponivel("modulo indisponivel"), None])

        def marca(nome, retorno=None):
            def f(*a, **_k):
                ordem.append(nome)
                if len(a) >= 4 and isinstance(a[3], float):
                    prazos.add(a[3])
                return retorno
            return f

        def formulario(*a, **_k):
            ordem.append("formulario")
            prazos.add(a[3])
            r = next(formularios)
            if r is not None:
                raise r

        deadline = time.perf_counter() + 400
        with patch.object(cf, "open_consulta", marca("menu")), patch.object(cf, "_confirmar_modulo", marca("confirmacao")), \
                patch.object(cf, "open_rede", marca("rede")), patch.object(cf, "_garantir_buscar", formulario), \
                patch.object(cf, "_limpar_antes_do_buscar", marca("limpeza")), \
                patch.object(cf, "_buscar_requisicao_nova", marca("busca", "linha")), \
                patch.object(cf, "_fechar_aba_modulo", marca("fechar_aba")), \
                patch.object(cf, "copy_request_bash", marca("copia", {})), \
                patch("builtins.print"):
            cf._coletar_modulo(None, ACAD, RunLog(), deadline)
        self.assertEqual(ordem, ["menu", "confirmacao", "rede", "formulario", "fechar_aba",
                                 "menu", "confirmacao", "rede", "formulario", "limpeza", "busca", "copia"])
        self.assertEqual(prazos, {deadline})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
