"""Espera limitada do canvas durante "conectando" (falha da renovação de 17/11 07:30).

Páginas e locators falsos, relógio simulado, sem navegador nem rede. Confere que releituras
do canvas não repetem Conectar, link direto, senha ou TOTP.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_AQUI = Path(__file__).resolve().parent
for _p in (str(_AQUI), str(_AQUI.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from playwright.sync_api import Error as PlaywrightError  # noqa: E402
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError  # noqa: E402

from canvas_remote import canvas_actions as ca  # noqa: E402
from canvas_remote import login_actions as la  # noqa: E402
from canvas_remote import renovador as rv  # noqa: E402
from canvas_remote import resource_connect as rc  # noqa: E402

GRANDE = {"x": 0, "y": 0, "width": 1918, "height": 838}


class Loc:
    """Um canvas: devolve caixa, None, ou levanta (sumiu/trocado) conforme o roteiro."""

    def __init__(self, roteiro):
        self.roteiro = roteiro
        self.timeouts = []

    def bounding_box(self, timeout=None):
        self.timeouts.append(timeout)
        acao = self.roteiro.pop(0) if self.roteiro else GRANDE
        if isinstance(acao, Exception):
            raise acao
        return acao


class Locs:
    def __init__(self, itens):
        self.itens = itens

    def count(self):
        return len(self.itens)

    def nth(self, i):
        return self.itens[i]


class PaginaCanvas:
    def __init__(self, itens):
        self._locs = Locs(itens)

    def locator(self, _sel):
        return self._locs


class CaixaCanvasTest(unittest.TestCase):
    def test_timeout_curto_e_canvas_substituido_vira_nao_pronto(self) -> None:
        loc = Loc([PlaywrightTimeoutError("Locator.bounding_box: Timeout 1500ms exceeded.")])
        self.assertFalse(ca.canvas_ready(PaginaCanvas([loc])))
        self.assertEqual(loc.timeouts, [ca.OBSERVACAO_CANVAS_MS])
        self.assertLessEqual(ca.OBSERVACAO_CANVAS_MS, 2000)

    def test_canvas_ausente_ou_oculto(self) -> None:
        self.assertFalse(ca.canvas_ready(PaginaCanvas([])))
        self.assertFalse(ca.canvas_ready(PaginaCanvas([Loc([None])])))
        self.assertEqual(ca.canvas_size(PaginaCanvas([Loc([None])])), "ausente")

    def test_canvas_pronto(self) -> None:
        self.assertTrue(ca.canvas_ready(PaginaCanvas([Loc([GRANDE])])))
        self.assertEqual(ca.canvas_size(PaginaCanvas([Loc([GRANDE])])), "1918x838")

    def test_outros_erros_nao_sao_engolidos(self) -> None:
        for erro in (PlaywrightError("Target page, context or browser has been closed"), RuntimeError("x")):
            with self.subTest(erro=type(erro).__name__):
                with self.assertRaises(type(erro)):
                    ca.canvas_ready(PaginaCanvas([Loc([erro])]))

    def test_canvas_size_e_refresh_com_canvas_substituido(self) -> None:
        sumiu = PlaywrightTimeoutError("Timeout exceeded.")
        self.assertEqual(ca.canvas_size(PaginaCanvas([Loc([sumiu])])), "ausente")
        loc = Loc([sumiu])
        with self.assertRaises(RuntimeError):  # "canvas remoto sem dimensao valida", tratado pelos chamadores
            ca.refresh(PaginaCanvas([loc]))
        self.assertEqual(loc.timeouts, [ca.CAPTURA_CANVAS_MS])
        self.assertLess(ca.CAPTURA_CANVAS_MS, 30000)

    def test_leituras_de_recurso_tem_teto_curto(self) -> None:
        fonte = Path(rc.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".bounding_box()", fonte)
        self.assertLessEqual(rc._OBSERVACAO_MS, 2000)


# ---------------------------------------------------------------------------
# settle_after_local: estado "acompanhar" (recurso conectando)
# ---------------------------------------------------------------------------

class Relogio:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Aba:
    """Aba do Windows App em sessão. Registra qualquer ação: nenhuma é esperada aqui."""

    url = "https://windows.cloud.microsoft/webclient/avd/recurso/sessao"

    def __init__(self, contexto):
        self.context = contexto
        self.acoes = []

    def bring_to_front(self):
        pass

    def goto(self, *a, **k):
        self.acoes.append("goto")

    def click(self, *a, **k):
        self.acoes.append("click")

    def fill(self, *a, **k):
        self.acoes.append("fill")

    def locator(self, *a, **k):
        self.acoes.append("locator")
        raise AssertionError("o laço não deve agir na página")


class Contexto:
    def __init__(self):
        self.pages = []


class SettleConectandoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.relogio = Relogio()
        self.ctx = Contexto()
        self.aba = Aba(self.ctx)
        self.ctx.pages = [self.aba]
        self.marcas = []
        self.prontos = []
        self.estado_recurso = "indefinida"
        self.leituras = 0

        def pronto(_pagina, *a, **k):
            self.leituras += 1
            return self.prontos.pop(0) if self.prontos else False

        self._patches = [
            patch.object(la.time, "monotonic", self.relogio.monotonic),
            patch.object(la.time, "sleep", self.relogio.sleep),
            patch.object(la, "page_layer", lambda url: "sessao_avd"),
            patch.object(ca, "canvas_ready", pronto),
            patch.object(ca, "canvas_size", lambda *_a, **_k: "ausente"),
            patch.object(rc, "follow_client", lambda *_a, **_k: "acompanhar"),
            patch.object(rc, "handoff_after_link", lambda *_a, **_k: "acompanhar"),
            patch.object(rc, "em_transicao_de_retorno", lambda *_a, **_k: False),
            patch.object(rc, "read_resource_snapshot", lambda *_a, **_k: type("S", (), {"connect_visible": False})()),
            patch.object(rc, "classify_resource", lambda _s: self.estado_recurso),
            patch.object(la, "_finish_local", self._nao_autenticar),
            patch.object(la, "_aba_de_recurso", lambda *_a, **_k: None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()

    def _nao_autenticar(self, *a, **k):
        raise AssertionError("releitura do canvas não pode repetir autenticação local")

    def settle(self, prazo_s: float):
        return la.settle_after_local(
            self.aba, "https://windows.cloud.microsoft/link", "conta@exemplo.test",
            self.relogio.t + prazo_s, self.marcas.append, link_opened=True, sinal=la.SinalLogin(),
        )

    def sem_acoes(self) -> None:
        self.assertEqual(self.aba.acoes, [])
        texto = " | ".join(self.marcas)
        for proibido in ("acao clicar conectar", "acao abrir link", "acao senha", "acao totp", "acao preencher"):
            self.assertNotIn(proibido, texto)

    def test_canvas_atrasado_segue_sem_repetir_acoes(self) -> None:
        self.prontos = [False, False, False, True]
        self.assertIs(self.settle(120), self.aba)
        self.assertTrue(any(m.startswith("observado canvas") for m in self.marcas))
        self.assertEqual(self.leituras, 4)
        self.sem_acoes()

    def test_canvas_ausente_ate_o_prazo_para_com_motivo_proprio(self) -> None:
        self.assertIsNone(self.settle(10))
        self.assertTrue(any(m.startswith("parado canvas nao ficou pronto") for m in self.marcas), self.marcas)
        self.assertFalse(any(m.startswith("parado tempo esgotado") for m in self.marcas))
        self.assertLessEqual(self.relogio.t, 1000.0 + 10 + 1)  # respeita o prazo global
        self.sem_acoes()

    def test_canvas_substituido_durante_a_leitura_nao_derruba(self) -> None:
        # canvas_ready real: o primeiro canvas some entre a contagem e a leitura.
        reais = [PaginaCanvas([Loc([PlaywrightTimeoutError("Timeout 1500ms exceeded.")])]),
                 PaginaCanvas([Loc([GRANDE])])]
        with patch.object(ca, "canvas_ready", lambda _pg, *a, **k: _canvas_ready_original(reais.pop(0))):
            self.assertIs(self.settle(60), self.aba)
        self.assertEqual(reais, [])
        self.sem_acoes()

    def test_prazo_esgotado_fora_da_espera_do_canvas_nao_diz_canvas(self) -> None:
        # Primeiro "conectando", depois o cliente some (aguardar) até o prazo: parada genérica.
        escolhas = ["acompanhar", "acompanhar"]
        with patch.object(rc, "follow_client", lambda *_a, **_k: escolhas.pop(0) if escolhas else "aguardar"), \
                patch.object(rc, "handoff_after_link", lambda escolha, *_a, **_k: escolha):
            self.assertIsNone(self.settle(10))
        self.assertTrue(any(m.startswith("parado tempo esgotado") for m in self.marcas), self.marcas)
        self.assertFalse(any(m.startswith("parado canvas nao ficou pronto") for m in self.marcas))
        self.sem_acoes()

    def test_cliente_desconectado_devolve_sem_agir(self) -> None:
        self.estado_recurso = "desconectado"
        self.assertIs(self.settle(60), self.aba)
        self.assertTrue(any(m.startswith("observado desconectado") for m in self.marcas), self.marcas)
        self.sem_acoes()


_canvas_ready_original = ca.canvas_ready


# ---------------------------------------------------------------------------
# Resultado para o painel
# ---------------------------------------------------------------------------

class ResultadoTest(unittest.TestCase):
    def test_canvas_indisponivel_distinto_de_credencial_recusada(self) -> None:
        linhas = ["t=1.2s login remoto", "t=7.8s observado conectando /avd canvas=ausente conectar=0",
                  "t=170.0s parado canvas nao ficou pronto /avd canvas=ausente conectar=0"]
        r = rv.resultado_da_prova(linhas, 1)
        self.assertEqual((r.estado, r.erro, r.credenciais_enviadas), ("falhou", "canvas_indisponivel", False))
        self.assertIn("canvas_indisponivel", rv.ERROS)
        recusa = rv.resultado_da_prova(["t=1.2s login remoto", "t=9s parado solicitacao negada"], 1)
        self.assertEqual(recusa.erro, "solicitacao_negada")  # classe do contrato #43 (antes: autenticacao_recusada)

    def test_excecao_nao_tratada_nao_vira_falha_de_login(self) -> None:
        linhas = ["t=1.2s login remoto", "Traceback (most recent call last):",
                  "playwright._impl._errors.TimeoutError: Locator.bounding_box: Timeout 30000ms exceeded."]
        r = rv.resultado_da_prova(linhas, 1)
        self.assertEqual((r.estado, r.erro), ("falhou", "saida_inesperada"))


if __name__ == "__main__":
    unittest.main()
