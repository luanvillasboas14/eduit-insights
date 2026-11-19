"""Espera da área de transferência depois do único clique em "cURL (bash)" (falha de 19/11/2026).

Sem navegador, sem rede e sem área de transferência real: OCR, cliques, pausas e
clipboard simulados. O conteúdo "copiado" é um marcador fictício, nunca um cURL real.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, ShotTarget
from remoteapp_ocr import OcrLine

_MARCADOR = "marcador-curl-ficticio-xyz"


def _linha(texto, x0, y0, x1):
    return OcrLine(texto, (x0 + x1) / 2, y0 + 6, x1 - x0, 13, x0, y0, x1, y0 + 13)


_MENU = [
    _linha("Limpar cache do navegador", 1462, 381, 1632),
    _linha("Cepia", 1462, 461, 1496),
    _linha("Bloquear solicitacoes", 1462, 509, 1590),
]
_SUBMENU = [_linha("Copiar como", 1088, 301, 1166), _linha("cURL", 1186, 301, 1216),
            _linha("bash", 1260, 301, 1288)]


class _Copia(unittest.TestCase):
    def copiar(self, leituras_clipboard, validar=None, deadline=None, estoura_na_pausa=None):
        """Roda copy_request_bash com o submenu já aberto e o clipboard dado (lista de leituras)."""
        self.pausas: list[float] = []
        self.cliques_bash: list[str] = []
        self.validados: list[str] = []
        self.lidas = 0
        area = list(leituras_clipboard)

        def ler_clipboard():
            self.lidas += 1
            if not area:
                raise AssertionError("leitura além do limite")
            return area.pop(0)

        def pausa(segundos, prazo):
            self.pausas.append(segundos)
            if estoura_na_pausa is not None and len(self.pausas) >= estoura_na_pausa:
                raise RuntimeError("tempo esgotado")  # o prazo global vence no meio da espera

        def validar_curl(raw, modulo, needles=()):
            self.validados.append(raw)
            if validar is not None:
                return validar(raw)
            return {"modulo": modulo, "cookie": "sim", "http": "200",
                    "classe": "provavel_vivo_200_jsf", "autenticado": "sim"}

        log = RunLog()
        spec = {"modulo": "academico", "needles": ()}
        with patch.object(cf, "refresh", return_value=object()), patch.object(cf, "_pause", side_effect=pausa), \
                patch.object(cf, "_locate_list", return_value=ShotTarget(1, (0, 0, 10, 10), 1439.0, 338.0, "x")), \
                patch.object(cf, "click_target"), patch.object(cf, "_menu_lines", return_value=_MENU + _SUBMENU), \
                patch.object(cf, "_click_bash", side_effect=lambda _v, alvo: self.cliques_bash.append(alvo.text)), \
                patch.object(cf, "clear_clipboard"), patch.object(cf, "read_clipboard", side_effect=ler_clipboard), \
                patch.object(cf, "validate_curl", side_effect=validar_curl), \
                patch("src.session_service.extract_cookie_header", return_value=""):
            try:
                item, motivo = cf.copy_request_bash(None, spec, log, deadline), ""
            except RuntimeError as exc:
                item, motivo = None, str(exc)
        self.log = log
        return item, motivo

    def pausas_apos_clique(self) -> list[float]:
        # a primeira pausa (0,45 s) é a do menu de contexto, antes do clique em bash
        return self.pausas[1:]


class EsperaDoClipboardTest(_Copia):
    def test_clipboard_atrasado_e_aceito_sem_novo_clique(self) -> None:
        item, motivo = self.copiar(["limpo", "limpo", "limpo", "", _MARCADOR])
        self.assertEqual(motivo, "")
        self.assertEqual(item["autenticado"], "sim")
        self.assertEqual(self.cliques_bash, ["bash"])  # um único clique
        self.assertEqual(self.validados, [_MARCADOR])  # validador chamado uma vez
        self.assertEqual(self.lidas, 5)  # leitura "antes" + 4 releituras
        self.assertTrue(any("clipboard atrasado academico leituras=4" in r for r in self.log.recoveries))

    def test_clipboard_imediato_le_uma_vez_sem_aviso(self) -> None:
        item, motivo = self.copiar(["limpo", _MARCADOR])
        self.assertEqual((motivo, self.lidas, self.cliques_bash), ("", 2, ["bash"]))
        self.assertEqual(self.pausas_apos_clique(), [0.7])
        self.assertFalse(any("clipboard atrasado" in r for r in self.log.recoveries))

    def test_clipboard_que_nunca_chega_para_em_3s_sem_novo_clique(self) -> None:
        item, motivo = self.copiar(["limpo"] * 7)
        self.assertIsNone(item)
        self.assertEqual(motivo, "clipboard nao mudou")
        self.assertEqual(self.cliques_bash, ["bash"])
        self.assertEqual(self.lidas, 1 + len(cf._ESPERAS_CLIPBOARD))
        self.assertAlmostEqual(sum(self.pausas_apos_clique()), 3.0)
        self.assertEqual(self.validados, [])

    def test_conteudo_igual_ao_anterior_nao_conta_como_copia(self) -> None:
        _item, motivo = self.copiar(["antigo"] + ["antigo"] * 6)
        self.assertEqual(motivo, "clipboard nao mudou")

    def test_so_o_validador_existente_aceita_o_conteudo(self) -> None:
        recusa = {"modulo": "academico", "cookie": "nao", "http": "-", "classe": "nao_e_curl", "autenticado": "nao"}
        item, motivo = self.copiar(["limpo", "limpo", "texto qualquer"], validar=lambda _raw: recusa)
        self.assertEqual(motivo, "")
        self.assertEqual(item, recusa)  # o veredito do validador volta como antes (sem aceitar)
        self.assertEqual(self.validados, ["texto qualquer"])

    def test_prazo_global_interrompe_a_espera(self) -> None:
        # pausa 1 = menu; 2 e 3 = releituras; o prazo vence na 4a pausa
        _item, motivo = self.copiar(["limpo"] * 7, estoura_na_pausa=4)
        self.assertEqual(motivo, "tempo esgotado")
        self.assertEqual(self.cliques_bash, ["bash"])  # um clique, sem repetir
        self.assertEqual(self.lidas, 3)  # "antes" + 2 releituras, nada além do prazo
        self.assertEqual(self.validados, [])

    def test_registros_nao_levam_o_conteudo(self) -> None:
        self.copiar(["limpo", "limpo", _MARCADOR])
        texto = repr(self.log.recoveries) + repr(self.log.diagnostics)
        self.assertNotIn(_MARCADOR, texto)


class LeituraComTetoTest(unittest.TestCase):
    def test_leitura_travada_vira_vazia_com_teto(self) -> None:
        import subprocess

        from canvas_remote import canvas_actions as ca

        vistos = {}

        def travada(comando, **kw):
            vistos.update(kw)
            raise subprocess.TimeoutExpired(comando, kw.get("timeout"))

        with patch.object(ca.subprocess, "check_output", side_effect=travada), patch.object(ca.sys, "platform", "linux"):
            self.assertEqual(ca.read_clipboard(), "")
        self.assertEqual(vistos["timeout"], ca.LEITURA_CLIPBOARD_PADRAO_S)
        self.assertLessEqual(ca.LEITURA_CLIPBOARD_PADRAO_S, 3.0)


class LimitesTest(unittest.TestCase):
    def test_espera_total_e_leituras_limitadas(self) -> None:
        self.assertAlmostEqual(sum(cf._ESPERAS_CLIPBOARD), 3.0)
        self.assertLessEqual(len(cf._ESPERAS_CLIPBOARD), 8)
        self.assertEqual(cf._ESPERAS_CLIPBOARD[0], 0.7)  # a primeira leitura continua como antes


if __name__ == "__main__":
    unittest.main()
