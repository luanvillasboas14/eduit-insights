"""Aba "Rede" como âncora na passagem do acadêmico para o financeiro (prova p4, 15/11/2026).

Usa a captura real sanitizada `fixtures/rede_linux/rede_financeiro_com_rede_do_academico.png`
(Consulta Alunos - Caf com o DevTools deixado pela etapa acadêmica) e o Tesseract real. Na
tela bruta o recorte principal de `_rede` não lia a aba; na fixture sanitizada lê, por isso
a falha do recorte principal é simulada tirando o rótulo só dessa leitura.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View
from remoteapp_ocr import OcrLine

_FIXTURE = (
    Path(__file__).resolve().parent
    / "canvas_remote"
    / "fixtures"
    / "rede_linux"
    / "rede_financeiro_com_rede_do_academico.png"
)
_FINANCEIRO = cf._MODULES[1]
_LER = cf.read_region


def _vista() -> View:
    bgr = cv2.imread(str(_FIXTURE))
    if bgr is None:
        raise FileNotFoundError(_FIXTURE)
    altura, largura = bgr.shape[:2]
    return View(None, float(largura), float(altura), largura, altura, bgr, 0, 0, capture_id=9)


def _recorte_principal(view: View):
    return (0, int(view.shot_h * 0.02), view.shot_w - 2, int(view.shot_h * 0.96))


def _sem_rede(lines):
    return [line for line in lines if not cf._REDE.search(cf.normalize_text(line.text))]


def _leitura(*, principal_sem_rede: bool = True, tela_sem_rede: bool = False, extras=(), chamadas=None):
    """read_region real, tirando o rótulo "Rede" das leituras escolhidas."""

    def ler(view, box, *, psm=6):
        lines = _LER(view, box, psm=psm)
        if chamadas is not None:
            chamadas.append(tuple(box))
        if principal_sem_rede and tuple(box) == _recorte_principal(view):
            return _sem_rede(lines)
        if tuple(box) == cf._full_box(view):
            lines = _sem_rede(lines) if tela_sem_rede else list(lines)
            return lines + list(extras)
        return lines

    return ler


class AncoraDaRedeTest(unittest.TestCase):
    def test_caminho_que_ja_funcionava_nao_rele_a_tela_inteira(self) -> None:
        vista = _vista()
        chamadas: list[tuple] = []
        with patch.object(cf, "read_region", side_effect=_leitura(principal_sem_rede=False, chamadas=chamadas)):
            rede = cf._rede(vista)
        self.assertIsNotNone(rede)
        self.assertTrue(1650 < rede.center_x < 1760 and 85 < rede.center_y < 108, rede)
        self.assertNotIn(cf._full_box(vista), chamadas)

    def test_recorte_principal_sem_rotulo_usa_a_tela_inteira_com_a_mesma_posicao(self) -> None:
        vista = _vista()
        with patch.object(cf, "read_region", side_effect=_leitura()):
            rede = cf._rede(vista)
        self.assertIsNotNone(rede)
        self.assertTrue(1650 < rede.center_x < 1760 and 85 < rede.center_y < 108, rede)

    def test_dois_rotulos_no_topo_nao_dao_ancora(self) -> None:
        vista = _vista()
        outro = OcrLine("Rede", 1500.0, 96.0, vista.shot_w, vista.shot_h, 1484.0, 91.0, 1516.0, 101.0)
        with patch.object(cf, "read_region", side_effect=_leitura(extras=[outro])):
            self.assertIsNone(cf._rede(vista))

    def test_rotulo_fora_do_topo_ou_da_metade_direita_nao_conta(self) -> None:
        vista = _vista()
        baixo = OcrLine("Rede", 1700.0, 400.0, vista.shot_w, vista.shot_h, 1684.0, 395.0, 1716.0, 405.0)
        esquerda = OcrLine("Rede", 300.0, 96.0, vista.shot_w, vista.shot_h, 284.0, 91.0, 316.0, 101.0)
        with patch.object(cf, "read_region", side_effect=_leitura(tela_sem_rede=True, extras=[baixo, esquerda])):
            self.assertIsNone(cf._rede(vista))

    def test_sem_controles_da_rede_a_tela_inteira_nao_e_usada(self) -> None:
        vista = _vista()
        with patch.object(cf, "read_region", side_effect=_leitura()), patch.object(
            cf, "network_panel_open", return_value=False
        ):
            self.assertIsNone(cf._rede(vista))


class SequenciaAcademicoFinanceiroTest(unittest.TestCase):
    """open_rede do financeiro sobre a Rede deixada pelo acadêmico."""

    def _abrir(self, leitura):
        vista = _vista()
        cliques: list[tuple[float, float]] = []
        teclas: list[str] = []
        digitado: list[str] = []
        page = SimpleNamespace(
            keyboard=SimpleNamespace(
                press=lambda tecla: teclas.append(tecla),
                type=lambda texto, delay=0: digitado.append(texto),
            )
        )
        log = RunLog()
        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), patch.object(
            cf, "read_region", side_effect=leitura
        ), patch.object(cf, "refresh", return_value=vista), patch.object(cf, "dismiss_edge_banners"), patch.object(
            cf, "_pause"
        ), patch.object(
            cf, "_ensure_recording", side_effect=lambda _p, view, _r, _l, _d: view
        ), patch.object(
            cf, "click_shot", side_effect=lambda _v, x, y, **_k: cliques.append((x, y))
        ):
            with self.assertRaises(RuntimeError) as erro:
                cf.open_rede(page, _FINANCEIRO["filtro"], log, None, modulo="financeiro")
            gravados = sorted(p.name for p in (Path(estado) / "diagnostics").glob("*.png")) if (
                Path(estado) / "diagnostics"
            ).exists() else []
            recortes = [cv2.imread(str(Path(estado) / "diagnostics" / nome)) for nome in gravados]
        return str(erro.exception), cliques, teclas, digitado, log, gravados, recortes

    def test_rede_ja_aberta_chega_ao_filtro_sem_f12_e_sem_clicar_na_aba(self) -> None:
        motivo, cliques, teclas, digitado, _log, gravados, _r = self._abrir(_leitura())
        # A tela simulada não muda: o filtro é escrito, relido e reescrito uma vez.
        self.assertEqual(motivo, "filtro da rede nao recebeu o texto")
        self.assertNotIn("F12", teclas)
        self.assertEqual(digitado, [_FINANCEIRO["filtro"]] * 2)
        self.assertEqual(len(cliques), 2, cliques)
        for x, y in cliques:  # campo do filtro, não a aba "Rede" (y ~96)
            self.assertTrue(1340 < x < 1700 and 165 < y < 192, (x, y))
        # 03/12: a recusa do filtro grava só o recorte da linha do campo, nada de "sem rede".
        self.assertEqual(len(gravados), 1, gravados)
        self.assertTrue(gravados[0].endswith("-filtro-recusado.png"), gravados)

    def test_sem_rede_em_nenhuma_leitura_para_com_nota_e_recorte(self) -> None:
        motivo, cliques, teclas, digitado, log, gravados, recortes = self._abrir(_leitura(tela_sem_rede=True))
        self.assertEqual(motivo, "rede ausente")
        self.assertEqual((cliques, teclas, digitado), ([], [], []))
        self.assertTrue(any(nota.startswith("rotulo_ausente localizado") for nota in log.diagnostics), log.diagnostics)
        self.assertEqual(gravados, ["rede-captura-9-rotulo-ausente.png"])
        altura, largura = recortes[0].shape[:2]
        self.assertEqual(altura, int(838 * 0.35) - int(838 * 0.10))  # acaba antes do cabeçalho da lista (y ~312)
        self.assertTrue(300 < largura <= 1919 - 1340, largura)  # começa no DevTools, não na página do SIAA

    def test_rotulo_ambiguo_para_sem_acao(self) -> None:
        vista = _vista()
        outro = OcrLine("Rede", 1500.0, 96.0, vista.shot_w, vista.shot_h, 1484.0, 91.0, 1516.0, 101.0)
        motivo, cliques, teclas, digitado, _log, gravados, _r = self._abrir(_leitura(extras=[outro]))
        self.assertEqual(motivo, "rede ausente")
        self.assertEqual((cliques, teclas, digitado), ([], [], []))
        self.assertEqual(gravados, ["rede-captura-9-rotulo-ausente.png"])


class RecorteDoDiagnosticoTest(unittest.TestCase):
    def test_recorte_comeca_nos_tipos_e_cobre_texto_com_digitos(self) -> None:
        vista = _vista()
        linhas = cf.read_region(vista, cf._full_box(vista), psm=11)
        recorte = cf._recorte_devtools(vista, linhas)
        self.assertIsNotNone(recorte)
        altura, largura = recorte.shape[:2]
        x0, y0 = vista.shot_w - largura, int(vista.shot_h * 0.10)
        self.assertGreaterEqual(x0, 1340)  # borda do DevTools nesta captura
        self.assertLess(y0 + altura, 312)  # antes de "Nome / Status" da lista
        # Texto lido com dígitos dentro da faixa (sintético: a fixture já está sanitizada) é coberto.
        marca = OcrLine("12345", 1600.0, 240.0, vista.shot_w, vista.shot_h, 1580.0, 235.0, 1620.0, 245.0)
        recorte = cf._recorte_devtools(vista, linhas + [marca])
        trecho = recorte[int(marca.center_y) - y0, int(marca.box_left) - x0:int(marca.box_right) - x0]
        self.assertTrue((trecho == 40).all())

    def test_sem_painel_da_rede_nao_ha_imagem_so_nota(self) -> None:
        vista = _vista()
        linhas = cf.read_region(vista, cf._full_box(vista), psm=11)
        log = RunLog()
        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), patch.object(
            cf, "network_panel_open", return_value=False
        ):
            self.assertIsNone(cf._recorte_devtools(vista, linhas))
            with self.assertRaisesRegex(RuntimeError, "rede ausente"):
                cf._parar_rede(vista, log, linhas, "painel ausente")
            self.assertFalse((Path(estado) / "diagnostics").exists())
        self.assertTrue(any(nota.startswith("painel_ausente localizado") for nota in log.diagnostics), log.diagnostics)


if __name__ == "__main__":
    unittest.main()
