"""Conexão do recurso Windows App, sem navegador e sem segredo."""

from __future__ import annotations

import unittest

from canvas_remote.resource_connect import (
    CONNECT_SELECTOR,
    ResourceSnapshot,
    classify_resource,
    etapa_linha,
    follow_client,
    resource_action,
)

_CONTA = "aluno@example.com"


def _snap(**kwargs) -> ResourceSnapshot:
    base = dict(
        connect_visible=False,
        sign_in_visible=False,
        password_present=False,
        password_filled=False,
        account="nao_visivel",
    )
    base.update(kwargs)
    return ResourceSnapshot(**base)


class ResourceConnectTest(unittest.TestCase):
    def test_depois_do_mfa_abre_o_catalogo_uma_vez_e_acompanha_o_avd(self) -> None:
        self.assertEqual(follow_client(["conexao_recurso"], False), "abrir")
        self.assertEqual(follow_client(["conexao_recurso"], True), "catalogo")
        self.assertEqual(
            follow_client(["conexao_recurso", "sessao_avd"], False),
            "acompanhar",
        )
        self.assertEqual(follow_client(["autenticacao_microsoft"], False), "aguardar")
        import inspect

        from canvas_remote.login_actions import settle_after_local

        fonte = inspect.getsource(settle_after_local)
        self.assertEqual(fonte.count(".goto("), 1)
        self.assertIn("canvas_ready", fonte)
        self.assertIn("_finish_local", fonte)
        self.assertNotIn("nao reiniciada", fonte)

    def test_link_aberto_entrega_escolha_de_conta_ao_tratamento_local(self) -> None:
        from canvas_remote.local_microsoft import LocalView, local_action
        from canvas_remote.resource_connect import handoff_after_link

        self.assertEqual(follow_client(["conexao_recurso"], False), "abrir")
        aberto = True
        self.assertEqual(follow_client(["conexao_recurso"], aberto), "catalogo")
        self.assertEqual(
            handoff_after_link("catalogo", ["conexao_recurso"]),
            "catalogo",
        )
        self.assertEqual(follow_client(["sessao_avd"], aberto), "acompanhar")
        layers = ["autenticacao_microsoft"]
        choice = follow_client(layers, aberto)
        self.assertEqual(choice, "aguardar")
        self.assertEqual(handoff_after_link(choice, layers), "autenticar_local")
        step = local_action(LocalView("escolha_conta", "confirmada"), frozenset())
        self.assertEqual((step.kind, step.reason), ("conta", "conta institucional"))

    def test_configuracoes_clicam_conectar_sem_mexer_nas_opcoes(self) -> None:
        snap = _snap(connect_visible=True)
        step = resource_action(snap)
        self.assertEqual(classify_resource(snap), "configuracoes_sessao")
        self.assertEqual((step.kind, step.reason), ("clicar", "conectar"))
        self.assertEqual(CONNECT_SELECTOR, "#resources-connect")
        self.assertNotIn("checkbox", CONNECT_SELECTOR)

    def test_login_do_recurso_nao_repete_conectar(self) -> None:
        snap = _snap(
            connect_visible=True,
            sign_in_visible=True,
            password_present=True,
            password_filled=True,
            account="confirmada",
        )
        step = resource_action(snap)
        self.assertEqual(classify_resource(snap), "login_recurso")
        self.assertEqual(step.reason, "entrar no recurso")

    def test_senha_vazia_ou_conta_divergente_param(self) -> None:
        vazia = resource_action(
            _snap(sign_in_visible=True, password_present=True, account="confirmada")
        )
        outra = resource_action(
            _snap(
                sign_in_visible=True,
                password_present=True,
                password_filled=True,
                account="divergente",
            )
        )
        self.assertEqual(vazia.reason, "senha do recurso vazia")
        self.assertEqual(outra.reason, "conta divergente")
        self.assertNotIn(_CONTA, vazia.reason + outra.reason)

    def test_conta_ausente_no_login_nao_e_tratada_como_divergente(self) -> None:
        step = resource_action(
            _snap(
                sign_in_visible=True,
                password_present=True,
                password_filled=True,
                account="nao_visivel",
            )
        )
        self.assertEqual(step.reason, "conta nao visivel")

    def test_siaa_autenticado_lista_etapas_nao_exercitadas(self) -> None:
        linha = etapa_linha({"configuracoes_sessao"}, set())
        self.assertIn("conectar=executada", linha)
        self.assertIn("entrar_recurso=nao_alcancada", linha)
        self.assertIn("senha_siaa=nao_alcancada", linha)
        self.assertIn("totp=nao_alcancada", linha)
        self.assertNotIn("dispensada", linha)
        self.assertNotIn("@", linha)

    def test_tela_observada_nao_fica_como_nao_alcancada(self) -> None:
        linha = etapa_linha(set(), {"entrar com office365"}, observed={"escolha_conta"})
        self.assertIn("office365=executada", linha)
        self.assertIn("escolha_conta=alcancada", linha)
        self.assertNotIn("escolha_conta=nao_alcancada", linha)
        self.assertIn("senha_siaa=nao_alcancada", linha)

    def test_inicio_ja_autenticado_marca_etapas_nao_exercitadas(self) -> None:
        linha = etapa_linha(set(), set(), omissao="nao_exercitada")
        self.assertIn("conectar=nao_exercitada", linha)
        self.assertIn("senha_siaa=nao_exercitada", linha)
        self.assertIn("totp=nao_exercitada", linha)
        self.assertNotIn("nao_alcancada", linha)
        self.assertNotIn("dispensada", linha)
