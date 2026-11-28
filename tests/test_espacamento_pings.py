"""Espaçamento dos pings por módulo expirado ou bloqueado (PR 3, ``SIAA_KEEPALIVE_ESPACAMENTO``)."""

from __future__ import annotations

import json
import os
from datetime import timedelta

from src import espacamento_pings as ep_
from src import renovacao, session_keepalive, session_store
from tests.test_renovacao import T0, _Base
from tests.test_renovacao_repeticao import EV_NAO, MIN, _Repeticao

FLAG = ep_.ENV


def _ms(t) -> int:
    return int(t.timestamp() * 1000)


class _Esp(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self._flag = os.environ.get(FLAG)
        os.environ[FLAG] = "1"

    def tearDown(self) -> None:
        if self._flag is None:
            os.environ.pop(FLAG, None)
        else:
            os.environ[FLAG] = self._flag
        super().tearDown()

    def bloquear(self, agora=T0) -> None:
        """Financeiro expira; a única tentativa automática falha (sem política): bloqueado."""
        self.ativar()
        ex = self.iniciar(agora)
        self.falhar(ex, agora + MIN, "login_falhou")
        self.assertTrue(self.ep(agora + MIN)["modulos_estado"]["financeiro"]["bloqueado"])

    def decide(self, modulo: str, t) -> dict | None:
        return ep_.decidir(modulo, _ms(t))


class DesligadoTest(_Esp):
    def test_sem_flag_nunca_espaca(self) -> None:
        self.bloquear()
        os.environ.pop(FLAG)
        for minutos in (2, 3, 4):
            self.assertIsNone(self.decide("financeiro", T0 + minutos * MIN))


class BloqueadoTest(_Esp):
    def test_escada_15_30_60_com_teto(self) -> None:
        self.bloquear()
        t = T0 + 2 * MIN
        self.assertIsNone(self.decide("financeiro", t))  # sonda agora e agenda +15
        self.assertEqual(self.decide("financeiro", t + 10 * MIN)["motivo"], "bloqueado")
        self.assertIsNone(self.decide("financeiro", t + 16 * MIN))  # +30 a partir daqui
        self.assertIsNotNone(self.decide("financeiro", t + 40 * MIN))
        self.assertIsNone(self.decide("financeiro", t + 47 * MIN))  # +60 a partir daqui
        self.assertIsNotNone(self.decide("financeiro", t + 100 * MIN))
        self.assertIsNone(self.decide("financeiro", t + 108 * MIN))  # teto: +60 de novo
        self.assertEqual(ep_.ler()["financeiro"]["degrau"], 2)

    def test_modulo_saudavel_nao_e_espacado(self) -> None:
        self.bloquear()
        for minutos in (2, 3, 4, 5):
            self.decide("financeiro", T0 + minutos * MIN)
            self.assertIsNone(self.decide("academico", T0 + minutos * MIN))

    def test_publicacao_nova_restaura_o_ritmo(self) -> None:
        self.bloquear()
        self.assertIsNone(self.decide("financeiro", T0 + 2 * MIN))
        self.assertIsNotNone(self.decide("financeiro", T0 + 5 * MIN))
        session_store.save_module_cookies("financeiro", "JSESSIONID=novo-ficticio; TS01x=novo",
                                          publicacao_id="f" * 32)
        # Ritmo normal com a sessão publicada (o bloqueio na renovação ainda espera confirmação).
        for minutos in (6, 7, 8, 9):
            self.assertIsNone(self.decide("financeiro", T0 + minutos * MIN))
        # A sessão publicada aparece expirada num ping posterior: o espaçamento recomeça do 15.
        self.expira("financeiro", em=T0 + 10 * MIN)
        self.assertIsNone(self.decide("financeiro", T0 + 11 * MIN))
        self.assertIsNotNone(self.decide("financeiro", T0 + 20 * MIN))
        self.assertEqual(ep_.ler()["financeiro"]["degrau"], 0)

    def test_liberar_volta_ao_ritmo_normal(self) -> None:
        self.bloquear()
        self.decide("financeiro", T0 + 2 * MIN)
        ep = self.ep(T0 + 3 * MIN)
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, T0 + 3 * MIN)
        self.assertIsNone(self.decide("financeiro", T0 + 4 * MIN))

    def test_estado_ilegivel_nao_impede_sondar(self) -> None:
        self.bloquear()
        renovacao.estado_path().write_text("{corrompido", encoding="utf-8")
        self.assertIsNone(self.decide("financeiro", T0 + 5 * MIN))


class PoliticaTest(_Esp):
    POLITICA = True

    def test_aguarda_ate_a_conferencia_e_depois_sonda(self) -> None:
        self.ativar()
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)  # próxima em T0+6
        espera = self.decide("financeiro", T0 + 3 * MIN)
        self.assertEqual(espera["motivo"], "aguardando_repeticao")
        self.assertEqual(espera["proxima_sonda"], _ms(T0 + 6 * MIN))
        self.assertIsNone(self.decide("financeiro", T0 + 6 * MIN))  # conferência
        self.assertIsNone(self.decide("academico", T0 + 3 * MIN))

    def test_orcamento_esgotado_vira_escada(self) -> None:
        self.ativar()
        agora = T0
        for _ in range(3):
            ex = self.iniciar(agora)
            self.falhar(ex, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            agora += 20 * MIN
        self.assertIsNone(self.decide("financeiro", agora))
        self.assertEqual(self.decide("financeiro", agora + 5 * MIN)["motivo"], "bloqueado")

    def test_confirmando_recuperacao_sonda_normal(self) -> None:
        self.ativar(False)
        self.expira("financeiro", em=T0)
        self.ativar(True)
        self.ka({}, T0 + 3 * MIN)
        self.status(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertIsNone(self.decide("financeiro", T0 + 4 * MIN))


class _Resp:
    status_code = 200
    headers: dict = {}
    text = ""
    url = "https://siaa.teste/"


class KeepaliveTest(_Esp):
    def test_bloqueado_nao_chama_o_siaa_e_saudavel_chama(self) -> None:
        self.bloquear()
        self.decide("financeiro", T0 + 2 * MIN)  # primeira sonda do degrau
        chamadas = []

        def transporte(url):
            chamadas.append(url)
            return _Resp()

        r = session_keepalive.keepalive_once("financeiro", agora_ms=_ms(T0 + 5 * MIN), jitter_minutos=0,
                                             transport=transporte)
        self.assertTrue(r.get("adiado"))
        self.assertEqual(chamadas, [])
        session_keepalive.keepalive_once("academico", agora_ms=_ms(T0 + 5 * MIN), jitter_minutos=0,
                                         transport=transporte)
        self.assertEqual(len(chamadas), 1)

    def test_arquivo_sem_segredo(self) -> None:
        self.bloquear()
        self.decide("financeiro", T0 + 2 * MIN)
        texto = ep_._arquivo().read_text(encoding="utf-8")
        self.assertNotIn("JSESSIONID", texto)
        self.assertEqual(set(json.loads(texto)["financeiro"]), {"degrau", "proxima_sonda", "hash"})
