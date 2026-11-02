"""Classificação de estados (texto OCR sintético, sem imagem)."""

import unittest

from remoteapp_ocr import OcrLine, OcrPage
from siaa_login_states import classify_login_state, passo_click_target


def _page(*lines: str) -> OcrPage:
    ocr_lines = tuple(
        OcrLine(text=t, center_x=100, center_y=20 + i * 30, width=800, height=600)
        for i, t in enumerate(lines)
    )
    return OcrPage(lines=ocr_lines, width=800, height=600)


class SiaaLoginStatesTest(unittest.TestCase):
    def test_entrar_office365(self) -> None:
        st = classify_login_state(_page("Entrar com Office365"))
        self.assertEqual(st.state_id, "entrar_office365")

    def test_escolha_conta(self) -> None:
        st = classify_login_state(_page("Escolha uma conta", "user@empresa.com"))
        self.assertEqual(st.state_id, "escolha_conta")

    def test_passo_conta_unica(self) -> None:
        page = _page("Escolha uma conta", "fabio@empresa.com")
        hit, err = passo_click_target("escolha_conta", page, "fabio@empresa.com")
        self.assertIsNone(err)
        self.assertIsNotNone(hit)

    def test_siaa_autenticado(self) -> None:
        st = classify_login_state(
            _page("Portal novo-siaa", "Consulta Academica", "Tesouraria")
        )
        self.assertEqual(st.state_id, "siaa_autenticado")

    def test_portal_aberto_com_verifique_no_mesmo_texto(self) -> None:
        st = classify_login_state(
            _page(
                "siaa.cruzeirodosul.edu.br home verifique",
                "menu inicio",
                "academico",
                "financeiro",
                "sair",
            )
        )
        self.assertEqual(st.state_id, "siaa_autenticado")
        self.assertFalse(st.ambiguous)

    def test_marca_isolada_nao_e_sessao(self) -> None:
        st = classify_login_state(_page("siaa"))
        self.assertNotEqual(st.state_id, "siaa_autenticado")

    def test_desafio_de_identidade_nao_e_portal(self) -> None:
        st = classify_login_state(
            _page("Verifique sua identidade", "codigo de verificacao")
        )
        self.assertEqual(st.state_id, "verifique_identidade")
        self.assertNotEqual(st.state_id, "siaa_autenticado")

    def test_aprovar_entrada_com_use_sua_senha(self) -> None:
        page = _page("Aprovar entrada", "Use sua senha")
        st = classify_login_state(page)
        self.assertEqual(st.state_id, "aprovar_entrada")
        self.assertFalse(st.ambiguous)
        hit, err = passo_click_target("aprovar_entrada", page, "")
        self.assertIsNone(err)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.label, "use_sua_senha")

    def test_use_sua_senha_nao_e_insira_senha(self) -> None:
        st = classify_login_state(_page("Aprovar entrada", "Use sua senha"))
        self.assertNotEqual(st.state_id, "insira_senha")

    def test_insira_senha_exige_titulo(self) -> None:
        st = classify_login_state(_page("Insira a senha", "campo de senha"))
        self.assertEqual(st.state_id, "insira_senha")

    def test_conflito_insira_e_aprovar(self) -> None:
        st = classify_login_state(
            _page("Insira a senha", "Aprovar entrada", "Use sua senha")
        )
        self.assertEqual(st.state_id, "desconhecida")


if __name__ == "__main__":
    unittest.main()
