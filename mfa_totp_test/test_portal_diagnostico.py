"""Tela desconhecida diante do SIAA autenticado (14/12/2026: rn-21f9433a, rn-94e52173, rn-8c60e3d0).

Fatos: as três capturas preservadas são idênticas e mostram o SIAA autenticado; o classificador
implantado, sobre elas (inteiras, recortadas no canvas, sem tarjas e com a URL recolocada), devolve
``siaa_autenticado``. Ao vivo deu ``desconhecida`` sete vezes. A imagem preservada vinha de
``page.screenshot`` tirado na parada — não do canvas classificado por ``refresh``.

Este arquivo cobre: critérios do portal na parada (0/1 e nomes fixos, sem texto da tela),
inventário dos canvas, comparação canvas x página, preservação da captura classificada e a
escolha do canvas por visibilidade quando há mais de um.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import canvas_actions as ca
from canvas_remote import login_actions as la
from canvas_remote.canvas_actions import View
from canvas_remote.login_actions import Observation
from siaa_login_states import criterios_portal

_PORTAL = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "login_linux" / "siaa_caf_devtools_url_coberta.png"
_AVD = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
_BLOB_PORTAL = ("cruzeiro do sul virtual educacao a distancia ajuda sistema fulano (sair) menu inicio "
                "consulta academica empresas aluno buscar financeiro")


def _campos(linha: str) -> dict:
    return dict(p.split("=", 1) for p in linha.split()[1:])


class CriteriosTest(unittest.TestCase):

    def test_portal_pela_moldura(self) -> None:
        c = _campos(criterios_portal(_BLOB_PORTAL))
        self.assertEqual({k: c[k] for k in ("endereco", "moldura", "marca", "sair", "inicio", "aba", "sessao", "modulos")},
                         {"endereco": "0", "moldura": "1", "marca": "1", "sair": "1", "inicio": "1", "aba": "1",
                          "sessao": "1", "modulos": "1"})
        self.assertEqual((c["entra"], c["exclusao"]), ("-", "-"))

    def test_marcador_do_entra_anula_a_moldura_e_aparece_pelo_nome(self) -> None:
        c = _campos(criterios_portal(_BLOB_PORTAL + " minha conta"))
        self.assertEqual((c["moldura"], c["entra"]), ("0", "conta"))

    def test_sem_texto_da_tela_na_linha(self) -> None:
        linha = criterios_portal(_BLOB_PORTAL + " joao da silva 12345678 aluno@exemplo.com")
        for proibido in ("fulano", "joao", "silva", "12345678", "@", "exemplo"):
            self.assertNotIn(proibido, linha)

    def test_captura_real_do_portal(self) -> None:
        from canvas_remote.login_gate import _ocr_page

        b = cv2.imread(str(_PORTAL))
        h, w = b.shape[:2]
        c = _campos(criterios_portal(_ocr_page(View(None, float(w), float(h), w, h, b, 0, 0)).blob))
        self.assertEqual((c["moldura"], c["sessao"], c["modulos"], c["entra"]), ("1", "1", "1", "-"))


def _cands(*caixas):
    return [(w * h, i, {"x": x, "y": y, "width": w, "height": h}) for i, (x, y, w, h) in enumerate(caixas)]


class EscolhaCanvasTest(unittest.TestCase):

    def test_um_canvas_nao_le_visibilidade(self) -> None:
        def nunca(_i):
            raise AssertionError("não deveria ler")
        self.assertEqual(ca.escolher_canvas(_cands((0, 41, 1918, 838)), nunca), (0, ""))

    def test_canvas_antigo_maior_fora_da_janela_perde(self) -> None:
        vis = {0: {"dentro": False, "topo": False}, 1: {"dentro": True, "topo": True}}
        i, nota = ca.escolher_canvas(_cands((0, 2000, 1919, 959), (0, 41, 1918, 838)), vis.get)
        self.assertEqual(i, 1)
        self.assertIn("escolhido=1 antiga=0", nota)
        self.assertIn("tamanhos=1919x959,1918x838", nota)

    def test_dois_visiveis_vale_o_do_topo(self) -> None:
        vis = {0: {"dentro": True, "topo": False}, 1: {"dentro": True, "topo": True}}
        self.assertEqual(ca.escolher_canvas(_cands((0, 41, 1918, 838), (0, 41, 1918, 838)), vis.get)[0], 1)

    def test_sem_topo_unico_vale_a_maior_area_entre_os_visiveis(self) -> None:
        vis = {0: {"dentro": True, "topo": False}, 1: {"dentro": True, "topo": False}, 2: {"dentro": False}}
        cands = _cands((0, 41, 800, 600), (0, 41, 1918, 838), (0, 2000, 1919, 959))
        self.assertEqual(ca.escolher_canvas(cands, vis.get)[0], 1)

    def test_sem_leitura_de_visibilidade_mantem_a_regra_antiga(self) -> None:
        cands = _cands((0, 41, 1918, 838), (0, 2000, 1919, 959))
        self.assertEqual(ca.escolher_canvas(cands, lambda _i: None)[0], 1)


class _Loc:
    def __init__(self, box, vis):
        self.box, self.vis = box, vis

    def bounding_box(self, timeout=None):
        return self.box

    def evaluate(self, _js, timeout=None):
        if isinstance(self.vis, Exception):
            raise self.vis
        return self.vis


class _Locs:
    def __init__(self, itens):
        self.itens = itens

    def count(self):
        return len(self.itens)

    def nth(self, i):
        return self.itens[i]


class _Pagina:
    def __init__(self, itens, png=b""):
        self.locs, self.png = _Locs(itens), png

    def locator(self, _sel):
        return self.locs

    def screenshot(self, type="png", timeout=None):  # noqa: A002
        return self.png


class InventarioTest(unittest.TestCase):

    def test_inventario_sem_conteudo(self) -> None:
        pagina = _Pagina([_Loc({"x": 0, "y": 2000, "width": 1919, "height": 959}, {"dentro": False, "topo": False}),
                          _Loc({"x": 0, "y": 41, "width": 1918, "height": 838}, {"dentro": True, "topo": True}),
                          _Loc(None, None), _Loc({"x": 0, "y": 41, "width": 10, "height": 10}, RuntimeError("x"))])
        self.assertEqual(ca.inventario_canvas(pagina),
                         "canvas_total=4 0:1919x959@0,2000 d=0 t=0 | 1:1918x838@0,41 d=1 t=1 | 2:sem_caixa"
                         " | 3:10x10@0,41 d=0 t=0")


class ComparacaoTest(unittest.TestCase):

    def _vista(self, bgr, x=0, y=41):
        h, w = bgr.shape[:2]
        return View(None, float(w), float(h), w, h, bgr, float(x), float(y))

    def test_mesmos_pixels(self) -> None:
        rng = np.random.default_rng(1)
        pagina = rng.integers(0, 255, (879, 1919, 3), dtype=np.uint8)
        vista = self._vista(pagina[41:879, 0:1918].copy())
        self.assertEqual(ca.diferenca_canvas_pagina(vista, pagina), "dif_media=0.0 dhash=0")

    def test_canvas_diferente_da_pagina(self) -> None:
        pagina = np.full((879, 1919, 3), 240, np.uint8)
        pagina[:, :900] = 30
        vista = self._vista(np.full((838, 1918, 3), 240, np.uint8))
        self.assertNotEqual(ca.diferenca_canvas_pagina(vista, pagina).split()[0], "dif_media=0.0")

    def test_sem_pagina(self) -> None:
        self.assertEqual(ca.diferenca_canvas_pagina(self._vista(np.zeros((10, 10, 3), np.uint8)), None),
                         "comparacao=indisponivel")


class _Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _obs(blob: str = _BLOB_PORTAL) -> Observation:
    return Observation(_AVD, _AVD, "conta@example.com", True, "desconhecida", True, blob, False, None)


class ParadaTest(unittest.TestCase):

    def _esperar(self, diagnosticar):
        rel, marcas = _Relogio(), []
        with patch.object(la.time, "monotonic", rel.monotonic), patch.object(la.time, "sleep", rel.sleep):
            with self.assertRaisesRegex(RuntimeError, "diagnostico"):
                la._wait_known_remote(lambda: _obs(), rel.t + 480, marcas.append, diagnosticar=diagnosticar)
        return marcas

    def test_diagnostico_antes_da_parada_e_parada_igual(self) -> None:
        chamadas = []
        marcas = self._esperar(lambda obs: chamadas.append(obs.state_id))
        self.assertEqual(chamadas, ["desconhecida"])
        self.assertTrue(marcas[-1].startswith("parado diagnostico tempo_limite=0"))

    def test_erro_no_diagnostico_nao_muda_a_parada(self) -> None:
        def falha(_obs):
            raise ValueError("x")
        marcas = self._esperar(falha)
        self.assertIn("diagnostico portal indisponivel ValueError", marcas)
        self.assertTrue(marcas[-1].startswith("parado diagnostico"))

    def test_linhas_do_diagnostico_sem_texto_da_tela(self) -> None:
        pagina = np.full((879, 1919, 3), 200, np.uint8)
        ok, png = cv2.imencode(".png", pagina)
        vista = View(None, 1918.0, 838.0, 1918, 838, pagina[41:879, 0:1918].copy(), 0.0, 41.0, capture_id=7)
        obs = Observation(_AVD, _AVD, "conta@example.com", True, "desconhecida", True,
                          _BLOB_PORTAL + " joao da silva", False, None, vista=vista)
        marcas, preservadas = [], []
        with patch.object(la, "_preservar_vista", lambda v, origem: preservadas.append((v.capture_id, origem))):
            la.diagnosticar_desconhecida(_Pagina([_Loc({"x": 0, "y": 41, "width": 1918, "height": 838},
                                                       {"dentro": True, "topo": True})], png.tobytes()),
                                         obs, marcas.append)
        self.assertTrue(marcas[0].startswith("diagnostico portal endereco=0 moldura=1"))
        self.assertEqual(marcas[1], "diagnostico canvas_total=1 0:1918x838@0,41 d=1 t=1")
        self.assertTrue(marcas[2].startswith("diagnostico captura canvas_x_pagina dif_media=0.0 dhash=0 canvas=1918x838"))
        self.assertEqual(preservadas, [(7, "login-canvas")])
        for m in marcas:
            for proibido in ("joao", "silva", "fulano", "conta@"):
                self.assertNotIn(proibido, m)


class RenovadorTest(unittest.TestCase):
    """As linhas novas não mudam o resultado: continua ``tela_desconhecida`` sem credencial."""

    def test_mapeamento_inalterado(self) -> None:
        from canvas_remote import renovador

        linhas = ["login remoto", "observado remoto estado=desconhecida ambiguo=sim canvas=sim",
                  "observado canvas=2 tamanhos=1919x959,1918x838 dentro=01 topo=01 escolhido=1 antiga=0",
                  "diagnostico portal endereco=0 moldura=1 marca=1 sair=1 inicio=1 aba=1 sessao=1 modulos=1 "
                  "entra=- exclusao=- caracteres=900",
                  "diagnostico canvas_total=2 0:1919x959@0,2000 d=0 t=0 | 1:1918x838@0,41 d=1 t=1",
                  "diagnostico captura canvas_x_pagina dif_media=0.0 dhash=0 canvas=1918x838 tela_dhash=00ff",
                  "parado diagnostico tempo_limite=0 use_sua_senha=0 avancar=0 transacao_invalida=0 aprovar_entrada=0"]
        r = renovador.resultado_da_prova(linhas, 1)
        self.assertEqual((r.erro, r.credenciais_enviadas), ("tela_desconhecida", False))
        self.assertNotIn("tela", r.evidencia)  # flag desligada: contrato atual da API

    def test_tela_na_evidencia_so_com_a_flag(self) -> None:
        import os

        from canvas_remote import renovador

        linhas = ["instrumentacao credencial ativa", "login remoto",
                  "observado remoto estado=desconhecida ambiguo=sim canvas=sim",
                  "diagnostico captura canvas_x_pagina dif_media=0.0 dhash=0 canvas=1918x838 tela_dhash=0123456789abcdef",
                  "parado diagnostico tempo_limite=0", "termino_execucao 2026-12-14T20:59:21"]
        with patch.dict(os.environ, {renovador.EVIDENCIA_TELA_ENV: "1"}):
            r = renovador.resultado_da_prova(linhas, 1)
        self.assertEqual(r.evidencia, {"credencial_na_etapa": "nao", "etapa": "login_remoto",
                                       "tela": "0123456789abcdef"})
        self.assertIsNone(renovador.tela_da_parada(["parado x", "diagnostico captura tela_dhash=0123456789abcdef"]))


if __name__ == "__main__":
    unittest.main()
