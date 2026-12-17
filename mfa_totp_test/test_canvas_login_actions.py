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
    botao: tuple[float, float] | None = (40.0, 60.0),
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
        botao=botao,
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
        from canvas_remote.login_actions import AcaoNaoConfirmada, confirmar_acao

        passo = decide(_obs("aprovar_solicitacao", "aprovar solicitacao", ambiguous=True))
        self.assertEqual(
            confirmar_acao(passo, _obs("aprovar_solicitacao", "aprovar solicitacao")).kind,
            "clicar",
        )
        with self.assertRaises(AcaoNaoConfirmada) as ruido:
            confirmar_acao(passo, _obs("desconhecida", "", ambiguous=True))
        self.assertEqual(ruido.exception.motivo, "tela em transicao")
        with self.assertRaises(AcaoNaoConfirmada) as mudou:
            confirmar_acao(passo, _obs("verifique_identidade", "verifique sua identidade"))
        self.assertEqual(mudou.exception.motivo, "estado mudou antes da acao")
        with self.assertRaises(RuntimeError) as negada_depois:
            confirmar_acao(passo, _obs("solicitacao_negada", "solicitacao negada"))
        self.assertNotIsInstance(negada_depois.exception, AcaoNaoConfirmada)
        self.assertEqual(str(negada_depois.exception), "solicitacao negada")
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
        self.assertEqual(passo.kind, "esperar")
        self.assertEqual(passo.reason, "leituras conflitantes")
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
        self.assertEqual(decide(preenchida).kind, "senha")
        sem_conta = replace(_obs("insira_senha", "insira a senha"), fill_view="mascarado")
        self.assertEqual(decide(sem_conta).reason, "conta nao visivel")

    def test_campo_incerto_substitui_uma_vez_e_bloqueia_sem_conta(self) -> None:
        from canvas_remote.password_fill import substituir_senha_remota
        from dataclasses import replace

        incerto = replace(
            _obs("insira_senha", f"insira a senha {_CONTA}"),
            fill_view="incerto",
        )
        passo = decide(incerto)
        self.assertEqual(passo.kind, "senha")
        repetida = decide(incerto, frozenset({"senha"}))
        self.assertEqual(repetida.reason, "senha ja enviada")
        sem_conta = replace(incerto, blob="insira a senha", account_view="nao_visivel")
        self.assertEqual(decide(sem_conta).reason, "conta nao visivel")
        self.assertNotEqual(decide(sem_conta).kind, "senha")

        acoes: list[str] = []

        def substituir() -> None:
            acoes.append("substituir")

        resultado = substituir_senha_remota(
            (10.0, 20.0),
            (30.0, 40.0),
            lambda xy: acoes.append(f"focar {xy[0]:.0f}"),
            substituir,
            lambda xy: acoes.append(f"entrar {xy[0]:.0f}"),
        )
        self.assertEqual(resultado, "substituida")
        self.assertEqual(acoes, ["focar 10", "substituir", "entrar 30"])
        acoes.clear()
        self.assertEqual(
            substituir_senha_remota(None, (1.0, 1.0), lambda _xy: None, substituir, lambda _xy: None),
            "alvo nao localizado",
        )
        self.assertEqual(acoes, [])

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
        self.assertEqual(one_time_code(segredo, 20), totp_at(segredo, 30))

    def test_executor_nao_coleta_nem_carrega_segredo_na_decisao(self) -> None:
        from canvas_remote import login_actions

        fonte = inspect.getsource(login_actions)
        self.assertNotIn("collect_flow", fonte)
        self.assertNotIn(_CONTA, fonte)
        self.assertNotIn("load_password_utf8", inspect.getsource(decide))


_ESPERADA = "aluno50@example.com"
_CONFUSA = "alunoSO@example.com"
_MESMO_DOMINIO = "aluno@example.com"
_OUTRA = "aluna@example.com"


# Fonte dos geradores sintéticos: Arial no Windows; no Linux, Liberation Sans (métricas iguais às da
# Arial, pacote fonts-liberation da imagem linux/testes). Sem fonte nenhuma o teste FALHA (não pula).
_FONTES_ARIAL = (
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
)


def _fonte_arial(tamanho: int):
    from pathlib import Path
    from PIL import ImageFont

    for caminho in _FONTES_ARIAL:
        if Path(caminho).is_file():
            return ImageFont.truetype(caminho, tamanho)
    raise FileNotFoundError("nenhuma fonte Arial/Liberation Sans: " + ", ".join(_FONTES_ARIAL))


def _imagem_sanitizada(linhas: list[str]) -> object:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    imagem = Image.new("RGB", (1400, 24 + 72 * len(linhas)), "white")
    desenho = ImageDraw.Draw(imagem)
    fonte = _fonte_arial(48)
    y = 12
    for linha in linhas:
        desenho.text((24, y), linha, fill=(0, 0, 0), font=fonte)
        y += 72
    return cv2.cvtColor(np.array(imagem), cv2.COLOR_RGB2BGR)


def _pagina_no_recorte(texto: str, imagem) -> OcrPage:
    altura, largura = imagem.shape[:2]
    return OcrPage(
        (
            OcrLine(
                texto,
                largura / 2,
                48,
                largura,
                altura,
                4,
                4,
                largura - 4,
                altura - 4,
            ),
        ),
        largura,
        altura,
    )


class ContaEAvisoSanitizadosTest(unittest.TestCase):
    def test_leitura_simples_recupera_igualdade_exata(self) -> None:
        from unittest.mock import patch

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import remote_account_view
        from remoteapp_ocr import ocr_account_line_plain
        from senha_field_account import extract_email_addresses_from_ocr

        imagem = _imagem_sanitizada([_ESPERADA])
        altura, largura = imagem.shape[:2]
        simples = ocr_account_line_plain(imagem, 4, 4, largura - 4, altura - 4, largura, altura)
        lidos = extract_email_addresses_from_ocr(" ".join(linha.text for linha in simples))
        self.assertEqual(list(lidos), [_ESPERADA])
        vista = View(None, float(largura), float(altura), largura, altura, imagem, 0, 0)
        with patch(
            "canvas_remote.canvas_actions.read_region",
            return_value=[OcrLine(_CONFUSA, 100, 40, 400, 30, 16, 8, 500, 80)],
        ):
            status = remote_account_view(_pagina_no_recorte(_CONFUSA, imagem), vista, _ESPERADA)
        self.assertEqual(status, "confirmada")

    def test_leituras_conflitantes_ficam_insuficientes(self) -> None:
        from unittest.mock import patch

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import remote_account_view, veredito_das_leituras

        imagem = _imagem_sanitizada([_MESMO_DOMINIO])
        altura, largura = imagem.shape[:2]
        vista = View(None, float(largura), float(altura), largura, altura, imagem, 0, 0)
        with patch(
            "remoteapp_ocr.ocr_account_line_plain",
            return_value=[OcrLine(_OUTRA, 100, 40, 400, 30, 16, 8, 500, 80)],
        ):
            status = remote_account_view(
                _pagina_no_recorte(_MESMO_DOMINIO, imagem), vista, _ESPERADA
            )
        self.assertEqual(status, "insuficiente")
        self.assertEqual(
            veredito_das_leituras(_ESPERADA, [[_MESMO_DOMINIO], [_OUTRA]]),
            "insuficiente",
        )

    def test_outra_conta_do_mesmo_dominio_continua_bloqueada(self) -> None:
        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import remote_account_view

        imagem = _imagem_sanitizada([_MESMO_DOMINIO])
        altura, largura = imagem.shape[:2]
        vista = View(None, float(largura), float(altura), largura, altura, imagem, 0, 0)
        status = remote_account_view(
            _pagina_no_recorte(_MESMO_DOMINIO, imagem), vista, _ESPERADA
        )
        self.assertEqual(status, "divergente")

    def test_aviso_de_verificacao_nao_e_divergencia_nem_totp(self) -> None:
        from canvas_remote.login_gate import _ocr_page
        from canvas_remote.canvas_actions import View
        from siaa_login_states import classify_login_state

        imagem = _imagem_sanitizada(
            [
                "Verifique sua identidade",
                "Usar um código de verificação",
                "Problema ao verificar sua conta. Tente novamente.",
            ]
        )
        altura, largura = imagem.shape[:2]
        vista = View(None, float(largura), float(altura), largura, altura, imagem, 0, 0)
        estado = classify_login_state(_ocr_page(vista))
        self.assertEqual(estado.state_id, "falha_verificacao_conta")
        passo = decide(
            _obs(
                estado.state_id,
                "problema ao verificar sua conta tente novamente",
                confirmed=True,
            )
        )
        self.assertEqual(passo.kind, "clicar")
        self.assertEqual(passo.reason, "metodo de codigo")
        self.assertNotEqual(passo.kind, "totp")
        sem_campo = decide(
            _obs("inserir_codigo", f"inserir codigo {_CONTA}", confirmed=True, point=None)
        )
        self.assertNotEqual(sem_campo.kind, "totp")
        sem_aviso = classify_login_state(
            OcrPage(
                (OcrLine("Verifique sua identidade", 40, 40, 200, 20, 10, 20, 300, 50),),
                400,
                200,
            )
        )
        self.assertEqual(sem_aviso.state_id, "verifique_identidade")


class AvisoVerificacaoCodigoTest(unittest.TestCase):
    def test_aviso_antigo_nao_esconde_a_tela_de_codigo(self) -> None:
        from siaa_login_states import classify_login_state

        aviso = classify_login_state(
            OcrPage(
                (
                    OcrLine("Problema ao verificar sua conta", 40, 40, 200, 20, 10, 20, 400, 50),
                    OcrLine("Usar um codigo de verificacao", 40, 80, 200, 20, 10, 70, 400, 100),
                ),
                800,
                600,
            )
        )
        self.assertEqual(aviso.state_id, "falha_verificacao_conta")
        codigo = classify_login_state(
            OcrPage(
                (
                    OcrLine("Error code 500121", 40, 40, 200, 20, 10, 20, 300, 50),
                    OcrLine("Problema ao verificar sua conta", 40, 80, 200, 20, 10, 70, 400, 100),
                    OcrLine("Inserir codigo", 40, 140, 200, 20, 10, 130, 300, 160),
                ),
                800,
                600,
            )
        )
        self.assertEqual(codigo.state_id, "inserir_codigo")

    def test_aviso_segue_para_o_codigo_e_so_entao_envia_totp(self) -> None:
        telas = [
            _obs(
                "falha_verificacao_conta",
                "problema ao verificar sua conta usar um codigo de verificacao",
                confirmed=True,
            ),
            _obs("inserir_codigo", f"inserir codigo {_CONTA}", confirmed=True),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []

        def perform(step, obs) -> None:
            feitas.append(step.kind)
            if step.kind == "totp":
                self.assertEqual(obs.state_id, "inserir_codigo")

        fim = drive(
            lambda: telas.pop(0),
            perform,
            sent={"senha"},
            sleep=lambda _segundos: None,
        )
        self.assertEqual(feitas, ["clicar", "totp"])
        self.assertEqual(fim.reason, "siaa autenticado")

    def test_aviso_sem_transicao_nao_repete_o_clique(self) -> None:
        clock = {"t": 0.0}
        feitas: list[str] = []
        aviso = _obs(
            "falha_verificacao_conta",
            "problema ao verificar sua conta usar um codigo de verificacao",
            confirmed=True,
        )
        fim = drive(
            lambda: aviso,
            lambda step, _obs_atual: feitas.append(step.kind),
            deadline=1.6,
            transition_sec=1.6,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
            sent={"senha"},
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.reason, "transicao nao ocorreu")
        self.assertGreaterEqual(clock["t"], 1.6)

    def test_outra_conta_no_aviso_nao_seleciona_o_codigo(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        feitas: list[str] = []
        fim = drive(
            lambda: replace(
                _obs("falha_verificacao_conta", "problema ao verificar sua conta"),
                account_view="divergente",
                confirmed_in_run=True,
            ),
            lambda step, _obs_atual: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, [])
        self.assertEqual(fim.reason, "conta divergente")
        self.assertEqual(clock["t"], 0.0)


def _cartao_sanitizado(linhas: list[str]) -> object:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    fonte = _fonte_arial(72)
    imagem = Image.new("RGB", (1600, 40 + 110 * len(linhas)), "white")
    desenho = ImageDraw.Draw(imagem)
    y = 20
    for linha in linhas:
        desenho.text((40, y), linha, fill=(0, 0, 0), font=fonte)
        y += 110
    return cv2.cvtColor(np.array(imagem), cv2.COLOR_RGB2BGR)


class EscolhaContaIncertaTest(unittest.TestCase):
    def test_captura_sanitizada_confirma_so_o_endereco_inteiro(self) -> None:
        from dataclasses import replace

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_gate import _ocr_page
        from escolha_conta_selection import read_account_card

        imagem = _cartao_sanitizado(["Escolha uma conta", _ESPERADA])
        altura, largura = imagem.shape[:2]
        pagina = _ocr_page(View(None, float(largura), float(altura), largura, altura, imagem, 0, 0))
        status, linha = read_account_card(pagina, _ESPERADA, imagem)
        self.assertEqual(status, "confirmada")
        self.assertIsNotNone(linha)
        outra = _cartao_sanitizado(["Escolha uma conta", _MESMO_DOMINIO])
        altura, largura = outra.shape[:2]
        pagina_outra = _ocr_page(View(None, float(largura), float(altura), largura, altura, outra, 0, 0))
        self.assertNotEqual(read_account_card(pagina_outra, _ESPERADA, outra)[0], "confirmada")
        passo = decide(replace(_obs("escolha_conta", "escolha uma conta"), account_view="confirmada"))
        self.assertEqual(passo.kind, "clicar")

    def test_leituras_conflitantes_releem_e_depois_confirmam(self) -> None:
        from dataclasses import replace

        from escolha_conta_selection import verdict_from_passes

        self.assertEqual(
            verdict_from_passes(_ESPERADA, [[_OUTRA], [_MESMO_DOMINIO]]),
            "insuficiente",
        )
        clock = {"t": 0.0}
        telas = [
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="insuficiente"),
            replace(_obs("escolha_conta", f"escolha uma conta {_ESPERADA}"), account_view="confirmada"),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []
        fim = drive(
            lambda: telas.pop(0),
            lambda step, _o: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.status, "concluido")
        self.assertGreater(clock["t"], 0)

    def test_outra_conta_confirmada_bloqueia_sem_releitura(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        feitas: list[str] = []
        fim = drive(
            lambda: replace(_obs("escolha_conta", "escolha uma conta"), account_view="divergente"),
            lambda step, _o: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, [])
        self.assertEqual(fim.reason, "outro endereco confirmado")
        self.assertEqual(clock["t"], 0.0)

    def test_leitura_incerta_espera_ate_o_prazo(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        feitas: list[str] = []
        fim = drive(
            lambda: replace(_obs("escolha_conta", "escolha uma conta"), account_view="insuficiente"),
            lambda step, _o: feitas.append(step.kind),
            deadline=1.6,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, [])
        self.assertEqual(fim.reason, "leituras conflitantes")
        self.assertGreaterEqual(clock["t"], 1.6)


class EsperaAposContaConfirmadaTest(unittest.TestCase):
    def test_divergencia_na_mesma_tela_segue_ate_a_escolha_de_metodo(self) -> None:
        from dataclasses import replace

        clock = {"t": 0.0}
        marcas: list[str] = []
        telas = [
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="confirmada", capture_id=1),
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="divergente", capture_id=2),
            replace(
                _obs("forma_de_entrar", "escolha uma forma de entrar"),
                account_view="insuficiente",
                capture_id=3,
            ),
            _obs("siaa_autenticado", "novo siaa portal academico"),
        ]
        feitas: list[str] = []
        fim = drive(
            lambda: telas.pop(0),
            lambda step, _obs_atual: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
            mark=marcas.append,
        )
        self.assertEqual(feitas, ["clicar", "clicar"])
        self.assertEqual(fim.status, "concluido")
        self.assertIn("divergencia na espera conta confirmada preservada", marcas)
        self.assertNotIn("senha", feitas)
        self.assertNotIn("totp", feitas)
        self.assertFalse(any("@" in marca for marca in marcas))

    def test_divergencia_persistente_nao_clica_de_novo(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import diagnostico_da_parada

        clock = {"t": 0.0}
        caixas = (("cartao", 10, 20, 30, 40), ("lista", 5, 20, 90, 80))
        lidas: list[Observation] = []
        primeira = replace(
            _obs("escolha_conta", "escolha uma conta"),
            account_view="confirmada",
            capture_id=1,
        )
        proximo = {"n": 2}

        def ler() -> Observation:
            if not lidas:
                lidas.append(primeira)
                return primeira
            atual = replace(
                _obs("escolha_conta", "escolha uma conta"),
                account_view="divergente",
                capture_id=proximo["n"],
                caixas=caixas,
            )
            proximo["n"] += 1
            lidas.append(atual)
            return atual

        feitas: list[str] = []
        fim = drive(
            ler,
            lambda step, _obs_atual: feitas.append(step.kind),
            deadline=30.0,
            transition_sec=1.6,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.reason, "outro endereco confirmado")
        self.assertGreaterEqual(clock["t"], 1.6)
        self.assertEqual(fim.capture_id, lidas[-1].capture_id)
        self.assertEqual(fim.caixas, lidas[-1].caixas)
        texto = diagnostico_da_parada(fim.reason, fim.capture_id, fim.caixas)
        self.assertIn(f"captura={lidas[-1].capture_id}", texto)
        self.assertIn("cartao=10,20,30,40", texto)
        self.assertNotIn("@", texto)

    def test_proxima_tela_com_outra_conta_nao_envia_credencial(self) -> None:
        from dataclasses import replace

        telas = [
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="confirmada"),
            replace(_obs("insira_senha", "insira a senha"), account_view="divergente"),
        ]
        feitas: list[str] = []
        fim = drive(
            lambda: telas.pop(0),
            lambda step, _obs_atual: feitas.append(step.kind),
            sleep=lambda _segundos: None,
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual(fim.reason, "conta divergente")
        self.assertNotIn("senha", feitas)
        self.assertNotIn("totp", feitas)

    def test_divergencia_antes_do_clique_continua_bloqueada(self) -> None:
        from dataclasses import replace

        from canvas_remote.login_actions import diagnostico_da_parada

        clock = {"t": 0.0}
        caixas = (("cartao", 1, 2, 3, 4),)
        lidas: list[Observation] = []
        tela = replace(
            _obs("escolha_conta", "escolha uma conta"),
            account_view="divergente",
            capture_id=9,
            caixas=caixas,
        )

        def ler() -> Observation:
            lidas.append(tela)
            return tela

        feitas: list[str] = []
        fim = drive(
            ler,
            lambda step, _obs_atual: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        self.assertEqual(feitas, [])
        self.assertEqual(len(lidas), 1)
        self.assertEqual(fim.reason, "outro endereco confirmado")
        self.assertEqual(fim.capture_id, 9)
        self.assertEqual(fim.caixas, caixas)
        self.assertEqual(clock["t"], 0.0)
        self.assertNotIn("@", diagnostico_da_parada(fim.reason, fim.capture_id, fim.caixas))


class TelaRestauradaTest(unittest.TestCase):
    def test_primeira_tela_de_codigo_nao_e_sequencia_nova(self) -> None:
        from canvas_remote.login_actions import tela_de_codigo_restaurada

        self.assertTrue(tela_de_codigo_restaurada("inserir_codigo"))
        self.assertFalse(tela_de_codigo_restaurada("entrar_office365"))
        self.assertFalse(tela_de_codigo_restaurada("insira_senha"))


class SubmissaoCodigoTest(unittest.TestCase):
    def test_botao_sai_do_texto_e_nao_de_outro_rotulo(self) -> None:
        from canvas_remote.login_actions import botao_verificar

        pagina = OcrPage(
            (_line("Inserir codigo", 80, 40), _line("Verificar", 80, 90)),
            400,
            200,
        )
        self.assertEqual(botao_verificar(pagina), (80, 90))
        self.assertIsNone(
            botao_verificar(OcrPage((_line("Continuar", 80, 90),), 400, 200))
        )
        self.assertIsNone(
            botao_verificar(
                OcrPage(
                    (_line("Verificar", 80, 90), _line("Verificar", 80, 140)),
                    400,
                    200,
                )
            )
        )

    def test_frase_nao_substitui_o_botao(self) -> None:
        from canvas_remote.login_actions import escolher_botao_verificar

        frase = _line("Problema ao verificar sua conta", 80, 90)
        ponto, variante = escolher_botao_verificar((frase,), (frase,))
        self.assertIsNone(ponto)
        self.assertEqual(variante, "pagina=ausente recorte=ausente")

    def test_recorte_recupera_o_rotulo_que_a_pagina_nao_leu(self) -> None:
        from canvas_remote.login_actions import escolher_botao_verificar

        botao = _line("Verificar", 300, 180)
        ponto, variante = escolher_botao_verificar((), (botao,))
        self.assertEqual(ponto, (300, 180))
        self.assertEqual(variante, "pagina=ausente recorte=exato")

    def test_escala_diferente_usa_o_centro_da_propria_captura(self) -> None:
        from canvas_remote.canvas_coords import shot_to_css
        from canvas_remote.login_actions import escolher_botao_verificar, regiao_do_botao

        def linha(texto: str, x: float, y: float, w: float, h: float, pw: int, ph: int) -> OcrLine:
            return OcrLine(texto, x, y, pw, ph, x - w / 2, y - h / 2, x + w / 2, y + h / 2)

        pequena = OcrPage((linha("Inserir codigo", 200, 100, 80, 20, 800, 400),), 800, 400)
        grande = OcrPage((linha("Inserir codigo", 400, 200, 160, 40, 1600, 800),), 1600, 800)
        regiao_pequena = regiao_do_botao(pequena)
        regiao_grande = regiao_do_botao(grande)
        self.assertIsNotNone(regiao_pequena)
        self.assertIsNotNone(regiao_grande)
        self.assertEqual(regiao_grande[1], regiao_pequena[1] * 2)
        self.assertNotEqual(regiao_grande[1] - regiao_pequena[1], 30)

        baixo = linha("Verificar", 300, 180, 40, 16, 800, 400)
        alto = linha("Verificar", 600, 360, 80, 32, 1600, 800)
        ponto_baixo, _ = escolher_botao_verificar((), (baixo,))
        ponto_alto, _ = escolher_botao_verificar((), (alto,))
        self.assertEqual(ponto_baixo, (300, 180))
        self.assertEqual(ponto_alto, (600, 360))
        css_baixo = shot_to_css(300, 180, shot_width=800, shot_height=400, css_width=640, css_height=320)
        css_alto = shot_to_css(600, 360, shot_width=1600, shot_height=800, css_width=1600, css_height=800)
        self.assertAlmostEqual(css_baixo.css_x, 240)
        self.assertAlmostEqual(css_alto.css_x, 600)
        self.assertNotAlmostEqual(css_baixo.css_x - 300, css_alto.css_x - 600)

    def test_botao_visivel_nao_espera_e_so_gera_com_os_dois_alvos(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, aguardar_codigo, submeter_codigo

        clock = {"t": 0.0}
        gerado = []
        localizar = lambda: aguardar_codigo(
            lambda: AlvoCodigo("inserir_codigo", (10, 20), (30, 40)),
            prazo=8.0,
            now=lambda: clock["t"],
            sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
        )
        resultado = submeter_codigo(
            localizar,
            lambda: gerado.append("000000") or "000000",
            lambda *_args: None,
            lambda *_args: None,
        )
        self.assertEqual(resultado, "enviado")
        self.assertEqual(gerado, ["000000"])
        self.assertEqual(clock["t"], 0.0)

    def test_botao_atrasado_espera_antes_de_gerar(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, aguardar_codigo, submeter_codigo

        clock = {"t": 0.0}
        gerado = []
        leituras = [
            AlvoCodigo("inserir_codigo", (10, 20), None),
            AlvoCodigo("inserir_codigo", (10, 20), None),
            AlvoCodigo("inserir_codigo", (12, 22), (50, 60)),
        ]
        ultimo = leituras[-1]

        def ler():
            nonlocal ultimo
            if leituras:
                ultimo = leituras.pop(0)
            return ultimo

        def localizar():
            return aguardar_codigo(
                ler,
                prazo=8.0,
                now=lambda: clock["t"],
                sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
            )

        resultado = submeter_codigo(
            localizar,
            lambda: gerado.append("000000") or "000000",
            lambda *_args: None,
            lambda botao: self.assertEqual(botao, (50, 60)),
        )
        self.assertEqual(resultado, "enviado")
        self.assertEqual(gerado, ["000000"])
        self.assertGreater(clock["t"], 0.0)
        self.assertLess(clock["t"], 8.0)

    def test_botao_ausente_nao_gera_codigo(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, submeter_codigo

        gerado = []
        cliques = []
        resultado = submeter_codigo(
            lambda: AlvoCodigo("inserir_codigo", (10, 20), None),
            lambda: gerado.append("000000") or "000000",
            lambda *_args: None,
            lambda botao: cliques.append(botao),
        )
        self.assertEqual(resultado, "botao verificar ausente")
        self.assertEqual(gerado, [])
        self.assertEqual(cliques, [])

    def test_ausencia_persistente_espera_o_prazo_sem_gerar(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, aguardar_codigo, submeter_codigo

        clock = {"t": 0.0}
        gerado = []

        def localizar():
            return aguardar_codigo(
                lambda: AlvoCodigo("inserir_codigo", (10, 20), None),
                prazo=1.6,
                now=lambda: clock["t"],
                sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
            )

        resultado = submeter_codigo(
            localizar,
            lambda: gerado.append("000000") or "000000",
            lambda *_args: None,
            lambda *_args: None,
        )
        self.assertEqual(resultado, "botao verificar ausente")
        self.assertEqual(gerado, [])
        self.assertGreaterEqual(clock["t"], 1.6)

    def test_desconexao_entre_preenchimento_e_envio(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, submeter_codigo

        chamadas = {"n": 0}
        gerado = []
        preenchido = []
        cliques = []

        def localizar():
            chamadas["n"] += 1
            if chamadas["n"] == 1:
                return AlvoCodigo("inserir_codigo", (10, 20), (30, 40))
            return AlvoCodigo("desconectado", None, None)

        resultado = submeter_codigo(
            localizar,
            lambda: gerado.append(1) or "000000",
            lambda _codigo, campo: preenchido.append(campo),
            lambda botao: cliques.append(botao),
        )
        self.assertEqual(resultado, "desconectado")
        self.assertEqual(gerado, [1])
        self.assertEqual(preenchido, [(10, 20)])
        self.assertEqual(cliques, [])

    def test_envio_clica_o_botao_da_captura_atual(self) -> None:
        from canvas_remote.login_actions import AlvoCodigo, submeter_codigo

        chamadas = {"n": 0}
        cliques = []

        def localizar():
            chamadas["n"] += 1
            botao = (30, 40) if chamadas["n"] == 1 else (50, 60)
            return AlvoCodigo("inserir_codigo", (10, 20), botao)

        resultado = submeter_codigo(
            localizar,
            lambda: "000000",
            lambda *_args: None,
            lambda botao: cliques.append(botao),
        )
        self.assertEqual(resultado, "enviado")
        self.assertEqual(cliques, [(50, 60)])

    def test_telas_ficticias_separam_rejeicao_e_desconexao(self) -> None:
        from siaa_login_states import classify_login_state

        def pagina(*textos: str) -> OcrPage:
            return OcrPage(
                tuple(_line(texto, 40, 20 + 30 * indice) for indice, texto in enumerate(textos)),
                400,
                240,
            )

        self.assertEqual(
            classify_login_state(pagina("Inserir codigo", "Verificar")).state_id,
            "inserir_codigo",
        )
        self.assertEqual(
            classify_login_state(pagina("Inserir codigo", "Error code 500121")).state_id,
            "inserir_codigo",
        )
        self.assertEqual(
            classify_login_state(pagina("Inserir codigo", "O codigo esta incorreto")).state_id,
            "codigo_rejeitado",
        )
        self.assertEqual(
            classify_login_state(pagina("Desconectado", "Reconectar", "Inserir codigo")).state_id,
            "desconectado",
        )

    def test_ausencia_erro_e_desconexao_nao_repetem_o_codigo(self) -> None:
        clock = {"t": 0.0}
        codigo = _obs("inserir_codigo", f"inserir codigo {_CONTA}", confirmed=True)

        def parada(proxima: Observation) -> str:
            telas = [codigo, proxima]
            feitas: list[str] = []
            fim = drive(
                lambda: telas.pop(0) if telas else proxima,
                lambda step, _obs_atual: feitas.append(step.kind),
                deadline=1.6,
                transition_sec=1.6,
                now=lambda: clock["t"],
                sleep=lambda segundos: clock.__setitem__("t", clock["t"] + segundos),
            )
            clock["t"] = 0.0
            self.assertEqual(feitas, ["totp"])
            return fim.reason

        self.assertEqual(parada(codigo), "ausencia de resposta")
        self.assertEqual(
            parada(_obs("codigo_rejeitado", "o codigo esta incorreto")),
            "erro de codigo",
        )
        self.assertEqual(
            parada(_obs("desconectado", "desconectado reconectar")),
            "desconectado",
        )


class ReleituraUseSenha(unittest.TestCase):
    def test_a_leitura_ja_feita_nao_e_repetida_antes_do_clique(self) -> None:
        chamadas: list[str] = []
        relogio = {"t": 0.0}

        def ler():
            chamadas.append("ler")
            relogio["t"] = 40.0
            return _obs("tempo_limite_push", f"solicitar tempo limite {_CONTA}")

        def agir(step, _obs_atual):
            chamadas.append(step.reason)

        drive(
            ler,
            agir,
            deadline=50.0,
            transition_sec=30.0,
            now=lambda: relogio["t"],
            sleep=lambda _s: None,
            inicial=_obs(
                "tempo_limite_push",
                f"solicitar tempo limite use sua senha {_CONTA}",
            ),
        )
        self.assertEqual(chamadas[0], "use sua senha")

    def test_conta_exata_nao_abre_outro_ocr(self) -> None:
        from canvas_remote.login_actions import remote_account_view

        linha = OcrLine(_CONTA, 120, 40, 90, 14, 70, 32, 170, 48)
        pagina = OcrPage((linha,), 800, 600)
        self.assertEqual(remote_account_view(pagina, None, _CONTA), "confirmada")

    def test_o_link_nao_e_o_botao_avancar(self) -> None:
        from canvas_remote.login_actions import ponto_unico_use_senha

        link = OcrLine("Use sua senha", 400, 520, 90, 12, 360, 514, 450, 526)
        botao = OcrLine("Avancar", 520, 580, 70, 24, 485, 568, 555, 592)
        self.assertEqual(ponto_unico_use_senha([link, botao]), (400.0, 520.0))
        self.assertIsNone(ponto_unico_use_senha([botao]))

    def test_office365_reconhece_decide_e_clica_com_o_step_real(self) -> None:
        from siaa_login_states import classify_login_state

        from canvas_remote.login_actions import Step

        captura = OcrPage((_line("Entrar com Office365", 400, 200),), 1000, 800)
        estado = classify_login_state(captura)
        self.assertEqual(estado.state_id, "entrar_office365")
        passo = decide(_obs(estado.state_id, captura.blob))
        self.assertIsInstance(passo, Step)
        self.assertEqual(passo.kind, "clicar")
        self.assertEqual(passo.state_id, "entrar_office365")
        cliques: list[tuple[float, float]] = []

        class _Navegador:
            def click(self, x: float, y: float) -> None:
                cliques.append((x, y))

        alvo = navigation_center(captura, passo.state_id, _CONTA)
        self.assertIsNotNone(alvo)
        _Navegador().click(alvo[0], alvo[1])
        self.assertEqual(cliques, [(400.0, 200.0)])

    def test_captura_existente_aponta_o_link_e_nao_o_botao(self) -> None:
        from pathlib import Path

        import cv2

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import (
            faixa_dialogo,
            faixa_link_senha,
            ponto_unico_use_senha,
            titulo_use_senha,
            _ler_cinza,
        )
        from remoteapp_ocr import ocr_region_from_bgr_crop

        caminho = Path(
            r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
            r"\tentativa-20261112-201210\antes-use-senha.png"
        )
        if not caminho.is_file():
            self.skipTest("captura local ausente")
        bgr = cv2.imread(str(caminho))
        altura, largura = bgr.shape[:2]
        caixa = faixa_dialogo(largura, altura)
        linhas, _palavras = ocr_region_from_bgr_crop(
            bgr, caixa[0], caixa[1], caixa[2], caixa[3], largura, altura, psm=6
        )
        titulo = titulo_use_senha(linhas)
        self.assertIsNotNone(titulo)
        faixa = faixa_link_senha(titulo, largura)
        self.assertIsNotNone(faixa)
        area = (faixa[2] - faixa[0]) * (faixa[3] - faixa[1])
        self.assertLess(area, largura * altura * 0.05)
        vista = View(None, largura, altura, largura, altura, bgr, 0, 0)
        ponto = ponto_unico_use_senha(_ler_cinza(vista, faixa, psm=7))
        self.assertIsNotNone(ponto)
        self.assertGreater(ponto[1], titulo.box_bottom + 140)
        self.assertLess(ponto[1], titulo.box_bottom + 190)

    def _vista(self, caminho: str):
        from pathlib import Path

        import cv2

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import faixa_dialogo, titulo_use_senha
        from remoteapp_ocr import ocr_region_from_bgr_crop

        arquivo = Path(caminho)
        if not arquivo.is_file():
            self.skipTest("captura local ausente")
        bgr = cv2.imread(str(arquivo))
        altura, largura = bgr.shape[:2]
        caixa = faixa_dialogo(largura, altura)
        linhas, _palavras = ocr_region_from_bgr_crop(
            bgr, caixa[0], caixa[1], caixa[2], caixa[3], largura, altura, psm=6
        )
        titulo = titulo_use_senha(linhas)
        self.assertIsNotNone(titulo)
        return View(None, largura, altura, largura, altura, bgr, 0, 0), titulo

    def test_aprovar_entrada_acha_o_link_abaixo_da_faixa_fina(self) -> None:
        from canvas_remote.login_actions import (
            faixa_link_senha,
            localizar_link_use_senha,
            ponto_unico_use_senha,
            _ler_cinza,
        )

        vista, titulo = self._vista(
            r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
            r"\tentativa-20261112-213923\010-aprovar.png"
        )
        fina = faixa_link_senha(titulo, vista.shot_w)
        self.assertIsNone(ponto_unico_use_senha(_ler_cinza(vista, fina, psm=7)))
        ponto, origem, faixa = localizar_link_use_senha(vista, titulo)
        self.assertEqual(origem, "ampliada")
        self.assertIsNotNone(ponto)
        self.assertGreater(ponto[1], titulo.box_bottom + 200)
        self.assertGreaterEqual(ponto[0], faixa[0])
        self.assertLessEqual(ponto[0], faixa[2])
        self.assertGreaterEqual(ponto[1], faixa[1])
        self.assertLessEqual(ponto[1], faixa[3])
        self.assertLess(ponto[1], vista.shot_h)

    def test_tempo_limite_continua_na_faixa_fina(self) -> None:
        from canvas_remote.login_actions import localizar_link_use_senha

        vista, titulo = self._vista(
            r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
            r"\tentativa-20261112-201210\antes-use-senha.png"
        )
        ponto, origem, faixa = localizar_link_use_senha(vista, titulo)
        self.assertEqual(origem, "faixa")
        self.assertGreater(ponto[1], titulo.box_bottom + 140)
        self.assertLess(ponto[1], titulo.box_bottom + 190)
        self.assertGreaterEqual(ponto[0], faixa[0])
        self.assertLessEqual(ponto[0], faixa[2])

    def test_sem_o_link_nao_devolve_ponto_nas_duas_telas(self) -> None:
        import cv2

        from canvas_remote.canvas_actions import View
        from canvas_remote.login_actions import localizar_link_use_senha

        caminhos = [
            r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
            r"\tentativa-20261112-201210\antes-use-senha.png",
            r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
            r"\tentativa-20261112-213923\010-aprovar.png",
        ]
        cliques: list[tuple[float, float]] = []
        for caminho in caminhos:
            vista, titulo = self._vista(caminho)
            ponto, _origem, _faixa = localizar_link_use_senha(vista, titulo)
            self.assertIsNotNone(ponto)
            apagada = vista.bgr.copy()
            cv2.rectangle(
                apagada,
                (int(ponto[0]) - 60, int(ponto[1]) - 16),
                (int(ponto[0]) + 60, int(ponto[1]) + 16),
                (255, 255, 255),
                thickness=-1,
            )
            sem_link = View(
                None, vista.shot_w, vista.shot_h, vista.css_w, vista.css_h, apagada, 0, 0
            )
            achado, origem, _faixa = localizar_link_use_senha(sem_link, titulo)
            self.assertIsNone(achado)
            self.assertEqual(origem, "ausente")
            if achado is not None:
                cliques.append(achado)
        self.assertEqual(cliques, [])


_LINUX = r"C:\Users\Fabio Villas Boas\DEV\diagnostico-avd-linux"
_WINDOWS = r"C:\Users\Fabio Villas Boas\DEV\eduit-insights-mfa-teste\mfa_totp_test\canvas_remote\diagnostics"
_OFFICE = _LINUX + r"\tentativa-20261112-215344\015-office.png"
_APROVAR = _LINUX + r"\tentativa-20261112-213923\010-aprovar.png"
_SENHA = _LINUX + r"\tentativa-20261112-195939\010-tela-final.png"
_CODIGO = _WINDOWS + r"\captura-posterior-codigo.png"

# Caixas medidas na imagem, independentes do localizador.
_BOTAO_OFFICE = (710, 575, 1209, 618)
_LINK_SENHA = (783, 635, 868, 650)
_CAMPO_SENHA = (783, 457, 1134, 495)
_ENTRAR = (1027, 590, 1136, 622)
_CAMPO_CODIGO = (740, 498, 1180, 540)
_VERIFICAR = (1044, 615, 1180, 655)


def _dentro(ponto, caixa) -> bool:
    x0, y0, x1, y1 = caixa
    return ponto is not None and x0 <= ponto[0] <= x1 and y0 <= ponto[1] <= y1


class CaminhoRealDoLogin(unittest.TestCase):
    """Capturas do canvas com observar, decide e confirmar_acao reais."""

    def _imagem(self, caminho: str):
        from pathlib import Path

        import cv2

        if not Path(caminho).is_file():
            self.skipTest("captura local ausente")
        return cv2.imread(caminho)

    def _vista(self, bgr, captura: int = 1):
        from canvas_remote.canvas_actions import View

        altura, largura = bgr.shape[:2]
        return View(None, float(largura), float(altura), largura, altura, bgr, 0, 0, capture_id=captura)

    def _sem_contas(self, bgr):
        import cv2

        from canvas_remote.login_gate import _ocr_page

        limpa = bgr.copy()
        for linha in _ocr_page(self._vista(bgr)).lines:
            if "@" in linha.text and linha.has_box():
                cv2.rectangle(
                    limpa,
                    (int(linha.box_left) - 6, int(linha.box_top) - 6),
                    (int(linha.box_right) + 6, int(linha.box_bottom) + 6),
                    (255, 255, 255),
                    thickness=-1,
                )
        return limpa

    def _observar(self, vista, *, confirmado: bool, conta: str = _CONTA):
        from canvas_remote.login_actions import observar

        return observar(vista, url=_AVD, configured=_AVD, expected=conta, confirmed=confirmado)

    def test_senha_tem_campo_e_entrar_na_captura_que_decide(self) -> None:
        vista = self._vista(self._imagem(_SENHA))
        obs = self._observar(vista, confirmado=True)
        self.assertEqual(obs.state_id, "insira_senha")
        self.assertTrue(_dentro(obs.point, _CAMPO_SENHA), obs.point)
        self.assertTrue(_dentro(obs.botao, _ENTRAR), obs.botao)
        passo = decide(obs)
        self.assertEqual(passo.kind, "senha")
        self.assertEqual(passo.reason, "continuidade da conta ja confirmada")
        self.assertEqual(decide(obs, frozenset({"senha"})).reason, "senha ja enviada")
        sem_continuidade = self._observar(vista, confirmado=False)
        self.assertEqual(decide(sem_continuidade).reason, "conta nao visivel")

    def test_aprovar_entrada_decide_no_mesmo_link_que_recebe_o_clique(self) -> None:
        from canvas_remote.login_actions import confirmar_acao

        original = self._imagem(_APROVAR)
        vista = self._vista(self._sem_contas(original))
        obs = self._observar(vista, confirmado=True)
        self.assertEqual(obs.state_id, "aprovar_entrada")
        self.assertFalse(obs.ambiguous)
        self.assertTrue(_dentro(obs.point, _LINK_SENHA), obs.point)
        passo = decide(obs)
        self.assertEqual((passo.kind, passo.reason), ("clicar", "use sua senha"))
        confirmado = confirmar_acao(passo, self._observar(self._vista(vista.bgr, 2), confirmado=True))
        self.assertEqual(confirmado.state_id, "aprovar_entrada")
        outra = self._observar(self._vista(original), confirmado=True)
        self.assertEqual(outra.account_view, "insuficiente")
        bloqueio = decide(outra)
        self.assertEqual((bloqueio.kind, bloqueio.reason), ("parar", "leitura insuficiente"))

    def test_office365_reconhecido_tem_o_botao_na_mesma_captura(self) -> None:
        obs = self._observar(self._vista(self._imagem(_OFFICE)), confirmado=False)
        self.assertEqual(obs.state_id, "entrar_office365")
        self.assertTrue(_dentro(obs.point, _BOTAO_OFFICE), obs.point)
        self.assertEqual(decide(obs).kind, "clicar")

    def test_campo_de_codigo_no_dialogo_do_tamanho_linux(self) -> None:
        """Captura do Windows reduzida a 80%, o tamanho do diálogo no canvas Linux."""
        import cv2

        from canvas_remote.login_actions import _code_point
        from canvas_remote.login_gate import _ocr_page

        original = self._sem_contas(self._imagem(_CODIGO))
        vista = self._vista(original)
        self.assertTrue(_dentro(_code_point(vista, _ocr_page(vista)), _CAMPO_CODIGO))
        menor = cv2.resize(original, None, fx=0.8, fy=0.8, interpolation=cv2.INTER_AREA)
        canvas = original.copy()
        canvas[:] = 245
        dy = (canvas.shape[0] - menor.shape[0]) // 2
        dx = (canvas.shape[1] - menor.shape[1]) // 2
        canvas[dy : dy + menor.shape[0], dx : dx + menor.shape[1]] = menor
        reduzida = self._vista(canvas)
        x0, y0, x1, y1 = _CAMPO_CODIGO
        campo = tuple(int(v * 0.8) for v in (x0, y0, x1, y1))
        campo = (campo[0] + dx, campo[1] + dy, campo[2] + dx, campo[3] + dy)
        self.assertTrue(_dentro(_code_point(reduzida, _ocr_page(reduzida)), campo))

    def test_alvo_ausente_espera_e_a_senha_sai_uma_vez(self) -> None:
        import cv2

        from canvas_remote.login_actions import confirmar_acao

        bgr = self._imagem(_SENHA)
        x0, y0, x1, y1 = _CAMPO_SENHA
        apagada = bgr.copy()
        cv2.rectangle(apagada, (x0 - 4, y0 - 8), (x1 + 4, y1 + 8), (255, 255, 255), thickness=-1)
        com_campo = self._vista(bgr, 1)
        sem_campo = self._vista(apagada, 2)
        leituras = [sem_campo, com_campo]
        confirmacoes = [sem_campo, com_campo]
        relogio = {"t": 0.0}
        marcas: list[str] = []
        enviados: list[tuple[str, tuple[float, float] | None]] = []

        def ler():
            vista = leituras.pop(0) if leituras else com_campo
            return self._observar(vista, confirmado=True)

        def agir(passo, _obs):
            atual = self._observar(confirmacoes.pop(0), confirmado=True)
            confirmar_acao(passo, atual)
            enviados.append((passo.kind, atual.point))

        fim = drive(
            ler,
            agir,
            deadline=200.0,
            transition_sec=30.0,
            now=lambda: relogio["t"],
            sleep=lambda s: relogio.__setitem__("t", relogio["t"] + s),
            mark=marcas.append,
        )
        self.assertEqual([tipo for tipo, _p in enviados], ["senha"])
        self.assertTrue(_dentro(enviados[0][1], _CAMPO_SENHA))
        self.assertIn("releitura alvo nao localizado", marcas)
        self.assertIn("confirmacao sem acao alvo nao localizado", marcas)
        self.assertEqual(fim.reason, "transicao nao ocorreu")
        self.assertEqual(fim.actions, 1)
        self.assertIsNotNone(fim.vista)

    def test_execute_ponta_a_ponta_com_fronteiras_simuladas(self) -> None:
        import contextlib
        import io
        from types import SimpleNamespace
        from unittest.mock import patch

        from canvas_remote import login_actions
        from canvas_remote.canvas_actions import View

        portal = _imagem_sanitizada(
            ["siaa.cruzeirodosul.edu.br", "Portal SIAA", "Inicio", "Consulta Academica", "Financeiro", "Sair"]
        )
        telas = [
            (self._imagem(_OFFICE), [("office", _BOTAO_OFFICE, True)]),
            (self._sem_contas(self._imagem(_APROVAR)), [("link", _LINK_SENHA, True)]),
            (self._imagem(_SENHA), [("campo_senha", _CAMPO_SENHA, False), ("entrar", _ENTRAR, True)]),
            (
                self._sem_contas(self._imagem(_CODIGO)),
                [("campo_codigo", _CAMPO_CODIGO, False), ("verificar", _VERIFICAR, True)],
            ),
            (portal, []),
        ]
        estado = {"tela": 0, "capturas": 0}
        caches: dict[int, dict] = {}
        cliques: list[str] = []
        teclas: list[tuple[int, str, bool]] = []

        def capturar(_page):
            indice = estado["tela"]
            bgr = telas[indice][0]
            estado["capturas"] += 1
            altura, largura = bgr.shape[:2]
            return View(
                indice, float(largura), float(altura), largura, altura, bgr, 0, 0,
                capture_id=estado["capturas"], ocr_cache=caches.setdefault(indice, {}),
            )

        def clicar(vista, x, y, **_kw):
            self.assertEqual(vista.loc, estado["tela"], "clique em captura de outra tela")
            for nome, caixa, avanca in telas[estado["tela"]][1]:
                if _dentro((x, y), caixa):
                    cliques.append(nome)
                    if avanca:
                        estado["tela"] += 1
                    return
            self.fail(f"clique fora dos controles da tela {estado['tela']}")

        def digitar(_page, segredo, *, confirmar=True):
            teclas.append((estado["tela"], segredo, confirmar))

        pagina = SimpleNamespace(url=_AVD)
        saida = io.StringIO()
        with (
            patch("canvas_remote.canvas_actions.open_direct_link", return_value=(SimpleNamespace(stop=lambda: None), pagina, False)),
            patch("canvas_remote.canvas_actions.refresh", side_effect=capturar),
            patch("canvas_remote.canvas_actions.click_shot", side_effect=clicar),
            patch("canvas_remote.login_gate.readiness_line", return_value="link=sim"),
            patch("canvas_remote.resource_connect.fluxo_linux", return_value=True),
            patch("canvas_remote.resource_connect.read_resource_snapshot", return_value=None),
            patch(
                "canvas_remote.resource_connect.open_resource",
                return_value=("canvas", {"configuracoes_sessao", "login_recurso"}, True),
            ),
            patch.object(login_actions, "configured_entry", return_value=_AVD),
            patch.object(login_actions, "configured_account", return_value=_CONTA),
            patch.object(login_actions, "settle_after_local", side_effect=lambda page, *_a, **_k: page),
            patch.object(login_actions, "_type_secret", side_effect=digitar),
            patch.object(login_actions, "_load_password", return_value="senha-ficticia"),
            patch.object(login_actions, "_load_code", return_value="123456"),
            patch.object(login_actions, "_registrar_parada"),
            patch.object(login_actions, "_guardar_diagnostico", return_value=False),
            patch.object(login_actions, "_guardar_parada"),
            contextlib.redirect_stdout(saida),
        ):
            codigo = login_actions.execute("http://cdp.invalid", timeout_sec=180.0)
        registro = saida.getvalue()
        self.assertEqual(codigo, 0, registro[-2000:])
        self.assertEqual(
            cliques, ["office", "link", "campo_senha", "entrar", "campo_codigo", "verificar"]
        )
        self.assertEqual(teclas, [(2, "senha-ficticia", False), (3, "123456", False)])
        self.assertEqual(registro.count("acao senha"), 1)
        self.assertEqual(registro.count("totp gerado"), 1)
        self.assertIn("concluido siaa autenticado", registro)
        self.assertNotIn(_CONTA, registro)


class ConfirmacaoAntigaDivergenteTest(unittest.TestCase):
    """A conta confirmada antes não cobre um endereço explicitamente diferente."""

    _TELAS = (
        ("escolha_conta", "escolha uma conta"),
        ("forma_de_entrar", "escolha uma forma de entrar"),
        ("aprovar_entrada", "aprovar entrada use sua senha"),
        ("tempo_limite_push", "solicitar tempo limite use sua senha"),
        ("insira_senha", "insira a senha"),
        ("aprovar_solicitacao", "aprovar solicitacao de entrada"),
        ("verifique_identidade", "verifique sua identidade"),
        ("falha_verificacao_conta", "problema ao verificar sua conta"),
        ("inserir_codigo", "inserir codigo"),
    )

    def test_nenhuma_tela_de_conta_age_com_endereco_divergente(self) -> None:
        from dataclasses import replace

        for estado, texto in self._TELAS:
            for enviados in (frozenset(), frozenset({"senha"})):
                with self.subTest(estado=estado, enviados=sorted(enviados)):
                    obs = replace(
                        _obs(estado, texto, confirmed=True), account_view="divergente"
                    )
                    passo = decide(obs, enviados)
                    self.assertEqual(passo.kind, "parar", passo)
                    self.assertIn(passo.reason, {"outro endereco confirmado", "conta divergente"})

    def test_confirmacao_da_escolha_nao_libera_a_senha_de_outra_conta(self) -> None:
        from dataclasses import replace

        telas = [
            replace(_obs("escolha_conta", "escolha uma conta"), account_view="confirmada", capture_id=1),
            replace(_obs("insira_senha", "insira a senha"), account_view="divergente", capture_id=2),
        ]
        feitas: list[str] = []
        fim = drive(
            lambda: telas.pop(0),
            lambda step, _atual: feitas.append(step.kind),
            deadline=30.0,
            now=lambda: 0.0,
            sleep=lambda _s: None,
        )
        self.assertEqual(feitas, ["clicar"])
        self.assertEqual((fim.status, fim.reason), ("parado", "conta divergente"))
        self.assertEqual(fim.capture_id, 2)
