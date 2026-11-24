"""Aba do módulo ambígua (incidente de 24/11/2026): requisição nova em vez da linha já visível.

Sem navegador nem OCR real: capturas, leituras da lista e cliques simulados. Confere que
- com o destaque explícito do módulo o fluxo continua igual (atalho da linha já visível permitido);
- com a aba ambígua (inclusive fatos ausentes) a linha já visível nunca é usada: um Buscar e uma linha
  200 nova com evidência suficiente (antigas no lugar, uma a mais, abaixo das antigas, em duas capturas);
- rolagem, reordenação e OCR instável não fazem uma linha antiga parecer nova: parada sem cópia;
- na captura da cópia a lista é reconferida e só a linha nova do módulo com 200 é clicada.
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
A, B, C = 332.0, 350.0, 368.0  # posições de linhas consecutivas na lista
VELHA, NOVA_SIG, OUTRA = "200 fetch 45ms", "200 fetch 61ms", "200 fetch 38ms"  # assinaturas (outras colunas)


def L(*linhas, ok=None):
    """Leitura da lista: linhas (y, assinatura) e as posições com 200 (padrão: todas)."""
    todas = [(y, s) for y, s in linhas]
    return todas, (list(ok) if ok is not None else [y for y, _s in todas])


def _view(i=1):
    return SimpleNamespace(shot_w=1919, shot_h=838, capture_id=i)


def _palavra(y, texto="consultaTesouraria.jsf"):
    return SimpleNamespace(text=texto, center_x=1420.0, center_y=float(y), box_left=1368.0, box_top=y - 6.0,
                           box_right=1510.0, box_bottom=y + 6.0)


class OrquestracaoTest(unittest.TestCase):
    """_coletar_modulo escolhe o caminho pela confirmação da aba."""

    def rodar(self, fatos):
        chamadas = []
        nova = cf.LinhaNova(B, ((A, VELHA),))
        with patch.object(cf, "open_consulta"), patch.object(cf, "open_rede"), \
                patch.object(cf, "_confirmar_modulo", return_value=fatos), \
                patch.object(cf, "_gerar_consulta_200", side_effect=lambda *a, **k: chamadas.append("atalho_ou_buscar")), \
                patch.object(cf, "_gerar_consulta_nova", side_effect=lambda *a, **k: chamadas.append("nova") or nova), \
                patch.object(cf, "copy_request_bash",
                             side_effect=lambda *a, linha_nova=None, **k: chamadas.append(("copia", linha_nova)) or {"http": "200"}):
            item, _ = cf._coletar_modulo(SimpleNamespace(), FIN, RunLog(), deadline=10 ** 12)
        return chamadas, item, nova

    def test_financeiro_confirmado_segue_o_fluxo_atual(self) -> None:
        chamadas, item, _ = self.rodar(ScreenFacts(True, "financeiro", "financeiro", None))
        self.assertEqual(chamadas, ["atalho_ou_buscar", ("copia", None)])

    def test_aba_ambigua_usa_requisicao_nova_e_copia_so_ela(self) -> None:
        chamadas, _, nova = self.rodar(ScreenFacts(True, "financeiro", None, None))
        self.assertEqual(chamadas, ["nova", ("copia", nova)])

    def test_fatos_ausentes_contam_como_ambiguos(self) -> None:
        # Em produção _confirmar_modulo sempre devolve fatos ou levanta; ausência é tratada como ambígua.
        chamadas, _, nova = self.rodar(None)
        self.assertEqual(chamadas, ["nova", ("copia", nova)])


class ConfirmarModuloTest(unittest.TestCase):
    """_confirmar_modulo real: devolve os fatos ou levanta (nunca None)."""

    def test_devolve_fatos_quando_confirmado_e_levanta_quando_contradiz(self) -> None:
        ok = ScreenFacts(True, "financeiro", None, None)
        with patch.object(cf, "refresh", return_value=_view()), patch.object(cf, "_facts", return_value=ok):
            self.assertIs(cf._confirmar_modulo(SimpleNamespace(), "financeiro"), ok)
        ruim = ScreenFacts(True, "financeiro", "academico", None)
        with patch.object(cf, "refresh", return_value=_view()), patch.object(cf, "_facts", return_value=ruim), \
                patch.object(cf, "_refuse_screen", side_effect=RuntimeError("destaque divergente")):
            with self.assertRaises(RuntimeError):
                cf._confirmar_modulo(SimpleNamespace(), "financeiro")


class AvaliarLinhaNovaTest(unittest.TestCase):
    """Regra pura: antigas no lugar e com a mesma assinatura, uma a mais, a nova com 200 e abaixo."""

    ANT = ((A, VELHA),)

    def test_nova_abaixo_das_antigas(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, VELHA), (B, NOVA_SIG))), (B, "ok"))

    def test_lista_vazia_e_nova_valida(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova((), L((A, NOVA_SIG))), (A, "ok"))

    def test_rolagem_desloca_as_antigas(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((B, VELHA), (C, NOVA_SIG))), (None, "antigas_deslocadas"))

    def test_rolagem_sem_nova_nao_parece_nova(self) -> None:
        # só a antiga, deslocada uma linha: a regra anterior (só posição) a aceitaria como nova
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((B, VELHA))), (None, "antigas_deslocadas"))

    def test_reordenacao_mais_nova_no_topo_e_detectada_pela_assinatura(self) -> None:
        # nova entrou em A (topo) e a antiga desceu para B: por posição seria igual a "nova em B"
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, NOVA_SIG), (B, VELHA))), (None, "antiga_trocada"))

    def test_reordenacao_com_duas_antigas(self) -> None:
        ant = ((A, VELHA), (B, OUTRA))
        self.assertEqual(cf.avaliar_linha_nova(ant, L((A, NOVA_SIG), (B, VELHA), (C, OUTRA))), (None, "antiga_trocada"))

    def test_ocr_leu_diferente_a_assinatura_da_antiga_para(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, "200 fetch 4Sms"), (B, NOVA_SIG))), (None, "antiga_trocada"))

    def test_ocr_perdeu_uma_antiga_depois(self) -> None:
        ant = ((A, VELHA), (B, OUTRA))
        self.assertEqual(cf.avaliar_linha_nova(ant, L((A, VELHA), (C, NOVA_SIG))), (None, "antigas_deslocadas"))

    def test_linha_a_mais_sem_200(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, VELHA), (B, "pendente"), ok=[A])), (None, "sem_200_nova"))

    def test_duas_a_mais(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, VELHA), (B, NOVA_SIG), (C, OUTRA))),
                         (None, "total_inesperado"))

    def test_nenhuma_a_mais(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, VELHA))), (None, "sem_linha_nova"))

    def test_ilegivel(self) -> None:
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, None), (None, "lista_ilegivel"))

    def test_limite_conhecido_assinatura_identica_nao_e_detectavel(self) -> None:
        # Limitação documentada: nova no topo com assinatura idêntica à antiga (mesmo tamanho e tempo)
        # é indistinguível por OCR; a sonda (validate_curl + probe) continua impedindo publicar cookie
        # que não responde 200 autenticado.
        self.assertEqual(cf.avaliar_linha_nova(self.ANT, L((A, VELHA), (B, VELHA))), (B, "ok"))


class RequisicaoNovaTest(unittest.TestCase):
    """_gerar_consulta_nova: duas leituras iguais antes; a mesma nova em duas capturas depois."""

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
                nova = cf._gerar_consulta_nova(SimpleNamespace(), FIN, log, deadline=None)
                erro = ""
            except RuntimeError as exc:
                nova, erro = None, str(exc)
        return nova, erro, cliques, log

    def test_aba_ambigua_com_requisicao_antiga_ignora_a_antiga(self) -> None:
        antes, depois = L((A, VELHA)), L((A, VELHA), (B, NOVA_SIG))
        nova, erro, cliques, log = self.rodar([antes, antes, depois, depois])
        self.assertEqual((erro, nova), ("", cf.LinhaNova(B, ((A, VELHA),))))
        self.assertEqual(cliques, ["buscar"])  # Buscar sempre, mesmo com 200 já visível
        self.assertNotIn("requisicao 200 ja visivel financeiro", log.recoveries)

    def test_nova_requisicao_valida_com_lista_vazia(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(), L(), L(), L((A, NOVA_SIG)), L((A, NOVA_SIG))])
        self.assertEqual((erro, nova.y, cliques), ("", A, ["buscar"]))

    def test_nova_vista_uma_vez_so_nao_basta(self) -> None:
        # OCR mostra a nova numa captura e depois ela some: sem duas capturas iguais, sem evidência
        nova, erro, _c, _l = self.rodar([L((A, VELHA)), L((A, VELHA)), L((A, VELHA), (B, NOVA_SIG)), L((A, VELHA))])
        self.assertTrue(erro.startswith("requisicao nova sem evidencia"), erro)

    def test_lista_instavel_antes_do_clique_para_sem_clicar(self) -> None:
        # OCR perdeu a linha antiga numa das leituras de antes: não clica
        nova, erro, cliques, log = self.rodar([L(), L((A, VELHA))])
        self.assertEqual((erro, cliques), ("lista da rede instavel", []))
        self.assertTrue(any("lista_antes=instavel" in d for d in log.diagnostics))

    def test_reordenacao_depois_do_clique_para_sem_copia(self) -> None:
        antes = L((A, VELHA))
        nova, erro, cliques, _l = self.rodar([antes, antes, L((A, NOVA_SIG), (B, VELHA))])
        self.assertEqual(erro, "requisicao nova sem evidencia antiga trocada")

    def test_rolagem_depois_do_clique_para_sem_copia(self) -> None:
        nova, erro, cliques, log = self.rodar([L((A, VELHA)), L((A, VELHA)), L((B, VELHA), (C, NOVA_SIG))])
        self.assertEqual(erro, "requisicao nova sem evidencia antigas deslocadas")
        self.assertEqual(cliques, ["buscar"])

    def test_ambiguidade_persistente_para_com_diagnostico_sanitizado(self) -> None:
        nova, erro, cliques, log = self.rodar([L((A, VELHA))])  # nada novo aparece
        self.assertEqual((erro, nova, cliques), ("requisicao nova sem evidencia sem linha nova", None, ["buscar"]))
        nota = [d for d in log.diagnostics if d.startswith("aba_ambigua")][-1]
        self.assertIn("modulo=financeiro caminho=requisicao_nova linhas_antes=1 linhas_depois=1 resultado=sem_linha_nova", nota)
        for s in SENSIVEIS:
            self.assertNotIn(s, " ".join(log.diagnostics))

    def test_lista_ilegivel_antes_do_clique_para_sem_clicar(self) -> None:
        nova, erro, cliques, _l = self.rodar([None])
        self.assertEqual((erro, cliques), ("lista da rede ilegivel", []))

    def test_sem_botao_buscar_para(self) -> None:
        nova, erro, cliques, _l = self.rodar([L()], botao=False)
        self.assertEqual((erro, cliques), ("buscar ausente", []))


class CopiaDaLinhaNovaTest(unittest.TestCase):
    """_locate_list com linha_nova: reconfere a lista na captura da cópia; só a linha nova 200."""

    def localizar(self, todas, ok_200, nova, sig=None):
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "module_rows", return_value=[_palavra(y) for y in todas]), \
                patch.object(cf, "row_signature", side_effect=lambda _w, _l, y, _t: (sig or {}).get(y, VELHA if y == A else NOVA_SIG)), \
                patch.object(cf, "request_words", return_value=[_palavra(y) for y in ok_200]), \
                patch.object(cf, "list_target", side_effect=AssertionError("não pode cair na primeira linha")):
            try:
                alvo = cf._locate_list(_view(7), FIN, log, nova)
                erro = ""
            except RuntimeError as exc:
                alvo, erro = None, str(exc)
        return alvo, erro, log

    def test_copia_mira_a_linha_nova_e_nao_a_antiga(self) -> None:
        alvo, erro, log = self.localizar([A, B], [A, B], cf.LinhaNova(B, ((A, VELHA),)))
        self.assertEqual((erro, alvo.shot_y), ("", B))
        self.assertTrue(any("linha linha_nova" in d for d in log.diagnostics))

    def test_rolou_entre_a_busca_e_a_copia_para_sem_clicar(self) -> None:
        alvo, erro, log = self.localizar([B, C], [B, C], cf.LinhaNova(B, ((A, VELHA),)))
        self.assertEqual((alvo, erro), (None, "linha nova ausente antigas deslocadas"))

    def test_reordenou_entre_a_busca_e_a_copia_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([A, B], [A, B], cf.LinhaNova(B, ((A, VELHA),)), sig={A: NOVA_SIG, B: VELHA})
        self.assertEqual((alvo, erro), (None, "linha nova ausente antiga trocada"))

    def test_linha_nova_perdeu_o_200_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([A, B], [A], cf.LinhaNova(B, ((A, VELHA),)))
        self.assertEqual((alvo, erro), (None, "linha nova ausente sem 200 nova"))

    def test_linha_nova_em_outra_posicao_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([A, C], [A, C], cf.LinhaNova(B, ((A, VELHA),)))
        self.assertEqual((alvo, erro), (None, "linha nova ausente linha deslocada"))

    def test_linha_de_outro_modulo_nao_conta(self) -> None:
        # module_rows/request_words já filtram pelo nome do módulo: outra requisição não entra na contagem
        alvo, erro, _ = self.localizar([A], [A], cf.LinhaNova(B, ((A, VELHA),)))
        self.assertEqual((alvo, erro), (None, "linha nova ausente sem linha nova"))

    def test_sem_linha_nova_continua_o_comportamento_atual(self) -> None:
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "list_target", return_value=(_palavra(A), "tabela_200")), \
                patch.object(cf, "url_ocr_note", return_value="ocr_url painel_ausente"):
            alvo = cf._locate_list(_view(8), FIN, log)
        self.assertEqual(alvo.shot_y, A)


class AssinaturaRealTest(unittest.TestCase):
    """row_signature real: outras colunas da mesma linha, sem a coluna Nome."""

    def test_assinatura_da_linha(self) -> None:
        from canvas_remote import network_panel as np_
        from remoteapp_ocr import OcrLine

        def w(t, x, y):
            return OcrLine(t, float(x), float(y), 1919, 838, x - 10.0, y - 5.0, x + 10.0, y + 5.0)

        layout = np_.NetworkLayout(panel=(690, 107, 1917, 834), filter_band=(690, 160, 1917, 200), header_top=300.0,
                                   header_bottom=318.0,
                                   columns={"nome": (1345.0, 1520.0), "status": (1520.0, 1580.0), "tipo": (1580.0, 1650.0)},
                                   data=(1345, 318, 1917, 776))
        palavras = [w("consultaTesouraria.jsf", 1420, A), w("200", 1540, A), w("fetch", 1600, A),
                    w("consultaTesouraria.jsf", 1420, B), w("200", 1540, B), w("xhr", 1600, B)]
        self.assertEqual(np_.row_signature(palavras, layout, A), "200 fetch")
        self.assertEqual(np_.row_signature(palavras, layout, B), "200 xhr")


class PainelHelpersTest(unittest.TestCase):
    def test_request_word_e_a_primeira_de_request_words(self) -> None:
        from canvas_remote import network_panel as np_
        with patch.object(np_, "request_words", return_value=[_palavra(A), _palavra(B)]):
            self.assertEqual(np_.request_word([], object(), FIN["nome"]).center_y, A)
        with patch.object(np_, "request_words", return_value=[]):
            self.assertIsNone(np_.request_word([], object(), FIN["nome"]))


if __name__ == "__main__":
    unittest.main()
