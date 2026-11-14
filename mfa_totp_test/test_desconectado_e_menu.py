"""Entrada com a sessão remota caída e fechamento do menu de contexto no cliente web do Linux."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import canvas_actions as ca
from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog
from canvas_remote.context_menu import foco_remoto

_LINK = "https://windows.cloud.microsoft/webclient/avd/aaaa/bbbb"
_CATALOGO = "https://windows.cloud.microsoft/"


class _Pagina:
    def __init__(self, url: str) -> None:
        self.url = url
        self.idas: list[str] = []

    def bring_to_front(self) -> None:
        pass

    def goto(self, url: str, **_k) -> None:
        self.idas.append(url)
        self.url = url


def _abrir(pagina: _Pagina, *, caida: bool, canvas: bool):
    navegador = SimpleNamespace(contexts=[SimpleNamespace(pages=[pagina])])
    pw = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=lambda _u: navegador), stop=lambda: None)
    with patch("playwright.sync_api.sync_playwright", return_value=SimpleNamespace(start=lambda: pw)), patch.object(
        ca, "_sessao_caida", return_value=caida
    ), patch.object(ca, "canvas_ready", return_value=canvas):
        return ca.open_direct_link("http://127.0.0.1:9222", _LINK)


class EntradaDesconectadaTest(unittest.TestCase):
    def test_sessao_caida_vai_ao_catalogo_e_abre_o_link_direto(self) -> None:
        pagina = _Pagina(_LINK)
        _pw, escolhida, aberto = _abrir(pagina, caida=True, canvas=True)
        self.assertIs(escolhida, pagina)
        self.assertEqual(pagina.idas, [_CATALOGO, _LINK])
        self.assertTrue(aberto)

    def test_sessao_viva_com_canvas_nao_navega(self) -> None:
        pagina = _Pagina(_LINK)
        _pw, _escolhida, aberto = _abrir(pagina, caida=False, canvas=True)
        self.assertEqual(pagina.idas, [])
        self.assertFalse(aberto)

    def test_nao_ha_clique_em_reconectar_no_codigo(self) -> None:
        import inspect

        fonte = inspect.getsource(ca.open_direct_link).lower()
        self.assertNotIn("click", fonte)
        self.assertNotIn("get_by_role", fonte)


_CAMPO_AVD = {"tag": "INPUT", "tipo": "text", "campo_do_cliente": True, "somente_leitura": True, "canvas_da_sessao": True}


class FocoRemotoTest(unittest.TestCase):
    def test_canvas_vale_nas_duas_plataformas(self) -> None:
        self.assertTrue(foco_remoto({"tag": "CANVAS"}, "win32"))
        self.assertTrue(foco_remoto("canvas", "linux"))

    def test_campo_do_cliente_avd_so_vale_fora_do_windows(self) -> None:
        self.assertTrue(foco_remoto(_CAMPO_AVD, "linux"))
        self.assertFalse(foco_remoto(_CAMPO_AVD, "win32"))

    def test_campo_de_texto_qualquer_nao_vale(self) -> None:
        for falta in ("campo_do_cliente", "somente_leitura", "canvas_da_sessao"):
            self.assertFalse(foco_remoto({**_CAMPO_AVD, falta: False}, "linux"), falta)
            self.assertFalse(foco_remoto({k: v for k, v in _CAMPO_AVD.items() if k != falta}, "linux"), falta)
        self.assertFalse(foco_remoto({"tag": "INPUT", "tipo": "text"}, "linux"))
        self.assertFalse(foco_remoto({**_CAMPO_AVD, "tipo": "password"}, "linux"))
        self.assertFalse(foco_remoto({**_CAMPO_AVD, "tag": "TEXTAREA"}, "linux"))
        self.assertFalse(foco_remoto({**_CAMPO_AVD, "canvas_da_sessao": "sim"}, "linux"))

    def test_outros_elementos_e_leituras_invalidas_nao_valem(self) -> None:
        for ativo in ({"tag": "BODY"}, {"tag": "BUTTON"}, {"tag": ""}, {}, None, ["INPUT", "text"], "INPUT"):
            self.assertFalse(foco_remoto(ativo, "linux"), ativo)

    def test_o_script_exige_o_par_campo_canvas_da_mesma_sessao(self) -> None:
        from canvas_remote.context_menu import JS_ELEMENTO_ATIVO

        self.assertIn("/^input_(.+)_primary$/", JS_ELEMENTO_ATIVO)
        self.assertIn("'canvas_' + m[1] + '_primary'", JS_ELEMENTO_ATIVO)
        self.assertIn("hasAttribute('readonly')", JS_ELEMENTO_ATIVO)
        self.assertNotIn(".value", JS_ELEMENTO_ATIVO)


class FecharMenuTest(unittest.TestCase):
    def _fechar(self, abertos: list[bool], *, ativo, devtools=None):
        """abertos[i]: menu lido como aberto na i-ésima captura."""
        teclas: list[str] = []
        focos: list[str] = []
        leitura = {"n": -1}
        devtools = devtools or [True] * len(abertos)

        def refresh(_page):
            leitura["n"] = min(leitura["n"] + 1, len(abertos) - 1)
            return SimpleNamespace(loc=SimpleNamespace(focus=lambda: focos.append("foco")))

        pagina = SimpleNamespace(
            evaluate=lambda _js: ativo,
            keyboard=SimpleNamespace(press=lambda tecla: teclas.append(tecla)),
        )
        with patch.object(cf, "refresh", side_effect=refresh), patch.object(cf, "_pause"), patch.object(
            cf, "_menu_lines", return_value=[]
        ), patch.object(cf, "cluster_menu", side_effect=lambda _l: [1] if abertos[leitura["n"]] else None), patch.object(
            cf, "_rede", side_effect=lambda _v: object() if devtools[leitura["n"]] else None
        ), patch.object(cf.sys, "platform", "linux"):
            try:
                cf._dismiss_menu(pagina, None)
                motivo = ""
            except cf.FlowStopped as exc:
                motivo = str(exc)
        return teclas, focos, motivo

    def test_submenu_e_menu_fecham_com_duas_teclas(self) -> None:
        teclas, _focos, motivo = self._fechar([True, True, False], ativo=_CAMPO_AVD)
        self.assertEqual((teclas, motivo), (["Escape", "Escape"], ""))

    def test_um_nivel_fecha_com_uma_tecla(self) -> None:
        teclas, _focos, motivo = self._fechar([True, False], ativo=_CAMPO_AVD)
        self.assertEqual((teclas, motivo), (["Escape"], ""))

    def test_menu_fechado_nao_recebe_tecla(self) -> None:
        teclas, _focos, motivo = self._fechar([False], ativo=_CAMPO_AVD)
        self.assertEqual((teclas, motivo), ([], ""))

    def test_menu_que_nao_fecha_para_em_duas_teclas(self) -> None:
        teclas, _focos, motivo = self._fechar([True, True, True, True], ativo=_CAMPO_AVD)
        self.assertEqual(teclas, ["Escape", "Escape"])
        self.assertEqual(motivo, "menu de contexto nao fechou")

    def test_devtools_fechado_depois_da_tecla_para_sem_segunda_tecla(self) -> None:
        teclas, _focos, motivo = self._fechar([True, False], ativo=_CAMPO_AVD, devtools=[True, False])
        self.assertEqual(teclas, ["Escape"])
        self.assertEqual(motivo, "devtools fechou ao dispensar o menu")

    def test_foco_nao_reconhecido_nao_envia_tecla(self) -> None:
        for ativo in ({"tag": "BODY"}, {"tag": "INPUT", "tipo": "text"}, {**_CAMPO_AVD, "canvas_da_sessao": False}):
            teclas, focos, motivo = self._fechar([True, True], ativo=ativo)
            self.assertEqual(teclas, [], ativo)
            self.assertEqual(focos, ["foco"])
            self.assertEqual(motivo, "foco do canvas nao confirmado")


class MenuAbertoNoInicioTest(unittest.TestCase):
    def _preparar(self, *, rede: bool, menu: bool):
        chamadas: list[str] = []
        vista = SimpleNamespace(shot_w=1919, shot_h=838, css_w=1918.0, css_h=838.0, bgr=None)
        log = RunLog()
        with patch.object(cf, "refresh", return_value=vista), patch.object(cf, "_raise_if_expired"), patch.object(
            cf, "_rede", return_value=object() if rede else None
        ), patch.object(cf, "_menu_lines", return_value=[]), patch.object(
            cf, "cluster_menu", return_value=[1] if menu else None
        ), patch.object(cf, "_dismiss_menu", side_effect=lambda *_a: chamadas.append("fechar")), patch.object(
            cf, "dismiss_edge_banners"
        ), patch.object(cf, "_menu", return_value=((0, 0, 1, 1), [])), patch.object(
            cf, "read_region", return_value=[]
        ):
            cf.prepare_start(None, log, None)
        return chamadas, log.recoveries

    def test_menu_aberto_com_devtools_e_fechado_no_inicio(self) -> None:
        chamadas, recuperacoes = self._preparar(rede=True, menu=True)
        self.assertEqual(chamadas, ["fechar"])
        self.assertIn("menu de contexto fechado no inicio", recuperacoes)

    def test_sem_devtools_ou_sem_menu_nada_e_fechado(self) -> None:
        self.assertEqual(self._preparar(rede=False, menu=True)[0], [])
        self.assertEqual(self._preparar(rede=True, menu=False)[0], [])


if __name__ == "__main__":
    unittest.main()
