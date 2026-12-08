"""Recuperação limitada do aviso "Funcionalidade indisponível" (07/12/2026).

Fatos: no ciclo controlado de 07/12 (15:49) e na renovação manual ``rn-06c7b5cf`` (16:24), fechar
só a aba Consulta Acadêmica e reabrir pelo menu fez o Buscar voltar a gerar duas XHRs, a sonda dar
200 e a consulta autenticada funcionar, sem logoff, sem login e com o Financeiro intacto.

Regra: só diante de ``ModuloIndisponivel`` (aviso reconhecido na página, #63), uma única reabertura
por módulo e por execução, dentro do prazo da prova. Aviso de novo → para. Sessão expirada, falha da
Rede ou qualquer outra parada → nenhuma reabertura.

Captura: ``rede_linux/abas_consulta_academica_e_caf.png`` (real, só a linha das abas).
"""

from __future__ import annotations

import io
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View
from remoteapp_ocr import OcrLine

_FIX = cf.Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
# Origem do recorte na tela de 1919x838 (rótulo da aba em x 445–581, y 185–195).
_ORIGEM = (325, 173)


def _tela_com_abas() -> View:
    recorte = cv2.imread(str(_FIX / "abas_consulta_academica_e_caf.png"))
    assert recorte is not None
    bgr = np.full((838, 1919, 3), 255, dtype=np.uint8)
    x, y = _ORIGEM
    h, w = recorte.shape[:2]
    bgr[y:y + h, x:x + w] = recorte
    return View(None, 1919.0, 838.0, 1919, 838, bgr, 0, 0)


def _w(texto: str, x0: float, x1: float, y: float = 190) -> OcrLine:
    return OcrLine(texto, (x0 + x1) / 2, y, int(x1 - x0), 10, x0, y - 5, x1, y + 5)


class BotaoFecharTest(unittest.TestCase):
    ROTULO = _w("Consulta Académica *", 445, 581)

    def test_palavras_de_07_12(self) -> None:
        palavras = [_w("Consulta", 445, 495), _w("Académica", 499, 561), _w("*", 574, 581, 189)]
        self.assertEqual(cf.botao_fechar_da_aba(palavras, self.ROTULO), (577.5, 189))

    def test_x_letra(self) -> None:
        rotulo = _w("Consulta Alunos - Caf x", 627, 766)
        palavras = [_w("Consulta", 627, 673), _w("Alunos", 677, 713), _w("-", 717, 720),
                    _w("Caf", 724, 743), _w("x", 759, 766, 189)]
        self.assertEqual(cf.botao_fechar_da_aba(palavras, rotulo), (762.5, 189))

    def test_sem_simbolo_ou_dois_simbolos_nao_clica(self) -> None:
        base = [_w("Consulta", 445, 495), _w("Académica", 499, 561)]
        self.assertIsNone(cf.botao_fechar_da_aba(base, self.ROTULO))
        dois = base + [_w("*", 566, 571), _w("x", 576, 581)]
        self.assertIsNone(cf.botao_fechar_da_aba(dois, self.ROTULO))

    def test_simbolo_longe_ou_noutra_linha_nao_clica(self) -> None:
        base = [_w("Consulta", 445, 495), _w("Académica", 499, 561)]
        self.assertIsNone(cf.botao_fechar_da_aba(base + [_w("*", 600, 606)], self.ROTULO))
        self.assertIsNone(cf.botao_fechar_da_aba(base + [_w("*", 574, 581, 210)], self.ROTULO))


class CapturaRealTest(unittest.TestCase):
    """Tesseract real sobre a linha das abas de 07/12; só o clique é simulado."""

    def _fechar(self, spec, depois: View):
        cliques = []
        telas = [_tela_com_abas(), depois]
        with patch.object(cf, "refresh", side_effect=lambda _p: telas.pop(0)), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))), \
                patch.object(cf, "_pause"):
            try:
                cf._fechar_aba_modulo(None, spec, None)
                return cliques, None
            except RuntimeError as exc:
                return cliques, exc

    def test_fecha_a_aba_academica_no_x(self) -> None:
        sem_aba = View(None, 1919.0, 838.0, 1919, 838, np.full((838, 1919, 3), 255, np.uint8), 0, 0)
        cliques, exc = self._fechar(ACAD, sem_aba)
        self.assertIsNone(exc)
        self.assertEqual(len(cliques), 1)
        x, y = cliques[0]
        self.assertTrue(570 <= x <= 585 and 184 <= y <= 195, cliques)

    def test_fecha_a_aba_do_financeiro_no_x(self) -> None:
        sem_aba = View(None, 1919.0, 838.0, 1919, 838, np.full((838, 1919, 3), 255, np.uint8), 0, 0)
        cliques, exc = self._fechar(FIN, sem_aba)
        self.assertIsNone(exc)
        self.assertEqual(len(cliques), 1)
        x, y = cliques[0]
        self.assertTrue(755 <= x <= 770 and 184 <= y <= 195, cliques)

    def test_aba_que_continua_aberta_para(self) -> None:
        cliques, exc = self._fechar(ACAD, _tela_com_abas())
        self.assertEqual(len(cliques), 1)
        self.assertIsInstance(exc, cf.FlowStopped)
        self.assertIn("nao fechou", str(exc))


class _Fluxo(unittest.TestCase):
    SPEC = ACAD

    def rodar(self, buscas: list, *, fechar=None, restante: float = 400.0):
        """``buscas``: resultado de cada abertura+Buscar (exceção ou LinhaNova simulada)."""
        self.eventos: list[str] = []
        self.prazos: list[float] = []
        fila = list(buscas)

        def abrir_e_buscar(_page, spec, _log, deadline):
            assert spec is self.SPEC
            self.prazos.append(deadline)
            self.eventos.append("abrir_e_buscar")
            r = fila.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r

        def fechar_aba(_page, spec, deadline):
            assert spec is self.SPEC
            self.prazos.append(deadline)
            self.eventos.append("fechar_aba")
            if fechar is not None:
                raise fechar

        def copiar(_page, spec, log, _deadline, linha_nova=None):
            self.eventos.append("copia")
            log.held_cookie = "x"
            return {"modulo": spec["modulo"]}

        log = RunLog()
        saida = io.StringIO()
        from canvas_remote import login_actions, trava_executor

        def proibido(*_a, **_k):
            raise AssertionError("login, credencial ou trava durante a coleta")

        self.deadline = time.perf_counter() + restante
        with redirect_stdout(saida), patch.object(cf, "_abrir_e_buscar", abrir_e_buscar), \
                patch.object(cf, "_fechar_aba_modulo", fechar_aba), \
                patch.object(cf, "copy_request_bash", copiar), \
                patch.object(login_actions, "execute", proibido), \
                patch.object(trava_executor, "adquirir", proibido):
            try:
                cf._coletar_modulo(None, self.SPEC, log, self.deadline)
                self.erro = None
            except Exception as exc:  # noqa: BLE001
                self.erro = exc
        self.log = log
        self.saida = saida.getvalue()

    def resultados(self) -> list[str]:
        return [d.split("resultado=")[1] for d in self.log.diagnostics if d.startswith("recuperacao ")]


class FluxoTest(_Fluxo):
    INDISP = cf.ModuloIndisponivel("modulo indisponivel")

    def test_sem_aviso_nao_reabre(self) -> None:
        self.rodar(["linha"])
        self.assertIsNone(self.erro)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "copia"])
        self.assertEqual(self.resultados(), [])

    def test_aviso_reabre_uma_vez_e_copia(self) -> None:
        self.rodar([self.INDISP, "linha"])
        self.assertIsNone(self.erro)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "fechar_aba", "abrir_e_buscar", "copia"])
        self.assertEqual(self.resultados(), ["inicio", "requisicao_nova"])
        self.assertIn(f"aba {self.SPEC['modulo']} reaberta apos modulo indisponivel", self.log.recoveries)
        # Mesmo prazo total em todas as etapas: nada é reiniciado.
        self.assertEqual(set(self.prazos), {self.deadline})

    def test_aviso_persiste_para_sem_terceira_tentativa(self) -> None:
        self.rodar([self.INDISP, cf.ModuloIndisponivel("modulo indisponivel")])
        self.assertIsInstance(self.erro, cf.ModuloIndisponivel)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "fechar_aba", "abrir_e_buscar"])
        self.assertEqual(self.resultados(), ["inicio", "aviso_persistiu"])

    def test_aba_ambigua_para_como_modulo_indisponivel(self) -> None:
        self.rodar([self.INDISP], fechar=cf.FlowStopped("aba do modulo ambigua"))
        self.assertIsInstance(self.erro, cf.ModuloIndisponivel)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "fechar_aba"])
        self.assertEqual(self.resultados(), ["inicio", "aba_nao_fechada"])

    def test_aba_nao_fechada_para_como_modulo_indisponivel(self) -> None:
        self.rodar([self.INDISP], fechar=cf.FlowStopped("aba do modulo nao fechou"))
        self.assertIsInstance(self.erro, cf.ModuloIndisponivel)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "fechar_aba"])
        self.assertEqual(self.resultados(), ["inicio", "aba_nao_fechada"])

    def test_login_ao_fechar_e_sessao_expirada(self) -> None:
        self.rodar([self.INDISP], fechar=cf.SessionExpired("sessao expirada"))
        self.assertIsInstance(self.erro, cf.SessionExpired)
        self.assertEqual(self.eventos, ["abrir_e_buscar", "fechar_aba"])

    def test_sem_tempo_nao_reabre(self) -> None:
        self.rodar([self.INDISP], restante=cf.RESERVA_REABERTURA_S - 1)
        self.assertIsInstance(self.erro, cf.ModuloIndisponivel)
        self.assertEqual(self.eventos, ["abrir_e_buscar"])
        self.assertEqual(self.resultados(), ["sem_tempo"])

    def test_outras_paradas_nao_reabrem(self) -> None:
        for exc in (cf.SessionExpired("sessao expirada"), RuntimeError("rede limpa quantidade 1"),
                    cf.FlowStopped("menu")):
            with self.subTest(exc=type(exc).__name__):
                self.rodar([exc])
                self.assertIs(self.erro, exc)
                self.assertEqual(self.eventos, ["abrir_e_buscar"])
                self.assertEqual(self.resultados(), [])

    def test_saida_nao_tem_texto_da_tela(self) -> None:
        self.rodar([self.INDISP, cf.ModuloIndisponivel("modulo indisponivel")])
        for proibido in ("funcionalidade", "logoff", "siaa"):
            self.assertNotIn(proibido, self.saida.lower())


class FluxoFinanceiroTest(FluxoTest):
    """Os mesmos casos com o Financeiro (Consulta Alunos - Caf)."""

    SPEC = FIN


class FecharAbaTest(unittest.TestCase):
    """``_fechar_aba_modulo`` com leituras simuladas: nada é clicado na dúvida."""

    def _fechar(self, abas, palavras):
        cliques = []
        v = _tela_com_abas()
        with patch.object(cf, "refresh", return_value=v), patch.object(cf, "_raise_if_expired"), \
                patch.object(cf, "_module_tabs", return_value=abas), \
                patch.object(cf, "read_words", return_value=palavras), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))), \
                patch.object(cf, "_pause"):
            with self.assertRaises(cf.FlowStopped) as ctx:
                cf._fechar_aba_modulo(None, ACAD, None)
        return cliques, str(ctx.exception)

    def test_duas_abas_do_modulo_nao_clica(self) -> None:
        rotulo = BotaoFecharTest.ROTULO
        cliques, motivo = self._fechar([rotulo, _w("Consulta Académica *", 800, 936)], [])
        self.assertEqual((cliques, motivo), ([], "aba do modulo ambigua"))

    def test_sem_aba_nao_clica(self) -> None:
        self.assertEqual(self._fechar([], []), ([], "aba do modulo ausente"))

    def test_dois_simbolos_nao_clica(self) -> None:
        palavras = [_w("Consulta", 445, 495), _w("Académica", 499, 561), _w("*", 566, 571), _w("x", 576, 581)]
        self.assertEqual(self._fechar([BotaoFecharTest.ROTULO], palavras), ([], "fechar aba nao identificado"))

    def test_login_na_tela_ao_fechar(self) -> None:
        with patch.object(cf, "refresh", return_value=_tela_com_abas()), \
                patch.object(cf, "_raise_if_expired", side_effect=cf.SessionExpired("sessao expirada")), \
                patch.object(cf, "click_shot") as clique:
            with self.assertRaises(cf.SessionExpired):
                cf._fechar_aba_modulo(None, ACAD, None)
        clique.assert_not_called()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
