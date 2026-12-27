"""Confirmação lenta no Buscar com várias linhas (``_aguardar_buscar``), com as durações REAIS dos logs.

26/12/2026 07:30 (rn-44638897): Acadêmico, leituras de 8,6 s (sem 200) e 10,4 s (ok) terminaram em
19,5 s; a confirmação não coube na janela de 20 s e a coleta parou com ``rede limpa ok``. 07:44
(rn-2fe8d4c7): a mesma busca confirmou com leituras de 3,7/4,1/4,7 s. O teste do #115 cobria só o
caminho de uma linha (``aguardar_requisicao_nova``). O prazo global é o real (``ensure_deadline``).
"""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote import rede_limpa as rl

_DUAS = (300.0, 322.0)


class _Log:
    def __init__(self) -> None:
        self.diagnostics: list[str] = []


class BuscarComDuracoesReaisTest(unittest.TestCase):
    def rodar(self, duracoes, estados, *, ligada, restante=400.0):
        """Uma captura por leitura; cada uma leva a duração do log. ``restante``: prazo global."""
        rel = [1000.0]
        seq = iter(zip(duracoes, estados))
        atual: dict = {}

        def refresh(_page):
            d, e = next(seq)
            rel[0] += d
            atual["e"] = e
            return object()

        def avaliar(_l, _spec):
            return (_DUAS, "ok") if atual["e"] == "ok" else ((), atual["e"])

        env = {rl.CONFIRMACAO_LENTA_ENV: "1"} if ligada else {}
        with patch.dict(os.environ, env), \
                patch.object(rl.time, "perf_counter", lambda: rel[0]), \
                patch.object(cf.time, "perf_counter", lambda: rel[0]), \
                patch.object(cf, "refresh", refresh), \
                patch.object(cf, "_pause", lambda s, _d=None: rel.__setitem__(0, rel[0] + s)), \
                patch.object(rl, "ler_lista", lambda _v, _s: None), \
                patch.object(rl, "avaliar_requisicoes_buscar", avaliar), \
                patch.object(rl, "_desselecionar_se_preciso", lambda *a, **k: False), \
                patch.object(rl, "_aviso_antes_da_parada", lambda *a, **k: None), \
                patch.object(rl, "recorte_da_lista", lambda *a, **k: None), \
                patch("builtins.print"):
            if not ligada:
                os.environ.pop(rl.CONFIRMACAO_LENTA_ENV, None)
            inicio = rel[0]
            try:
                res = rl._aguardar_buscar(None, {"modulo": "academico"}, _Log(), inicio + restante)
            except Exception as exc:  # noqa: BLE001 - RuntimeError da Rede ou do prazo global
                res = str(exc)
            return res, round(rel[0] - inicio, 1)

    def test_26_12_0730_desligada_reproduz_a_parada(self) -> None:
        self.assertEqual(self.rodar([8.6, 10.4, 10.0], ["sem_200", "ok", "ok"], ligada=False),
                         ("rede limpa ok", 19.5))

    def test_26_12_0730_ligada_confirma_com_uma_leitura_a_mais(self) -> None:
        res, t = self.rodar([8.6, 10.4, 10.0], ["sem_200", "ok", "ok"], ligada=True)
        self.assertIsInstance(res, rl.LinhaNova)
        self.assertEqual(t, 30.0)  # 19,5 + 0,5 de pausa + 10 s da leitura extra

    def test_26_12_0744_igual_com_e_sem_a_opcao(self) -> None:
        for d in ([3.7, 4.1, 4.7], [7.8, 4.0, 7.4]):
            for ligada in (False, True):
                with self.subTest(d=d, ligada=ligada):
                    res, _t = self.rodar(d, ["sem_200", "ok", "ok"], ligada=ligada)
                    self.assertIsInstance(res, rl.LinhaNova)

    def test_leitura_extra_divergente_para_sem_quarta(self) -> None:
        self.assertEqual(self.rodar([8.6, 10.4, 10.0, 10.0], ["sem_200", "ok", "sem_200", "ok"], ligada=True),
                         ("rede limpa sem 200", 30.0))

    def test_nunca_valida_nao_ganha_tempo(self) -> None:
        for ligada in (False, True):
            self.assertEqual(self.rodar([8.6, 10.4, 10.0], ["sem_200"] * 3, ligada=ligada),
                             ("rede limpa sem 200", 19.5))

    def test_prazo_global_esgotado_nao_comeca_a_leitura_extra(self) -> None:
        # Restam 19 s: a extra só começaria em 20 s e o prazo global já passou.
        res, t = self.rodar([8.6, 10.4, 10.0], ["sem_200", "ok", "ok"], ligada=True, restante=19.0)
        self.assertNotIsInstance(res, rl.LinhaNova)
        self.assertEqual(t, 20.0)

    def test_excesso_sobre_o_prazo_global_e_no_maximo_uma_leitura(self) -> None:
        # Com ou sem a opção, uma leitura iniciada antes do prazo pode terminar depois dele (já era
        # assim); a opção não acrescenta mais que essa mesma leitura.
        for restante in (20.0, 22.0, 25.0):
            with self.subTest(restante=restante):
                _r, t = self.rodar([8.6, 10.4, 10.0], ["sem_200", "ok", "ok"], ligada=True, restante=restante)
                self.assertLessEqual(t - restante, 10.0)


if __name__ == "__main__":
    unittest.main()
