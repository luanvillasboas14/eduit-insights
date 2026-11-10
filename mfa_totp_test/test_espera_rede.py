"""Espera da aba Rede depois de um único F12. Sem navegador."""

from __future__ import annotations

import unittest

from canvas_remote.collect_flow import _aguardar_sinal, acionar_f12, plano_rede


class EsperaRedeTest(unittest.TestCase):
    def test_painel_ja_aberto_nao_pressiona_f12(self) -> None:
        presses = []

        def press() -> None:
            presses.append("f12")

        def aguardar():
            raise AssertionError("releitura")

        estado = acionar_f12(painel_aberto=True, aba=False, press=press, aguardar=aguardar)
        self.assertEqual(estado, "ja_aberto")
        self.assertEqual(presses, [])

    def test_abertura_atrasada_pressiona_uma_vez(self) -> None:
        leituras = iter([(False, False), (False, False), (True, True)])
        relogio = {"t": 0.0}

        def ler():
            return next(leituras)

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        presses = []
        estado = acionar_f12(
            painel_aberto=False,
            aba=False,
            press=lambda: presses.append("f12"),
            aguardar=lambda: _aguardar_sinal(ler, agora=lambda: relogio["t"], dormir=dormir),
        )
        self.assertEqual(estado, "aberto")
        self.assertEqual(presses, ["f12"])
        self.assertLess(relogio["t"], 10)

    def test_painel_nao_reconhecido_espera_e_nao_repete(self) -> None:
        relogio = {"t": 0.0}
        leituras = {"n": 0}

        def ler():
            leituras["n"] += 1
            return False, False

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        presses = []
        with self.assertRaisesRegex(RuntimeError, "rede ausente"):
            acionar_f12(
                painel_aberto=False,
                aba=False,
                press=lambda: presses.append("f12"),
                aguardar=lambda: _aguardar_sinal(
                    ler, agora=lambda: relogio["t"], dormir=dormir, prazo=10
                ),
            )
        self.assertEqual(presses, ["f12"])
        self.assertGreaterEqual(relogio["t"], 10)
        self.assertGreater(leituras["n"], 2)


class Linha:
    def __init__(self, text: str) -> None:
        self.text = text


class PlanoRedeTest(unittest.TestCase):
    def test_tres_estados_e_barra_de_icones(self) -> None:
        self.assertEqual(
            plano_rede([Linha("consulta academica")], aba=False, painel=False),
            "fechado",
        )
        self.assertEqual(
            plano_rede([Linha("Bem-vindo")], aba=False, painel=False),
            "sem_menu",
        )
        self.assertEqual(
            plano_rede([Linha("Bem-vindo"), Linha(">>")], aba=False, painel=False),
            "abrir_menu",
        )
        self.assertEqual(
            plano_rede([Linha("rede")], aba=True, painel=False),
            "clicar_rotulo",
        )
        self.assertEqual(
            plano_rede([Linha("Bem-vindo")], aba=False, painel=True),
            "ja_selecionada",
        )

    def test_barra_de_icones_nao_pressiona_f12(self) -> None:
        acoes = []
        plano = plano_rede([Linha("Bem-vindo"), Linha(">>")], aba=False, painel=False)
        self.assertEqual(plano, "abrir_menu")
        if plano == "fechado":
            acoes.append("f12")
        self.assertEqual(acoes, [])


if __name__ == "__main__":
    unittest.main()
