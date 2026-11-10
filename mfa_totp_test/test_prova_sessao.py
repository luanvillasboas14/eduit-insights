"""Orquestração da prova com o Chrome fechado. Não abre o navegador."""

from __future__ import annotations

import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from canvas_remote import session_publish
from canvas_remote.login_gate import resolver_entrada
from canvas_remote.prova_sessao import _LAB_PUBLISH_URL, cdp_available, ensure_browser, main, run_proof
from canvas_remote.session_publish import PublishConfig

_LINK = "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions"
_CONTA = "aluno@example.com"
_PREPARO = {
    "SIAA_SESSION_PUBLISH": "0",
    "SIAA_AVD_URL": _LINK,
    "SIAA_LOGIN_ACCOUNT": _CONTA,
}


def _arquivo_ficticio(caso: unittest.TestCase, conteudo: str) -> Path:
    pasta = tempfile.TemporaryDirectory()
    caso.addCleanup(pasta.cleanup)
    path = Path(pasta.name) / "ficticio.env"
    path.write_text(conteudo, encoding="utf-8")
    return path


class ProvaSessaoTest(unittest.TestCase):
    def test_porta_recusada_indica_chrome_fechado(self) -> None:
        def opener(_url: str) -> None:
            raise ConnectionRefusedError

        self.assertFalse(cdp_available(opener=opener))

    def test_cdp_ativo_nao_reabre_o_chrome(self) -> None:
        launched = []
        status = ensure_browser(
            probe=lambda: True,
            launch=lambda: launched.append(1),
            deadline=10,
            sleep=lambda _s: None,
            now=lambda: 0,
        )
        self.assertEqual(status, "ja_ativo")
        self.assertEqual(launched, [])

    def test_chrome_fechado_abre_e_espera_o_cdp(self) -> None:
        seen = {"up": False}

        def probe() -> bool:
            return seen["up"]

        def launch() -> None:
            seen["up"] = True

        status = ensure_browser(
            probe=probe,
            launch=launch,
            deadline=5,
            sleep=lambda _s: None,
            now=lambda: 0,
        )
        self.assertEqual(status, "iniciado")

    def test_cdp_que_nao_sobe_nao_chama_o_login(self) -> None:
        clock = {"t": 0.0}
        called = []

        def sleep(seconds: float) -> None:
            clock["t"] += seconds

        code = run_proof(
            probe=lambda: False,
            launch=lambda: called.append("abrir"),
            login=lambda _t: called.append("login") or 0,
            collect=lambda _t: called.append("coleta") or 0,
            timeout_sec=1,
            now=lambda: clock["t"],
            sleep=sleep,
        )
        self.assertEqual(code, 1)
        self.assertEqual(called, ["abrir"])

    def test_login_interrompido_nao_coleta(self) -> None:
        called = []
        code = run_proof(
            probe=lambda: True,
            launch=lambda: called.append("abrir"),
            login=lambda budget: called.append(("login", budget)) or 1,
            collect=lambda _t: called.append("coleta") or 0,
            timeout_sec=360,
            now=lambda: 0,
            sleep=lambda _s: None,
        )
        self.assertEqual(code, 1)
        self.assertEqual(called, [("login", 180.0)])

    def test_sucesso_encadeia_login_e_coleta_no_tempo_restante(self) -> None:
        clock = {"t": 0.0}

        def now() -> float:
            return clock["t"]

        def login(budget: float) -> int:
            self.assertEqual(budget, 180.0)
            clock["t"] = 90.0
            return 0

        def collect(budget: float) -> int:
            self.assertEqual(budget, 270.0)
            return 0

        code = run_proof(
            probe=lambda: True,
            launch=lambda: None,
            login=login,
            collect=collect,
            timeout_sec=360,
            now=now,
            sleep=lambda _s: None,
        )
        self.assertEqual(code, 0)

    def test_executor_solta_o_cliente_sem_fechar_o_chrome(self) -> None:
        from canvas_remote import login_actions

        fonte = inspect.getsource(login_actions.execute)
        self.assertIn("pw.stop()", fonte)
        self.assertNotIn("chrome.exe", fonte)
        self.assertNotIn("taskkill", fonte.lower())

    def test_coleta_usa_o_filtro_corrigido(self) -> None:
        from canvas_remote.collect_flow import open_rede
        from canvas_remote.prova_sessao import _conduzir_prova, main

        self.assertIn("_apply_network_filter", inspect.getsource(open_rede))
        fonte_main = inspect.getsource(main)
        self.assertLess(fonte_main.index("capture_publish_config"), fonte_main.index("prova_exclusiva"))
        self.assertLess(fonte_main.index("prova_exclusiva"), fonte_main.index("_conduzir_prova"))
        fonte = inspect.getsource(_conduzir_prova)
        self.assertIn("collect_run", fonte)
        self.assertLess(fonte.index("config.erro"), fonte.index("def launch"))
        self.assertLess(fonte.index("def launch"), fonte.index("run_proof"))

    def test_limite_informado_chega_ao_executor(self) -> None:
        visto: dict[str, float] = {}

        def executar(_url: str, timeout_sec: float = 0) -> int:
            visto["login"] = timeout_sec
            return 0

        def coletar(_url: str, timeout_sec: float = 300, publish_config=None) -> int:
            visto["coleta"] = timeout_sec
            return 0

        config = PublishConfig(enabled=False, url="", token="")
        with (
            patch.dict(os.environ, _PREPARO, clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.session_publish.capture_publish_config", return_value=config),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True),
            patch("canvas_remote.login_actions.execute", executar),
            patch("canvas_remote.collect_flow.run", coletar),
            patch.object(sys, "argv", ["prova_sessao", "90"]),
        ):
            self.assertEqual(main(), 0)
            self.assertAlmostEqual(visto["login"], 90.0, delta=1)
            self.assertAlmostEqual(visto["coleta"], 90.0, delta=1)
            visto.clear()
            self.assertEqual(main(["90"]), 0)
            self.assertAlmostEqual(visto["login"], 90.0, delta=1)
            visto.clear()
            self.assertEqual(main([]), 0)
            self.assertAlmostEqual(visto["login"], 180.0, delta=1)

    def test_processo_preenchido_prevalece_sobre_arquivo(self) -> None:
        arquivo = _arquivo_ficticio(self, 
            "SIAA_AVD_URL=https://arquivo.example/webclient/avd/arm/outro\n"
            "SIAA_LOGIN_ACCOUNT=arquivo@example.com\n"
        )
        processo = {
            "SIAA_AVD_URL": _LINK,
            "SIAA_LOGIN_ACCOUNT": _CONTA,
        }
        self.assertEqual(resolver_entrada(processo, arquivo), (_LINK, _CONTA))

    def test_processo_vazio_nao_usa_arquivo(self) -> None:
        arquivo = _arquivo_ficticio(self, 
            "SIAA_AVD_URL=https://arquivo.example/webclient/avd/arm/outro\n"
            "SIAA_LOGIN_ACCOUNT=arquivo@example.com\n"
        )
        processo = {"SIAA_AVD_URL": "", "SIAA_LOGIN_ACCOUNT": ""}
        self.assertEqual(resolver_entrada(processo, arquivo), ("", ""))
        with (
            patch.dict(os.environ, processo, clear=False),
            patch("src.env_loader.get_env_file", return_value=arquivo),
        ):
            from canvas_remote.prova_sessao import _entrada_do_processo

            self.assertEqual(_entrada_do_processo(), ("", ""))

    def test_chave_ausente_usa_arquivo(self) -> None:
        link = "https://arquivo.example/webclient/avd/arm/subscriptions"
        conta = "arquivo@example.com"
        arquivo = _arquivo_ficticio(self, 
            f"SIAA_AVD_URL={link}\nSIAA_LOGIN_ACCOUNT={conta}\nOUTRA=ignorada\n"
        )
        self.assertEqual(resolver_entrada({}, arquivo), (link, conta))

    def test_configuracao_ausente_nao_abre_o_navegador(self) -> None:
        ambiente = {
            "SIAA_SESSION_PUBLISH": "0",
            "SIAA_AVD_URL": "",
            "SIAA_LOGIN_ACCOUNT": "",
        }
        with (
            patch.dict(os.environ, ambiente, clear=False),
            patch("canvas_remote.prova_sessao.cdp_available") as cdp,
            patch("canvas_remote.login_actions.execute") as login,
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
        ):
            self.assertEqual(main(["30"]), 1)
        cdp.assert_not_called()
        login.assert_not_called()

    def test_url_invalida_nao_abre_o_navegador(self) -> None:
        ambiente = {
            "SIAA_SESSION_PUBLISH": "0",
            "SIAA_AVD_URL": "https://example.com/nao",
            "SIAA_LOGIN_ACCOUNT": _CONTA,
        }
        with (
            patch.dict(os.environ, ambiente, clear=False),
            patch("canvas_remote.prova_sessao.cdp_available") as cdp,
            patch("canvas_remote.login_actions.execute") as login,
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
        ):
            self.assertEqual(main(["30"]), 1)
        cdp.assert_not_called()
        login.assert_not_called()

    def test_configuracao_valida_chega_ao_executor(self) -> None:
        visto: dict[str, bool] = {}

        def executar(_url: str, timeout_sec: float = 0) -> int:
            from canvas_remote.login_gate import configured_account, configured_entry, direct_entry

            visto["link"] = direct_entry(configured_entry())
            visto["conta"] = "@" in configured_account()
            visto["chegou"] = timeout_sec > 0
            return 0

        with (
            patch.dict(os.environ, _PREPARO, clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True),
            patch("canvas_remote.login_actions.execute", executar),
            patch("canvas_remote.collect_flow.run", return_value=0),
        ):
            self.assertEqual(main(["60"]), 0)
        self.assertTrue(visto["link"])
        self.assertTrue(visto["conta"])
        self.assertTrue(visto["chegou"])

    def _publicacao(self, url: str, token: str, flag: str = "1") -> dict[str, str]:
        session_publish._PROCESSO = None
        return {
            "SIAA_SESSION_PUBLISH": flag,
            "SIAA_SESSION_URL": url,
            "SIAA_SESSION_TOKEN": token,
            "SIAA_AVD_URL": _LINK,
            "SIAA_LOGIN_ACCOUNT": _CONTA,
        }

    def test_publicacao_zero_continua_ate_o_executor(self) -> None:
        with (
            patch.dict(os.environ, self._publicacao("", "", "0"), clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True),
            patch("canvas_remote.login_actions.execute", return_value=0),
            patch("canvas_remote.collect_flow.run", return_value=0),
        ):
            self.assertEqual(main(["30"]), 0)

    def test_somente_a_url_do_laboratorio_abre_a_prova(self) -> None:
        visto: dict[str, object] = {}

        def coletar(_url: str, timeout_sec: float = 300, publish_config=None) -> int:
            visto["url"] = publish_config.url
            visto["enabled"] = publish_config.enabled
            visto["token"] = bool(publish_config.token)
            return 0

        with (
            patch.dict(os.environ, self._publicacao(_LAB_PUBLISH_URL, "token-de-teste"), clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.availability.consultar_availability", return_value={"estado": "ok", "motivo": ""}),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True) as cdp,
            patch("canvas_remote.login_actions.execute", return_value=0) as login,
            patch("canvas_remote.collect_flow.run", coletar),
        ):
            self.assertEqual(main(["30"]), 0)
        cdp.assert_called()
        login.assert_called()
        self.assertEqual(visto["url"], _LAB_PUBLISH_URL)
        self.assertTrue(visto["enabled"])
        self.assertTrue(visto["token"])

    def test_producao_exata_e_laboratorio_seguem_autorizados(self) -> None:
        from canvas_remote.prova_sessao import _URL_PRODUCAO_PUBLICACAO, urls_de_publicacao_permitidas

        producao = "https://siaa-session-prod.6tqx2r.easypanel.host"
        self.assertEqual(_URL_PRODUCAO_PUBLICACAO, producao)
        self.assertEqual(urls_de_publicacao_permitidas(), (_LAB_PUBLISH_URL, producao))
        recusados = (
            "http://siaa-session-prod.6tqx2r.easypanel.host",
            producao + "/",
            producao + "/session",
            "https://siaa-session-prod.6tqx2r.easypanel.host.evil",
            "https://producao.example",
        )
        permitidas = urls_de_publicacao_permitidas()
        for url in recusados:
            self.assertNotIn(url, permitidas)

        visto: dict[str, object] = {}

        def coletar(_url: str, timeout_sec: float = 300, publish_config=None) -> int:
            visto["url"] = publish_config.url
            return 0

        with (
            patch.dict(os.environ, self._publicacao(producao, "token-de-teste"), clear=False),
            patch("login_password_store.has_stored_password", return_value=True),
            patch("protected_store.has_stored_secret", return_value=True),
            patch("canvas_remote.availability.consultar_availability", return_value={"estado": "ok", "motivo": ""}),
            patch("canvas_remote.prova_sessao.cdp_available", return_value=True),
            patch("canvas_remote.login_actions.execute", return_value=0),
            patch("canvas_remote.collect_flow.run", coletar),
        ):
            self.assertEqual(main(["30"]), 0)
        self.assertEqual(visto["url"], producao)

    def test_redirecionamento_nao_publica(self) -> None:
        from canvas_remote.session_publish import PublishConfig, publish_validated

        vistos: dict[str, object] = {}

        class _Redirecionamento:
            status_code = 302
            headers = {"Location": "https://outro.example"}
            text = ""

            def json(self):
                raise ValueError("redirect")

        def post(url, json, headers, timeout, verify, allow_redirects):
            vistos["url"] = url
            vistos["verify"] = verify
            vistos["redirects"] = allow_redirects
            return _Redirecionamento()

        resultado = publish_validated(
            {"academico": "JSESSIONID=ficticio"},
            config=PublishConfig(
                True,
                "https://siaa-session-prod.6tqx2r.easypanel.host",
                "token-de-teste",
            ),
            post=post,
        )
        self.assertFalse(vistos["redirects"])
        self.assertIs(vistos["verify"], True)
        self.assertEqual(
            vistos["url"],
            "https://siaa-session-prod.6tqx2r.easypanel.host/session/academico",
        )
        self.assertEqual(resultado[0].status, "falha")

    def test_outro_destino_nao_abre_o_navegador(self) -> None:
        destinos = (
            ("https://example.com", "token-de-teste", "1"),
            ("http://siaa-session-prod.6tqx2r.easypanel.host", "token-de-teste", "1"),
            ("http://banco-siaa-session-https-lab.6tqx2r.easypanel.host", "token-de-teste", "1"),
            (_LAB_PUBLISH_URL + "/", "token-de-teste", "1"),
            (_LAB_PUBLISH_URL, "", "1"),
            (_LAB_PUBLISH_URL, "token-de-teste", "2"),
        )
        for url, token, flag in destinos:
            with (
                patch.dict(os.environ, self._publicacao(url, token, flag), clear=False),
                patch("canvas_remote.prova_sessao.cdp_available") as cdp,
                patch("canvas_remote.login_actions.execute") as login,
                patch("login_password_store.has_stored_password", return_value=True),
                patch("protected_store.has_stored_secret", return_value=True),
            ):
                self.assertEqual(main(["30"]), 1, url)
            cdp.assert_not_called()
            login.assert_not_called()
