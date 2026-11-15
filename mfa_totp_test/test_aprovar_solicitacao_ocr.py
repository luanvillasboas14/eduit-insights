"""Aprovar solicitação com o Tesseract real e capturas sanitizadas do canvas Linux.

As fixtures ficam no repositório: estes testes não são pulados por falta de captura.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import cv2

import remoteapp_ocr
from canvas_remote.canvas_actions import View
from canvas_remote.login_actions import confirmar_acao, decide, observar, ponto_metodo_alternativo
from canvas_remote.login_gate import _ocr_page
from remoteapp_ocr import OcrLine, OcrPage
from siaa_login_states import (
    classify_login_state,
    linhas_metodo_alternativo,
    linhas_metodo_alternativo_na_faixa,
    titulo_aprovar_solicitacao,
)

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "login_linux"
_IDIOMAS = ("eng", "por+eng")
_AVD = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
_CONTA = "aluno@example.com"
# Caixa da primeira linha do link "Não consigo usar meu aplicativo Microsoft Authenticator".
_LINK = (780, 566, 1118, 594)
_NEGATIVAS = {
    "aprovar_entrada.png": "aprovar_entrada",
    "insira_senha.png": "insira_senha",
    "entrar_office365.png": "entrar_office365",
    "escolha_conta.png": "escolha_conta",
}


def _vista(nome: str, captura: int = 1) -> View:
    bgr = cv2.imread(str(_FIXTURES / nome))
    if bgr is None:
        raise FileNotFoundError(_FIXTURES / nome)
    altura, largura = bgr.shape[:2]
    return View(None, float(largura), float(altura), largura, altura, bgr, 0, 0, capture_id=captura)


def _observar(vista: View, confirmado: bool = True):
    return observar(vista, url=_AVD, configured=_AVD, expected=_CONTA, confirmed=confirmado)


def _dentro(ponto, caixa) -> bool:
    return ponto is not None and caixa[0] <= ponto[0] <= caixa[2] and caixa[1] <= ponto[1] <= caixa[3]


def _pagina(*textos: str) -> OcrPage:
    linhas = tuple(
        OcrLine(texto, 200, 40 + 30 * i, 300, 20, 50, 30 + 30 * i, 350, 50 + 30 * i)
        for i, texto in enumerate(textos)
    )
    return OcrPage(linhas, 800, 600)


class AprovarSolicitacaoNoCanvasLinuxTest(unittest.TestCase):
    def test_modelo_eng_le_o_titulo_sem_cedilha(self) -> None:
        """A falha de 13/11: com eng o título não traz "solicitacao"."""
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            pagina = _ocr_page(_vista("aprovar_solicitacao.png"))
        titulo = titulo_aprovar_solicitacao(pagina)
        self.assertIsNotNone(titulo)
        self.assertNotIn("aprovar solicitacao", pagina.blob)

    def test_reconhece_localiza_e_confirma_com_os_dois_idiomas(self) -> None:
        for idioma in _IDIOMAS:
            with self.subTest(idioma=idioma), patch.object(
                remoteapp_ocr, "_tesseract_lang", return_value=idioma
            ):
                obs = _observar(_vista("aprovar_solicitacao.png"))
                self.assertEqual(obs.state_id, "aprovar_solicitacao")
                self.assertFalse(obs.ambiguous)
                self.assertTrue(_dentro(obs.point, _LINK), obs.point)
                passo = decide(obs)
                self.assertEqual(
                    (passo.kind, passo.reason), ("clicar", "nao consigo usar o authenticator")
                )
                atual = _observar(_vista("aprovar_solicitacao.png", captura=2))
                self.assertEqual(confirmar_acao(passo, atual).kind, "clicar")
                self.assertTrue(_dentro(atual.point, _LINK), atual.point)

    def test_conta_divergente_continua_parando(self) -> None:
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            obs = _observar(_vista("aprovar_solicitacao.png"))
        passo = decide(replace(obs, account_view="divergente"))
        self.assertEqual((passo.kind, passo.reason), ("parar", "conta divergente"))

    def test_outras_telas_nao_viram_aprovar_solicitacao_nem_dao_o_link(self) -> None:
        for nome, esperado in _NEGATIVAS.items():
            vista = _vista(nome)
            for idioma in _IDIOMAS:
                with self.subTest(tela=nome, idioma=idioma), patch.object(
                    remoteapp_ocr, "_tesseract_lang", return_value=idioma
                ):
                    pagina = _ocr_page(vista)
                    self.assertEqual(classify_login_state(pagina).state_id, esperado)
                    self.assertIsNone(titulo_aprovar_solicitacao(pagina))
                    self.assertIsNone(ponto_metodo_alternativo(vista, pagina))


class TituloAprovarSolicitacaoTest(unittest.TestCase):
    _INSTRUCAO = "Abra o aplicativo Authenticator e aprove a"

    def test_variantes_lidas_com_a_instrucao_do_authenticator(self) -> None:
        for titulo in (
            "Aprovar solicitação de entradas",
            "Aprovar solicitagao de entradas",
            "Aprovar solicitacdo de entradas",
        ):
            with self.subTest(titulo=titulo):
                estado = classify_login_state(_pagina(titulo, self._INSTRUCAO))
                self.assertEqual(estado.state_id, "aprovar_solicitacao")
                self.assertFalse(estado.ambiguous)

    def test_titulo_lido_com_erro_sem_evidencia_nao_basta(self) -> None:
        estado = classify_login_state(_pagina("Aprovar solicitagao de entradas", "Mais informagdes"))
        self.assertNotEqual(estado.state_id, "aprovar_solicitacao")

    def test_correspondencias_vagas_nao_viram_a_tela(self) -> None:
        for linhas in (
            ("Aprovar entrada", self._INSTRUCAO, "Use sua senha"),
            ("Microsoft", "e aprovar solicitagao de entrada", self._INSTRUCAO),
            ("Aprovar solicitante", self._INSTRUCAO),
            ("Aprovar solicitar", self._INSTRUCAO),
            ("Aprovar solicitagao de entradas", "Abra o aplicativo e aprove a solicitacao"),
        ):
            with self.subTest(linhas=linhas):
                self.assertNotEqual(classify_login_state(_pagina(*linhas)).state_id, "aprovar_solicitacao")

    def test_titulo_repetido_nao_ancora_a_faixa(self) -> None:
        pagina = _pagina("Aprovar solicitagao de entradas", "Aprovar solicitacdo de entradas")
        self.assertIsNone(titulo_aprovar_solicitacao(pagina))

    def test_link_do_metodo_aceita_so_o_nao_lido_com_erro(self) -> None:
        for texto in (
            "Não consigo usar meu aplicativo Microsoft Authenticator",
            "N&o consigo usar meu aplicativo Microsoft Authenticator",
            "Ndo consigo usar meu aplicativo Microsoft Authenticator",
        ):
            with self.subTest(texto=texto):
                self.assertEqual(len(linhas_metodo_alternativo(_pagina(texto))), 1)
        for texto in ("Consigo usar meu aplicativo", "Mais informações", "Use sua senha"):
            with self.subTest(texto=texto):
                self.assertEqual(linhas_metodo_alternativo(_pagina(texto)), [])


# Caixa de "Usar um código de verificação" na captura real de 14/11/2026 (1919x838).
_OPCAO_CODIGO = (780, 468, 1100, 514)


class VerifiqueIdentidadeTest(unittest.TestCase):
    """O `eng` leu "Usar um código de verificação" como "usar um cddigo de verificagao"."""

    def test_captura_real_tem_o_codigo_ilegivel_para_a_regra_antiga(self) -> None:
        import re

        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            pagina = _ocr_page(_vista("verifique_identidade.png"))
        self.assertIn("cddigo de verificagao", pagina.blob)
        self.assertIsNone(re.search(r"codigo de verificacao|usar um codigo", pagina.blob))

    def test_captura_real_classifica_sem_ambiguidade_e_localiza_a_opcao(self) -> None:
        for idioma in _IDIOMAS:
            with self.subTest(idioma=idioma), patch.object(
                remoteapp_ocr, "_tesseract_lang", return_value=idioma
            ):
                obs = _observar(_vista("verifique_identidade.png"))
                self.assertEqual(obs.state_id, "verifique_identidade")
                self.assertFalse(obs.ambiguous)
                self.assertTrue(_dentro(obs.point, _OPCAO_CODIGO), obs.point)
                self.assertEqual(decide(obs).kind, "clicar")

    def test_variantes_lidas_da_opcao_de_codigo(self) -> None:
        for opcao in (
            "Usar um código de verificação",
            "Usar um codigo de verificacao",
            "Usar um cddigo de verificagao",
            "Usar um cédigo de verificagdo",
        ):
            with self.subTest(opcao=opcao):
                estado = classify_login_state(_pagina("Verifique sua identidade", opcao))
                self.assertEqual(estado.state_id, "verifique_identidade")
                self.assertFalse(estado.ambiguous)

    def test_sem_a_opcao_de_codigo_continua_ambiguo(self) -> None:
        for linhas in (
            ("Verifique sua identidade", "Mais informacoes"),
            ("Verifique sua identidade", "Usar um tipo de verificacao"),
            ("Verifique sua identidade", "Usar um cdigo de verificagao"),
            ("Verifique sua identidade", "Aprovar uma solicitacao em meu aplicativo"),
        ):
            with self.subTest(linhas=linhas):
                estado = classify_login_state(_pagina(*linhas))
                self.assertEqual(estado.state_id, "verifique_identidade")
                self.assertTrue(estado.ambiguous)


# Botão azul "Verificar" do quadro vivo de 14/11/2026 (1918x838), com URL, e-mail e código cobertos.
_BOTAO_AZUL = (1028, 561, 1140, 596)


class BotaoVerificarPorCorTest(unittest.TestCase):
    """O recorte com psm 6 não leu "Verificar" (texto claro sobre azul) num quadro vivo."""

    def _vista_e_regiao(self):
        from canvas_remote.login_actions import regiao_do_botao

        vista = _vista("inserir_codigo_botao_azul.png")
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            pagina = _ocr_page(vista)
        return vista, pagina, regiao_do_botao(pagina)

    def test_a_falha_do_psm6_e_o_plano_b_pela_cor(self) -> None:
        from canvas_remote.login_actions import botao_verificar_por_cor, escolher_botao_verificar
        from remoteapp_ocr import ocr_lines_from_bgr_crop

        vista, pagina, regiao = self._vista_e_regiao()
        self.assertIsNotNone(regiao)
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            linhas = ocr_lines_from_bgr_crop(vista.bgr, *regiao, vista.shot_w, vista.shot_h, scale=3.0, psm=6)
            ponto, variante = escolher_botao_verificar(pagina.lines, linhas)
            self.assertIsNone(ponto)  # o defeito: nenhum rótulo exato lido
            self.assertEqual(variante, "pagina=ausente recorte=ausente")
            por_cor = botao_verificar_por_cor(vista.bgr, regiao, vista.shot_w, vista.shot_h)
        self.assertTrue(_dentro(por_cor, _BOTAO_AZUL), por_cor)

    def test_sem_o_botao_nao_ha_ponto(self) -> None:
        from canvas_remote.login_actions import botao_verificar_por_cor

        vista, _pagina, regiao = self._vista_e_regiao()
        x, y, largura, altura = 1028, 561, 108, 32
        vista.bgr[y - 4:y + altura + 4, x - 4:x + largura + 4] = 255
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            self.assertIsNone(botao_verificar_por_cor(vista.bgr, regiao, vista.shot_w, vista.shot_h))

    def test_caixa_azul_sem_o_rotulo_nao_vale(self) -> None:
        from canvas_remote.login_actions import botao_verificar_por_cor

        vista, _pagina, regiao = self._vista_e_regiao()
        x, y, largura, altura = 1028, 561, 108, 32
        vista.bgr[y:y + altura, x:x + largura] = vista.bgr[y + 2, x + 2]  # só o azul, sem texto
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            self.assertIsNone(botao_verificar_por_cor(vista.bgr, regiao, vista.shot_w, vista.shot_h))

    def test_duas_caixas_azuis_recusam(self) -> None:
        from canvas_remote.login_actions import botao_verificar_por_cor

        vista, _pagina, regiao = self._vista_e_regiao()
        x, y, largura, altura = 1028, 561, 108, 32
        vista.bgr[y:y + altura, 700:700 + largura] = vista.bgr[y:y + altura, x:x + largura]  # outra caixa igual
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            self.assertIsNone(botao_verificar_por_cor(vista.bgr, (631, 450, 1840, 700), vista.shot_w, vista.shot_h))

    def test_tela_sem_botao_azul(self) -> None:
        from canvas_remote.login_actions import botao_verificar_por_cor

        vista = _vista("verifique_identidade.png")
        with patch.object(remoteapp_ocr, "_tesseract_lang", return_value="eng"):
            self.assertIsNone(botao_verificar_por_cor(vista.bgr, (631, 300, 1840, 760), vista.shot_w, vista.shot_h))


class LinkSemNaoTest(unittest.TestCase):
    """Captura real sanitizada da parada p7 (15/11/2026): a faixa leu o link sem o "Não"."""

    _NOME = "aprovar_solicitacao_sem_nao.png"

    def test_captura_real_da_p7_da_o_ponto_no_link(self) -> None:
        vista = _vista(self._NOME)
        pagina = _ocr_page(vista)
        self.assertIsNotNone(titulo_aprovar_solicitacao(pagina))
        self.assertTrue(_dentro(ponto_metodo_alternativo(vista, pagina), _LINK))

    def test_regra_antiga_recusava_a_leitura_da_faixa(self) -> None:
        from canvas_remote.login_actions import _ler_cinza, faixa_metodo_alternativo

        vista = _vista(self._NOME)
        titulo = titulo_aprovar_solicitacao(_ocr_page(vista))
        faixa = OcrPage(tuple(_ler_cinza(vista, faixa_metodo_alternativo(titulo, vista.shot_w, vista.shot_h), psm=6)),
                        vista.shot_w, vista.shot_h)
        self.assertEqual(linhas_metodo_alternativo(faixa), [])  # a causa da parada da p7
        self.assertEqual(len(linhas_metodo_alternativo_na_faixa(faixa)), 1)

    def test_sem_authenticator_ou_fora_do_inicio_nao_conta(self) -> None:
        self.assertEqual(linhas_metodo_alternativo_na_faixa(_pagina("consigo usar outro metodo")), [])
        self.assertEqual(linhas_metodo_alternativo_na_faixa(_pagina("eu consigo usar o authenticator")), [])

    def test_duas_linhas_na_faixa_nao_dao_ponto(self) -> None:
        vista = _vista(self._NOME)
        duas = [
            OcrLine("consigo usar meu aplicativo microsoft authenticator", 950, 579, 1919, 838, 813, 571, 1118, 588),
            OcrLine("consigo usar meu aplicativo microsoft authenticator", 950, 640, 1919, 838, 813, 632, 1118, 649),
        ]
        with patch("canvas_remote.login_actions._ler_cinza", return_value=duas):
            self.assertIsNone(ponto_metodo_alternativo(vista, _ocr_page(vista)))

    def test_sem_titulo_nao_ha_ponto(self) -> None:
        vista = _vista(self._NOME)
        pagina = _ocr_page(vista)
        sem_titulo = OcrPage(tuple(l for l in pagina.lines if titulo_aprovar_solicitacao(OcrPage((l,), 1919, 838)) is None),
                             pagina.width, pagina.height)
        self.assertIsNone(ponto_metodo_alternativo(vista, sem_titulo))


if __name__ == "__main__":
    unittest.main()
