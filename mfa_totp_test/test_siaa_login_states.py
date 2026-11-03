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

    def test_aprovar_sem_o_link_permanece_ambiguo(self) -> None:
        st = classify_login_state(_page("Aprovar entrada", "Insira o numero"))
        self.assertEqual(st.state_id, "aprovar_entrada")
        self.assertTrue(st.ambiguous)
        self.assertNotEqual(st.state_id, "desconhecida")

    def test_faixa_do_link_fica_abaixo_da_conta(self) -> None:
        from siaa_login_states import password_link_box

        title = OcrLine(
            "Aprovar entrada", 400, 350, 400, 30, 200, 335, 600, 365
        )
        conta = OcrLine("aluno@example.com", 400, 400, 400, 24, 200, 388, 600, 412)
        link = OcrLine("Use sua senha", 400, 668, 200, 16, 300, 662, 500, 674)
        page = OcrPage((title, conta, link), 1000, 873)
        box = password_link_box(page)
        self.assertIsNotNone(box)
        assert box is not None
        _x0, y0, _x1, y1 = box
        self.assertGreater(y0, conta.box_bottom)
        self.assertLessEqual(link.box_top, y1)
        self.assertGreaterEqual(link.box_bottom, y0)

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

    def test_timeout_do_push_nao_e_transacao_invalida(self) -> None:
        from siaa_login_states import _lines_use_sua_senha

        page = _page(
            "Solicitar tempo limite",
            "Enviamos uma solicitacao de entrada para seu aplicativo do Microsoft Authenticator para [conta] mas nao",
            "recebemos sua aprovacao.",
            "Toque em Avancar para enviar outra solicitacao.",
            "Use sua senha",
        )
        st = classify_login_state(page)
        self.assertEqual(st.state_id, "tempo_limite_push")
        self.assertFalse(st.ambiguous)
        self.assertNotEqual(st.state_id, "transacao_invalida")
        self.assertNotEqual(st.state_id, "desafio_expirado")
        self.assertNotEqual(st.state_id, "desconhecida")
        linhas = _lines_use_sua_senha(page)
        self.assertEqual(len(linhas), 1)
        self.assertIn("use sua senha", linhas[0].normalized())
        self.assertNotIn("avancar", linhas[0].normalized())
        hit, err = passo_click_target("tempo_limite_push", page, "")
        self.assertIsNone(err)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.label, "use_sua_senha")
        invalida = classify_login_state(
            _page("A transacao de autenticacao nao e mais valida")
        )
        self.assertEqual(invalida.state_id, "transacao_invalida")

    def test_faixa_do_link_sem_titulo_fica_abaixo_da_conta(self) -> None:
        from siaa_login_states import password_link_box

        conta = OcrLine("[conta]", 400, 400, 300, 20, 200, 390, 600, 410)
        page = OcrPage((conta,), 1000, 873)
        box = password_link_box(page)
        self.assertIsNotNone(box)
        assert box is not None
        self.assertGreater(box[1], conta.box_bottom)

    def test_forma_de_entrar_clica_usar_minha_senha(self) -> None:
        page = _page(
            "Escolha uma forma de entrar",
            "Aprovar uma solicitacao em meu aplicativo Microsoft Authenticator",
            "Usar minha senha",
        )
        st = classify_login_state(page)
        self.assertEqual(st.state_id, "forma_de_entrar")
        self.assertFalse(st.ambiguous)
        self.assertNotEqual(st.state_id, "aprovar_solicitacao")
        self.assertNotEqual(st.state_id, "aprovar_entrada")
        hit, err = passo_click_target("forma_de_entrar", page, "")
        self.assertIsNone(err)
        assert hit is not None
        self.assertEqual(hit.label, "usar_minha_senha")
        self.assertNotIn("authenticator", hit.label)
        self.assertGreater(hit.center_y, 40)
        sem_opcao = classify_login_state(_page("Escolha uma forma de entrar", "Aprovar uma solicitacao"))
        self.assertTrue(sem_opcao.ambiguous)
        senha = classify_login_state(
            _page("Escolha uma forma de entrar", "Usar minha senha", "Insira a senha")
        )
        self.assertEqual(senha.state_id, "insira_senha")

    def test_cobertura_remoto_e_local_sem_misturar_o_clique(self) -> None:
        from canvas_remote.local_microsoft import classify_local

        remoto = {
            "escolha de conta": classify_login_state(_page("Escolha uma conta")).state_id,
            "escolha de metodo": classify_login_state(
                _page("Escolha uma forma de entrar", "Usar minha senha")
            ).state_id,
            "aprovacao com senha": classify_login_state(
                _page("Aprovar entrada", "Use sua senha")
            ).state_id,
            "senha": classify_login_state(_page("Insira a senha")).state_id,
            "timeout do push": classify_login_state(
                _page("Solicitar tempo limite", "nao recebemos sua aprovacao", "Use sua senha")
            ).state_id,
            "metodo de codigo": classify_login_state(
                _page("Verifique sua identidade", "codigo de verificacao")
            ).state_id,
            "totp": classify_login_state(_page("Inserir codigo")).state_id,
            "sucesso": classify_login_state(_page("novo siaa portal academico")).state_id,
        }
        self.assertEqual(
            list(remoto.values()),
            [
                "escolha_conta",
                "forma_de_entrar",
                "aprovar_entrada",
                "insira_senha",
                "tempo_limite_push",
                "verifique_identidade",
                "inserir_codigo",
                "siaa_autenticado",
            ],
        )
        self.assertEqual(
            classify_local({"use_my_password": True, "approve": True}),
            "use_senha",
        )
        self.assertEqual(classify_local({"pick": True}), "escolha_conta")
        self.assertEqual(classify_local({"code": True}), "codigo")


if __name__ == "__main__":
    unittest.main()
