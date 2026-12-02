"""Nome da linha da Rede com o ícone de documento separado pela POSIÇÃO (01/12/2026, ``rn-e037399b``).

Captura real ``rede_linux/rede_inscricoes_icone_qo.png``: a parada em ``inscricoes_abertura`` com
``nome_nao_exato``. Exatamente uma linha ``wsvcon01.jsf`` 200 documento; na execução o OCR leu o ícone
como ``QO`` (x 1453–1467) e o nome ficou ``qowsvcon01jsf``. As variações trocam só as palavras lidas
da própria captura (mesmas posições), ou apagam células da imagem. Tesseract real, sem navegador.
"""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

import cv2

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl
from canvas_remote.canvas_actions import View
from canvas_remote.network_panel import layout_of
from remoteapp_ocr import OcrLine

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "rede_linux"
INSC = cf._inscricoes.SPEC
_LINHA = (349, 370)          # faixa da linha na captura real
_X_STATUS = (1593, 1636)
_X_TIPO = (1639, 1682)
_CACHE: dict[str, object] = {}


def _vista(bgr) -> View:
    h, w = bgr.shape[:2]
    return View(None, float(w), float(h), w, h, bgr, 0, 0, capture_id=1)


def _bgr(nome: str = "rede_inscricoes_icone_qo.png"):
    if nome not in _CACHE:
        _CACHE[nome] = cv2.imread(str(_FIX / nome))
    return _CACHE[nome].copy()


def _palavras_reais():
    """Layout e palavras da captura real (uma leitura, reaproveitada pelas variações)."""
    if "palavras" not in _CACHE:
        view = _vista(_bgr())
        panel = cf._panel_box(view, cf._rede(view))
        lines, words = cf.read_ocr(view, panel, psm=6)
        _CACHE["palavras"] = (layout_of(panel, [*lines, *words]), list(words))
    return _CACHE["palavras"]


def _w(texto: str, x0: float, x1: float, y: float = 360.0) -> OcrLine:
    return OcrLine(texto, (x0 + x1) / 2, y, int(x1 - x0), 12, x0, y - 6, x1, y + 6)


def _linha(trocas: dict[str, OcrLine | None] | None = None, extras=()):
    """A linha da captura real com palavras da célula Nome trocadas (``None`` remove)."""
    layout, words = _palavras_reais()
    trocas = trocas or {}
    novas = []
    for w in words:
        na_linha = _LINHA[0] <= w.center_y <= _LINHA[1] and w.center_x < 1590
        if na_linha and w.text in trocas:
            if trocas[w.text] is not None:
                novas.append(trocas[w.text])
            continue
        novas.append(w)
    novas.extend(extras)
    linhas = rl.linhas_da_lista(novas, layout)
    assert len(linhas) == 1, linhas
    return linhas[0]


def _avaliar(linha: rl.LinhaLida) -> tuple[float | None, str]:
    leitura = rl.LeituraLista(
        ("x",), (linha.y,), (linha.y,) if linha.ok_200 else (),
        (linha.y,) if rl._nome_exato(linha) else (), (linha.y,) if linha.documento else (),
        (linha.y,) if linha.nome_ambiguo else ())
    return rl.avaliar_requisicao_unica(leitura)


class CapturaRealTest(unittest.TestCase):
    def test_captura_da_falha_e_aceita(self) -> None:
        leitura = rl.ler_lista(_vista(_bgr()), INSC)
        self.assertEqual(len(leitura.modulo), 1)
        y, motivo = rl.avaliar_requisicao_unica(leitura)
        self.assertEqual(motivo, "ok")
        self.assertAlmostEqual(y, 360, delta=4)

    def test_icone_separado_pela_posicao(self) -> None:
        linha = _linha()
        self.assertEqual((linha.nome, linha.nome_ambiguo), ("wsvcon01jsf", False))

    def test_icone_lido_como_qo(self) -> None:
        # A leitura da execução: "QO" no lugar do ícone, na mesma posição.
        linha = _linha({"O": _w("QO", 1453, 1467)})
        self.assertEqual((linha.nome, linha.nome_ambiguo), ("wsvcon01jsf", False))
        self.assertEqual(_avaliar(linha), (linha.y, "ok"))

    def test_icone_com_outras_leituras(self) -> None:
        for texto in ("o", "0", "|", "©", "[)"):
            with self.subTest(texto=texto):
                linha = _linha({"O": _w(texto, 1456, 1466)})
                self.assertEqual(_avaliar(linha)[1], "ok")

    def test_nome_correto_sem_icone_lido(self) -> None:
        linha = _linha({"O": None})
        self.assertEqual((linha.nome, linha.nome_ambiguo), ("wsvcon01jsf", False))
        self.assertEqual(_avaliar(linha)[1], "ok")

    def test_nome_com_ponto_lido(self) -> None:
        linha = _linha({"wsvcon01": _w("wsvcon01.jsf", 1473, 1538), "jsf": None})
        self.assertEqual(_avaliar(linha)[1], "ok")


class NomeRecusadoTest(unittest.TestCase):
    def test_nome_diferente(self) -> None:
        for texto in ("wsvcon02", "wsvcon0l", "wsvcon"):
            with self.subTest(texto=texto):
                linha = _linha({"O": _w("QO", 1453, 1467), "wsvcon01": _w(texto, 1473, 1520)})
                self.assertEqual(_avaliar(linha)[1], "nome_nao_exato")

    def test_texto_realmente_prefixado_nao_e_cortado(self) -> None:
        # O prefixo está na posição do TEXTO (depois da fronteira do ícone): faz parte do nome.
        for texto in ("owsvcon01", "Qwsvcon01", "xwsvcon01", "0wsvcon01"):
            with self.subTest(texto=texto):
                linha = _linha({"wsvcon01": _w(texto, 1473, 1526)})
                self.assertFalse(linha.nome_ambiguo)
                self.assertEqual(_avaliar(linha)[1], "nome_nao_exato")

    def test_terminar_com_o_nome_nao_basta(self) -> None:
        linha = _linha({"wsvcon01": _w("abcwsvcon01", 1473, 1530)})
        self.assertTrue(linha.nome.endswith("wsvcon01jsf"))
        self.assertEqual(_avaliar(linha)[1], "nome_nao_exato")

    def test_palavra_seguinte_no_nome(self) -> None:
        linha = _linha(extras=(_w("x", 1545, 1552),))
        self.assertEqual(_avaliar(linha)[1], "nome_nao_exato")


class LeituraAmbiguaTest(unittest.TestCase):
    def test_icone_e_nome_grudados(self) -> None:
        linha = _linha({"O": None, "wsvcon01": _w("Owsvcon01", 1455, 1520)})
        self.assertTrue(linha.nome_ambiguo)
        self.assertEqual(_avaliar(linha), (None, "nome_ambiguo"))

    def test_dois_itens_na_faixa_do_icone(self) -> None:
        linha = _linha({"O": _w("Q", 1453, 1459)}, extras=(_w("O", 1461, 1467),))
        self.assertEqual(_avaliar(linha), (None, "nome_ambiguo"))

    def test_item_longo_na_faixa_do_icone(self) -> None:
        linha = _linha({"O": _w("wsvc", 1452, 1467)})
        self.assertEqual(_avaliar(linha), (None, "nome_ambiguo"))

    def test_funcao_pura_sem_texto(self) -> None:
        self.assertEqual(rl.separar_nome([], 1455.0), ("", False))
        self.assertEqual(rl.separar_nome([_w("QO", 1453, 1467)], 1455.0), ("", False))


class CriteriosPreservadosTest(unittest.TestCase):
    def _real(self, x=None):
        bgr = _bgr()
        if x is not None:
            bgr[_LINHA[0]:_LINHA[1], x[0]:x[1]] = 255
        return rl.avaliar_requisicao_unica(rl.ler_lista(_vista(bgr), INSC))[1]

    def test_sem_200(self) -> None:
        self.assertEqual(self._real(_X_STATUS), "sem_200")

    def test_sem_documento(self) -> None:
        self.assertEqual(self._real(_X_TIPO), "tipo_nao_documento")

    def test_duas_linhas_reais_sao_trafego_concorrente(self) -> None:
        # Captura real acumulada: as duas linhas legíveis têm o ícone separado e o nome exato.
        bgr = _bgr("rede_inscricoes_acumulada.png")
        bgr[349:369, 1449:1913] = 255
        leitura = rl.ler_lista(_vista(bgr), INSC)
        self.assertEqual((len(leitura.modulo), len(leitura.exato), leitura.ambiguo), (2, 2, ()))
        self.assertEqual(rl.avaliar_requisicao_unica(leitura), (None, "trafego_concorrente"))

    def test_ambigua_nao_passa_mesmo_com_200_e_documento(self) -> None:
        linha = _linha({"O": None, "wsvcon01": _w("Owsvcon01", 1455, 1520)})
        self.assertTrue(linha.ok_200 and linha.documento)
        self.assertEqual(_avaliar(linha)[1], "nome_ambiguo")


if __name__ == "__main__":
    unittest.main()
