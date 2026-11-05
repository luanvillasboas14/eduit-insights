"""Seleção na lista de contas (dedup por caixa)."""

import unittest

from escolha_conta_selection import (
    AccountListStatus,
    box_overlap_ratio,
    dedupe_lines_by_box_overlap,
    resolve_account_list_selection,
)
from remoteapp_ocr import OcrLine, OcrPage
from siaa_login_states import passo_click_target

_EMAIL = "aluno50@example.com"


def _ln(
    text: str,
    cx: float,
    cy: float,
    *,
    dx: float = 180.0,
    dy: float = 14.0,
) -> OcrLine:
    return OcrLine(
        text=text,
        center_x=cx,
        center_y=cy,
        width=1200,
        height=700,
        box_left=cx - dx,
        box_top=cy - dy,
        box_right=cx + dx,
        box_bottom=cy + dy,
    )


class EscolhaContaSelectionTest(unittest.TestCase):
    def test_overlap_dedupes_duplicate_readings(self) -> None:
        a = _ln(_EMAIL, 400, 200)
        b = _ln(_EMAIL.upper(), 402, 201, dx=175, dy=13)
        self.assertGreater(box_overlap_ratio(a, b), 0.5)
        unique = dedupe_lines_by_box_overlap([a, b])
        self.assertEqual(len(unique), 1)

    def test_two_positions_stay_ambiguous(self) -> None:
        page = OcrPage(
            lines=(
                _ln("Escolha uma conta", 400, 80, dx=120),
                _ln(_EMAIL, 400, 200),
                _ln(_EMAIL, 400, 320),
            ),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.MULTIPLE)
        self.assertEqual(len(sel.unique_targets), 2)

    def test_zero_matches(self) -> None:
        page = OcrPage(
            lines=(_ln("Escolha uma conta", 400, 80), _ln("outro@empresa.br", 400, 200)),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.ZERO)

    def test_ok_after_dedup(self) -> None:
        page = OcrPage(
            lines=(
                _ln("Escolha uma conta", 400, 80),
                _ln(_EMAIL, 400, 200),
                _ln(f" {_EMAIL} ", 401, 199),
            ),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.OK)
        hit, err = passo_click_target("escolha_conta", page, _EMAIL)
        self.assertIsNone(err)
        self.assertIsNotNone(hit)

    def test_ocr_spaces_still_match(self) -> None:
        spaced = "aluno50 @example.com"
        page = OcrPage(
            lines=(_ln("Escolha uma conta", 400, 80), _ln(spaced, 400, 200)),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.OK)

    def test_email_embedded_in_line(self) -> None:
        label = f"Aluno Exemplo  {_EMAIL}  Entrar conectado"
        page = OcrPage(
            lines=(_ln("Escolha uma conta", 400, 80), _ln(label, 400, 200)),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.OK)
        hit, err = passo_click_target("escolha_conta", page, _EMAIL)
        self.assertIsNone(err)
        self.assertIsNotNone(hit)

    def test_zero_lists_candidates_with_reason(self) -> None:
        page = OcrPage(
            lines=(
                _ln("Escolha uma conta", 400, 80),
                _ln("outro@empresa.br", 400, 200),
            ),
            width=1200,
            height=700,
        )
        sel = resolve_account_list_selection(page, _EMAIL)
        self.assertEqual(sel.status, AccountListStatus.ZERO)
        self.assertEqual(len(sel.candidate_audits), 1)
        self.assertIn("≠", sel.candidate_audits[0].rejection)


class AccountCardTest(unittest.TestCase):
    def test_cartao_exato_confirma_e_dominio_nao_basta(self) -> None:
        from escolha_conta_selection import read_account_card, verdict_from_passes

        page = OcrPage(
            (
                _ln("Escolha uma conta", 500, 80, dx=120, dy=12),
                _ln("aluno@example.com", 500, 140, dx=140, dy=10),
            ),
            1000,
            800,
        )
        status, line = read_account_card(page, "aluno@example.com")
        self.assertEqual(status, "confirmada")
        self.assertIsNotNone(line)
        domain = OcrPage(
            (
                _ln("Escolha uma conta", 500, 80, dx=120, dy=12),
                _ln("example.com", 500, 140, dx=80, dy=10),
            ),
            1000,
            800,
        )
        self.assertEqual(read_account_card(domain, "aluno@example.com")[0], "nao_visivel")
        self.assertEqual(
            verdict_from_passes(
                "aluno@example.com",
                [["aluno.x@example.com"], ["aluno@example.com"]],
            ),
            "confirmada",
        )

    def test_outra_conta_estavel_diverge_e_leitura_instavel_nao(self) -> None:
        from escolha_conta_selection import verdict_from_passes

        expected = "aluno@example.com"
        self.assertEqual(
            verdict_from_passes(expected, [["outra@example.com"], ["outra@example.com"]]),
            "divergente",
        )
        self.assertEqual(
            verdict_from_passes(expected, [["aluno.x@example.com"], []]),
            "insuficiente",
        )
        self.assertNotEqual(
            verdict_from_passes(expected, [["outra@example.com"], ["outra@example.com"]]),
            "confirmada",
        )


class ComplementoDaMesmaCapturaTest(unittest.TestCase):
    def _pagina(self, *contas: str) -> OcrPage:
        linhas = [_ln("Escolha uma conta", 500, 80, dx=120, dy=12)]
        for indice, conta in enumerate(contas):
            linhas.append(_ln(conta, 500, 140 + indice * 36, dx=140, dy=10))
        return OcrPage(tuple(linhas), 1000, 800)

    def _crop(self, respostas: dict[int, str]):
        from unittest.mock import patch

        vistas: list[str] = []

        def crop(_bgr, box, page, psm):
            vistas.append(f"recorte_psm{psm}")
            texto = respostas.get(psm, "")
            if not texto:
                return []
            return [_ln(texto, 500, 140, dx=140, dy=10)]

        return patch("escolha_conta_selection._crop_lines", crop), vistas

    def test_discordancia_recupera_o_exato_na_leitura_complementar(self) -> None:
        from canvas_remote.login_actions import decide
        from escolha_conta_selection import formato_variantes, read_account_card
        from test_canvas_login_actions import _obs
        from dataclasses import replace

        pagina = self._pagina("aluno.x@example.com")
        trilha: list[tuple[str, str]] = []
        contexto, vistas = self._crop({7: "outra@example.com", 6: "aluno@example.com"})
        with contexto:
            status, linha = read_account_card(pagina, "aluno@example.com", object(), trace=trilha)
        self.assertEqual(status, "confirmada")
        self.assertIsNotNone(linha)
        self.assertIn("recorte_psm6", vistas)
        self.assertNotIn("lista_pagina_psm6", formato_variantes(trilha))
        self.assertIn("pagina_psm6=outro", formato_variantes(trilha))
        self.assertIn("recorte_psm7=outro", formato_variantes(trilha))
        self.assertIn("recorte_psm6=exato", formato_variantes(trilha))
        self.assertNotIn("@", formato_variantes(trilha))
        passo = decide(replace(_obs("escolha_conta"), account_view=status, point=(500, 140)))
        self.assertEqual(passo.kind, "clicar")

    def test_incerteza_persistente_nao_clica(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import decide
        from escolha_conta_selection import formato_variantes, read_account_card
        from test_canvas_login_actions import _obs

        pagina = self._pagina("alfa@example.com")
        trilha: list[tuple[str, str]] = []
        contexto, _vistas = self._crop(
            {7: "beta@example.com", 6: "gama@example.com"}
        )
        with contexto:
            status, linha = read_account_card(pagina, "aluno@example.com", object(), trace=trilha)
        texto = formato_variantes(trilha)
        self.assertEqual(status, "insuficiente")
        self.assertIsNone(linha)
        self.assertIn("recorte_psm6=outro", texto)
        self.assertIn("lista_pagina_psm6=", texto)
        self.assertNotIn("@", texto)
        passo = decide(replace(_obs("escolha_conta"), account_view=status, point=(1, 1)))
        self.assertEqual(passo.kind, "esperar")
        self.assertEqual(passo.reason, "leituras conflitantes")

    def test_outra_conta_confirmada_nao_consulta_o_complemento(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import decide
        from escolha_conta_selection import formato_variantes, read_account_card
        from test_canvas_login_actions import _obs

        pagina = self._pagina("outra@example.com")
        trilha: list[tuple[str, str]] = []
        contexto, vistas = self._crop({7: "outra@example.com", 6: "aluno@example.com"})
        with contexto:
            status, linha = read_account_card(pagina, "aluno@example.com", object(), trace=trilha)
        self.assertEqual(status, "divergente")
        self.assertIsNone(linha)
        self.assertEqual(vistas, ["recorte_psm7"])
        self.assertNotIn("recorte_psm6", formato_variantes(trilha))
        passo = decide(replace(_obs("escolha_conta"), account_view=status))
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "outro endereco confirmado")

    def test_exato_em_dois_alvos_permanece_ambiguo(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import decide
        from escolha_conta_selection import formato_variantes, read_account_card
        from test_canvas_login_actions import _obs

        pagina = self._pagina("aluno@example.com", "aluno@example.com")
        trilha: list[tuple[str, str]] = []
        status, linha = read_account_card(pagina, "aluno@example.com", trace=trilha)
        self.assertEqual(status, "ambiguo")
        self.assertIsNone(linha)
        self.assertIn("alvos=varios", formato_variantes(trilha))
        self.assertNotIn("@", formato_variantes(trilha))
        passo = decide(replace(_obs("escolha_conta"), account_view=status, point=(500, 140)))
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "endereco em varios alvos")


if __name__ == "__main__":
    unittest.main()
