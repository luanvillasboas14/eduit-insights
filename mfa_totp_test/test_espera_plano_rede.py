"""Espera pelo plano da Rede depois do F12 (08/12/2026, rn-86c582e9).

Fatos do log: DevTools fechado antes do F12 (``filtro localizado nenhum``); a espera saiu sem
"rede ausente" (aba ou painel visto) e a única decisão seguinte foi ``sem_menu`` → "menu da rede
ausente", 8,9 s na etapa, sem captura. Leitura posterior, sem clique: Rede selecionada e painel
pronto. Hipótese (não comprovada): o painel ainda renderizava na decisão.

Agora ``open_rede`` relê, sem nenhuma tecla, até um plano acionável (``ja_selecionada``,
``clicar_rotulo``, ``abrir_menu``) ou o limite (12 s, dentro do prazo global). Sem plano: para
como antes, com nota e recorte. Telas, OCR e cliques são simulados; sem navegador e sem SIAA.
"""

from __future__ import annotations

import time
import unittest
from contextlib import ExitStack, redirect_stdout
import io
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View


class _Linha:
    def __init__(self, text: str, x: float = 1700, y: float = 140) -> None:
        self.text = text
        self.center_x = x
        self.center_y = y
        self.box_left = x - 10
        self.box_right = x + 10
        self.box_top = y - 5
        self.box_bottom = y + 5

    def has_box(self) -> bool:
        return True


# Quadros: (linhas, aba Rede achada, painel da Rede aberto)
FECHADO = ([_Linha("consulta academica", 400, 230)], False, False)
ABA_SEM_PAINEL = ([_Linha("Rede x"), _Linha("Manter log")], True, False)  # o quadro de rn-86c582e9
BEM_VINDO = ([_Linha("Bem-vindo")], False, False)  # outra ferramenta, sem controle legível
ROTULO_REDE = ([_Linha("Bem-vindo"), _Linha("Rede", 1700, 136)], True, False)
PAINEL = ([_Linha("Rede"), _Linha("Tudo"), _Linha("Fetch/XHR"), _Linha("CSS"), _Linha("Nome")], True, True)


class _Tela:
    def __init__(self, quadros) -> None:
        self.quadros = list(quadros)
        self.i = -1
        self.teclas: list[str] = []
        self.cliques: list[tuple[float, float]] = []
        self.keyboard = self

    def press(self, tecla: str) -> None:
        self.teclas.append(tecla)

    def refresh(self, _page) -> View:
        self.i = min(self.i + 1, len(self.quadros) - 1)
        return View(None, 1919.0, 838.0, 1919, 838, None, 0, 0, capture_id=self.i)

    def atual(self):
        return self.quadros[max(self.i, 0)]


class _Base(unittest.TestCase):
    def abrir(self, quadros, *, deadline: float | None = None, espera: float = 1.5):
        tela = _Tela(quadros)
        self.tela = tela
        self.log = RunLog()
        self.gravados: list[str] = []
        saida = io.StringIO()
        with ExitStack() as st:
            st.enter_context(redirect_stdout(saida))
            st.enter_context(patch.object(cf, "refresh", side_effect=tela.refresh))
            st.enter_context(patch.object(cf, "read_region", side_effect=lambda *_a, **_k: tela.atual()[0]))
            st.enter_context(patch.object(cf, "_rede", side_effect=lambda _v: (_Linha("Rede") if tela.atual()[1] else None)))
            st.enter_context(patch.object(cf, "network_panel_open", side_effect=lambda _l: tela.atual()[2]))
            st.enter_context(patch.object(cf, "dismiss_edge_banners", return_value=None))
            st.enter_context(patch.object(cf, "_facts", return_value=None))
            st.enter_context(patch.object(cf, "tela_para_rede", return_value=None))
            st.enter_context(patch.object(cf, "_focus", return_value=None))
            st.enter_context(patch.object(cf, "_pause", side_effect=lambda s, d: (cf.ensure_deadline(d), time.sleep(min(s, 0.05)))))
            st.enter_context(patch.object(cf, "click_shot", side_effect=lambda _v, x, y, *a, **k: tela.cliques.append((x, y))))
            st.enter_context(patch.object(cf, "_recorte_devtools", return_value=None))
            st.enter_context(patch.object(cf, "_gravar_diagnostico", side_effect=lambda _l, _c, nome: self.gravados.append(nome)))
            st.enter_context(patch.object(cf, "_ensure_recording", side_effect=lambda _p, v, *a, **k: v))
            st.enter_context(patch.object(cf, "_apply_network_filter", return_value="filtrada"))
            st.enter_context(patch.object(cf, "ESPERA_PLANO_REDE_S", espera))
            inicio = time.perf_counter()
            try:
                self.resultado = cf.open_rede(tela, "consultaAcademico.jsf", self.log, deadline, modulo="academico")
                self.erro = None
            except RuntimeError as exc:
                self.resultado = None
                self.erro = exc
            self.duracao = time.perf_counter() - inicio
        self.saida = saida.getvalue()

    def espera(self) -> list[str]:
        return [d for d in self.log.diagnostics if d.startswith("rede_espera ")]


class AberturaLentaTest(_Base):
    def test_f12_uma_vez_e_espera_o_painel(self) -> None:
        # Antes: o 2º quadro (aba sem painel) já virava "menu da rede ausente".
        self.abrir([FECHADO, ABA_SEM_PAINEL, ABA_SEM_PAINEL, ABA_SEM_PAINEL, PAINEL])
        self.assertIsNone(self.erro)
        self.assertEqual(self.resultado, "filtrada")
        self.assertEqual(self.tela.teclas, ["F12"])
        self.assertEqual(len(self.espera()), 1)
        self.assertIn("inicial=sem_menu final=ja_selecionada", self.espera()[0])


class DevtoolsJaAbertoTest(_Base):
    def test_painel_aberto_sem_f12_e_sem_espera(self) -> None:
        self.abrir([PAINEL])
        self.assertIsNone(self.erro)
        self.assertEqual(self.tela.teclas, [])
        self.assertEqual(self.espera(), [])

    def test_aberto_em_outra_ferramenta_espera_sem_f12(self) -> None:
        self.abrir([BEM_VINDO, BEM_VINDO, ROTULO_REDE, PAINEL])
        self.assertIsNone(self.erro)
        self.assertEqual(self.tela.teclas, [])
        self.assertIn("inicial=sem_menu final=clicar_rotulo", self.espera()[0])


class RedeAindaNaoSelecionadaTest(_Base):
    def test_rotulo_aparece_e_e_clicado_uma_vez(self) -> None:
        self.abrir([FECHADO, ABA_SEM_PAINEL, ROTULO_REDE, PAINEL])
        self.assertIsNone(self.erro)
        self.assertEqual(self.tela.teclas, ["F12"])
        self.assertEqual(len(self.tela.cliques), 1)
        self.assertIn("final=clicar_rotulo", self.espera()[0])


class PainelNuncaApareceTest(_Base):
    def test_para_sem_repetir_f12_com_nota_e_recorte(self) -> None:
        self.abrir([FECHADO, ABA_SEM_PAINEL], espera=1.0)
        self.assertEqual(str(self.erro), "menu da rede ausente")
        self.assertEqual(self.tela.teclas, ["F12"])
        self.assertEqual(self.tela.cliques, [])
        self.assertIn("final=sem_menu", self.espera()[0])
        self.assertTrue(any(d.startswith("menu_da_rede_ausente ") for d in self.log.diagnostics))
        self.assertEqual(len(self.gravados), 1)
        self.assertGreaterEqual(self.duracao, 1.0)
        self.assertLess(self.duracao, 4.0)

    def test_espera_nao_passa_do_prazo_global(self) -> None:
        self.abrir([FECHADO, ABA_SEM_PAINEL], deadline=time.perf_counter() + 1.0, espera=60)
        self.assertIsNotNone(self.erro)
        self.assertEqual(self.tela.teclas, ["F12"])
        self.assertLess(self.duracao, 4.0)


class TelaRecusadaTest(_Base):
    def test_tela_desconhecida_continua_recusada(self) -> None:
        tela = _Tela([BEM_VINDO])
        with patch.object(cf, "dismiss_edge_banners", return_value=None), \
                patch.object(cf, "refresh", side_effect=tela.refresh), \
                patch.object(cf, "_facts", return_value=SimpleNamespace(identified=None, highlight=None)), \
                patch.object(cf, "tela_para_rede", return_value="tela desconhecida"), \
                redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "tela desconhecida"):
                cf.open_rede(tela, "consultaAcademico.jsf", RunLog(), None, modulo="academico")
        self.assertEqual(tela.teclas, [])


class FuncaoDeEsperaTest(unittest.TestCase):
    def test_nao_aperta_tecla_e_respeita_o_prazo(self) -> None:
        relogio = {"t": 0.0}
        planos = iter(["sem_menu", "fechado", "sem_menu", "abrir_menu"])
        plano, n = cf.aguardar_plano_rede(
            lambda: next(planos), dormir=lambda s: relogio.__setitem__("t", relogio["t"] + s),
            prazo=12, agora=lambda: relogio["t"],
        )
        self.assertEqual((plano, n), ("abrir_menu", 4))

    def test_prazo_zero_le_uma_vez(self) -> None:
        plano, n = cf.aguardar_plano_rede(lambda: "sem_menu", dormir=lambda s: None, prazo=0)
        self.assertEqual((plano, n), ("sem_menu", 1))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
