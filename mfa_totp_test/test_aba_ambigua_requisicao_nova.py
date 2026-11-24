"""Aba do módulo ambígua (incidente de 24/11/2026): requisição nova em vez da linha já visível.

Sem navegador nem OCR real: capturas, leituras da lista e cliques simulados. Confere que
- com o destaque explícito do módulo o fluxo continua igual (atalho da linha já visível permitido);
- com a aba ambígua a linha já visível nunca é usada: um Buscar e exatamente uma linha 200 nova;
- a cópia mira só essa linha nova (nunca a primeira da lista);
- ambiguidade persistente para com diagnóstico sanitizado, sem cópia (logo, sem publicação).
A causa do 302 de 24/11 continua hipótese; estes testes cobrem só o comportamento novo.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog
from canvas_remote.screen_nav import ScreenFacts

FIN = next(m for m in cf._MODULES if m["modulo"] == "financeiro")
SENSIVEIS = ("JSESSIONID", "TS01", "cookie", "curl", "ViewState", "Bearer", "@")


def _view(i=1):
    return SimpleNamespace(shot_w=1919, shot_h=838, capture_id=i)


def _palavra(y, texto="consultaTesouraria.jsf"):
    return SimpleNamespace(text=texto, center_x=1420.0, center_y=float(y), box_left=1368.0, box_top=y - 6.0,
                           box_right=1510.0, box_bottom=y + 6.0)


class OrquestracaoTest(unittest.TestCase):
    """_coletar_modulo escolhe o caminho pela confirmação da aba."""

    def rodar(self, destaque):
        chamadas = []
        log = RunLog()
        fatos = ScreenFacts(True, "financeiro", destaque, None)
        with patch.object(cf, "open_consulta"), patch.object(cf, "open_rede"), \
                patch.object(cf, "_confirmar_modulo", return_value=fatos), \
                patch.object(cf, "_gerar_consulta_200", side_effect=lambda *a, **k: chamadas.append("atalho_ou_buscar")), \
                patch.object(cf, "_gerar_consulta_nova", side_effect=lambda *a, **k: chamadas.append("nova") or 350.0), \
                patch.object(cf, "copy_request_bash",
                             side_effect=lambda *a, linha_y=None, **k: chamadas.append(("copia", linha_y)) or {"http": "200"}):
            item, _ = cf._coletar_modulo(SimpleNamespace(), FIN, log, deadline=10 ** 12)
        return chamadas, item

    def test_financeiro_confirmado_segue_o_fluxo_atual(self) -> None:
        chamadas, item = self.rodar("financeiro")
        self.assertEqual(chamadas, ["atalho_ou_buscar", ("copia", None)])
        self.assertEqual(item["http"], "200")

    def test_aba_ambigua_usa_requisicao_nova_e_copia_so_ela(self) -> None:
        chamadas, _ = self.rodar(None)
        self.assertEqual(chamadas, ["nova", ("copia", 350.0)])


class RequisicaoNovaTest(unittest.TestCase):
    """_gerar_consulta_nova: um Buscar; só uma linha 200 numa posição nova."""

    def rodar(self, leituras, *, botao=True):
        cliques = []
        log = RunLog()
        seq = iter(leituras)
        ultima = {"v": leituras[-1]}

        def ler(_view, _spec):
            try:
                ultima["v"] = next(seq)
            except StopIteration:
                pass
            return ultima["v"]

        relogio = {"t": 0.0}

        def agora():
            relogio["t"] += 1.0
            return relogio["t"]

        with patch.object(cf, "refresh", side_effect=lambda _p: _view()), patch.object(cf, "_linhas_modulo", side_effect=ler), \
                patch.object(cf, "_button", return_value=object() if botao else None), \
                patch.object(cf, "_click_button", side_effect=lambda *a: cliques.append("buscar")), \
                patch.object(cf, "_pause"), patch.object(cf.time, "perf_counter", side_effect=agora):
            try:
                y = cf._gerar_consulta_nova(SimpleNamespace(), FIN, log, deadline=None)
                erro = ""
            except RuntimeError as exc:
                y, erro = None, str(exc)
        return y, erro, cliques, log

    def test_aba_ambigua_com_requisicao_antiga_ignora_a_antiga(self) -> None:
        # antes: uma linha 200 antiga (y=332); depois do Buscar: a antiga e uma nova (y=350)
        y, erro, cliques, log = self.rodar([([332.0], [332.0]), ([332.0, 350.0], [332.0, 350.0])])
        self.assertEqual((erro, y), ("", 350.0))
        self.assertEqual(cliques, ["buscar"])  # Buscar sempre, mesmo com 200 já visível
        self.assertNotIn("requisicao 200 ja visivel financeiro", log.recoveries)
        self.assertIn("requisicao nova financeiro", log.recoveries)

    def test_nova_requisicao_valida_com_lista_vazia(self) -> None:
        y, erro, cliques, _log = self.rodar([([], []), ([], []), ([332.0], [332.0])])
        self.assertEqual((erro, y, cliques), ("", 332.0, ["buscar"]))

    def test_linha_antiga_pendente_que_vira_200_nao_conta_como_nova(self) -> None:
        # a linha antiga (pendente antes) vira 200 na mesma posição: não é nova
        y, erro, _c, _l = self.rodar([([332.0], []), ([332.0], [332.0])])
        self.assertEqual(erro, "requisicao nova ausente")

    def test_ambiguidade_persistente_para_sem_copia_e_com_diagnostico_sanitizado(self) -> None:
        y, erro, cliques, log = self.rodar([([332.0], [332.0])])  # nada novo aparece
        self.assertEqual((erro, y, cliques), ("requisicao nova ausente", None, ["buscar"]))
        nota = [d for d in log.diagnostics if d.startswith("aba_ambigua")][-1]
        self.assertIn("modulo=financeiro caminho=requisicao_nova linhas_antes=1", nota)
        self.assertIn("novas_200=0", nota)
        for s in SENSIVEIS:
            self.assertNotIn(s, " ".join(log.diagnostics))

    def test_duas_linhas_novas_e_ambiguo_e_para(self) -> None:
        y, erro, _c, _l = self.rodar([([], []), ([332.0, 350.0], [332.0, 350.0])])
        self.assertEqual(erro, "requisicao nova ambigua")

    def test_lista_ilegivel_antes_do_clique_para_sem_clicar(self) -> None:
        y, erro, cliques, _l = self.rodar([None])
        self.assertEqual((erro, cliques), ("lista da rede ilegivel", []))

    def test_sem_botao_buscar_para(self) -> None:
        y, erro, cliques, _l = self.rodar([([], [])], botao=False)
        self.assertEqual((erro, cliques), ("buscar ausente", []))


class CopiaDaLinhaNovaTest(unittest.TestCase):
    """_locate_list com linha_y: só a linha nova; nunca a primeira da lista."""

    def localizar(self, linhas_200, linha_y):
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "request_words", return_value=[_palavra(y) for y in linhas_200]), \
                patch.object(cf, "list_target", side_effect=AssertionError("não pode cair na primeira linha")):
            try:
                alvo = cf._locate_list(_view(7), FIN, log, linha_y)
                erro = ""
            except RuntimeError as exc:
                alvo, erro = None, str(exc)
        return alvo, erro, log

    def test_copia_mira_a_linha_nova_e_nao_a_antiga(self) -> None:
        alvo, erro, log = self.localizar([332.0, 350.0], 350.0)
        self.assertEqual((erro, alvo.shot_y), ("", 350.0))
        self.assertTrue(any("linha linha_nova" in d for d in log.diagnostics))

    def test_linha_nova_sumiu_para_sem_clicar(self) -> None:
        alvo, erro, log = self.localizar([332.0], 350.0)
        self.assertEqual((erro, alvo), ("linha nova ausente", None))
        self.assertTrue(any("linha_nova=ausente" in d for d in log.diagnostics))

    def test_sem_linha_y_continua_o_comportamento_atual(self) -> None:
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "list_target", return_value=(_palavra(332.0), "tabela_200")), \
                patch.object(cf, "url_ocr_note", return_value="ocr_url painel_ausente"):
            alvo = cf._locate_list(_view(8), FIN, log)
        self.assertEqual(alvo.shot_y, 332.0)


class PainelHelpersTest(unittest.TestCase):
    """request_word continua devolvendo a primeira linha 200 (comportamento preservado)."""

    def test_request_word_e_a_primeira_de_request_words(self) -> None:
        from canvas_remote import network_panel as np_
        with patch.object(np_, "request_words", return_value=[_palavra(332.0), _palavra(350.0)]):
            self.assertEqual(np_.request_word([], object(), FIN["nome"]).center_y, 332.0)
        with patch.object(np_, "request_words", return_value=[]):
            self.assertIsNone(np_.request_word([], object(), FIN["nome"]))


if __name__ == "__main__":
    unittest.main()
