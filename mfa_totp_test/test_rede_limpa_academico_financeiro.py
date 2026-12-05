"""Rede limpa antes do Buscar no Acadêmico e no Financeiro (02 e 03/12/2026).

rn-0afbe92d e rn-abe8fc2b (02/12, Acadêmico): o DevTools da coleta anterior estava aberto, a lista já
tinha uma linha ``consultaAcademico.jsf`` 200, a coleta registrou "requisicao 200 ja visivel", não
clicou em Buscar, copiou essa linha e a sonda deu 302. O fluxo agora limpa a Rede, confirma a lista
vazia, clica Buscar uma vez e só copia uma linha nova (xhr 200), como Inscrições já fazia.

p60b-20261205 (05/12, Acadêmico): um único Buscar gera duas XHRs ``consultaAcademico.jsf`` 200; o nome
vem truncado e o cabeçalho "Tipo" não é lido. O Acadêmico aceita as duas (quantidade validada), escolhe
a primeira de cima e reconfere na cópia; o Financeiro, ainda não contado no SIAA real, aceita uma.

Capturas: ``rede_linux/rede_academico_duas_xhr_buscar.png`` (Edge do RemoteApp, real, e variantes com
uma e três linhas), ``rede_edge158_isolado`` (Edge 158 isolado, página local com XHR
``consultaTesouraria.jsf`` 200; PR #38) e ``rede_linux/rede_inscricoes_acumulada.png``. Tesseract real,
sem navegador, sem cookie. O fluxo é exercitado com telas reais e cliques simulados.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
ACAD = next(m for m in cf._MODULES if m["modulo"] == "academico")
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
INSC = cf._inscricoes.SPEC
_CACHE: dict[str, np.ndarray] = {}


_REAIS = {
    "acumulada": "rede_linux/rede_inscricoes_acumulada.png",
    # p60b-20261205: lista vazia confirmada e UM Buscar → duas XHRs consultaAcademico.jsf 200.
    "acad_duas": "rede_linux/rede_academico_duas_xhr_buscar.png",
}
# Linhas da captura real (y do centro) e faixa da lista, para as variantes derivadas.
_ACAD_Y = (360, 381)
_LISTA_X0 = 1450


def _bgr(nome: str) -> np.ndarray:
    if nome not in _CACHE:
        caminho = _FIX / _REAIS.get(nome, f"rede_edge158_isolado/{nome}.png")
        _CACHE[nome] = cv2.imread(str(caminho))
    return _CACHE[nome].copy()


def _view(bgr: np.ndarray, capture_id: int = 1) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


def _vista(nome: str, capture_id: int = 1) -> View:
    return _view(_bgr(nome), capture_id)


def _acad_uma() -> View:
    """Variante da captura real: só a primeira linha (a segunda apagada com o fundo da lista)."""
    bgr = _bgr("acad_duas")
    bgr[_ACAD_Y[1] - 9:_ACAD_Y[1] + 10, _LISTA_X0:1915] = 255
    return _view(bgr, 2)


def _acad_tres() -> View:
    """Variante da captura real: a segunda linha repetida logo abaixo (três linhas)."""
    bgr = _bgr("acad_duas")
    faixa = bgr[_ACAD_Y[1] - 10:_ACAD_Y[1] + 11, _LISTA_X0:1915].copy()
    bgr[_ACAD_Y[1] + 11:_ACAD_Y[1] + 32, _LISTA_X0:1915] = faixa
    return _view(bgr, 3)


def _leitura(modulo, ok_200=None, exato=None, tipo=None, ambiguo=()) -> rl.LeituraLista:
    modulo = tuple(modulo)
    return rl.LeituraLista(("x",), modulo, tuple(modulo if ok_200 is None else ok_200),
                           tuple(modulo if exato is None else exato),
                           tuple(modulo if tipo is None else tipo), tuple(ambiguo))


class CapturaRealAcademicoTest(unittest.TestCase):
    """Captura real do Edge do RemoteApp (p60b): nome truncado e cabeçalho "Tipo" não lido."""

    def test_duas_xhr_do_buscar_sao_aceitas_e_a_primeira_e_escolhida(self) -> None:
        leitura = rl.ler_lista(_vista("acad_duas"), ACAD)
        ys, motivo = rl.avaliar_requisicoes_buscar(leitura, ACAD)
        self.assertEqual(motivo, "ok")
        self.assertEqual(len(ys), 2)
        self.assertLess(abs(ys[0] - _ACAD_Y[0]), rl.TOL_LINHA)  # primeira de cima

    def test_tipo_lido_pela_posicao_so_no_buscar(self) -> None:
        from canvas_remote.network_panel import layout_of

        view = _vista("acad_duas")
        rede = cf._rede(view)
        panel = cf._panel_box(view, rede)
        lines, words = cf.read_ocr(view, panel, psm=6)
        layout = layout_of(panel, [*lines, *words])
        self.assertNotIn("tipo", layout.columns)  # o fato da captura real
        self.assertEqual({l.tipo for l in rl.linhas_da_lista(words, layout, tipo_sem_coluna=True)}, {"xhr"})
        # Inscrições (padrão) continua sem tipo quando a coluna não é lida.
        self.assertEqual({l.tipo for l in rl.linhas_da_lista(words, layout)}, {""})

    def test_uma_linha_no_academico_nao_e_o_comportamento_validado(self) -> None:
        ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(_acad_uma(), ACAD), ACAD)
        self.assertEqual((ys, motivo), ((), "quantidade_1"))

    def test_tres_linhas_sao_trafego_concorrente(self) -> None:
        leitura = rl.ler_lista(_acad_tres(), ACAD)
        self.assertEqual(len(leitura.modulo), 3)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, ACAD), ((), "trafego_concorrente"))

    def test_linhas_do_academico_nao_valem_para_o_financeiro(self) -> None:
        ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(_vista("acad_duas"), FIN), FIN)
        self.assertEqual((ys, motivo), ((), "trafego_concorrente"))  # 2 > 1 validada
        ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(_acad_uma(), FIN), FIN)
        self.assertEqual((ys, motivo), ((), "nome_nao_exato"))


class AmbiguidadesTest(unittest.TestCase):
    def test_uma_linha_valida_e_outra_sem_200_param(self) -> None:
        self.assertEqual(rl.avaliar_requisicoes_buscar(_leitura((360.0, 381.0), ok_200=(360.0,)), ACAD),
                         ((), "sem_200"))

    def test_tipo_diferente_de_xhr_para(self) -> None:
        self.assertEqual(rl.avaliar_requisicoes_buscar(_leitura((360.0, 381.0), tipo=(360.0,)), ACAD),
                         ((), "tipo_nao_xhr"))

    def test_nome_ambiguo_ou_de_outro_modulo_para(self) -> None:
        self.assertEqual(rl.avaliar_requisicoes_buscar(_leitura((360.0, 381.0), ambiguo=(381.0,)), ACAD),
                         ((), "nome_ambiguo"))
        self.assertEqual(rl.avaliar_requisicoes_buscar(_leitura((360.0, 381.0), exato=(360.0,)), ACAD),
                         ((), "nome_nao_exato"))

    def test_sem_linha_ou_ilegivel(self) -> None:
        self.assertEqual(rl.avaliar_requisicoes_buscar(_leitura(()), ACAD), ((), "sem_requisicao"))
        self.assertEqual(rl.avaliar_requisicoes_buscar(None, FIN), ((), "lista_ilegivel"))

    def test_escolha_independe_da_ordem_da_leitura(self) -> None:
        ys, motivo = rl.avaliar_requisicoes_buscar(_leitura((381.0, 360.0)), ACAD)
        self.assertEqual((ys, motivo), ((360.0, 381.0), "ok"))

    def test_nome_truncado_so_com_prefixo_inteiro(self) -> None:
        def linha(nome: str) -> rl.LinhaLida:
            return rl.LinhaLida(380.0, nome, True, False, 1480.0, False, "xhr")

        self.assertTrue(rl._nome_exato(linha("consultaacademico...."), ACAD))
        self.assertTrue(rl._nome_exato(linha("consultaacademico…"), ACAD))
        self.assertTrue(rl._nome_exato(linha("consultatesouraria..."), FIN))
        self.assertFalse(rl._nome_exato(linha("consultaacademico"), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultaacademicox...."), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultaacademico."), ACAD))
        self.assertFalse(rl._nome_exato(linha("wsvcon01...."), None))  # Inscrições não muda


class RegraPorModuloTest(unittest.TestCase):
    def test_buscar_do_financeiro_xhr_200_e_a_unica_linha_nova(self) -> None:
        ys, motivo = rl.avaliar_requisicoes_buscar(rl.ler_lista(_vista("e5_nova_apos_limpar"), FIN), FIN)
        self.assertEqual(motivo, "ok")
        self.assertEqual(len(ys), 1)

    def test_dois_buscar_sao_trafego_concorrente(self) -> None:
        """Financeiro: só 1 linha está validada; duas param (até serem verificadas no SIAA real)."""
        leitura = rl.ler_lista(_vista("e3_duas_requisicoes"), FIN)
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN), ((), "trafego_concorrente"))

    def test_regra_de_inscricoes_continua_documento(self) -> None:
        """A mesma linha xhr não vale para Inscrições (nome e tipo são de outro módulo)."""
        self.assertEqual(rl._regra(INSC)[1], "documento")
        y, motivo = rl.avaliar_requisicao_unica(rl.ler_lista(_vista("e5_nova_apos_limpar"), INSC))
        self.assertIsNone(y)
        self.assertNotEqual(motivo, "ok")

    def test_linha_documento_nao_vale_para_o_buscar(self) -> None:
        linha = rl.LinhaLida(380.0, "consultatesourariajsf", True, True, 1480.0, False, "documento")
        self.assertTrue(rl._nome_exato(linha, FIN))
        self.assertFalse(rl._tipo_ok(linha, FIN))
        leitura = rl.LeituraLista(("x",), (380.0,), (380.0,), (380.0,), ())
        self.assertEqual(rl.avaliar_requisicoes_buscar(leitura, FIN), ((), "tipo_nao_xhr"))

    def test_nome_exato_por_modulo(self) -> None:
        def linha(nome: str) -> rl.LinhaLida:
            return rl.LinhaLida(380.0, nome, True, False, 1480.0, False, "xhr")

        self.assertTrue(rl._nome_exato(linha("consultaacademico.jsf"), ACAD))
        self.assertTrue(rl._nome_exato(linha("consultaacademicojsf"), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultatesouraria.jsf"), ACAD))
        self.assertFalse(rl._nome_exato(linha("consultaacademico.jsf?x"), ACAD))
        self.assertTrue(rl._nome_exato(linha("wsvcon01.jsf")))  # sem spec: Inscrições, como antes


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pausa(self, s, _d=None) -> None:
        self.t += max(s, 0.0) or 0.01


class FluxoAcademicoTest(unittest.TestCase):
    """``_coletar_modulo`` do Acadêmico com a Rede já contendo uma linha 200 antiga."""

    def _coletar(self, telas: list[View], spec=ACAD):
        restantes = list(telas)

        def _proxima(_p):
            return restantes.pop(0) if len(restantes) > 1 else restantes[0]

        relogio = _Relogio()
        eventos: list[str] = []
        log = RunLog()

        def _clique_limpar(_v, x, y, **_k):
            eventos.append("limpar")

        def _clique_buscar(_v, _b):
            eventos.append("buscar")

        def _copiar(_page, _spec, _log, _deadline, linha_nova=None):
            eventos.append(f"copia linha_nova={'sim' if linha_nova is not None else 'nao'}")
            return {"cookie": "sim", "http": "200", "classe": "c", "autenticado": "sim"}

        with patch.object(cf, "open_consulta"), patch.object(cf, "_confirmar_modulo"), \
                patch.object(cf, "open_rede"), \
                patch.object(cf, "refresh", side_effect=_proxima), \
                patch.object(cf, "click_shot", side_effect=_clique_limpar), \
                patch.object(cf, "_button", return_value=object()), \
                patch.object(cf, "_click_button", side_effect=_clique_buscar), \
                patch.object(cf, "copy_request_bash", side_effect=_copiar), \
                patch.object(cf, "_gerar_consulta_200",
                             side_effect=AssertionError("atalho da linha ja visivel usado")), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio):
            try:
                cf._coletar_modulo(None, spec, log, None)
                resultado = "ok"
            except RuntimeError as exc:
                resultado = str(exc)
        return resultado, eventos, log

    def test_linha_antiga_e_limpa_antes_de_um_unico_buscar(self) -> None:
        """rn-0afbe92d: com a linha antiga na lista, primeiro Limpar, depois um Buscar, e a cópia só da
        linha nova. No código anterior a linha antiga era copiada sem Buscar."""
        vazia = _vista("e4_apos_limpar")
        nova = _vista("e5_nova_apos_limpar")
        telas = [_vista("e3_duas_requisicoes"), vazia, vazia, vazia, vazia, vazia, nova, nova]
        resultado, eventos, log = self._coletar(telas, FIN)
        self.assertEqual(resultado, "ok")
        self.assertEqual(eventos, ["limpar", "buscar", "copia linha_nova=sim"])
        self.assertFalse(any("ja visivel" in r for r in log.recoveries))
        self.assertIn("rede limpa financeiro", log.recoveries)

    def test_lista_que_nao_esvazia_para_sem_buscar_nem_copiar(self) -> None:
        antiga = _vista("e3_duas_requisicoes")
        resultado, eventos, _log = self._coletar([antiga] * 40, FIN)
        self.assertEqual(resultado, "rede limpa limpeza malsucedida")
        self.assertEqual(eventos, ["limpar"])

    def test_duas_linhas_depois_do_buscar_param_sem_copiar(self) -> None:
        vazia = _vista("e4_apos_limpar")
        resultado, eventos, _log = self._coletar(
            [_vista("e3_duas_requisicoes"), vazia, vazia, vazia, vazia, vazia, _vista("e3_duas_requisicoes")], FIN)
        self.assertEqual(resultado, "rede limpa trafego concorrente")
        self.assertEqual(eventos, ["limpar", "buscar"])

    def test_academico_usa_o_mesmo_caminho(self) -> None:
        """Mesma ordem no Acadêmico (a regra do nome e do tipo vem do módulo)."""
        chamadas: list[str] = []
        with patch.object(cf, "open_consulta"), patch.object(cf, "_confirmar_modulo"), \
                patch.object(cf, "open_rede"), \
                patch.object(rl, "limpar_rede", side_effect=lambda *a, **k: chamadas.append("limpar")), \
                patch.object(rl, "confirmar_vazia",
                             side_effect=lambda _p, _s, _l, momento, _d=None: chamadas.append(f"vazia {momento}")), \
                patch.object(cf, "refresh", return_value=_vista("e4_apos_limpar")), \
                patch.object(cf, "_button", return_value=object()), \
                patch.object(cf, "_click_button", side_effect=lambda *_a: chamadas.append("buscar")), \
                patch.object(rl, "aguardar_requisicao_nova",
                             side_effect=lambda _p, spec, *_a: chamadas.append(f"nova {spec['modulo']}") or rl.LinhaNova(380.0)), \
                patch.object(cf, "copy_request_bash",
                             side_effect=lambda *_a, linha_nova=None: chamadas.append(f"copia {linha_nova.y:.0f}") or {}), \
                patch.object(cf, "_gerar_consulta_200", side_effect=AssertionError("atalho usado")):
            cf._coletar_modulo(None, ACAD, RunLog(), None)
        self.assertEqual(chamadas, ["limpar", "vazia antes_do_buscar", "buscar", "nova academico", "copia 380"])


class _Gravados:
    def __init__(self) -> None:
        self.itens: list[tuple[str, int]] = []

    def __call__(self, _log, crop, nome) -> None:
        self.itens.append((nome, int(crop.shape[1])))


class BuscarComCapturaRealTest(unittest.TestCase):
    """``_aguardar_buscar`` e ``alvo_da_copia`` com a captura real do Acadêmico."""

    def _aguardar(self, telas: list[View], spec=ACAD):
        restantes = list(telas)
        relogio = _Relogio()
        gravados = _Gravados()

        def _proxima(_p):
            return restantes.pop(0) if len(restantes) > 1 else restantes[0]

        log = RunLog()
        with patch.object(cf, "refresh", side_effect=_proxima), patch.object(cf, "_pause", relogio.pausa), \
                patch.object(rl.time, "perf_counter", relogio), \
                patch.object(cf, "_gravar_diagnostico", side_effect=gravados):
            try:
                return rl.aguardar_requisicao_nova(None, spec, log, None), gravados, log
            except RuntimeError as exc:
                return str(exc), gravados, log

    def test_duas_linhas_estaveis_viram_a_primeira(self) -> None:
        linha, gravados, log = self._aguardar([_vista("acad_duas"), _vista("acad_duas")])
        self.assertIsInstance(linha, rl.LinhaNova)
        self.assertEqual(len(linha.posicoes), 2)
        self.assertLess(abs(linha.y - _ACAD_Y[0]), rl.TOL_LINHA)
        self.assertEqual(gravados.itens, [])
        self.assertTrue(any("escolhida=1_de_2" in d for d in log.diagnostics))

    def test_segunda_linha_chegando_depois_espera(self) -> None:
        """Uma linha primeiro (a segunda XHR ainda não chegou), depois as duas, estáveis."""
        linha, _g, _l = self._aguardar([_acad_uma(), _vista("acad_duas"), _vista("acad_duas")])
        self.assertIsInstance(linha, rl.LinhaNova)
        self.assertEqual(len(linha.posicoes), 2)

    def test_uma_linha_ate_o_prazo_para_com_recorte(self) -> None:
        resultado, gravados, _l = self._aguardar([_acad_uma()])
        self.assertEqual(resultado, "rede limpa quantidade 1")
        self.assertEqual(len(gravados.itens), 1)
        nome, largura = gravados.itens[0]
        self.assertTrue(nome.endswith("-academico-quantidade_1.png"), nome)
        self.assertLessEqual(largura, 1919 - 1446)  # só da coluna Nome em diante, sem a página

    def test_tres_linhas_param_na_hora_com_recorte(self) -> None:
        resultado, gravados, _l = self._aguardar([_acad_tres()])
        self.assertEqual(resultado, "rede limpa trafego concorrente")
        self.assertEqual([n for n, _ in gravados.itens], ["rede-captura-3-academico-trafego_concorrente.png"])

    def test_copia_reconfere_quantidade_posicoes_e_escolha(self) -> None:
        linha, _g, _l = self._aguardar([_vista("acad_duas"), _vista("acad_duas")])
        alvo = rl.alvo_da_copia(_vista("acad_duas", 9), ACAD, RunLog(), linha)
        self.assertLess(abs(alvo.shot_y - _ACAD_Y[0]), rl.TOL_LINHA)
        self.assertEqual(alvo.capture_id, 9)
        self.assertEqual(alvo.text, "consultaacademico....")
        gravados = _Gravados()
        with patch.object(cf, "_gravar_diagnostico", side_effect=gravados):
            with self.assertRaisesRegex(RuntimeError, "copia quantidade 1"):
                rl.alvo_da_copia(_acad_uma(), ACAD, RunLog(), linha)
            with self.assertRaisesRegex(RuntimeError, "copia trafego concorrente"):
                rl.alvo_da_copia(_acad_tres(), ACAD, RunLog(), linha)
            deslocada = rl.LinhaNova(linha.y + 40, tuple(y + 40 for y in linha.posicoes))
            with self.assertRaisesRegex(RuntimeError, "copia linha deslocada"):
                rl.alvo_da_copia(_vista("acad_duas"), ACAD, RunLog(), deslocada)
        self.assertEqual(len(gravados.itens), 3)

    def test_detalhes_da_requisicao_nunca_sao_gravados(self) -> None:
        self.assertTrue(rl.detalhes_visiveis(["cabecalhos", "x"]))
        self.assertTrue(rl.detalhes_visiveis(["cookie: a=b"]))
        self.assertFalse(rl.detalhes_visiveis(["consultaacademico....", "200", "xhr"]))


class RecorteDoFiltroTest(unittest.TestCase):
    def test_recorte_so_da_linha_do_campo(self) -> None:
        bgr = np.full((838, 1919, 3), 255, np.uint8)
        view = View(None, 1919.0, 838.0, 1919, 838, bgr, 0, 0, capture_id=7)

        class _Campo:
            box_left, box_top, box_right, box_bottom = 1488.0, 174.0, 1595.0, 186.0

        gravados = []
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((1344, 107, 1917, 834), [], 300.0, _Campo())), \
                patch.object(cf, "_gravar_diagnostico",
                             side_effect=lambda _l, crop, nome: gravados.append((crop.shape, nome))):
            cf._recorte_do_filtro(view, None, RunLog())
        # Começa 40 px antes do campo (não na borda do painel, que pode estar dentro da página).
        self.assertEqual(gravados, [((24, 1615 - 1448, 3), "rede-captura-7-filtro-recusado.png")])

    def test_sem_campo_nao_grava(self) -> None:
        bgr = np.full((838, 1919, 3), 255, np.uint8)
        view = View(None, 1919.0, 838.0, 1919, 838, bgr, 0, 0)
        with patch.object(cf, "_rede_ou_ancora", return_value=(object(), False)), \
                patch.object(cf, "_read_filter", return_value=((1344, 107, 1917, 834), [], None, None)), \
                patch.object(cf, "_gravar_diagnostico") as gravar:
            cf._recorte_do_filtro(view, None, RunLog())
        gravar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
