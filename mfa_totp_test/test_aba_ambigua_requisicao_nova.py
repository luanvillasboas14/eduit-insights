"""Aba do módulo ambígua (incidente de 24/11/2026): Rede limpa e requisição nova, sem reaproveitar linha.

Sem navegador nem OCR real: capturas, leituras da lista e cliques simulados. Confere que
- com o destaque explícito do módulo o fluxo continua igual (atalho da linha já visível permitido);
- com a aba ambígua (inclusive fatos ausentes) a linha já visível nunca é usada: um clique em Limpar,
  lista vazia com evidência POSITIVA (indicador confirmado) em duas capturas e de novo imediatamente
  antes do Buscar, um Buscar e exatamente uma requisição do módulo com 200;
- sem indicador confirmado neste ambiente, para antes de qualquer clique (validação pendente);
- limpeza malsucedida, OCR sem linhas e sem indicador, tráfego concorrente: parada sem cópia;
- na captura da cópia a lista é reconferida e só a requisição única do módulo com 200 é clicada.
Comprova requisição posterior à limpeza; não prova que o Buscar a causou se houver tráfego automático.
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
VAZIA_TXT = "indicador de lista vazia"  # marcador fictício (o real ainda não foi confirmado no Edge)
MARC = (VAZIA_TXT,)


def L(*ys, ok=None, textos=()):
    """Leitura da lista: posições das linhas do módulo e as com 200 (padrão: todas)."""
    return cf.LeituraLista(tuple(textos), tuple(ys), tuple(ok) if ok is not None else tuple(ys))


def V():
    """Lista vazia com o indicador visível."""
    return L(textos=(VAZIA_TXT,))


def _view(i=1):
    return SimpleNamespace(shot_w=1919, shot_h=838, capture_id=i)


def _palavra(y, texto="consultaTesouraria.jsf"):
    return SimpleNamespace(text=texto, center_x=1420.0, center_y=float(y), box_left=1368.0, box_top=y - 6.0,
                           box_right=1510.0, box_bottom=y + 6.0)


class OrquestracaoTest(unittest.TestCase):
    """_coletar_modulo escolhe o caminho pela confirmação da aba."""

    def rodar(self, fatos):
        chamadas = []
        nova = cf.LinhaNova(B)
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


class AvaliarListaVaziaTest(unittest.TestCase):
    """Evidência positiva de lista vazia: indicador confirmado presente e nenhuma linha do módulo."""

    def test_sem_indicador_confirmado_nunca_e_vazia(self) -> None:
        self.assertEqual(cf.avaliar_lista_vazia(V(), ()), "indicador_nao_confirmado")

    def test_indicador_e_nenhuma_linha_e_vazia(self) -> None:
        self.assertEqual(cf.avaliar_lista_vazia(V(), MARC), "vazia")

    def test_ocr_sem_linhas_e_sem_indicador_nao_basta(self) -> None:
        self.assertEqual(cf.avaliar_lista_vazia(L(), MARC), "sem_indicador")

    def test_ocr_sem_linhas_com_lista_nao_vazia_nao_passa(self) -> None:
        # OCR não achou linhas, mas a lista não esvaziou: o indicador não aparece → não é vazia
        self.assertEqual(cf.avaliar_lista_vazia(L(textos=("nome", "status", "tipo")), MARC), "sem_indicador")

    def test_indicador_com_linha_do_modulo_e_contradicao(self) -> None:
        self.assertEqual(cf.avaliar_lista_vazia(L(A, textos=(VAZIA_TXT,)), MARC), "nao_vazia")

    def test_ilegivel(self) -> None:
        self.assertEqual(cf.avaliar_lista_vazia(None, MARC), "lista_ilegivel")


class AvaliarRequisicaoUnicaTest(unittest.TestCase):
    def test_uma_requisicao_200(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(L(A)), (A, "ok"))

    def test_nenhuma(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(V()), (None, "sem_requisicao"))

    def test_trafego_concorrente(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(L(A, B)), (None, "trafego_concorrente"))

    def test_sem_200(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(L(A, ok=())), (None, "sem_200"))

    def test_200_em_outra_linha_nao_conta(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(L(A, ok=(C,))), (None, "sem_200"))

    def test_ilegivel(self) -> None:
        self.assertEqual(cf.avaliar_requisicao_unica(None), (None, "lista_ilegivel"))


class LimpezaDaRedeTest(unittest.TestCase):
    """_gerar_consulta_nova: Limpar uma vez, vazia positiva, reconferência antes do Buscar, um Buscar."""

    def rodar(self, leituras, *, marcadores=MARC, botao=(900.0, 140.0), buscar=True):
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

        with patch.object(cf, "MARCADORES_LISTA_VAZIA", marcadores), \
                patch.object(cf, "refresh", side_effect=lambda _p: _view()), \
                patch.object(cf, "_rede", return_value=object()), \
                patch.object(cf, "_botao_limpar", return_value=botao), \
                patch.object(cf, "_ler_lista", side_effect=ler), \
                patch.object(cf, "click_shot", side_effect=lambda *a: cliques.append("limpar")), \
                patch.object(cf, "_button", return_value=object() if buscar else None), \
                patch.object(cf, "_click_button", side_effect=lambda *a: cliques.append("buscar")), \
                patch.object(cf, "_pause"), patch.object(cf.time, "perf_counter", side_effect=agora):
            try:
                nova = cf._gerar_consulta_nova(SimpleNamespace(), FIN, log, deadline=None)
                erro = ""
            except RuntimeError as exc:
                nova, erro = None, str(exc)
        return nova, erro, cliques, log

    # leituras: [antes do Limpar, vazia 1, vazia 2, imediatamente antes do Buscar, depois do Buscar...]
    def test_aba_ambigua_com_requisicao_antiga_limpa_e_usa_so_a_nova(self) -> None:
        nova, erro, cliques, log = self.rodar([L(A), V(), V(), V(), L(B), L(B)])
        self.assertEqual((erro, nova), ("", cf.LinhaNova(B)))
        self.assertEqual(cliques, ["limpar", "buscar"])  # um clique em cada
        self.assertIn("requisicao nova financeiro", log.recoveries)
        self.assertNotIn("requisicao 200 ja visivel financeiro", log.recoveries)
        self.assertTrue(any("caminho=limpeza_rede linhas_antes=1 linhas_depois=1 resultado=ok" in d
                            for d in log.diagnostics))

    def test_indicador_nao_confirmado_para_antes_de_qualquer_clique(self) -> None:
        nova, erro, cliques, log = self.rodar([L(A)], marcadores=())
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia indicador nao confirmado", []))
        self.assertTrue(any("resultado=indicador_nao_confirmado" in d for d in log.diagnostics))

    def test_botao_limpar_ausente_para_sem_clicar(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(A)], botao=None)
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia botao limpar ausente", []))

    def test_limpeza_malsucedida_para_sem_buscar(self) -> None:
        nova, erro, cliques, log = self.rodar([L(A), L(A)])  # a linha antiga continua
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia limpeza malsucedida", ["limpar"]))

    def test_ocr_sem_linhas_com_lista_nao_vazia_para_sem_buscar(self) -> None:
        # OCR deixou de ler a linha antiga, mas o indicador de vazia não aparece: não basta
        nova, erro, cliques, _ = self.rodar([L(A), L()])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia sem indicador", ["limpar"]))

    def test_vazia_vista_uma_vez_so_nao_basta(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(A), V(), L()])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia sem indicador", ["limpar"]))

    def test_trafego_entre_a_limpeza_e_o_buscar_para_sem_buscar(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(A), V(), V(), L(B)])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia trafego antes do buscar", ["limpar"]))

    def test_trafego_concorrente_depois_do_buscar_para_sem_copia(self) -> None:
        nova, erro, cliques, log = self.rodar([L(A), V(), V(), V(), L(B, C)])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia trafego concorrente", ["limpar", "buscar"]))
        nota = [d for d in log.diagnostics if d.startswith("aba_ambigua")][-1]
        self.assertIn("linhas_antes=1 linhas_depois=2 resultado=trafego_concorrente", nota)
        for s in SENSIVEIS:
            self.assertNotIn(s, " ".join(log.diagnostics))

    def test_requisicao_vista_uma_vez_so_nao_basta(self) -> None:
        nova, erro, _c, _l = self.rodar([L(A), V(), V(), V(), L(B), V()])
        self.assertEqual(erro, "requisicao nova sem evidencia sem requisicao")

    def test_requisicao_sem_200_para(self) -> None:
        nova, erro, _c, _l = self.rodar([L(A), V(), V(), V(), L(B, ok=())])
        self.assertEqual(erro, "requisicao nova sem evidencia sem 200")

    def test_nenhuma_requisicao_depois_do_buscar(self) -> None:
        nova, erro, cliques, _ = self.rodar([V(), V(), V(), V()])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia sem requisicao", ["limpar", "buscar"]))

    def test_lista_ilegivel_depois_da_limpeza(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(A), None])
        self.assertEqual((erro, cliques), ("requisicao nova sem evidencia lista ilegivel", ["limpar"]))

    def test_sem_botao_buscar_para(self) -> None:
        nova, erro, cliques, _ = self.rodar([L(A), V(), V(), V()], buscar=False)
        self.assertEqual((erro, cliques), ("buscar ausente", ["limpar"]))

    def test_nunca_usa_ctrl_l(self) -> None:
        import inspect
        self.assertNotIn("ctrl+l", inspect.getsource(cf._gerar_consulta_nova).lower().replace("nunca ctrl+l", ""))


class CopiaDaLinhaNovaTest(unittest.TestCase):
    """_locate_list com linha_nova: reconfere na captura da cópia; só a requisição única 200."""

    def localizar(self, todas, ok_200, nova):
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "module_rows", return_value=[_palavra(y) for y in todas]), \
                patch.object(cf, "request_words", return_value=[_palavra(y) for y in ok_200]), \
                patch.object(cf, "list_target", side_effect=AssertionError("não pode cair na primeira linha")):
            try:
                alvo = cf._locate_list(_view(7), FIN, log, nova)
                erro = ""
            except RuntimeError as exc:
                alvo, erro = None, str(exc)
        return alvo, erro, log

    def test_copia_mira_a_requisicao_nova(self) -> None:
        alvo, erro, log = self.localizar([B], [B], cf.LinhaNova(B))
        self.assertEqual((erro, alvo.shot_y), ("", B))
        self.assertTrue(any("linha linha_nova" in d for d in log.diagnostics))

    def test_trafego_entre_a_busca_e_a_copia_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([B, C], [B, C], cf.LinhaNova(B))
        self.assertEqual((alvo, erro), (None, "linha nova ausente trafego concorrente"))

    def test_linha_antiga_reapareceu_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([A, B], [A, B], cf.LinhaNova(B))
        self.assertEqual((alvo, erro), (None, "linha nova ausente trafego concorrente"))

    def test_perdeu_o_200_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([B], [], cf.LinhaNova(B))
        self.assertEqual((alvo, erro), (None, "linha nova ausente sem 200"))

    def test_rolou_para_outra_posicao_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([C], [C], cf.LinhaNova(B))
        self.assertEqual((alvo, erro), (None, "linha nova ausente linha deslocada"))

    def test_sumiu_para_sem_clicar(self) -> None:
        alvo, erro, _ = self.localizar([], [], cf.LinhaNova(B))
        self.assertEqual((alvo, erro), (None, "linha nova ausente sem requisicao"))

    def test_sem_linha_nova_continua_o_comportamento_atual(self) -> None:
        log = RunLog()
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)), \
                patch.object(cf, "read_ocr", return_value=([], [])), patch.object(cf, "layout_of", return_value=object()), \
                patch.object(cf, "list_target", return_value=(_palavra(A), "tabela_200")), \
                patch.object(cf, "url_ocr_note", return_value="ocr_url painel_ausente"):
            alvo = cf._locate_list(_view(8), FIN, log)
        self.assertEqual(alvo.shot_y, A)


class LerListaTest(unittest.TestCase):
    """_ler_lista sem cabeçalho (lista vazia): só conta o que está abaixo da linha de tipos."""

    def ler(self, linhas):
        with patch.object(cf, "_rede", return_value=object()), patch.object(cf, "_panel_box", return_value=(0, 0, 1, 1)),                 patch.object(cf, "read_ocr", return_value=(linhas, [])), patch.object(cf, "layout_of", return_value=None):
            return cf._ler_lista(_view(), FIN)

    def test_filtro_acima_nao_conta_e_linha_abaixo_conta(self) -> None:
        filtro = SimpleNamespace(text="consultaTesouraria.jsf", center_y=181.0)
        tipos = SimpleNamespace(text="Tudo Fetch/XHR Doc CSS JS Fonte Img Midia Manifesto", center_y=206.0)
        linha = SimpleNamespace(text="consultaTesouraria.jsf", center_y=A)
        aviso = SimpleNamespace(text="Indicador de lista vazia", center_y=B)
        leitura = self.ler([filtro, tipos, linha, aviso])
        self.assertEqual(leitura.modulo, (A,))
        self.assertIn(VAZIA_TXT, leitura.textos)
        self.assertEqual(cf.avaliar_lista_vazia(leitura, MARC), "nao_vazia")
        vazia = self.ler([filtro, tipos, aviso])
        self.assertEqual(vazia.modulo, ())
        self.assertEqual(cf.avaliar_lista_vazia(vazia, MARC), "vazia")

    def test_sem_linha_de_tipos_e_ilegivel(self) -> None:
        aviso = SimpleNamespace(text="Indicador de lista vazia", center_y=B)
        self.assertIsNone(self.ler([aviso]))

    def test_rede_ausente_e_ilegivel(self) -> None:
        with patch.object(cf, "_rede", return_value=None):
            self.assertIsNone(cf._ler_lista(_view(), FIN))


class PainelHelpersTest(unittest.TestCase):
    def test_request_word_e_a_primeira_de_request_words(self) -> None:
        from canvas_remote import network_panel as np_
        with patch.object(np_, "request_words", return_value=[_palavra(A), _palavra(B)]):
            self.assertEqual(np_.request_word([], object(), FIN["nome"]).center_y, A)
        with patch.object(np_, "request_words", return_value=[]):
            self.assertIsNone(np_.request_word([], object(), FIN["nome"]))


if __name__ == "__main__":
    unittest.main()
