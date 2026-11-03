"""Ações de login no canvas, com telas fictícias e sem segredo real."""

from __future__ import annotations

import inspect
import unittest

from canvas_remote.login_actions import (
    Observation,
    client_action,
    decide,
    drive,
    navigation_center,
    one_time_code,
    recapture_decision,
    transition_kind,
)
from remoteapp_ocr import OcrLine, OcrPage
from totp_algorithm import totp_at

_AVD = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
_MS = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
_CONTA = "aluno@example.com"


def _obs(
    state: str,
    blob: str = "",
    *,
    url: str = _AVD,
    point: tuple[float, float] | None = (20.0, 30.0),
    canvas: bool = True,
    confirmed: bool = False,
    ambiguous: bool = False,
) -> Observation:
    return Observation(
        url,
        _AVD,
        _CONTA,
        canvas,
        state,
        ambiguous,
        blob,
        confirmed,
        point,
    )


def _line(text: str, x: float, y: float) -> OcrLine:
    return OcrLine(text, x, y, 120, 16, x - 60, y - 8, x + 60, y + 8)


class CanvasLoginActionsTest(unittest.TestCase):
    def test_aprovar_ambiguo_nao_libera_o_clique(self) -> None:
        passo = decide(_obs("aprovar_entrada", "aprovar entrada", ambiguous=True))
        self.assertEqual(passo.reason, "estado ambiguo")
        claro = decide(_obs("aprovar_entrada", f"aprovar entrada use sua senha {_CONTA}"))
        self.assertEqual(claro.kind, "clicar")
        self.assertEqual(claro.reason, "use sua senha")
        sem_conta = decide(_obs("aprovar_entrada", "aprovar entrada use sua senha"))
        self.assertEqual(sem_conta.reason, "nenhum endereco detectado")

    def test_timeout_do_push_usa_a_senha_e_transacao_invalida_para(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import unknown_diagnosis, unknown_should_stop

        prazo = decide(
            replace(
                _obs("tempo_limite_push", f"solicitar tempo limite use sua senha {_CONTA}"),
                account_view="confirmada",
            )
        )
        self.assertEqual(prazo.kind, "clicar")
        self.assertEqual(prazo.reason, "use sua senha")
        invalida = decide(
            _obs("transacao_invalida", "a transacao de autenticacao nao e mais valida")
        )
        self.assertEqual(invalida.reason, "transacao de autenticacao invalida")
        self.assertFalse(unknown_should_stop(19))
        self.assertTrue(unknown_should_stop(20))
        sinais = unknown_diagnosis(
            "solicitar tempo limite use sua senha toque em avancar para enviar outra solicitacao"
        )
        self.assertIn("tempo_limite=1", sinais)
        self.assertIn("use_sua_senha=1", sinais)
        self.assertIn("avancar=1", sinais)
        self.assertIn("transacao_invalida=0", sinais)
        self.assertNotIn("@", sinais)

    def test_forma_de_entrar_preserva_a_conta_sem_endereco(self) -> None:
        from dataclasses import replace

        sem_endereco = decide(_obs("forma_de_entrar", "escolha uma forma de entrar usar minha senha"))
        self.assertEqual(sem_endereco.kind, "clicar")
        self.assertEqual(sem_endereco.reason, "usar minha senha")
        self.assertTrue(sem_endereco.confirms_account)
        seguida = decide(
            replace(
                _obs("forma_de_entrar", "escolha uma forma de entrar usar minha senha"),
                confirmed_in_run=True,
            )
        )
        self.assertEqual(seguida.kind, "clicar")
        outra = decide(
            _obs("forma_de_entrar", "escolha uma forma de entrar usar minha senha outra@example.com")
        )
        self.assertEqual(outra.reason, "outro endereco confirmado")

    def test_fluxo_pula_etapas_ausentes_e_confirma_o_siaa(self) -> None:
        telas = [
            _obs("entrar_office365", "entrar com office 365"),
            _obs("aprovar_entrada", f"aprovar entrada use sua senha {_CONTA}"),
            _obs("insira_senha", f"insira a senha {_CONTA}"),
            _obs("inserir_codigo", "inserir codigo"),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []

        def read() -> Observation:
            return telas.pop(0)

        def perform(step, _obs_atual) -> None:
            feitas.append(step.kind)
            self.assertNotIn("segredo", step.reason)
            self.assertNotIn("@", step.reason)

        fim = drive(read, perform)
        self.assertEqual(feitas, ["clicar", "clicar", "senha", "totp"])
        self.assertEqual(fim.status, "concluido")
        self.assertEqual(fim.reason, "siaa autenticado")

    def test_totp_usa_continuidade_sem_o_endereco_na_tela(self) -> None:
        passo = decide(
            _obs("inserir_codigo", "inserir codigo", confirmed=True)
        )
        self.assertEqual(passo.kind, "totp")
        self.assertEqual(passo.reason, "continuidade da conta ja confirmada")

    def test_conta_divergente_nao_vira_continuidade(self) -> None:
        passo = decide(
            _obs(
                "inserir_codigo",
                "inserir codigo outra@example.com",
                confirmed=True,
            )
        )
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "conta divergente")

    def test_senha_sem_conta_visivel_nao_e_autorizada_pela_url(self) -> None:
        passo = decide(_obs("insira_senha", "insira a senha"))
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "conta nao visivel")

    def test_login_da_microsoft_nao_recebe_senha(self) -> None:
        passo = decide(
            _obs("insira_senha", f"insira a senha {_CONTA}", url=_MS)
        )
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "autenticacao do windows app local")

    def test_aprovacao_no_aplicativo_segue_para_o_codigo(self) -> None:
        telas = [
            _obs("aprovar_solicitacao", "aprovar solicitacao nao consigo usar authenticator"),
            _obs("verifique_identidade", "verifique sua identidade codigo de verificacao"),
            _obs("inserir_codigo", f"inserir codigo {_CONTA}"),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []

        def read() -> Observation:
            return telas.pop(0)

        def perform(step, _obs_atual) -> None:
            feitas.append(step.kind)
            self.assertNotEqual(step.kind, "senha")

        fim = drive(read, perform, sent={"senha"})
        self.assertEqual(feitas, ["clicar", "clicar", "totp"])
        self.assertEqual(fim.reason, "siaa autenticado")
        sem_conta = decide(_obs("inserir_codigo", "inserir codigo"))
        self.assertEqual(sem_conta.reason, "conta nao visivel")
        incerto = decide(
            _obs(
                "aprovar_solicitacao",
                "aprovar solicitacao nao consigo usar alunoX@example.com",
            )
        )
        self.assertEqual(incerto.kind, "clicar")
        self.assertFalse(incerto.confirms_account)
        outra = decide(
            _obs(
                "aprovar_solicitacao",
                "aprovar solicitacao nao consigo usar aluna@example.com",
            )
        )
        self.assertEqual(outra.reason, "conta divergente")
        codigo_incerto = decide(_obs("inserir_codigo", "inserir codigo alunoX@example.com"))
        self.assertEqual(codigo_incerto.reason, "leitura insuficiente")
        continuada = decide(
            _obs(
                "inserir_codigo",
                "inserir codigo alunoX@example.com",
                confirmed=True,
            )
        )
        self.assertEqual(continuada.kind, "totp")
        self.assertEqual(continuada.reason, "continuidade da conta ja confirmada")

    def test_estados_sem_suporte_param_com_motivo(self) -> None:
        self.assertEqual(
            decide(_obs("aprovar_solicitacao", "aprovar solicitacao", ambiguous=True)).kind,
            "clicar",
        )
        self.assertEqual(
            decide(
                _obs(
                    "aprovar_solicitacao",
                    "aprovar solicitacao",
                    ambiguous=True,
                    point=None,
                )
            ).reason,
            "estado ambiguo",
        )
        self.assertEqual(
            decide(_obs("aprovar_solicitacao", "aprovar solicitacao", point=None)).reason,
            "alvo nao localizado",
        )
        self.assertEqual(
            decide(_obs("insira_senha", f"insira a senha {_CONTA}", ambiguous=True)).reason,
            "estado ambiguo",
        )
        self.assertEqual(
            decide(_obs("desafio_expirado", "sessao expirou")).reason,
            "desafio expirado",
        )
        self.assertEqual(client_action(["https://login.microsoftonline.com/common"], _AVD), "microsoft")
        self.assertEqual(client_action(["https://windows.cloud.microsoft/"], _AVD), "abrir")
        self.assertEqual(client_action([_AVD], _AVD), "reutilizar")
        self.assertEqual(
            recapture_decision("aprovar_solicitacao", "aprovar_solicitacao", True),
            "seguir",
        )
        self.assertEqual(
            recapture_decision("aprovar_solicitacao", "desconhecida", True),
            "seguir",
        )
        self.assertEqual(
            recapture_decision("aprovar_solicitacao", "verifique_identidade", False),
            "mudou",
        )
        self.assertEqual(
            recapture_decision("aprovar_solicitacao", "solicitacao_negada", False),
            "terminal",
        )
        self.assertEqual(
            decide(_obs("solicitacao_negada", "solicitacao negada")).reason,
            "solicitacao negada",
        )
        from siaa_login_states import classify_login_state

        negada = classify_login_state(
            OcrPage((OcrLine("Solicitação negada", 40, 40, 80, 16, 10, 30, 90, 50),), 200, 100)
        )
        self.assertEqual(negada.state_id, "solicitacao_negada")
        self.assertFalse(negada.ambiguous)
        self.assertEqual(
            decide(
                _obs("aprovar_solicitacao", "aprovar solicitacao", ambiguous=True)
            ).kind,
            "clicar",
        )

    def test_tela_nao_reconhecida_apos_o_codigo_nao_e_rejeicao(self) -> None:
        ruido = _obs("desconhecida", "", ambiguous=True)
        portal = _obs(
            "siaa_autenticado",
            "siaa cruzeirodosul home inicio academico financeiro sair",
        )
        self.assertEqual(transition_kind(ruido, "inserir_codigo"), "espera")
        self.assertEqual(transition_kind(portal, "inserir_codigo"), "proximo")
        self.assertEqual(decide(portal).reason, "siaa autenticado")

    def test_transicao_igual_interrompe_sem_novo_segredo(self) -> None:
        telas = [
            _obs("insira_senha", f"insira a senha {_CONTA}"),
            _obs("insira_senha", f"insira a senha {_CONTA}"),
        ]
        enviados = []

        clock = {"t": 0.0}

        def now() -> float:
            return clock["t"]

        def sleep(seconds: float) -> None:
            clock["t"] += seconds

        fim = drive(
            lambda: telas[0],
            lambda step, _o: enviados.append(step.kind),
            deadline=100.0,
            transition_sec=30.0,
            now=now,
            sleep=sleep,
        )
        self.assertEqual(enviados, ["senha"])
        self.assertEqual(fim.reason, "transicao nao ocorreu")
        self.assertGreaterEqual(clock["t"], 30.0)

    def test_espera_carregamento_ate_a_proxima_tela(self) -> None:
        telas = [
            _obs("entrar_office365", "entrar com office 365"),
            _obs("entrar_office365", "entrar com office 365"),
            _obs("desconhecida", "carregando", ambiguous=True),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []

        fim = drive(
            lambda: telas.pop(0),
            lambda step, _o: feitas.append(step.kind),
            sleep=lambda _seconds: None,
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.status, "concluido")
        self.assertEqual(fim.reason, "siaa autenticado")

    def test_conta_divergente_interrompe_a_espera_sem_reenviar(self) -> None:
        telas = [
            _obs("insira_senha", f"insira a senha {_CONTA}"),
            _obs("insira_senha", "insira a senha outra@example.com"),
        ]
        enviados: list[str] = []

        fim = drive(
            lambda: telas.pop(0),
            lambda step, _o: enviados.append(step.kind),
            sleep=lambda _seconds: None,
        )
        self.assertEqual(enviados, ["senha"])
        self.assertEqual(fim.reason, "conta divergente")

    def test_leitura_insuficiente_nao_autoriza_o_clique(self) -> None:
        from dataclasses import replace

        passo = decide(replace(_obs("escolha_conta", "outra@example.com"), account_view="insuficiente"))
        self.assertEqual(passo.kind, "parar")
        self.assertEqual(passo.reason, "leitura insuficiente")
        vazio = decide(replace(_obs("escolha_conta", "escolha uma conta"), account_view="nao_visivel", point=None))
        self.assertEqual(vazio.kind, "esperar")
        self.assertEqual(vazio.reason, "nenhum endereco detectado")
        outra = decide(replace(_obs("escolha_conta", "escolha uma conta"), account_view="divergente"))
        self.assertEqual(outra.reason, "outro endereco confirmado")

    def test_cartao_vazio_repete_a_leitura_e_depois_seleciona(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        telas = [
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="nao_visivel", point=None),
            replace(
                _obs("escolha_conta", f"escolha uma conta {_CONTA}"),
                account_view="confirmada",
            ),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []

        fim = drive(
            lambda: telas.pop(0),
            lambda step, _o: feitas.append(step.kind),
            now=lambda: clock["t"],
            sleep=lambda seconds: clock.__setitem__("t", clock["t"] + seconds),
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.status, "concluido")

    def test_escolha_sem_endereco_nao_repete_o_recorte_por_30s(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        vazia = replace(_obs("escolha_conta", "escolha uma conta"), account_view="nao_visivel", point=None)
        telas = [vazia, vazia, replace(_obs("escolha_conta", f"escolha uma conta {_CONTA}"), account_view="confirmada")]
        feitas: list[str] = []

        fim = drive(
            lambda: telas.pop(0),
            lambda step, _o: feitas.append(step.kind),
            now=lambda: clock["t"],
            sleep=lambda seconds: clock.__setitem__("t", clock["t"] + seconds),
        )
        self.assertEqual(feitas, [])
        self.assertEqual(fim.reason, "conta nao selecionada")
        self.assertLess(clock["t"], 30)

    def test_endereco_fora_do_cartao_estreito_segue_o_executor(self) -> None:
        from dataclasses import replace

        from escolha_conta_selection import read_account_card

        title = _line("Escolha uma conta", 500, 80)
        abaixo = title.box_bottom + 8 + 112 + 24
        email = _line(_CONTA, 500, abaixo)
        page = OcrPage((title, email), 1000, 800)
        status, line = read_account_card(page, _CONTA)
        self.assertEqual(status, "confirmada")
        self.assertIsNotNone(line)
        assert line is not None
        self.assertGreater(line.center_y, title.box_bottom + 8 + 112)
        passo = decide(
            replace(
                _obs("escolha_conta", "escolha uma conta"),
                account_view=status,
                point=(line.center_x, line.center_y),
            )
        )
        self.assertEqual(passo.kind, "clicar")
        self.assertEqual(passo.reason, "conta institucional")
        dominio = OcrPage((title, _line("example.com", 500, abaixo)), 1000, 800)
        self.assertEqual(read_account_card(dominio, _CONTA)[0], "nao_visivel")
        self.assertNotEqual(
            decide(
                replace(_obs("escolha_conta", "escolha uma conta"), account_view="nao_visivel", point=None)
            ).kind,
            "clicar",
        )

    def test_faixa_do_cartao_inclui_o_endereco_abaixo_de_72(self) -> None:
        from escolha_conta_selection import account_card_box

        title = _line("Escolha uma conta", 400, 200)
        email = _line(_CONTA, 400, 292)
        page = OcrPage((title, email), 1000, 800)
        box, err = account_card_box(page)
        self.assertIsNone(err)
        self.assertIsNotNone(box)
        assert box is not None
        self.assertGreaterEqual(box.y1, email.center_y)
        self.assertGreater(email.center_y, title.box_bottom + 8 + 72)

    def test_senha_mascarada_clica_entrar_sem_cofre(self) -> None:
        from dataclasses import replace

        preenchida = replace(
            _obs("insira_senha", f"insira a senha {_CONTA}"),
            fill_view="mascarado",
        )
        passo = decide(preenchida)
        self.assertEqual(passo.kind, "entrar_preenchido")
        self.assertNotEqual(passo.kind, "senha")
        incerto = replace(preenchida, fill_view="incerto")
        self.assertEqual(decide(incerto).reason, "preenchimento incerto")
        vazia = replace(preenchida, fill_view="vazio")
        self.assertEqual(decide(vazia).kind, "senha")
        sem_conta = replace(_obs("insira_senha", "insira a senha"), fill_view="mascarado")
        self.assertEqual(decide(sem_conta).reason, "conta nao visivel")

    def test_alvos_de_clique_saem_da_captura_ficticia(self) -> None:
        entrar = OcrPage(
            (_line("Entrar com Office365", 400, 200),),
            1000,
            800,
        )
        self.assertEqual(navigation_center(entrar, "entrar_office365", _CONTA), (400, 200))

        contas = OcrPage(
            (
                _line("Escolha uma conta", 400, 80),
                _line(_CONTA, 400, 180),
                _line(_CONTA, 400, 320),
            ),
            1000,
            800,
        )
        self.assertIsNone(navigation_center(contas, "escolha_conta", _CONTA))

        unica = OcrPage(
            (
                _line("Escolha uma conta", 400, 80),
                _line(_CONTA, 400, 180),
                _line("outra@example.com", 400, 260),
            ),
            1000,
            800,
        )
        self.assertEqual(navigation_center(unica, "escolha_conta", _CONTA), (400, 180))

    def test_codigo_ficticio_espera_a_janela_seguinte(self) -> None:
        segredo = b"12345678901234567890"
        self.assertEqual(one_time_code(segredo, 100), totp_at(segredo, 100))
        self.assertEqual(one_time_code(segredo, 59), totp_at(segredo, 60))

    def test_executor_nao_coleta_nem_carrega_segredo_na_decisao(self) -> None:
        from canvas_remote import login_actions

        fonte = inspect.getsource(login_actions)
        self.assertNotIn("collect_flow", fonte)
        self.assertNotIn(_CONTA, fonte)
        self.assertNotIn("load_password_utf8", inspect.getsource(decide))
