"""Limpeza da Rede com capturas reais do Edge 158 isolado (fixtures/rede_edge158_isolado) e Tesseract real.

Página de teste local, sem credenciais. Confere, nas capturas reais:
- o botão Limpar localizado ao lado da gravação (o clique nesse ponto esvaziou a lista no Edge);
- a lista vazia com evidência positiva (indicador lido) e o campo de filtro sem contar como linha;
- duas requisições → não vazia e tráfego concorrente; uma requisição nova → aceita;
- o fluxo `_gerar_consulta_nova` de ponta a ponta sobre as capturas, com um Limpar e um Buscar.
Não valida o Edge do RemoteApp do SIAA (versão, escala e texto podem diferir).
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View

_DIR = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_edge158_isolado"
FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
_CACHE: dict[str, View] = {}


def _vista(nome: str, capture_id: int = 1) -> View:
    if nome not in _CACHE:
        bgr = cv2.imread(str(_DIR / f"{nome}.png"))
        if bgr is None:
            raise FileNotFoundError(nome)
        h, w = bgr.shape[:2]
        _CACHE[nome] = View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)
    v = _CACHE[nome]
    return View(None, v.css_w, v.css_h, v.shot_w, v.shot_h, v.bgr, 0, 0, capture_id=capture_id)


class CapturasReaisTest(unittest.TestCase):
    def test_botao_limpar_ao_lado_da_gravacao(self) -> None:
        for nome in ("e1_vazia_filtrada", "e3_duas_requisicoes", "e5_nova_apos_limpar"):
            v = _vista(nome)
            ponto = cf._botao_limpar(v, cf._rede(v))
            self.assertIsNotNone(ponto, nome)
            self.assertAlmostEqual(ponto[0], 1388, delta=4, msg=nome)
            self.assertAlmostEqual(ponto[1], 128, delta=4, msg=nome)

    def test_lista_vazia_positiva_e_filtro_nao_conta_como_linha(self) -> None:
        for nome in ("e1_vazia_filtrada", "e4_apos_limpar"):
            leitura = cf._ler_lista(_vista(nome), FIN)
            self.assertEqual(leitura.modulo, (), nome)  # o filtro "consultaTesouraria.jsf" fica de fora
            self.assertEqual(cf.avaliar_lista_vazia(leitura), "vazia", nome)

    def test_sem_marcador_confirmado_a_mesma_captura_nao_e_vazia(self) -> None:
        leitura = cf._ler_lista(_vista("e4_apos_limpar"), FIN)
        self.assertEqual(cf.avaliar_lista_vazia(leitura, ("texto de outra versao",)), "sem_indicador")

    def test_duas_requisicoes_nao_e_vazia_e_e_trafego_concorrente(self) -> None:
        leitura = cf._ler_lista(_vista("e3_duas_requisicoes"), FIN)
        self.assertEqual(len(leitura.modulo), 2)
        self.assertEqual(cf.avaliar_lista_vazia(leitura), "nao_vazia")
        self.assertEqual(cf.avaliar_requisicao_unica(leitura), (None, "trafego_concorrente"))

    def test_uma_requisicao_nova_e_aceita_e_copiada(self) -> None:
        leitura = cf._ler_lista(_vista("e5_nova_apos_limpar"), FIN)
        self.assertEqual(cf.avaliar_lista_vazia(leitura), "nao_vazia")
        y, motivo = cf.avaliar_requisicao_unica(leitura)
        self.assertEqual(motivo, "ok")
        log = RunLog()
        alvo = cf._locate_list(_vista("e5_nova_apos_limpar", 5), FIN, log, cf.LinhaNova(y))
        self.assertAlmostEqual(alvo.shot_y, y, delta=1)
        with self.assertRaises(RuntimeError):  # duas linhas na captura da cópia: não clica
            cf._locate_list(_vista("e3_duas_requisicoes", 6), FIN, RunLog(), cf.LinhaNova(y))


class FluxoSobreCapturasTest(unittest.TestCase):
    """_gerar_consulta_nova com as capturas reais em sequência; cliques registrados, nada executado."""

    def rodar(self, sequencia):
        telas = iter(sequencia)
        ultima = {"v": None}
        cliques: list[tuple] = []

        def refresh(_page):
            try:
                ultima["v"] = _vista(next(telas), len(cliques) + 1)
            except StopIteration:
                pass
            return ultima["v"]

        relogio = {"t": 0.0}

        def agora():
            relogio["t"] += 1.0
            return relogio["t"]

        log = RunLog()
        with patch.object(cf, "refresh", side_effect=refresh), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append(("limpar", round(x), round(y)))), \
                patch.object(cf, "_click_button", side_effect=lambda *_a: cliques.append(("buscar",))), \
                patch.object(cf, "_pause"), patch.object(cf.time, "perf_counter", side_effect=agora):
            try:
                return cf._gerar_consulta_nova(SimpleNamespace(), FIN, log, deadline=None), "", cliques, log
            except RuntimeError as exc:
                return None, str(exc), cliques, log

    def test_limpa_confirma_vazia_busca_e_aceita_so_a_nova(self) -> None:
        nova, erro, cliques, log = self.rodar(
            ["e3_duas_requisicoes", "e4_apos_limpar", "e4_apos_limpar", "e4_apos_limpar",
             "e5_nova_apos_limpar", "e5_nova_apos_limpar"])
        self.assertEqual(erro, "")
        self.assertEqual(cliques[0][0], "limpar")
        self.assertAlmostEqual(cliques[0][1], 1388, delta=4)
        self.assertEqual([c[0] for c in cliques], ["limpar", "buscar"])
        self.assertTrue(any("linhas_antes=2 linhas_depois=1 resultado=ok" in d for d in log.diagnostics))

    def test_limpeza_que_nao_esvazia_para_sem_buscar(self) -> None:
        nova, erro, cliques, _ = self.rodar(["e3_duas_requisicoes"])
        self.assertEqual(erro, "requisicao nova sem evidencia limpeza malsucedida")
        self.assertEqual([c[0] for c in cliques], ["limpar"])

    def test_trafego_antes_do_buscar_para_sem_buscar(self) -> None:
        nova, erro, cliques, _ = self.rodar(
            ["e3_duas_requisicoes", "e4_apos_limpar", "e4_apos_limpar", "e5_nova_apos_limpar"])
        self.assertEqual(erro, "requisicao nova sem evidencia trafego antes do buscar")
        self.assertEqual([c[0] for c in cliques], ["limpar"])

    def test_duas_depois_do_buscar_param_sem_copia(self) -> None:
        nova, erro, cliques, _ = self.rodar(
            ["e3_duas_requisicoes", "e4_apos_limpar", "e4_apos_limpar", "e4_apos_limpar", "e3_duas_requisicoes"])
        self.assertEqual(erro, "requisicao nova sem evidencia trafego concorrente")


if __name__ == "__main__":
    unittest.main()
