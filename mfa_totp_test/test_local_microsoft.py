"""Decisões da autenticação Microsoft local, sem página real e sem segredo."""

from __future__ import annotations

import unittest

from canvas_remote.local_microsoft import (
    LocalView,
    classify_local,
    local_action,
    password_switch_choice,
    restart_after,
)


class LocalMicrosoftTest(unittest.TestCase):
    def test_seleciona_a_conta_exata_uma_vez(self) -> None:
        passo = local_action(LocalView("escolha_conta", "confirmada"), frozenset())
        self.assertEqual(passo.kind, "conta")
        repetido = local_action(LocalView("escolha_conta", "confirmada"), frozenset({"conta"}))
        self.assertEqual(repetido.kind, "esperar")

    def test_conta_ausente_ou_divergente_nao_seleciona(self) -> None:
        ausente = local_action(LocalView("escolha_conta", "nao_visivel"), frozenset())
        outra = local_action(LocalView("escolha_conta", "divergente"), frozenset())
        self.assertEqual(ausente.reason, "conta nao visivel")
        self.assertEqual(outra.reason, "conta divergente")

    def test_senha_vazia_usa_o_cofre_e_preenchida_nao_digita(self) -> None:
        vazia = local_action(LocalView("senha_vazia", "confirmada"), frozenset())
        cheia = local_action(LocalView("senha_preenchida", "confirmada"), frozenset())
        self.assertEqual(vazia.kind, "senha")
        self.assertEqual(cheia.kind, "entrar")
        self.assertNotEqual(cheia.kind, "senha")

    def test_senha_sem_a_mesma_conta_nao_usa_o_cofre(self) -> None:
        passo = local_action(LocalView("senha_vazia", "nao_visivel"), frozenset())
        self.assertEqual(passo.reason, "conta nao visivel")

    def test_primeiro_acesso_informa_a_conta_antes_da_senha(self) -> None:
        entrada = classify_local({"email": "vazia"})
        self.assertEqual(entrada, "informar_conta")
        passo = local_action(LocalView(entrada, "nao_visivel"), frozenset())
        self.assertEqual(passo.kind, "conta_inicial")
        repetido = local_action(LocalView(entrada, "nao_visivel"), frozenset({"conta_inicial"}))
        self.assertEqual(repetido.kind, "esperar")
        pronta = local_action(LocalView("avancar_conta", "nao_visivel"), frozenset())
        self.assertEqual(pronta.kind, "avancar_conta")
        outra = local_action(LocalView("email_divergente", "divergente"), frozenset())
        self.assertEqual(outra.reason, "conta divergente")
        senha = classify_local({"email": "vazia", "password": True, "filled": False})
        self.assertEqual(senha, "senha_vazia")
        self.assertEqual(
            local_action(LocalView(senha, "nao_visivel"), frozenset()).reason,
            "conta nao visivel",
        )

    def test_codigo_uma_vez_e_rejeicao_sem_reenvio(self) -> None:
        codigo = local_action(LocalView("codigo", "confirmada"), frozenset())
        self.assertEqual(codigo.kind, "totp")
        repetido = local_action(LocalView("codigo", "confirmada"), frozenset({"totp"}))
        self.assertEqual(repetido.reason, "totp ja enviado")
        rejeitada = local_action(LocalView("rejeitada", "confirmada"), frozenset())
        self.assertEqual(rejeitada.reason, "credencial rejeitada")

    def test_metodo_nao_suportado_para(self) -> None:
        passo = local_action(LocalView("nao_suportado", "confirmada"), frozenset())
        self.assertEqual(passo.reason, "metodo local nao suportado")

    def test_aprovacao_com_alternativa_segue(self) -> None:
        entrada = classify_local({"approve": True, "use_password": True})
        self.assertEqual(entrada, "use_senha")
        self.assertEqual(
            local_action(LocalView(entrada, "confirmada"), frozenset()).kind,
            "use_senha",
        )
        mfa = classify_local({"approve": True, "other_method": True})
        self.assertEqual(mfa, "alternativa")
        self.assertEqual(classify_local({"verification": True}), "metodo_codigo")
        minha = classify_local({"use_my_password": True, "approve": True})
        self.assertEqual(minha, "use_senha")
        self.assertEqual(
            classify_local({"password": True, "filled": False, "use_my_password": True}),
            "senha_vazia",
        )
        obrigatorio = classify_local({"approve": True})
        self.assertEqual(
            local_action(LocalView(obrigatorio, "confirmada"), frozenset()).reason,
            "aprovacao obrigatoria",
        )

    def test_campo_de_senha_e_codigo_vencem_o_texto(self) -> None:
        self.assertEqual(
            classify_local({"password": True, "filled": False, "use_password": True}),
            "senha_vazia",
        )
        self.assertEqual(
            classify_local({"password": True, "filled": True}),
            "senha_preenchida",
        )
        self.assertEqual(
            classify_local({"code": True, "verification": True, "approve": True}),
            "codigo",
        )
        self.assertEqual(classify_local({"stay": True, "approve": True}), "permanecer")
        self.assertEqual(classify_local({"pick": True}), "escolha_conta")

    def test_links_e_permanecer_uma_vez(self) -> None:
        for state, kind, key in (
            ("use_senha", "use_senha", "use_senha"),
            ("alternativa", "alternativa", "alternativa"),
            ("metodo_codigo", "metodo", "metodo"),
            ("permanecer", "permanecer", "permanecer"),
        ):
            primeiro = local_action(LocalView(state, "confirmada"), frozenset())
            segundo = local_action(LocalView(state, "confirmada"), frozenset({key}))
            self.assertEqual(primeiro.kind, kind)
            self.assertEqual(segundo.kind, "esperar")

    def test_motivos_de_parada_sao_distintos(self) -> None:
        self.assertEqual(
            local_action(LocalView("expirada", "confirmada"), frozenset()).reason,
            "desafio expirado",
        )
        self.assertEqual(
            local_action(LocalView("negada", "confirmada"), frozenset()).reason,
            "solicitacao negada",
        )
        self.assertEqual(
            local_action(LocalView("rejeitada", "confirmada"), frozenset({"senha"})).reason,
            "credencial rejeitada",
        )
        self.assertEqual(
            local_action(LocalView("use_senha", "divergente"), frozenset()).reason,
            "conta divergente",
        )
        self.assertEqual(classify_local({"denied": True, "expired": True}), "negada")
        self.assertEqual(classify_local({"expired": True}), "expirada")
        # Palavra genérica sem frase nem campo: para, mas não afirma recusa de senha.
        self.assertEqual(classify_local({"rejected": True}), "recusa_sem_contexto")
        self.assertEqual(classify_local({"rejected": True, "rejected_password": True, "password": True}), "rejeitada")
        self.assertEqual(classify_local({"rejected": True, "rejected_password": True}), "recusa_sem_contexto")
        self.assertEqual(classify_local({"rejected": True, "rejected_code": True, "code": True}), "codigo_rejeitado")
        self.assertEqual(classify_local({"locked": True, "password": True}), "bloqueada")

    def test_continuidade_so_depois_da_conta_confirmada(self) -> None:
        sem = local_action(LocalView("use_senha", "nao_visivel"), frozenset())
        com = local_action(
            LocalView("use_senha", "nao_visivel"), frozenset(), confirmed=True
        )
        self.assertEqual(sem.reason, "conta nao visivel")
        self.assertEqual(com.kind, "use_senha")
        permanecer = local_action(
            LocalView("permanecer", "nao_visivel"), frozenset(), confirmed=True
        )
        self.assertEqual(permanecer.kind, "permanecer")

    def test_expiracao_reinicia_uma_vez_e_rejeicao_nao(self) -> None:
        self.assertTrue(restart_after("desafio expirado", False))
        self.assertFalse(restart_after("desafio expirado", True))
        self.assertFalse(restart_after("credencial rejeitada", False))
        self.assertFalse(restart_after("solicitacao negada", False))
        import inspect

        from canvas_remote.login_actions import _finish_local

        fonte = inspect.getsource(_finish_local)
        self.assertEqual(fonte.count("complete_local("), 2)
        self.assertEqual(fonte.count("_goto_no_prazo("), 1)

    def test_transacao_expirada_reabre_so_sem_credencial(self) -> None:
        from unittest.mock import MagicMock, patch

        from canvas_remote import local_microsoft as lm
        from canvas_remote import login_actions as la

        def rodar(primeira_envia: set[str], resultados: list[str]):
            chamadas = []

            def falso(page, expected, deadline, *, mark, sent=None):
                chamadas.append(set(sent) if sent is not None else None)
                if len(chamadas) == 1 and sent is not None:
                    sent.update(primeira_envia)
                return resultados[len(chamadas) - 1]

            page = MagicMock()
            page.url = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
            marcas: list[str] = []
            with patch.object(lm, "complete_local", falso):
                r = la._finish_local(page, "conta@x", "https://windows.cloud.microsoft/", 10**12, marcas.append,
                                     sinal=la.SinalLogin())
            return r, chamadas, page.goto.call_count, marcas

        # Expirada antes de qualquer credencial: uma transação nova, do zero.
        r, chamadas, gotos, _ = rodar({"use_senha"}, ["desafio expirado", "ok"])
        self.assertEqual((r, gotos, len(chamadas)), ("ok", 1, 2))
        self.assertFalse(chamadas[1])  # nada herdado da transação expirada
        # Expirada depois da senha: não reabre nem repete a senha.
        r, chamadas, gotos, marcas = rodar({"use_senha", "senha"}, ["desafio expirado"])
        self.assertEqual((r, gotos, len(chamadas)), ("desafio expirado", 0, 1))
        self.assertIn("parado transacao expirada apos credencial", marcas)
        # Expirada depois do código: idem.
        r, _c, gotos, _m = rodar({"totp"}, ["desafio expirado"])
        self.assertEqual((r, gotos), ("desafio expirado", 0))
        # Segunda expiração seguida: não reabre de novo.
        r, chamadas, gotos, _ = rodar(set(), ["desafio expirado", "desafio expirado"])
        self.assertEqual((r, gotos, len(chamadas)), ("desafio expirado", 1, 2))

    def test_sign_in_timed_out_e_expiracao(self) -> None:
        import inspect

        from canvas_remote.local_microsoft import read_local

        fonte = inspect.getsource(read_local)
        self.assertIn("timed out", fonte)
        self.assertEqual(classify_local({"expired": True, "password": True}), "expirada")
        self.assertEqual(local_action(LocalView("expirada", "confirmada"), frozenset()).reason, "desafio expirado")

    def test_opcao_de_senha_nao_clica_container(self) -> None:
        variante_a = password_switch_choice(1, 0, 4)
        self.assertEqual(variante_a[0], "known")
        self.assertEqual(variante_a[1], "#idA_PWD_SwitchToPassword")
        variante_b = password_switch_choice(0, 1, 1)
        self.assertEqual(variante_b[0], "password")
        self.assertEqual(variante_b[2], 1)
        ambiguo = password_switch_choice(0, 2, 0)
        self.assertEqual(ambiguo[0], "")
        self.assertEqual(ambiguo[2], 2)
        frase = password_switch_choice(0, 0, 1)
        self.assertEqual(frase[0], "phrase")
        ausente = password_switch_choice(0, 0, 0)
        self.assertEqual(ausente, ("", "ausente", 0))
        navegando = local_action(LocalView("aguardando", "nao_visivel"), frozenset())
        self.assertEqual(navegando.kind, "esperar")

    def test_fonte_nao_usa_ocr_no_fluxo_local(self) -> None:
        from canvas_remote import local_microsoft
        import inspect

        fonte = inspect.getsource(local_microsoft.complete_local)
        fonte += inspect.getsource(local_microsoft.read_local)
        fonte += inspect.getsource(local_microsoft._perform)
        fonte += inspect.getsource(local_microsoft._click_phrase)
        fonte += inspect.getsource(local_microsoft._click_submit)
        fonte += inspect.getsource(local_microsoft._click_password_switch)
        self.assertNotIn("click_shot", fonte)
        self.assertNotIn("div, span", inspect.getsource(local_microsoft._click_password_switch))
        self.assertNotIn("collect_flow", fonte)
        self.assertNotIn("refresh(", fonte)
