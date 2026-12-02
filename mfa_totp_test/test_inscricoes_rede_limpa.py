"""Rede limpa para Inscrições (30/11/2026): só a requisição gerada na coleta pode ser copiada.

Capturas reais:
- ``rede_linux/rede_inscricoes_acumulada.png``: Edge do RemoteApp, "Manter log" marcado, três linhas
  antigas ``wsvcon01.jsf`` 200 documento (a de cima foi a copiada por ``primeira_lista`` e deu 302);
- ``rede_edge158_isolado/*`` (PR #38): lista vazia com o indicador, depois de Limpar.
Variações sintéticas partem da captura real (linhas apagadas, status ou tipo apagados). Tesseract
real, sem navegador, sem cookie.
"""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import RunLog, View

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"
INSC = cf._inscricoes.SPEC
_LINHAS = ((349, 369), (370, 390), (391, 411))   # faixas das três linhas na captura real
_X_LISTA = (1449, 1913)
_X_STATUS = (1593, 1636)
_X_TIPO = (1639, 1682)
_BASE: dict[str, object] = {}


_REAIS = {"acumulada": "rede_inscricoes_acumulada.png", "vazia_f5": "rede_inscricoes_vazia_apos_f5.png"}


def _bgr(nome: str):
    if nome not in _BASE:
        caminho = (_FIX / "rede_linux" / _REAIS[nome]) if nome in _REAIS else (
            _FIX / "rede_edge158_isolado" / f"{nome}.png")
        _BASE[nome] = cv2.imread(str(caminho))
    return _BASE[nome].copy()


def _vista(bgr, capture_id: int = 1) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=capture_id)


def _acumulada(manter=(0, 1, 2), sem_status=(), sem_tipo=(), capture_id: int = 1) -> View:
    """A captura real com só as linhas ``manter`` (as outras apagadas) e células apagadas."""
    bgr = _bgr("acumulada")
    for i, (y0, y1) in enumerate(_LINHAS):
        if i not in manter:
            bgr[y0:y1, _X_LISTA[0]:_X_LISTA[1]] = 255
        if i in sem_status:
            bgr[y0:y1, _X_STATUS[0]:_X_STATUS[1]] = 255
        if i in sem_tipo:
            bgr[y0:y1, _X_TIPO[0]:_X_TIPO[1]] = 255
    return _vista(bgr, capture_id)


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def pausa(self, s, _d=None) -> None:
        self.t += max(s, 0.0) or 0.01


class LeituraRealTest(unittest.TestCase):
    def test_tres_linhas_antigas_com_200_nao_sao_vazias_nem_unicas(self) -> None:
        leitura = rl.ler_lista(_acumulada(), INSC)
        self.assertEqual(len(leitura.modulo), 3)
        # a linha selecionada (de cima) não tem o nome lido; as três têm 200 e documento
        self.assertEqual((len(leitura.exato), len(leitura.documento), len(leitura.ok_200)), (2, 3, 3))
        self.assertEqual(rl.avaliar_lista_vazia(leitura), "nao_vazia")
        self.assertEqual(rl.avaliar_requisicao_unica(leitura), (None, "trafego_concorrente"))

    def test_linha_selecionada_sozinha_tem_icone_separado(self) -> None:
        # Linha selecionada (fundo cinza) isolada: o OCR lê o ícone como "QO" (x 1453–1467) e o texto
        # "wsvcon01" "jsf" a partir de x 1472. Até 01/12/2026 isso dava "qowsvcon01jsf" e a linha era
        # recusada como nome não exato (o mesmo defeito de rn-e037399b). Com o ícone separado pela
        # posição, a única linha (200, documento) é aceita; linhas antigas são excluídas pela limpeza.
        leitura = rl.ler_lista(_acumulada(manter=(0,)), INSC)
        self.assertEqual(len(leitura.modulo), 1)
        self.assertEqual(rl.avaliar_requisicao_unica(leitura)[1], "ok")

    def test_rodape_nao_e_linha(self) -> None:
        leitura = rl.ler_lista(_acumulada(), INSC)
        self.assertTrue(all(y < 420 for y in leitura.modulo))

    def test_uma_linha_nome_exato_documento_200_e_aceita(self) -> None:
        y, motivo = rl.avaliar_requisicao_unica(rl.ler_lista(_acumulada(manter=(1,)), INSC))
        self.assertEqual(motivo, "ok")
        self.assertAlmostEqual(y, 380, delta=4)

    def test_sem_200_e_sem_documento_nao_servem(self) -> None:
        self.assertEqual(rl.avaliar_requisicao_unica(rl.ler_lista(_acumulada(manter=(1,), sem_status=(1,)), INSC))[1],
                         "sem_200")
        self.assertEqual(rl.avaliar_requisicao_unica(rl.ler_lista(_acumulada(manter=(1,), sem_tipo=(1,)), INSC))[1],
                         "tipo_nao_documento")

    def test_duas_linhas_novas_sao_trafego_concorrente(self) -> None:
        leitura = rl.ler_lista(_acumulada(manter=(1, 2)), INSC)
        self.assertEqual(rl.avaliar_requisicao_unica(leitura), (None, "trafego_concorrente"))

    def test_lista_vazia_positiva_com_indicador(self) -> None:
        for nome in ("e1_vazia_filtrada", "e4_apos_limpar"):
            leitura = rl.ler_lista(_vista(_bgr(nome)), INSC)
            self.assertEqual(rl.avaliar_lista_vazia(leitura), "vazia", nome)
            self.assertEqual(rl.avaliar_lista_vazia(leitura, ("texto de outra versao",)), "sem_indicador")
        self.assertEqual(rl.avaliar_lista_vazia(None), "lista_ilegivel")
        self.assertEqual(rl.avaliar_lista_vazia(rl.LeituraLista((), ()), ()), "indicador_nao_confirmado")

    def test_botao_limpar_localizado_no_edge_remoto_real(self) -> None:
        v = _acumulada()
        ponto = rl.botao_limpar(v, cf._rede(v))
        self.assertIsNotNone(ponto)
        self.assertAlmostEqual(ponto[0], 1493, delta=5)   # o ⊘ ao lado da gravação
        self.assertAlmostEqual(ponto[1], 125, delta=5)

    def test_nome_parecido_nao_e_exato(self) -> None:
        leitura = rl.LeituraLista(("x",), (380.0,), (380.0,), (), (380.0,))
        self.assertEqual(rl.avaliar_requisicao_unica(leitura), (None, "nome_nao_exato"))


def _vazia_f5(*, sem_rodape=False, rodape_de_acumulada=False, com_linha=False, filtro=None,
              capture_id: int = 1) -> View:
    """A captura real da lista vazia depois do F5, com variações."""
    bgr = _bgr("vazia_f5")
    if sem_rodape:
        bgr[808:834, 1449:1917] = 255
    if rodape_de_acumulada:
        bgr[808:834, 1449:1917] = _bgr("acumulada")[808:834, 1449:1917]
    if com_linha:
        y0, y1 = _LINHAS[1]
        bgr[y0:y1, _X_LISTA[0]:_X_LISTA[1]] = _bgr("acumulada")[y0:y1, _X_LISTA[0]:_X_LISTA[1]]
    if filtro is not None:
        bgr[170:188, 1478:1700] = 255
        cv2.putText(bgr, filtro, (1482, 184), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (40, 40, 40), 1, cv2.LINE_AA)
    return _vista(bgr, capture_id)


class RodapeTest(unittest.TestCase):
    def test_parser_zero_so_antes_da_barra_e_no_inicio(self) -> None:
        self.assertEqual(rl.avaliar_rodape(["O/ 38solicitagdes OOkB/ 37,9kBtransferidos"]), "zero")
        self.assertEqual(rl.avaliar_rodape(["0 / 38 solicitações 0,0 kB/"]), "zero")
        self.assertEqual(rl.avaliar_rodape(["1 / 38 solicitações"]), "nao_zero")
        self.assertEqual(rl.avaliar_rodape(["l/ 38 solicitações"]), "nao_zero")
        self.assertEqual(rl.avaliar_rodape(["3/ 221solicitagdes 32,1kB/"]), "nao_zero")
        # zero em outra posição (kB transferidos) não vale como contagem
        self.assertEqual(rl.avaliar_rodape(["OOkB/ 37,9kB transferidos 0 kB/"]), "ilegivel")
        self.assertEqual(rl.avaliar_rodape(["2/ 38 solicitações 0 / 0"]), "nao_zero")
        self.assertEqual(rl.avaliar_rodape(["O/ 38 solicitações", "1/ 38 solicitações"]), "nao_zero")
        self.assertEqual(rl.avaliar_rodape(["", "   "]), "ilegivel")

    def test_captura_real_vazia_apos_f5_e_vazia(self) -> None:
        leitura = rl.ler_lista(_vazia_f5(), INSC)
        self.assertEqual((leitura.modulo, leitura.cabecalho, leitura.filtro_ok, leitura.rodape),
                         ((), True, True, "zero"))
        self.assertEqual(rl.avaliar_lista_vazia(leitura), "vazia")

    def test_rodape_ilegivel_recusa(self) -> None:
        self.assertEqual(rl.avaliar_lista_vazia(rl.ler_lista(_vazia_f5(sem_rodape=True), INSC)), "rodape_ilegivel")

    def test_rodape_nao_zero_recusa(self) -> None:
        leitura = rl.ler_lista(_vazia_f5(rodape_de_acumulada=True), INSC)  # "3 / 221 solicitações"
        self.assertEqual(rl.avaliar_lista_vazia(leitura), "rodape_nao_zero")

    def test_linha_presente_apesar_do_rodape_zero_recusa(self) -> None:
        self.assertEqual(rl.avaliar_lista_vazia(rl.ler_lista(_vazia_f5(com_linha=True), INSC)), "nao_vazia")

    def test_filtro_incorreto_recusa(self) -> None:
        for texto in ("consultaTesouraria.jsf", ""):
            with self.subTest(texto=texto):
                leitura = rl.ler_lista(_vazia_f5(filtro=texto), INSC)
                self.assertFalse(leitura.filtro_ok)
                self.assertNotEqual(rl.avaliar_lista_vazia(leitura), "vazia")

    def test_indicador_existente_continua_valendo(self) -> None:
        self.assertEqual(rl.avaliar_lista_vazia(rl.ler_lista(_vista(_bgr("e4_apos_limpar")), INSC)), "vazia")


class ConfirmarVaziaTest(unittest.TestCase):
    def _confirmar(self, sequencia):
        telas = iter(sequencia)
        with patch.object(cf, "refresh", side_effect=lambda _p: next(telas)), patch.object(cf, "_pause"):
            try:
                rl.confirmar_vazia(None, INSC, RunLog(), "do_menu")
                return "ok"
            except RuntimeError as exc:
                return str(exc)

    def test_duas_capturas_consecutivas(self) -> None:
        self.assertEqual(self._confirmar([_vazia_f5(), _vazia_f5()]), "ok")

    def test_uma_so_nao_basta(self) -> None:
        self.assertEqual(self._confirmar([_vazia_f5(), _vazia_f5(sem_rodape=True)] * 3),
                         "rede limpa rodape ilegivel")

    def test_linha_antes_do_menu(self) -> None:
        self.assertEqual(self._confirmar([_vazia_f5(), _vazia_f5(com_linha=True)]),
                         "rede limpa trafego antes do menu")


class LimpezaTest(unittest.TestCase):
    def _limpar(self, sequencia):
        telas = iter(sequencia)
        relogio = _Relogio()
        cliques, log = [], RunLog()
        with patch.object(cf, "refresh", side_effect=lambda _p: next(telas)), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y, **k: cliques.append((x, y))), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio):
            try:
                resultado = rl.limpar_rede(None, INSC, log, None)
            except RuntimeError as exc:
                resultado = str(exc)
        return resultado, cliques, log

    def test_acumulada_limpa_com_um_clique_e_vazia_em_duas_capturas(self) -> None:
        vazia = _vista(_bgr("e4_apos_limpar"))
        resultado, cliques, log = self._limpar([_acumulada(), vazia, vazia])
        self.assertEqual(resultado, 3)
        self.assertEqual(len(cliques), 1)
        self.assertAlmostEqual(cliques[0][0], 1493, delta=5)
        self.assertIn("rede limpa inscricoes", log.recoveries)

    def test_limpeza_que_nao_esvazia_para(self) -> None:
        resultado, cliques, _ = self._limpar([_acumulada()] * 40)
        self.assertEqual(resultado, "rede limpa limpeza malsucedida")
        self.assertEqual(len(cliques), 1)

    def test_vazia_vista_uma_vez_so_nao_basta(self) -> None:
        vazia = _vista(_bgr("e4_apos_limpar"))
        resultado, _c, _l = self._limpar([_acumulada(), vazia, _acumulada()] + [_acumulada()] * 40)
        self.assertEqual(resultado, "rede limpa limpeza malsucedida")

    def test_sem_indicador_para_sem_seguir(self) -> None:
        with patch.object(rl, "MARCADORES_LISTA_VAZIA", ("texto de outra versao",)):
            resultado, _c, _l = self._limpar([_acumulada()] + [_vista(_bgr("e4_apos_limpar"))] * 40)
        self.assertEqual(resultado, "rede limpa sem indicador")

    def test_sem_botao_nao_clica(self) -> None:
        with patch.object(rl, "botao_limpar", return_value=None):
            resultado, cliques, _ = self._limpar([_acumulada()])
        self.assertEqual((resultado, cliques), ("rede limpa botao limpar ausente", []))

    def test_limpeza_confirmada_pelo_rodape_depois_do_clique(self) -> None:
        resultado, cliques, _ = self._limpar([_acumulada(), _vazia_f5(), _vazia_f5()])
        self.assertEqual((resultado, len(cliques)), (3, 1))

    def test_trafego_antes_do_menu(self) -> None:
        with patch.object(cf, "refresh", return_value=_acumulada(manter=(1,))), patch.object(cf, "_pause"):
            with self.assertRaisesRegex(RuntimeError, "rede limpa trafego antes do menu"):
                rl.confirmar_vazia(None, INSC, RunLog(), "do_menu")


class RequisicaoNovaTest(unittest.TestCase):
    def _aguardar(self, sequencia):
        telas = iter(sequencia)
        relogio = _Relogio()
        with patch.object(cf, "refresh", side_effect=lambda _p: next(telas)), \
                patch.object(cf, "_pause", relogio.pausa), patch.object(rl.time, "perf_counter", relogio):
            try:
                return rl.aguardar_requisicao_nova(None, INSC, RunLog(), None)
            except RuntimeError as exc:
                return str(exc)

    def test_linha_nova_estavel_em_duas_capturas(self) -> None:
        r = self._aguardar([_vista(_bgr("e4_apos_limpar")), _acumulada(manter=(1,)), _acumulada(manter=(1,))])
        self.assertIsInstance(r, rl.LinhaNova)
        self.assertAlmostEqual(r.y, 380, delta=4)

    def test_trafego_concorrente_depois_da_limpeza(self) -> None:
        self.assertEqual(self._aguardar([_acumulada(manter=(1, 2))]), "rede limpa trafego concorrente")

    def test_linhas_antigas_com_200_param(self) -> None:
        self.assertEqual(self._aguardar([_acumulada()]), "rede limpa trafego concorrente")

    def test_nova_sem_200_desiste(self) -> None:
        self.assertEqual(self._aguardar([_acumulada(manter=(1,), sem_status=(1,))] * 60), "rede limpa sem 200")


class CopiaTest(unittest.TestCase):
    def test_reconfere_na_captura_da_copia(self) -> None:
        nova = rl.LinhaNova(380.0)
        alvo = cf._locate_list(_acumulada(manter=(1,), capture_id=7), INSC, RunLog(), nova)
        self.assertAlmostEqual(alvo.shot_y, 380, delta=4)

    def test_varias_candidatas_na_copia_param_sem_clicar(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "rede limpa copia trafego concorrente"):
            cf._locate_list(_acumulada(capture_id=8), INSC, RunLog(), rl.LinhaNova(380.0))

    def test_linha_deslocada_param(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "rede limpa copia linha deslocada"):
            cf._locate_list(_acumulada(manter=(2,), capture_id=9), INSC, RunLog(), rl.LinhaNova(380.0))

    def test_nunca_usa_primeira_lista(self) -> None:
        with patch.object(cf, "list_target", side_effect=AssertionError("primeira_lista")):
            cf._locate_list(_acumulada(manter=(1,)), INSC, RunLog(), rl.LinhaNova(380.0))
            with self.assertRaises(RuntimeError):
                cf._locate_list(_acumulada(), INSC, RunLog(), rl.LinhaNova(380.0))

    def test_sem_linha_nova_segue_o_caminho_de_sempre(self) -> None:
        # Acadêmico/Financeiro (e chamadas sem linha_nova) continuam em list_target.
        with patch.object(cf, "list_target", side_effect=AssertionError("list_target")):
            with self.assertRaisesRegex(AssertionError, "list_target"):
                cf._locate_list(_acumulada(), INSC, RunLog())


class ImpressaoDigitalTest(unittest.TestCase):
    def test_hashes_comparaveis_sem_valor(self) -> None:
        header = "JSESSIONID=valor-ficticio-123; TS01abcd=ts-ficticio"
        texto = rl.impressao_digital(header)
        self.assertIn(f"cookie_sha256={hashlib.sha256(header.encode()).hexdigest()[:16]}", texto)
        self.assertIn(f"jsessionid_sha256={hashlib.sha256(b'valor-ficticio-123').hexdigest()[:12]}", texto)
        for proibido in ("valor-ficticio", "ts-ficticio", "JSESSIONID=", "curl"):
            self.assertNotIn(proibido, texto)
        self.assertEqual(rl.impressao_digital(""), "cookie=ausente")


if __name__ == "__main__":
    unittest.main()
