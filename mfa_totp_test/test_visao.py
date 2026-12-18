"""Camada visual (protótipo): desligada por padrão, estrita, sem desempate e sem reaproveitar entre capturas."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote import visao as v
from canvas_remote import visao_geometria as geo

BASE = Path(__file__).parent / "canvas_remote" / "fixtures"
ACAD = next(s for s in cf._MODULES if s["modulo"] == "academico")
FIN = next(s for s in cf._MODULES if s["modulo"] == "financeiro")


class Fixo:
    def __init__(self, nome, *textos):
        self.nome, self.textos, self.chamadas = nome, textos, 0

    def ler(self, _recorte):
        self.chamadas += 1
        yield from self.textos


def leitura(linhas, modulo="academico", **extra):
    """linhas: [(y, status, tipo, exato)]"""
    return rl.LeituraLista(
        textos=(), modulo=tuple(l[0] for l in linhas), ok_200=tuple(l[0] for l in linhas if l[1] == "200"),
        exato=tuple(l[0] for l in linhas if l[3]), documento=tuple(l[0] for l in linhas if l[2] == "xhr"),
        concretos=tuple((l[0], l[1], l[2]) for l in linhas), cabecalho=True, **extra)


class ValorTest(unittest.TestCase):
    def test_nada_e_aproximado(self):
        for comp, texto in (("rede_status", "20O"), ("rede_status", "2OO"), ("rede_tipo", "xhn"), ("rede_tipo", "xh"),
                            ("rede_nome", "consultaAcademica.jsf"), ("rede_nome", "consultaAcademico.jsp"),
                            ("rede_nome", "consultaAcademico"), ("rede_nome", "xconsultaAcademico.jsf"),
                            ("menu_item", "Consulta Academic"), ("menu_item", "Consultas Alunos - Caf")):
            self.assertNotEqual(v.valor(comp, texto)[0], v.UNICO, texto)

    def test_valores_concretos_diferentes_do_alvo_sao_reconhecidos_como_outros(self):
        self.assertEqual(v.valor("rede_status", "208"), (v.UNICO, "208"))
        self.assertEqual(v.valor("rede_status", "302"), (v.UNICO, "302"))
        self.assertEqual(v.valor("rede_tipo", "xhr / Redir..."), (v.UNICO, "xhr/"))
        self.assertEqual(v.valor("rede_tipo", "fetch"), (v.UNICO, "fetch"))
        self.assertEqual(v.valor("rede_nome", "consultaTesouraria.jsf"), (v.UNICO, "financeiro"))


class DecidirTest(unittest.TestCase):
    def test_uma_leitura_so_nao_confirma(self):
        r = v.decidir("rede_status", [("a", "200"), ("a", "2 0")])
        self.assertEqual(r.estado, v.DESCONHECIDO)

    def test_duas_iguais_confirmam_e_param_de_ler(self):
        def fonte():
            yield "a", "200"
            yield "a", "200"
            raise AssertionError("leu além do necessário")
        self.assertEqual(v.decidir("rede_status", fonte()).valor, "200")

    def test_contradicao_nunca_e_desempatada_por_maioria(self):
        r = v.decidir("rede_status", [("a", "200"), ("b", "302"), ("c", "200"), ("d", "200")])
        self.assertEqual((r.estado, r.valor), (v.CONTRADITORIO, None))

    def test_vazio(self):
        self.assertEqual(v.decidir("rede_tipo", [("a", ""), ("a", " ")]).estado, v.ILEGIVEL)


class LeitorTest(unittest.TestCase):
    def test_segundo_motor_so_na_duvida_e_cache_so_na_captura(self):
        img = cv2.imread(str(BASE / "visao_base" / "rede_acad_tipo_20261215_c21.png"))
        a, b = Fixo("a", "200", "200"), Fixo("b", "200")
        l1 = v.Leitor(img, (a, b))
        l1.celula("rede_status", (0, 0, 10, 10))
        l1.celula("rede_status", (0, 0, 10, 10))
        self.assertEqual((a.chamadas, b.chamadas), (1, 0))
        v.Leitor(img, (a, b)).celula("rede_status", (0, 0, 10, 10))  # captura nova: observação nova
        self.assertEqual(a.chamadas, 2)
        c, d = Fixo("c", "200", "2O"), Fixo("d", "200")
        self.assertEqual(v.Leitor(img, (c, d)).celula("rede_status", (0, 0, 10, 10)).motores, ("c", "d"))

    def test_paddle_ausente_nao_le_nada(self):
        with patch.dict(os.environ, {"SIAA_VISAO_PADDLE": ""}):
            self.assertEqual(list(v.Paddle().ler(None)), [])


class IntegracaoTest(unittest.TestCase):
    def setUp(self):
        self.view = SimpleNamespace(bgr=None, capture_id=1)

    def lista(self, modo, atual, nova, spec=ACAD, selecionada=False):
        notas = []
        rede = SimpleNamespace(linhas=[SimpleNamespace(selecionada=selecionada)])
        with patch.object(v, "ler_rede", return_value=rede), patch.object(v, "leitura_da_rede", return_value=nova), \
                patch.object(v, "resumo", return_value=""):
            r = v.ler_lista(self.view, spec, lambda: atual, notas.append, modo_atual=modo)
        return r, notas

    ruim = leitura([(10, "200", "", False), (31, "200", "xhr", True)])
    boa = leitura([(10, "200", "xhr", True), (31, "200", "xhr", True)], alvo_x=50.0)

    def test_desligada_por_padrao(self):
        for valor in ("", "1", "sim", "ativa"):
            with patch.dict(os.environ, {"SIAA_VISAO": valor}), patch.object(v, "ler_rede", side_effect=AssertionError):
                self.assertIs(v.ler_lista(self.view, ACAD, lambda: self.ruim), self.ruim)
                self.assertIsNone(v.leitor_do_menu())

    def test_sombra_nunca_muda_a_leitura(self):
        r, notas = self.lista("sombra", self.ruim, self.boa)
        self.assertIs(r, self.ruim)
        self.assertIn("atual=nome_nao_exato nova=ok usada=atual", notas[0])

    def test_apoio_so_entra_em_recusa_de_leitura(self):
        r, _ = self.lista("apoio", self.ruim, self.boa)
        self.assertEqual(rl.avaliar_requisicoes_buscar(r, ACAD)[1], "ok")
        for atual, motivo in ((leitura([(10, "200", "xhr", True)]), "quantidade_1"),
                              (leitura([(10, "302", "xhr", True), (31, "200", "xhr", True)], redirecionado=(10,)), "redirecionado"),
                              (leitura([(10, "200", "xhr", True), (31, "200", "xhr", True)], contraditorio=(10,)), "leitura_contraditoria")):
            self.assertEqual(rl.avaliar_requisicoes_buscar(atual, ACAD)[1], motivo)
            self.assertIs(self.lista("apoio", atual, self.boa)[0], atual)

    def test_valor_concreto_diferente_na_leitura_atual_recusa(self):
        for status, tipo in (("404", "xhr"), ("200", "fetch")):
            atual = leitura([(10, status, tipo, True), (31, "200", "xhr", True)])
            r, _ = self.lista("apoio", atual, self.boa)
            self.assertEqual(rl.avaliar_requisicoes_buscar(r, ACAD)[1], "leitura_contraditoria")

    def test_atual_ve_mais_linhas_recusa(self):
        atual = leitura([(10, "200", "", False), (31, "200", "xhr", True)])
        nova = leitura([(10, "200", "xhr", True)], alvo_x=1.0)
        r, _ = self.lista("apoio", atual, nova, FIN)
        self.assertNotEqual(rl.avaliar_requisicoes_buscar(r, FIN)[1], "ok")

    def test_primaria_contradicao_com_atual_aceita_recusa(self):
        nova = leitura([(10, "302", "xhr", True), (31, "200", "xhr", True)], redirecionado=(10,))
        r, _ = self.lista("primaria", leitura([(10, "200", "xhr", True), (31, "200", "xhr", True)]), nova)
        self.assertEqual(rl.avaliar_requisicoes_buscar(r, ACAD)[1], "leitura_contraditoria")

    def test_texto_selecionado_deixa_a_desselecao_acontecer(self):
        self.assertIs(self.lista("apoio", self.ruim, self.boa, selecionada=True)[0], self.ruim)

    def test_erro_na_camada_nova_nao_derruba(self):
        with patch.object(v, "ler_rede", side_effect=RuntimeError):
            self.assertIs(v.ler_lista(self.view, ACAD, lambda: self.ruim, modo_atual="apoio"), self.ruim)

    def test_inscricoes_fica_fora(self):
        r, _ = self.lista("primaria", self.ruim, self.boa, {"modulo": "inscricoes"})
        self.assertIs(r, self.ruim)


class CapturasTest(unittest.TestCase):
    """Capturas reais sanitizadas, só com o Tesseract."""

    def ler(self, nome, spec):
        img = cv2.imread(str(BASE / nome))
        h, w = img.shape[:2]
        rede = v.ler_rede(img, regiao=(0, 0, w, h) if w < 1000 else None, motores=(v.Tesseract(),))
        return rede, rl.avaliar_requisicoes_buscar(v.leitura_da_rede(rede, spec), spec)[1]

    def test_302_mais_200_nunca_e_aceito(self):
        self.assertNotEqual(self.ler("visao_base/rede_acad_302_mais_200_20261218.png", ACAD)[1], "ok")

    def test_quantidade_1_continua_recusada(self):
        self.assertNotEqual(self.ler("visao_base/rede_acad_quantidade1_20261207.png", ACAD)[1], "ok")

    def test_modulo_trocado_e_recusado(self):
        self.assertNotEqual(self.ler("visao_base/rede_acad_tipo_20261215_c21.png", FIN)[1], "ok")

    def test_area_sem_tabela(self):
        img = cv2.imread(str(BASE / "visao_base" / "rede_acad_tipo_20261215_c21.png"))
        self.assertIsNone(geo.tabela_da_rede(img[:60], (0, 0, img.shape[1], 60)))


class MenuTest(unittest.TestCase):
    item = SimpleNamespace(topo=5, base=18, texto_x0=2, cy=11.5, nivel=2, selecionado=False)

    def ler(self, atual, *textos, item=None):
        from canvas_remote import menu_arvore as ma

        img = cv2.imread(str(BASE / "visao_base" / "rede_acad_tipo_20261215_c21.png"))[:30, :200]
        with patch.object(ma, "ler_rotulo_tesseract", return_value=atual):
            return v.leitor_do_menu(modo_atual="apoio", motores=(Fixo("x", *textos),))(img, item or self.item, 200, 200, 30)

    def test_leitura_atual_conhecida_prevalece(self):
        self.assertEqual(self.ler(("consulta academica", (9, 9)), "Consultas", "Consultas"), ("consulta academica", (9, 9)))

    def test_desconhecida_exige_duas_iguais(self):
        self.assertEqual(self.ler(("consuta", (9, 9)), "Consulta Acadêmica", "Consulta Acadêmica")[0], "consulta academica")
        self.assertEqual(self.ler(("consuta", (9, 9)), "Consulta Acadêmica", "Consulta")[0], "consuta")

    def test_contradicao_e_folha_destacada_vazia_ficam_ilegiveis(self):
        self.assertEqual(self.ler(("x", (9, 9)), "Consultas", "Relatórios"), (None, None))
        destacada = SimpleNamespace(**{**vars(self.item), "selecionado": True})
        self.assertEqual(self.ler((None, None), "Consulta Acadêmica", "Consulta Acadêmica", item=destacada), (None, None))


if __name__ == "__main__":
    unittest.main()
