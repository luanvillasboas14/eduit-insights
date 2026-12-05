"""Rede limpa antes do Buscar no Acadêmico e no Financeiro (02 e 03/12/2026).

rn-0afbe92d e rn-abe8fc2b (02/12, Acadêmico): o DevTools da coleta anterior estava aberto, a lista já
tinha uma linha ``consultaAcademico.jsf`` 200, a coleta registrou "requisicao 200 ja visivel", não
clicou em Buscar, copiou essa linha e a sonda deu 302. O fluxo agora limpa a Rede, confirma a lista
vazia, clica Buscar uma vez e só copia a única linha nova (xhr 200), como Inscrições já fazia.

Capturas reais: ``rede_edge158_isolado`` (Edge 158 isolado, XHR ``consultaTesouraria.jsf`` 200; PR #38)
e ``rede_linux/rede_inscricoes_acumulada.png`` (Edge do RemoteApp). Tesseract real, sem navegador,
sem cookie. O fluxo é exercitado com telas reais e cliques simulados.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
INSC = cf._inscricoes.SPEC
_CACHE: dict[str, np.ndarray] = {}


def _bgr(nome: str) -> np.ndarray:
    if nome not in _CACHE:
        caminho = _FIX / ("rede_linux/rede_inscricoes_acumulada.png" if nome == "acumulada"
                          else f"rede_edge158_isolado/{nome}.png")
        _CACHE[nome] = cv2.imread(str(caminho))
    return _CACHE[nome].copy()


def _vista(nome: str, capture_id: int = 1) -> View:
    bgr = _bgr(nome)
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


class RegraPorModuloTest(unittest.TestCase):
    def test_buscar_do_financeiro_xhr_200_e_a_unica_linha_nova(self) -> None:
        y, motivo = rl.avaliar_requisicao_unica(rl.ler_lista(_vista("e5_nova_apos_limpar"), FIN), "xhr")
        self.assertEqual(motivo, "ok")
        self.assertIsNotNone(y)

    def test_dois_buscar_sao_trafego_concorrente(self) -> None:
        leitura = rl.ler_lista(_vista("e3_duas_requisicoes"), FIN)
        self.assertEqual(rl.avaliar_requisicao_unica(leitura, "xhr"), (None, "trafego_concorrente"))

    def test_regra_de_inscricoes_continua_documento(self) -> None:
        """A mesma linha xhr não vale para Inscrições (nome e tipo são de outro módulo)."""
        self.assertEqual(rl._regra(INSC)[1], "documento")
        y, motivo = rl.avaliar_requisicao_unica(rl.ler_lista(_vista("e5_nova_apos_limpar"), INSC))
        self.assertIsNone(y)
        self.assertNotEqual(motivo, "ok")

    def test_linha_documento_nao_vale_para_o_buscar(self) -> None:
        linha = rl.LinhaLida(380.0, "consultatesourariajsf", True, True, 1480.0, False, "documento")
        self.assertTrue(rl._nome_exato(linha, FIN))
        self.assertFalse(rl._tipo_ok(linha, FIN))
        leitura = rl.LeituraLista(("x",), (380.0,), (380.0,), (380.0,), ())
        self.assertEqual(rl.avaliar_requisicao_unica(leitura, "xhr"), (None, "tipo_nao_xhr"))

    def test_nome_exato_por_modulo(self) -> None:
        def linha(nome: str) -> rl.LinhaLida:
            return rl.LinhaLida(380.0, nome, True, False, 1480.0, False, "xhr")

        self.assertTrue(rl._nome_exato(linha("consultaacademico.jsf"), ACAD))
        self.assertTrue(rl._nome_exato(linha("consultaacademicojsf"), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultatesouraria.jsf"), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultaacademico.jsf?x"), ACAD))
        self.assertTrue(rl._nome_exato(linha("wsvcon01.jsf")))  # sem spec: Inscrições, como antes


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pausa(self, s, _d=None) -> None:
        self.t += max(s, 0.0) or 0.01


class FluxoAcademicoTest(unittest.TestCase):
    """``_coletar_modulo`` do Acadêmico com a Rede já contendo uma linha 200 antiga."""

    def _coletar(self, telas: list[View], spec=ACAD):
        restantes = list(telas)

        def _proxima(_p):
            return restantes.pop(0) if len(restantes) > 1 else restantes[0]

        relogio = _Relogio()
        eventos: list[str] = []
        log = RunLog()

        def _clique_limpar(_v, x, y, **_k):
            eventos.append("limpar")

        def _clique_buscar(_v, _b):
            eventos.append("buscar")

        def _copiar(_page, _spec, _log, _deadline, linha_nova=None):
            eventos.append(f"copia linha_nova={'sim' if linha_nova is not None else 'nao'}")
            return {"cookie": "sim", "http": "200", "classe": "c", "autenticado": "sim"}

        with patch.object(cf, "open_consulta"), patch.object(cf, "_confirmar_modulo"), \
                patch.object(cf, "open_rede"), \
                patch.object(cf, "refresh", side_effect=_proxima), \
                patch.object(cf, "click_shot", side_effect=_clique_limpar), \
                patch.object(cf, "_button", return_value=object()), \
                patch.object(cf, "_click_button", side_effect=_clique_buscar), \
                patch.object(cf, "copy_request_bash", side_effect=_copiar), \
                patch.object(cf, "_gerar_consulta_200",
                             side_effect=AssertionError("atalho da linha ja visivel usado")), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio):
            try:
                cf._coletar_modulo(None, spec, log, None)
                resultado = "ok"
            except RuntimeError as exc:
                resultado = str(exc)
        return resultado, eventos, log

    def test_linha_antiga_e_limpa_antes_de_um_unico_buscar(self) -> None:
        """rn-0afbe92d: com a linha antiga na lista, primeiro Limpar, depois um Buscar, e a cópia só da
        linha nova. No código anterior a linha antiga era copiada sem Buscar."""
        vazia = _vista("e4_apos_limpar")
        nova = _vista("e5_nova_apos_limpar")
        telas = [_vista("e3_duas_requisicoes"), vazia, vazia, vazia, vazia, vazia, nova, nova]
        resultado, eventos, log = self._coletar(telas, FIN)
        self.assertEqual(resultado, "ok")
        self.assertEqual(eventos, ["limpar", "buscar", "copia linha_nova=sim"])
        self.assertFalse(any("ja visivel" in r for r in log.recoveries))
        self.assertIn("rede limpa financeiro", log.recoveries)

    def test_lista_que_nao_esvazia_para_sem_buscar_nem_copiar(self) -> None:
        antiga = _vista("e3_duas_requisicoes")
        resultado, eventos, _log = self._coletar([antiga] * 40, FIN)
        self.assertEqual(resultado, "rede limpa limpeza malsucedida")
        self.assertEqual(eventos, ["limpar"])

    def test_duas_linhas_depois_do_buscar_param_sem_copiar(self) -> None:
        vazia = _vista("e4_apos_limpar")
        resultado, eventos, _log = self._coletar(
            [_vista("e3_duas_requisicoes"), vazia, vazia, vazia, vazia, vazia, _vista("e3_duas_requisicoes")], FIN)
        self.assertEqual(resultado, "rede limpa trafego concorrente")
        self.assertEqual(eventos, ["limpar", "buscar"])

    def test_academico_usa_o_mesmo_caminho(self) -> None:
        """Mesma ordem no Acadêmico (a regra do nome e do tipo vem do módulo)."""
        chamadas: list[str] = []
        with patch.object(cf, "open_consulta"), patch.object(cf, "_confirmar_modulo"), \
                patch.object(cf, "open_rede"), \
                patch.object(rl, "limpar_rede", side_effect=lambda *a, **k: chamadas.append("limpar")), \
                patch.object(rl, "confirmar_vazia",
                             side_effect=lambda _p, _s, _l, momento, _d=None: chamadas.append(f"vazia {momento}")), \
                patch.object(cf, "refresh", return_value=_vista("e4_apos_limpar")), \
                patch.object(cf, "_button", return_value=object()), \
                patch.object(cf, "_click_button", side_effect=lambda *_a: chamadas.append("buscar")), \
                patch.object(rl, "aguardar_requisicao_nova",
                             side_effect=lambda _p, spec, *_a: chamadas.append(f"nova {spec['modulo']}") or rl.LinhaNova(380.0)), \
                patch.object(cf, "copy_request_bash",
                             side_effect=lambda *_a, linha_nova=None: chamadas.append(f"copia {linha_nova.y:.0f}") or {}), \
                patch.object(cf, "_gerar_consulta_200", side_effect=AssertionError("atalho usado")):
            cf._coletar_modulo(None, ACAD, RunLog(), None)
        self.assertEqual(chamadas, ["limpar", "vazia antes_do_buscar", "buscar", "nova academico", "copia 380"])


class RecorteDoFiltroTest(unittest.TestCase):
    def test_recorte_so_da_linha_do_campo(self) -> None:
        bgr = np.full((838, 1919, 3), 255, np.uint8)
        view = View(None, 1919.0, 838.0, 1919, 838, bgr, 0, 0, capture_id=7)

        class _Campo:
            box_left, box_top, box_right, box_bottom = 1488.0, 174.0, 1595.0, 186.0

        gravados = []
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((1344, 107, 1917, 834), [], 300.0, _Campo())), \
                patch.object(cf, "_gravar_diagnostico",
                             side_effect=lambda _l, crop, nome: gravados.append((crop.shape, nome))):
            cf._recorte_do_filtro(view, None, RunLog())
        self.assertEqual(gravados, [((24, 1615 - 1344, 3), "rede-captura-7-filtro-recusado.png")])

    def test_sem_campo_nao_grava(self) -> None:
        bgr = np.full((838, 1919, 3), 255, np.uint8)
        view = View(None, 1919.0, 838.0, 1919, 838, bgr, 0, 0)
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((1344, 107, 1917, 834), [], None, None)), \
                patch.object(cf, "_gravar_diagnostico") as gravar:
            cf._recorte_do_filtro(view, None, RunLog())
        gravar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
