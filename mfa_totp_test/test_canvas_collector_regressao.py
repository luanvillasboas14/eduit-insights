"""Regressão do coletor com caixas e cURL sintéticos. Sem rede e sem navegador."""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote.canvas_actions import (
    ShotTarget,
    View,
    bounded_seconds,
    click_target,
    read_region,
    read_words,
    validate_curl,
)
from canvas_remote.context_menu import (
    arrow_point,
    bash_item,
    cluster_menu,
    copy_plan,
    copy_step,
    dismiss_outcome,
    menu_rect,
    plan_dismiss,
)
from canvas_remote.curl_guard import assess_curl
from canvas_remote.network_panel import (
    layout_of,
    list_target,
    nome_column,
    request_word,
    selected_request,
    split_header_columns,
    url_ocr_note,
)
from canvas_remote.screen_nav import (
    ScreenFacts,
    child_in_group,
    consultas_in_group,
    form_module_from_lines,
    identified_from_tabs,
    choose_active_tab,
    module_confirmed,
    confirmation_block,
)
from remoteapp_ocr import OcrLine, map_enlarged_span, normalize_text, ocr_region_from_bgr_crop

_ACA = "/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf"
_FIN = "/siaa_financeiro/secure/fin/wteseve02/consultaTesouraria.jsf"
_HOST = "https://siaa.cruzeirodosul.edu.br"
_MODULES = {
    "academico": re.compile(r"\bacademico\b"),
    "financeiro": re.compile(r"\bfinanceiro\b"),
}
_CONSULTAS = re.compile(r"\bconsultas\b")
_CHILD = {
    "academico": re.compile(r"consulta acad"),
    "financeiro": re.compile(r"consulta alunos"),
}


def _line(text: str, x0: float, y0: float, x1: float, y1: float) -> OcrLine:
    return OcrLine(text, (x0 + x1) / 2, (y0 + y1) / 2, 1000, 800, x0, y0, x1, y1)


def _menu_lines():
    return [
        _line("Academico", 20, 90, 110, 110),
        _line("Consultas", 30, 130, 120, 150),
        _line("Consulta Academica", 40, 170, 180, 190),
        _line("Financeiro", 20, 290, 120, 310),
        _line("Consultas", 30, 330, 120, 350),
        _line("Consulta Alunos - Caf", 40, 370, 200, 390),
    ]


def _curl(url: str, cookie: str = "OTHER=1; JSESSIONID=abc") -> str:
    return f"curl '{url}' -H 'cookie: {cookie}'"


class OffsetAndCaptureTest(unittest.TestCase):
    def test_crop_offset_applied_once(self) -> None:
        left, center, right = map_enlarged_span(50, 100, 140, 2)
        self.assertEqual((left, center, right), (100, 110, 120))

    def test_stale_target_is_rejected(self) -> None:
        view = View(
            None, 100, 100, 200, 200, np.zeros((200, 200, 3), np.uint8), 0, 0, capture_id=1
        )
        target = ShotTarget(2, (0, 0, 80, 80), 10, 10, "consulta")
        with self.assertRaisesRegex(RuntimeError, "outra captura"):
            click_target(view, target)

    def test_same_region_and_psm_reads_once(self) -> None:
        view = View(
            None, 100, 100, 200, 200, np.zeros((200, 200, 3), np.uint8), 0, 0, capture_id=3
        )
        calls = {"n": 0}

        def _fake(*_args, **_kwargs):
            calls["n"] += 1
            word = _line("Buscar", 10, 10, 40, 24)
            return [word], [word]

        with patch("canvas_remote.canvas_actions.ocr_region_from_bgr_crop", _fake):
            read_region(view, (0, 0, 50, 50), psm=6)
            read_words(view, (0, 0, 50, 50), psm=6)
            self.assertEqual(calls["n"], 1)
            read_region(view, (0, 0, 50, 50), psm=11)
            self.assertEqual(calls["n"], 2)


class NetworkGeometryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.header = _line("Nome Status Tipo Iniciador", 800, 300, 1400, 320)
        self.panel = (700, 200, 1500, 700)
        self.layout = layout_of(self.panel, [self.header])
        self.name = re.compile(r"consultaacademico")

    def test_grouped_header_tokens(self) -> None:
        columns = split_header_columns(self.header)
        self.assertIn("nome", columns)
        self.assertIn("status", columns)
        self.assertLess(columns["nome"][1], columns["status"][0])
        span = nome_column(columns)
        self.assertIsNotNone(span)
        self.assertEqual(span[0], columns["nome"][0])
        self.assertEqual(span[1], columns["status"][0])

    def test_word_in_nome_column_and_rejects_neighbors(self) -> None:
        assert self.layout is not None
        name = _line("consultaAcademico.jsf", 820, 350, 900, 366)
        status = _line("200", 960, 350, 1000, 366)
        other = _line("xhr", 1120, 350, 1180, 366)
        wide = _line("consultaAcademico.jsf", 800, 400, 1400, 416)
        found = request_word([name, status, other, wide], self.layout, self.name)
        self.assertIs(found, name)
        self.assertIsNone(request_word([other, status], self.layout, self.name))
        self.assertIsNone(request_word([wide, status], self.layout, self.name))

    def test_filter_text_is_not_a_request(self) -> None:
        assert self.layout is not None
        typed = _line("consultaAcademico.jsf", 820, 250, 980, 266)
        status = _line("200", 960, 250, 1000, 266)
        self.assertIsNone(request_word([typed, status], self.layout, self.name))

    def test_target_must_be_below_header(self) -> None:
        assert self.layout is not None
        self.assertGreater(self.layout.data[1], self.layout.header_bottom - 0.1)
        self.assertLess(self.layout.filter_band[3], self.layout.header_top + 0.1)
        on_header = _line("consultaAcademico.jsf", 820, 300, 900, 316)
        status = _line("200", 960, 300, 1000, 316)
        self.assertIsNone(request_word([on_header, status], self.layout, self.name))

    def test_real_crop_keeps_tesouraria_inside_nome(self) -> None:
        path = Path(__file__).resolve().parents[0] / "canvas_remote" / "fixtures" / "rede_tesouraria_200.png"
        bgr = cv2.imread(str(path))
        self.assertIsNotNone(bgr)
        height, width = bgr.shape[:2]
        lines, words = ocr_region_from_bgr_crop(bgr, 0, 0, width, height, width, height, psm=6)
        layout = layout_of((0, 0, width, height), [*lines, *words])
        self.assertIsNotNone(layout)
        found = request_word(words, layout, re.compile(r"consultatesouraria"))
        self.assertIsNotNone(found)
        nome = next(word for word in words if normalize_text(word.text) == "nome")
        status = next(word for word in words if normalize_text(word.text) == "status")
        self.assertGreater(found.center_x, nome.box_right)
        self.assertLess(found.center_x, status.box_left)

    def test_covered_status_keeps_the_selected_name(self) -> None:
        panel = (300, 100, 1000, 700)
        nome = _line("Nome", 420, 180, 470, 196)
        drawer = _line("Cabecalhos", 700, 170, 820, 190)
        name = _line("consultaTesouraria.jsf", 430, 230, 560, 248)
        other = _line("messages.png", 430, 270, 530, 288)
        url = _line("consultaTesouraria.jsf", 710, 220, 980, 240)
        items = [nome, drawer, name, other, url]
        layout = layout_of(panel, items)
        self.assertIsNotNone(layout)
        assert layout is not None
        self.assertNotIn("status", layout.columns)
        pattern = re.compile(r"consultatesouraria")
        self.assertIsNone(request_word(items, layout, pattern))
        found = selected_request(items, layout, pattern, items)
        self.assertEqual(found.reason, "ok")
        self.assertIs(found.word, name)
        hidden = items[:-1] + [_line("messages.png", 710, 220, 980, 240)]
        rejected = selected_request(hidden, layout_of(panel, hidden), pattern, hidden)
        self.assertEqual(rejected.reason, "outra_requisicao_selecionada")
        self.assertIsNone(rejected.word)
        duplicate = items + [_line("consultaTesouraria.jsf", 430, 310, 560, 328)]
        ambiguous = selected_request(duplicate, layout_of(panel, duplicate), pattern, duplicate)
        self.assertEqual(ambiguous.reason, "selecao_ambigua")

    def test_wide_table_line_is_not_headers_evidence(self) -> None:
        panel = (691, 132, 1918, 869)
        header = [
            _line("Nome", 1209, 382, 1248, 394),
            _line("Status", 1430, 382, 1468, 394),
            _line("Tipo", 1500, 382, 1528, 396),
            _line("Iniciador", 1573, 382, 1628, 394),
            _line("Tamanho", 1739, 382, 1798, 394),
            _line("Hora", 1812, 382, 1842, 394),
        ]
        name = _line("consultaTesouraria.jsf", 1232, 411, 1371, 430)
        status = _line("200", 1430, 413, 1453, 424)
        wide = _line("consultaTesouraria.jsf 200 xhr", 1209, 406, 1870, 430)
        words = [*header, name, status]
        items = [*words, wide]
        layout = layout_of(panel, items)
        self.assertIsNotNone(layout)
        assert layout is not None
        pattern = re.compile(r"consultatesouraria")
        self.assertIs(request_word(words, layout, pattern), name)
        found = selected_request(words, layout, pattern, items)
        self.assertIsNone(found.details)
        self.assertFalse(found.own)
        self.assertEqual(found.reason, "painel_detalhes_ausente")
        self.assertEqual(len(found.candidate_boxes), 1)

    def test_split_url_does_not_block_the_listed_row(self) -> None:
        panel = (300, 100, 1000, 700)
        rows = [
            _line("Nome", 400, 160, 460, 176),
            _line("Status", 560, 160, 620, 176),
            _line("Tipo", 660, 160, 710, 176),
            _line("consultaTesouraria.jsf", 410, 200, 540, 218),
            _line("200", 570, 200, 610, 218),
            _line("Cabecalhos", 700, 170, 820, 190),
            _line("https://siaa.cruzeirodosul.edu.br/siaa_fina", 710, 220, 980, 236),
            _line("nceiro/secure/fin/wteseve02/consultaTeso", 710, 236, 980, 252),
            _line("uraria.jsf", 710, 252, 820, 268),
        ]
        layout = layout_of(panel, rows)
        self.assertIsNotNone(layout)
        assert layout is not None
        pattern = re.compile(r"consultatesouraria")
        word, how = list_target(rows, layout, pattern)
        self.assertEqual(how, "tabela_200")
        self.assertIs(word, rows[3])
        self.assertFalse(any(pattern.search(re.sub(r"[^\w]", "", line.text.lower())) for line in rows[6:]))
        self.assertEqual(url_ocr_note(rows, layout, pattern), "ocr_url quebrada_reconhecida_no_conjunto")
        missing = rows[:7]
        self.assertEqual(url_ocr_note(missing, layout, pattern), "ocr_url nao_reconhecida")
        still, how_missing = list_target(missing, layout, pattern)
        self.assertIs(still, rows[3])
        self.assertEqual(how_missing, "tabela_200")

    def test_two_rows_of_the_same_module_use_the_upper_one(self) -> None:
        panel = (300, 100, 1000, 700)
        upper = _line("consultaAcademico.jsf", 410, 200, 540, 218)
        lower = _line("consultaAcademico.jsf", 410, 250, 540, 268)
        rows = [
            _line("consultaAcademico.jsf", 410, 140, 560, 156),
            _line("Nome", 400, 160, 460, 176),
            _line("Status", 560, 160, 620, 176),
            _line("Tipo", 660, 160, 710, 176),
            upper,
            _line("19,6 kB", 740, 200, 820, 218),
            lower,
            _line("200", 570, 250, 610, 268),
            _line("Cabecalhos", 700, 170, 820, 190),
            _line("consultaAcademico.jsf", 710, 300, 980, 318),
        ]
        layout = layout_of(panel, rows)
        self.assertIsNotNone(layout)
        assert layout is not None
        pattern = re.compile(r"consultaacademico")
        word, how = list_target(rows, layout, pattern)
        self.assertIs(word, upper)
        self.assertEqual(how, "primeira_lista")
        self.assertLess(word.center_y, lower.center_y)
        self.assertNotEqual(how, "selecao_ambigua")


class MenuAndNavigationTest(unittest.TestCase):
    def test_menu_rect_ignores_distant_text(self) -> None:
        copia = _line("Copia", 1400, 400, 1480, 420)
        longer = _line("Limpar Cookies do navegador", 1400, 440, 1680, 460)
        far = _line("https://exemplo/consultaAcademico.jsf", 1100, 400, 1900, 420)
        cluster = cluster_menu([copia, longer, far, _line("Reenviar", 1400, 360, 1560, 380)])
        self.assertIsNotNone(cluster)
        self.assertNotIn(far, cluster)
        self.assertEqual(menu_rect(cluster)[2], 1680)
        self.assertEqual(arrow_point(cluster, copia), (1674, copia.center_y))

    def test_bash_on_either_side_skips_cmd_and_copy_all(self) -> None:
        copia = _line("Copia", 1400, 400, 1480, 420)
        cluster = cluster_menu([copia, _line("Reenviar", 1400, 360, 1560, 380)])
        left = [
            _line("cURL (cmd)", 900, 360, 1100, 376),
            _line("cURL (bash)", 900, 400, 1120, 416),
            _line("Copiar todos cURL (bash)", 900, 680, 1200, 696),
        ]
        right = [_line("bash", 1760, 400, 1840, 416), _line("cURL", 1660, 400, 1740, 416)]
        self.assertEqual(bash_item(left, cluster).text, "cURL (bash)")
        self.assertEqual(bash_item(right, cluster).text, "bash")

    def test_consultas_stays_in_module_group(self) -> None:
        lines = _menu_lines()
        academic = consultas_in_group(lines, "academico", _MODULES, _CONSULTAS)
        financial = consultas_in_group(lines, "financeiro", _MODULES, _CONSULTAS)
        self.assertEqual(academic.center_y, 140)
        self.assertEqual(financial.center_y, 340)
        child = child_in_group(lines, "academico", _MODULES, _CHILD["academico"], _CONSULTAS)
        self.assertIn("academica", child.text.lower())
        self.assertIsNone(
            child_in_group(lines, "academico", _MODULES, _CHILD["financeiro"], _CONSULTAS)
        )

    def test_highlight_alone_does_not_confirm_module(self) -> None:
        self.assertFalse(module_confirmed(ScreenFacts(False, None, "academico"), "academico"))
        self.assertFalse(module_confirmed(ScreenFacts(True, None, "academico"), "academico"))
        self.assertTrue(module_confirmed(ScreenFacts(True, "academico", None), "academico"))
        self.assertTrue(
            module_confirmed(ScreenFacts(True, "academico", "academico", None), "academico")
        )
        self.assertTrue(
            module_confirmed(ScreenFacts(True, "academico", None, "academico"), "academico")
        )
        self.assertFalse(
            module_confirmed(ScreenFacts(True, "academico", "financeiro", "academico"), "academico")
        )

    def test_empty_academic_form_accepts_the_active_tab(self) -> None:
        academic = _line("Consulta Academica", 400, 200, 560, 220)
        caf = _line("Consulta Alunos - Caf", 580, 200, 760, 220)
        empty_body = [
            _line("Aluno", 300, 420, 360, 440),
            _line("Instituicao", 300, 460, 400, 480),
            _line("Curso", 300, 500, 360, 520),
            _line("Buscar", 500, 420, 560, 440),
        ]
        self.assertIsNone(form_module_from_lines(empty_body, _CHILD))
        self.assertEqual(identified_from_tabs([academic], _CHILD, [academic]), "academico")
        facts = ScreenFacts(True, "academico", "academico", None)
        self.assertTrue(module_confirmed(facts, "academico"))
        self.assertIsNone(confirmation_block(facts, "academico"))

    def test_open_academic_tab_does_not_override_the_active_financial_tab(self) -> None:
        academic = _line("Consulta Academica", 400, 200, 560, 220)
        caf = _line("Consulta Alunos - Caf", 580, 200, 760, 220)
        self.assertEqual(identified_from_tabs([academic, caf], _CHILD, [caf]), "financeiro")
        facts = ScreenFacts(True, "financeiro", None, None)
        self.assertFalse(module_confirmed(facts, "academico"))
        self.assertEqual(confirmation_block(facts, "academico"), "aba de outro modulo")

    def test_contradictory_form_body_is_refused(self) -> None:
        facts = ScreenFacts(True, "academico", "academico", "financeiro")
        self.assertFalse(module_confirmed(facts, "academico"))
        self.assertEqual(confirmation_block(facts, "academico"), "conteudo de outro modulo")

    def test_whiter_tab_is_active_when_both_consultations_are_open(self) -> None:
        self.assertEqual(
            choose_active_tab([("academico", 246), ("financeiro", 255)]),
            "financeiro",
        )
        self.assertIsNone(choose_active_tab([("academico", 250), ("financeiro", 252)]))
        facts = ScreenFacts(True, "financeiro", None, None)
        self.assertTrue(module_confirmed(facts, "financeiro"))
        self.assertFalse(module_confirmed(facts, "academico"))
        self.assertIsNone(confirmation_block(facts, "financeiro"))

    def test_both_tabs_use_the_active_one_and_the_form(self) -> None:
        academic = _line("Consulta Academica", 400, 200, 560, 220)
        caf = _line("Consulta Alunos - Caf", 580, 200, 760, 220)
        tabs = [academic, caf]
        self.assertIsNone(identified_from_tabs(tabs, _CHILD))
        self.assertEqual(identified_from_tabs(tabs, _CHILD, [caf]), "financeiro")
        form = [_line("Consulta Alunos - Caf", 300, 420, 560, 440), _line("Buscar", 400, 480, 460, 500)]
        self.assertEqual(form_module_from_lines(form, _CHILD), "financeiro")
        self.assertTrue(
            module_confirmed(ScreenFacts(True, "financeiro", None, "financeiro"), "financeiro")
        )
        self.assertFalse(
            module_confirmed(ScreenFacts(True, "financeiro", None, "academico"), "financeiro")
        )
        both = form + [_line("Consulta Academica", 300, 460, 520, 480)]
        self.assertIsNone(form_module_from_lines(both, _CHILD))

    def test_visible_bash_is_clicked_without_closing_the_menu(self) -> None:
        lines = [
            _line("Copiar URL", 700, 160, 900, 180),
            _line("Copiar como", 700, 230, 860, 250),
            _line("cURL", 870, 230, 930, 250),
            _line("( bash )", 940, 230, 1040, 250),
            _line("Copiar como", 700, 270, 860, 290),
            _line("( cmd )", 940, 270, 1040, 290),
            _line("Copia", 1400, 400, 1480, 420),
            _line("Copiar tudo como", 700, 640, 900, 660),
            _line("cURL", 910, 640, 970, 660),
            _line("( bash )", 980, 640, 1080, 660),
        ]
        kind, chosen = copy_step(lines)
        self.assertEqual(kind, "clicar_bash")
        self.assertAlmostEqual(chosen.center_y, 240)
        self.assertEqual(copy_plan(lines), ["clicar_bash"])
        self.assertNotIn("dispensar", copy_plan(lines))
        only_submenu = lines[:6]
        self.assertEqual(copy_step(only_submenu)[0], "clicar_bash")

    def test_copia_plan_clicks_bash_without_dismiss(self) -> None:
        lines = [
            _line("Reenviar", 1400, 360, 1560, 380),
            _line("Copia", 1400, 400, 1480, 420),
        ]
        self.assertEqual(copy_plan(lines), ["abrir_copia", "clicar_bash"])
        self.assertNotIn("dispensar", copy_plan(lines))

    def test_copy_request_bash_does_not_dismiss(self) -> None:
        import inspect

        from canvas_remote.collect_flow import copy_request_bash

        source = inspect.getsource(copy_request_bash)
        self.assertNotIn("_dismiss_menu", source)
        self.assertNotIn("Escape", source)

    def test_copy_advances_to_right_click_when_status_is_covered(self) -> None:
        from canvas_remote.canvas_actions import RunLog
        from canvas_remote.collect_flow import _MODULES, copy_request_bash

        spec = next(item for item in _MODULES if item["modulo"] == "financeiro")
        before = [
            _line("Nome", 400, 160, 460, 176),
            _line("Status", 560, 160, 620, 176),
            _line("Tipo", 660, 160, 710, 176),
            _line("consultaTesouraria.jsf", 410, 200, 540, 218),
            _line("200", 570, 200, 610, 218),
        ]
        after = [
            _line("Nome", 420, 180, 470, 196),
            _line("Cabecalhos", 700, 170, 820, 190),
            _line("consultaTesouraria.jsf", 430, 230, 560, 248),
            _line("messages.png", 430, 270, 530, 288),
            _line("consultaTesouraria.jsf", 710, 220, 980, 240),
        ]
        menu = [
            _line("Copiar como", 700, 230, 860, 250),
            _line("cURL", 870, 230, 930, 250),
            _line("( bash )", 940, 230, 990, 250),
        ]
        clicks: list[tuple[str, int, float, float]] = []
        validated: list[tuple[str, str, tuple[str, ...]]] = []

        def view(capture_id: int) -> View:
            return View(
                None,
                1000,
                800,
                1000,
                800,
                np.zeros((800, 1000, 3), np.uint8),
                0,
                0,
                capture_id=capture_id,
            )

        pending = [view(1), view(2)]

        def refresh(_page):
            return pending.pop(0)

        def read_ocr(current, _box, psm=6):
            if psm == 11 and current.capture_id == 2:
                return menu, menu
            if psm == 11:
                rede = _line("Rede", 700, 100, 760, 120)
                return [rede], [rede]
            return before, before

        def click(current, target, button="left"):
            if target.capture_id != current.capture_id:
                raise RuntimeError("alvo de outra captura")
            clicks.append((button, current.capture_id, target.shot_x, target.shot_y))

        def validate(raw, module, needles):
            validated.append((raw, module, needles))
            return {
                "modulo": module,
                "cookie": "sim",
                "http": "200",
                "classe": "provavel_vivo_200_jsf",
                "autenticado": "sim",
            }

        clipboard = iter(("limpo", "marcador-clipboard"))

        def read_region(current, box, psm=6):
            lines, _words = read_ocr(current, box, psm=psm)
            return lines

        with patch("canvas_remote.collect_flow.refresh", refresh), patch(
            "canvas_remote.collect_flow.read_ocr", read_ocr
        ), patch("canvas_remote.collect_flow.read_region", read_region), patch(
            "canvas_remote.collect_flow.click_target", click
        ), patch(
            "canvas_remote.collect_flow._pause"
        ), patch("canvas_remote.collect_flow.clear_clipboard"), patch(
            "canvas_remote.collect_flow.read_clipboard", lambda: next(clipboard)
        ), patch("canvas_remote.collect_flow.validate_curl", validate):
            item = copy_request_bash(object(), spec, RunLog(), None)
        self.assertEqual(item["cookie"], "sim")
        self.assertEqual(clicks[0], ("right", 1, 475, 209))
        self.assertNotIn(("left", 1), clicks)
        self.assertEqual(validated, [("marcador-clipboard", "financeiro", spec["needles"])])

    def test_copy_rejects_another_selected_request(self) -> None:
        from canvas_remote.canvas_actions import RunLog
        from canvas_remote.collect_flow import _MODULES, copy_request_bash

        spec = next(item for item in _MODULES if item["modulo"] == "financeiro")
        rows = [
            _line("Nome", 400, 160, 460, 176),
            _line("Status", 560, 160, 620, 176),
            _line("consultaTesouraria.jsf", 410, 200, 540, 218),
            _line("200", 570, 200, 610, 218),
            _line("messages.png", 410, 250, 520, 268),
            _line("Cabecalhos", 700, 170, 820, 190),
            _line("messages.png", 710, 220, 980, 240),
        ]
        clicks: list[tuple[str, float, float]] = []

        def view(capture_id: int) -> View:
            return View(
                None,
                1000,
                800,
                1000,
                800,
                np.zeros((800, 1000, 3), np.uint8),
                0,
                0,
                capture_id=capture_id,
            )

        pending = [view(1), view(2)]

        def refresh(_page):
            return pending.pop(0)

        def read_ocr(current, _box, psm=6):
            if psm == 11 and current.capture_id == 2:
                return [
                    _line("Copiar como", 700, 230, 860, 250),
                    _line("cURL", 870, 230, 930, 250),
                    _line("( bash )", 940, 230, 990, 250),
                ], []
            if psm == 11:
                rede = _line("Rede", 700, 100, 760, 120)
                return [rede], [rede]
            return rows, rows

        def click(current, target, button="left"):
            if target.capture_id != current.capture_id:
                raise RuntimeError("alvo de outra captura")
            clicks.append((button, target.shot_x, target.shot_y))

        log = RunLog()
        with patch("canvas_remote.collect_flow.refresh", refresh), patch(
            "canvas_remote.collect_flow.read_ocr", read_ocr
        ), patch(
            "canvas_remote.collect_flow.read_region",
            lambda current, box, psm=6: read_ocr(current, box, psm=psm)[0],
        ), patch("canvas_remote.collect_flow.click_target", click), patch(
            "canvas_remote.collect_flow._pause"
        ), patch("canvas_remote.collect_flow.clear_clipboard"), patch(
            "canvas_remote.collect_flow.read_clipboard", side_effect=("limpo", "marcador-clipboard")
        ), patch(
            "canvas_remote.collect_flow.validate_curl",
            return_value={
                "modulo": "financeiro",
                "cookie": "sim",
                "http": "200",
                "classe": "provavel_vivo_200_jsf",
                "autenticado": "sim",
            },
        ):
            copy_request_bash(object(), spec, log, None)
        self.assertEqual(clicks[0], ("right", 475, 209))
        self.assertNotIn(("right", 465, 259), clicks)
        self.assertTrue(any("ocr_url nao_reconhecida" in line for line in log.diagnostics))

    def test_open_headers_are_copied_without_a_left_click(self) -> None:
        from canvas_remote.canvas_actions import RunLog
        from canvas_remote.collect_flow import _MODULES, copy_request_bash

        spec = next(item for item in _MODULES if item["modulo"] == "financeiro")
        opened = [
            _line("Nome", 420, 180, 470, 196),
            _line("Cabecalhos", 700, 170, 820, 190),
            _line("consultaTesouraria.jsf", 430, 230, 560, 248),
            _line("messages.png", 430, 270, 530, 288),
            _line("consultaTesouraria.jsf", 710, 220, 980, 240),
        ]
        menu = [
            _line("Copiar como", 700, 230, 860, 250),
            _line("cURL", 870, 230, 930, 250),
            _line("( bash )", 940, 230, 990, 250),
        ]
        clicks: list[tuple[str, int]] = []
        log = RunLog()

        def view(capture_id: int) -> View:
            return View(
                None,
                1000,
                800,
                1000,
                800,
                np.zeros((800, 1000, 3), np.uint8),
                0,
                0,
                capture_id=capture_id,
            )

        pending = [view(1), view(2)]

        def refresh(_page):
            return pending.pop(0)

        def read_ocr(current, _box, psm=6):
            if psm == 11 and current.capture_id == 2:
                return menu, menu
            if psm == 11:
                rede = _line("Rede", 700, 100, 760, 120)
                return [rede], [rede]
            return opened, opened

        def click(current, target, button="left"):
            if target.capture_id != current.capture_id:
                raise RuntimeError("alvo de outra captura")
            clicks.append((button, current.capture_id))

        clipboard = iter(("limpo", "marcador-clipboard"))
        with patch("canvas_remote.collect_flow.refresh", refresh), patch(
            "canvas_remote.collect_flow.read_ocr", read_ocr
        ), patch(
            "canvas_remote.collect_flow.read_region",
            lambda current, box, psm=6: read_ocr(current, box, psm=psm)[0],
        ), patch("canvas_remote.collect_flow.click_target", click), patch(
            "canvas_remote.collect_flow._pause"
        ), patch("canvas_remote.collect_flow.clear_clipboard"), patch(
            "canvas_remote.collect_flow.read_clipboard", lambda: next(clipboard)
        ), patch(
            "canvas_remote.collect_flow.validate_curl",
            return_value={
                "modulo": "financeiro",
                "cookie": "sim",
                "http": "200",
                "classe": "provavel_vivo_200_jsf",
                "autenticado": "sim",
            },
        ):
            copy_request_bash(object(), spec, log, None)
        self.assertEqual(clicks[0], ("right", 1))
        self.assertNotIn(("left", 1), clicks)
        self.assertTrue(any(line.startswith("captura 1 linha lista") for line in log.diagnostics))

    def test_cli_copies_only_the_listed_module(self) -> None:
        import time

        from canvas_remote import collect_flow

        seen: dict[str, float | str] = {}

        def connect(_url):
            return type("Pw", (), {"stop": lambda self: None})(), "page"

        def copy(_page, spec, _log, deadline):
            seen["module"] = spec["modulo"]
            seen["remaining"] = deadline - time.perf_counter()
            return {
                "modulo": spec["modulo"],
                "cookie": "sim",
                "http": "200",
                "classe": "provavel_vivo_200_jsf",
                "autenticado": "sim",
            }

        with patch.object(collect_flow, "connect_avd", connect), patch.object(
            collect_flow, "copy_request_bash", copy
        ), patch.object(collect_flow, "run", side_effect=AssertionError("fluxo completo")), patch.object(
            collect_flow, "clear_clipboard"
        ):
            code = collect_flow.main(["--module", "academico", "--timeout", "90"])
        self.assertEqual(code, 0)
        self.assertEqual(seen["module"], "academico")
        self.assertGreater(seen["remaining"], 80)
        self.assertLess(seen["remaining"], 90)

    def test_dismiss_uses_focus_and_keeps_devtools(self) -> None:
        self.assertEqual(
            plan_dismiss(menu_open=True, devtools_open=True, canvas_focused=False),
            "focar_canvas",
        )
        self.assertEqual(
            plan_dismiss(menu_open=True, devtools_open=True, canvas_focused=True),
            "escape",
        )
        self.assertEqual(dismiss_outcome(menu_open=False, devtools_open=True), "fechado")
        self.assertEqual(dismiss_outcome(menu_open=False, devtools_open=False), "devtools_fechou")
        self.assertEqual(dismiss_outcome(menu_open=True, devtools_open=True), "menu_aberto")
        self.assertNotIn("click", plan_dismiss(menu_open=True, devtools_open=True, canvas_focused=True))


class CurlGuardTest(unittest.TestCase):
    def test_referer_and_headers_do_not_validate_the_url(self) -> None:
        raw = (
            "curl 'https://evil.example/nope' "
            f"-H 'referer: {_HOST}{_ACA}' "
            "-H 'cookie: JSESSIONID=abc'"
        )
        verdict = assess_curl(raw, "academico")
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.reason, "host_incorreto")
        only_referer = f"curl -H 'referer: {_HOST}{_ACA}' -H 'cookie: JSESSIONID=abc'"
        self.assertEqual(assess_curl(only_referer, "academico").reason, "url_ausente")

    def test_https_host_and_exact_path(self) -> None:
        good = _curl(f"{_HOST}{_FIN}?init=1")
        self.assertTrue(assess_curl(good, "financeiro").ok)
        self.assertEqual(assess_curl(_curl(f"http://siaa.cruzeirodosul.edu.br{_FIN}"), "financeiro").reason, "url_nao_https")
        self.assertEqual(
            assess_curl(_curl(f"{_HOST}/siaa_financeiro/consultaTesouraria.jsf"), "financeiro").reason,
            "path_incorreto",
        )
        self.assertEqual(assess_curl(_curl(f"{_HOST}{_ACA}"), "financeiro").reason, "path_incorreto")

    def test_cookie_name_is_exactly_jsessionid(self) -> None:
        self.assertTrue(assess_curl(_curl(f"{_HOST}{_ACA}"), "academico").ok)
        self.assertEqual(
            assess_curl(_curl(f"{_HOST}{_ACA}", "JSESSIONID2=abc"), "academico").reason,
            "jsessionid_ausente",
        )
        self.assertEqual(
            assess_curl(_curl(f"{_HOST}{_ACA}", "jsessionid=abc"), "academico").reason,
            "jsessionid_ausente",
        )

    def test_validate_curl_does_not_shell_or_probe_a_bad_url(self) -> None:
        raw = f"curl -H 'referer: {_HOST}{_ACA}' -H 'cookie: JSESSIONID=abc'"

        def _forbidden(*_args, **_kwargs):
            raise AssertionError("shell")

        with patch.object(subprocess, "check_output", _forbidden), patch.object(
            subprocess, "run", _forbidden
        ), patch.object(subprocess, "Popen", _forbidden):
            item = validate_curl(raw, "academico", ("/siaa_academico/", "consultaacademico.jsf"))
        self.assertEqual(item["classe"], "url_ausente")
        self.assertEqual(item["http"], "-")

    def test_validate_curl_probes_only_after_the_guard(self) -> None:
        import sys
        import types

        raw = _curl(f"{_HOST}{_ACA}")
        if "flask" not in sys.modules:
            flask = types.ModuleType("flask")

            class _Flask:
                def __init__(self, *_args, **_kwargs):
                    pass

                def route(self, *_args, **_kwargs):
                    return lambda fn: fn

            flask.Flask = _Flask
            flask.jsonify = lambda *_args, **_kwargs: None
            flask.request = types.SimpleNamespace(headers={}, args={})
            sys.modules["flask"] = flask
        import src.session_curl_diag as diag

        with patch.object(
            diag,
            "probe_readonly",
            return_value={"classification": "provavel_vivo_200_jsf", "status": 200},
        ) as probe:
            item = validate_curl(raw, "academico", ())
        self.assertEqual(item["autenticado"], "sim")
        self.assertEqual(item["http"], "200")
        probe.assert_called_once()
        self.assertNotIn("curl", probe.call_args.args[1])


class DeadlineTest(unittest.TestCase):
    def test_global_deadline_caps_the_wait(self) -> None:
        now = 1000.0
        self.assertEqual(bounded_seconds(8, now + 3, now), 3)
        self.assertEqual(bounded_seconds(8, None, now), 8)
        self.assertEqual(bounded_seconds(8, now - 1, now), 0)


class OcrImportTest(unittest.TestCase):
    def test_ocr_types_do_not_import_windows_modules(self) -> None:
        import sys

        sys.modules.pop("remoteapp_ocr", None)
        sys.modules.pop("remoteapp_dpi", None)
        sys.modules.pop("remoteapp_window", None)
        import remoteapp_ocr

        self.assertNotIn("remoteapp_dpi", sys.modules)
        self.assertNotIn("remoteapp_window", sys.modules)
        self.assertNotIn("CaptureContext", remoteapp_ocr.__dict__)


if __name__ == "__main__":
    unittest.main()
