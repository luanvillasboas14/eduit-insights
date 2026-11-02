"""Orquestração da prova com o Chrome fechado. Não abre o navegador."""

from __future__ import annotations

import inspect
import unittest

from canvas_remote.prova_sessao import cdp_available, ensure_browser, run_proof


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
        from canvas_remote.prova_sessao import main

        self.assertIn("_apply_network_filter", inspect.getsource(open_rede))
        self.assertIn("collect_run", inspect.getsource(main))
