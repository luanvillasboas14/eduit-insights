"""Regressão da porta de login no canvas. Sem navegador e sem segredo."""

from __future__ import annotations

import unittest

from canvas_remote.login_gate import (
    account_status,
    canvas_phase,
    credential_target,
    direct_entry,
    entry_match,
    page_layer,
)

_AVD = "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions"
_FEED = "https://windows.cloud.microsoft/webclient/feed"
_MS = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
_OUTRO = "https://evil.example/webclient/avd/arm"
_CONTA = "aluno@example.com"


class LoginGateTest(unittest.TestCase):
    def test_microsoft_login_is_not_the_siaa_password_screen(self) -> None:
        self.assertEqual(page_layer(_MS), "autenticacao_microsoft")
        self.assertEqual(canvas_phase(_MS, "insira_senha"), "autenticacao_microsoft")
        self.assertIsNone(
            credential_target(
                "autenticacao_microsoft", "insira_senha", _MS, ambiguous=False
            )
        )

    def test_feed_is_resource_connection_without_credentials(self) -> None:
        self.assertEqual(page_layer(_FEED), "conexao_recurso")
        self.assertEqual(canvas_phase(_FEED, "desconhecida"), "conexao_recurso")
        self.assertIsNone(
            credential_target("conexao_recurso", "insira_senha", _FEED, ambiguous=False)
        )

    def test_remote_screen_and_account_are_required_for_the_password(self) -> None:
        phase = canvas_phase(_AVD, "insira_senha")
        self.assertEqual(phase, "login_office_siaa")
        self.assertIsNone(
            credential_target(phase, "insira_senha", _AVD, ambiguous=False)
        )
        self.assertIsNone(
            credential_target(
                phase,
                "insira_senha",
                _AVD,
                ambiguous=False,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=False,
            )
        )
        self.assertEqual(
            credential_target(
                phase,
                "insira_senha",
                _AVD,
                ambiguous=False,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            ),
            "senha_siaa",
        )
        self.assertIsNone(
            credential_target(
                phase,
                "insira_senha",
                _AVD,
                ambiguous=True,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            )
        )
        self.assertIsNone(
            credential_target(
                canvas_phase(_OUTRO, "insira_senha"),
                "insira_senha",
                _OUTRO,
                ambiguous=False,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            )
        )

    def test_direct_link_is_configuration_and_ignores_the_query(self) -> None:
        self.assertTrue(direct_entry(_AVD + "?token=abc"))
        self.assertFalse(direct_entry(_FEED))
        self.assertFalse(direct_entry("https://windows.cloud.microsoft/webclient/avd/user@example.com"))
        self.assertEqual(entry_match(_AVD + "?session=1", _AVD + "?session=2"), "reutilizada")
        self.assertEqual(entry_match(_FEED, _AVD), "aba_diferente")
        self.assertEqual(entry_match(_AVD, ""), "ausente")

    def test_account_must_match_and_is_not_returned(self) -> None:
        self.assertEqual(account_status(f"conta {_CONTA}", _CONTA), "confirmada")
        self.assertEqual(account_status("outra@example.com", _CONTA), "divergente")
        self.assertEqual(account_status("portal academico", _CONTA), "nao_visivel")
        self.assertEqual(account_status(f"conta {_CONTA}", ""), "ausente")
        self.assertNotIn("@", account_status(f"conta {_CONTA}", _CONTA))

    def test_code_screen_names_totp_only_with_the_remote_account(self) -> None:
        phase = canvas_phase(_AVD, "inserir_codigo")
        self.assertIsNone(
            credential_target(phase, "inserir_codigo", _AVD, ambiguous=False, canvas_present=True)
        )
        self.assertEqual(
            credential_target(
                phase,
                "inserir_codigo",
                _AVD,
                ambiguous=False,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            ),
            "totp",
        )

    def test_authenticated_siaa_does_not_collect_from_this_gate(self) -> None:
        import inspect

        from canvas_remote import login_gate

        phase = canvas_phase(_AVD, "siaa_autenticado")
        self.assertEqual(phase, "siaa_autenticado")
        self.assertIsNone(
            credential_target(
                phase,
                "siaa_autenticado",
                _AVD,
                ambiguous=False,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            )
        )
        source = inspect.getsource(login_gate.diagnose)
        self.assertNotIn("collect_flow", source)
        self.assertNotIn("run(", source)

    def test_unknown_canvas_does_not_authorize_a_secret(self) -> None:
        phase = canvas_phase(_AVD, "desconhecida")
        self.assertEqual(phase, "sessao_avd_indefinida")
        self.assertIsNone(
            credential_target(
                phase,
                "desconhecida",
                _AVD,
                ambiguous=True,
                canvas_present=True,
                entry_matches=True,
                account_confirmed=True,
            )
        )


if __name__ == "__main__":
    unittest.main()
