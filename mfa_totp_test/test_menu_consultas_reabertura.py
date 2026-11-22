"""Abertura do menu acadêmico com "Consultas" selecionado (falha real de 21/11/2026, 22:22 UTC).

Tesseract real sobre recortes sanitizados do menu (x 0-422 da captura 1919x838):
- ``menu_consultas_selecionado_recolhido.png``: **captura real** da parada de 21/11
  (diagnóstico do executor). "Consultas" selecionado e recolhido; o psm 6 lê
  "Consuttas)" e a faixa azul lê "Consultas". Antes da correção: 0 cliques e parada
  "item de consulta ausente".
- ``menu_filho_destacado_composto.png``: **imagem composta** a partir da captura real
  ``menu_consultas_expandido.png``: "Consulta Acadêmica" destacado e "Consultas" sem
  destaque (linha tomada de ``menu_consultas_recolhido.png``).
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote.canvas_actions import RunLog, View, read_words
from canvas_remote.screen_nav import AlvoMenu, alvo_consultas, alvo_filho, consultas_recolhido

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "menu_linux"
_LARGURA, _ALTURA = 1919, 838
_TOPO_RECORTE = 167
_PADROES = {item["modulo"]: item["menu"] for item in cf._MODULES}
_ACADEMICO = cf._MODULES[0]


def _vista(nome: str, capture_id: int = 8) -> View:
    recorte = cv2.imread(str(_FIXTURES / nome))
    if recorte is None:
        raise FileNotFoundError(_FIXTURES / nome)
    bgr = np.zeros((_ALTURA, _LARGURA, 3), np.uint8)
    bgr[_TOPO_RECORTE:_TOPO_RECORTE + recorte.shape[0], 0:recorte.shape[1]] = recorte
    return View(None, float(_LARGURA), float(_ALTURA), _LARGURA, _ALTURA, bgr, 0, 0, capture_id=capture_id)


def _ler(vista: View):
    box, linhas = cf._menu(vista)
    return linhas, read_words(vista, box, psm=6)


class LeituraTest(unittest.TestCase):
    def test_consultas_selecionado_vira_alvo_na_captura_real(self) -> None:
        linhas, palavras = _ler(_vista("menu_consultas_selecionado_recolhido.png"))
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(60 <= alvo.x <= 125 and 274 <= alvo.y <= 290, alvo)
        self.assertIs(consultas_recolhido(linhas, "academico", _PADROES, cf._CONSULTAS), True)
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ausente")

    def test_filho_destacado_e_reconhecido(self) -> None:
        linhas, palavras = _ler(_vista("menu_filho_destacado_composto.png"))
        filho = alvo_filho(linhas, palavras, "academico", _PADROES, _ACADEMICO["child"], cf._CONSULTAS)
        self.assertEqual(filho.motivo, "ok")
        self.assertTrue(80 <= filho.x <= 200 and 318 <= filho.y <= 332, filho)
        self.assertIs(consultas_recolhido(linhas, "academico", _PADROES, cf._CONSULTAS), False)

    def test_linha_larga_sem_palavras_nao_vira_rotulo(self) -> None:
        from canvas_remote import screen_nav as sn
        from remoteapp_ocr import OcrLine

        larga = OcrLine("Consultas", 200, 282, _LARGURA, _ALTURA, 47, 275, 420, 289)
        justa = OcrLine("Consultas", 84, 282, _LARGURA, _ALTURA, 47, 275, 121, 289)
        self.assertEqual(sn._rotulo_isolado(larga, [], cf._CONSULTAS), [])
        self.assertEqual(sn._rotulo_isolado(justa, [], cf._CONSULTAS), [justa])

    def test_linha_fundida_com_o_painel_nao_vira_alvo_pela_faixa(self) -> None:
        linhas, palavras = _ler(_vista("menu_consultas_recolhido.png"))
        alvo = alvo_consultas(linhas, palavras, "academico", _PADROES, cf._CONSULTAS)
        self.assertEqual(alvo.motivo, "ok")
        self.assertTrue(60 <= alvo.x <= 125, alvo)  # rótulo, nunca o centro de "Consultas 1. Jurid"


class AberturaTest(unittest.TestCase):
    def _abrir(self, telas: list[View], *, filho_falso_na_primeira: bool = False, prazo_cai_em: int | None = None):
        """telas: capturas devolvidas em ordem (a última se repete). Cliques registrados."""
        fila = list(telas)
        cliques: list[tuple[float, float]] = []
        chamadas = {"filho": 0, "prazo": 0}
        real_filho = cf.alvo_filho

        def refresh(_page):
            return fila.pop(0) if len(fila) > 1 else fila[0]

        def filho(*a, **k):
            chamadas["filho"] += 1
            if filho_falso_na_primeira and chamadas["filho"] == 1:
                return AlvoMenu(None, None, "ausente")  # 1ª leitura não reconhece o filho
            return real_filho(*a, **k)

        def prazo(_deadline):
            chamadas["prazo"] += 1
            if prazo_cai_em is not None and chamadas["prazo"] >= prazo_cai_em:
                raise RuntimeError("tempo esgotado")

        with tempfile.TemporaryDirectory() as estado, patch.dict("os.environ", {"SIAA_STATE_DIR": estado}), \
                patch.object(cf, "refresh", refresh), patch.object(cf, "_pause"), \
                patch.object(cf, "wait_refresh", lambda page, _pred, **_k: refresh(page)), \
                patch.object(cf, "_raise_if_expired"), patch.object(cf, "ensure_deadline", prazo), \
                patch.object(cf, "alvo_filho", filho), \
                patch.object(cf, "_form_matches", side_effect=lambda *_a: len(cliques) >= 1 and cliques[-1][1] > 310), \
                patch.object(cf, "click_shot", side_effect=lambda _v, x, y: cliques.append((x, y))):
            log = RunLog()
            erro = None
            try:
                cf.open_consulta(None, _ACADEMICO, log)
            except RuntimeError as exc:
                erro = str(exc)
            arquivos = sorted(p.name for p in (Path(estado) / "diagnostics").glob("*.png"))
            obs = Path(estado) / "diagnostics" / "menu-observacao-inicial-academico.png"
            self.observacao = cv2.imread(str(obs)) if obs.exists() else None
        return cliques, erro, log, arquivos

    def test_arvore_expandida_com_filho_destacado_clica_o_filho(self) -> None:
        cliques, erro, log, arquivos = self._abrir([_vista("menu_filho_destacado_composto.png")])
        self.assertIsNone(erro)
        self.assertEqual(len(cliques), 1)  # direto no filho, nenhum clique em "Consultas"
        self.assertTrue(318 <= cliques[0][1] <= 332, cliques)
        self.assertIn("menu-observacao-inicial-academico.png", arquivos)
        self.assertTrue(any(n.startswith("menu inicial modulo=academico") and "filho=ok" in n for n in log.diagnostics))
        # Sanitizado: a faixa do painel central (x >= 322) sai em branco; a árvore fica.
        self.assertIsNotNone(self.observacao)
        self.assertTrue((self.observacao[:, 322:] == 255).all())
        self.assertFalse((self.observacao[:, 20:300] == 255).all())

    def test_arvore_recolhida_um_clique_abre(self) -> None:
        """Captura real de 21/11 como estado inicial; depois do clique, o grupo aberto."""
        cliques, erro, _log, _a = self._abrir(
            [_vista("menu_consultas_selecionado_recolhido.png"), _vista("menu_consultas_expandido.png")])
        self.assertIsNone(erro)
        self.assertEqual(len(cliques), 2)  # "Consultas" e depois o filho
        self.assertTrue(274 <= cliques[0][1] <= 290 and 318 <= cliques[1][1] <= 332, cliques)

    def test_primeiro_clique_recolhe_e_o_segundo_reabre(self) -> None:
        """Grupo já aberto com o filho não reconhecido: o 1º clique recolhe; a captura nova
        confirma recolhido e sem filho (duas leituras); o 2º reabre e o filho é clicado."""
        recolhido = _vista("menu_consultas_selecionado_recolhido.png")
        cliques, erro, log, _a = self._abrir(
            [_vista("menu_consultas_expandido.png"), recolhido, recolhido, _vista("menu_consultas_expandido.png")],
            filho_falso_na_primeira=True)
        self.assertIsNone(erro)
        self.assertEqual(len(cliques), 3, cliques)
        self.assertTrue(all(274 <= y <= 290 for _x, y in cliques[:2]), cliques)
        self.assertTrue(318 <= cliques[2][1] <= 332, cliques)
        self.assertIn("consultas reaberto academico", log.recoveries)

    def test_limite_de_dois_cliques_em_consultas(self) -> None:
        """Captura real fixa (o grupo nunca abre): no máximo dois cliques e parada diagnosticada."""
        cliques, erro, _log, arquivos = self._abrir([_vista("menu_consultas_selecionado_recolhido.png")])
        self.assertEqual(erro, "item de consulta ausente")
        self.assertEqual(len(cliques), 2, cliques)
        self.assertIn("menu-captura-8-item-de-consulta-ausente.png", arquivos)

    def test_estado_incerto_nao_autoriza_segundo_clique(self) -> None:
        cliques, erro, _log, arquivos = self._abrir_incerto()
        self.assertEqual(erro, "grupo de consultas incerto")
        self.assertEqual(len(cliques), 1, cliques)
        self.assertIn("menu-captura-8-grupo-de-consultas-incerto.png", arquivos)

    def _abrir_incerto(self):
        estados = iter([True, None, None, None, None])  # observação inicial legível; depois, dúvida
        with patch.object(cf, "consultas_recolhido", side_effect=lambda *a, **k: next(estados)):
            return self._abrir([_vista("menu_consultas_selecionado_recolhido.png")])

    def test_grupo_aberto_sem_filho_nao_clica_de_novo(self) -> None:
        estados = iter([True, False, False, False, False])
        with patch.object(cf, "consultas_recolhido", side_effect=lambda *a, **k: next(estados)):
            cliques, erro, _log, _a = self._abrir([_vista("menu_consultas_selecionado_recolhido.png")])
        self.assertEqual(erro, "item de consulta ausente")
        self.assertEqual(len(cliques), 1, cliques)

    def test_prazo_global_impede_o_segundo_clique(self) -> None:
        cliques, erro, _log, _a = self._abrir([_vista("menu_consultas_selecionado_recolhido.png")], prazo_cai_em=3)
        self.assertEqual(erro, "tempo esgotado")
        self.assertEqual(len(cliques), 1, cliques)


if __name__ == "__main__":
    unittest.main()
