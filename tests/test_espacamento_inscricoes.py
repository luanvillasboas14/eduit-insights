"""Espaçamento dos pings para Inscrições com a renovação automática dela ligada (30/11/2026).

Na execução rn-b9190142 Inscrições ficou bloqueada (coleta_falhou sem 302) e continuou sendo
sondada a cada 5–8 min: o espaçamento só valia para os automáticos. Offline, sem SIAA.
"""

from __future__ import annotations

import os
from datetime import timedelta
from unittest.mock import patch

from src import espacamento_pings as ep_
from src import session_keepalive, session_store
from tests import test_renovacao_inscricoes as ri
from tests.test_espacamento_pings import FLAG, _Esp, _ms
from tests.test_renovacao import T0, _COOKIE
from tests.test_renovacao_repeticao import MIN, _mods

ENV_INSC = session_store.INSCRICOES_RENOVACAO_ENV
_FALHA_TELA = {"coleta": "falhou", "http": None, "publicacao": "nao_executada"}
_FALHA_302 = {"coleta": "falhou", "http": 302, "publicacao": "nao_executada"}


class _EspInsc(_Esp):
    CONFIGURADA = True
    ka3 = ri._Base.ka3

    def setUp(self) -> None:
        self._env_insc = os.environ.get(ENV_INSC)
        os.environ[ENV_INSC] = "1"
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        if self._env_insc is None:
            os.environ.pop(ENV_INSC, None)
        else:
            os.environ[ENV_INSC] = self._env_insc

    def _novo_dir(self) -> None:
        super()._novo_dir()
        session_store.COOKIE_FILES["inscricoes"] = session_store.COOKIES_DIR / "inscricoes.txt"
        session_store.save_module_cookies("inscricoes", _COOKIE, publicacao_id="f" * 32)

    def falhar_insc(self, agora, dados) -> None:
        self.ativar()
        self.ka3({"inscricoes": "sessao_expirada"}, agora - timedelta(seconds=2))
        r = self.sondar(agora)
        self.assertEqual(r.get("modulos"), ["inscricoes"])
        self.falhar(r["execucao_id"], agora + MIN, "coleta_falhou", login="ok",
                    mods=_mods(["inscricoes"], inscricoes=dados))


class BloqueioTest(_EspInsc):
    def test_coleta_falhou_sem_302_bloqueia_e_espaca(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        self.assertTrue(self.ep(T0 + MIN)["modulos_estado"]["inscricoes"]["bloqueado"])
        t = T0 + 2 * MIN
        self.assertIsNone(self.decide("inscricoes", t))  # sonda agora e agenda +15
        self.assertEqual(self.decide("inscricoes", t + 7 * MIN)["motivo"], "bloqueado")
        self.assertIsNotNone(self.decide("inscricoes", t + 14 * MIN))
        self.assertIsNone(self.decide("inscricoes", t + 16 * MIN))  # degrau seguinte (+30)
        self.assertEqual(ep_.ler()["inscricoes"]["degrau"], 1)

    def test_academico_e_financeiro_saudaveis_seguem_o_ritmo(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        for minutos in (2, 5, 9, 13):
            self.decide("inscricoes", T0 + minutos * MIN)
            self.assertIsNone(self.decide("academico", T0 + minutos * MIN))
            self.assertIsNone(self.decide("financeiro", T0 + minutos * MIN))

    def test_publicacao_nova_restaura_o_ritmo(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        self.assertIsNone(self.decide("inscricoes", T0 + 2 * MIN))
        self.assertIsNotNone(self.decide("inscricoes", T0 + 6 * MIN))
        session_store.save_module_cookies("inscricoes", "JSESSIONID=novo-ficticio; TS01x=n", publicacao_id="e" * 32)
        for minutos in (7, 9, 12):
            self.assertIsNone(self.decide("inscricoes", T0 + minutos * MIN))

    def test_keepalive_nao_toca_o_siaa_quando_espacado(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        self.decide("inscricoes", T0 + 2 * MIN)  # primeira sonda do degrau
        with patch("requests.Session.request", side_effect=AssertionError("nao deveria sondar")):
            r = session_keepalive.keepalive_once("inscricoes", agora_ms=_ms(T0 + 6 * MIN), jitter_minutos=0)
        self.assertTrue(r.get("adiado"))


class EsperaDaRepeticaoTest(_EspInsc):
    POLITICA = True

    def test_coleta_302_aguarda_a_conferencia(self) -> None:
        self.falhar_insc(T0, _FALHA_302)
        d = self.ep(T0 + MIN)["modulos_estado"]["inscricoes"]
        self.assertTrue(d["repetir"])
        self.assertEqual(self.decide("inscricoes", T0 + 2 * MIN)["motivo"], "aguardando_repeticao")


class DesligadaTest(_EspInsc):
    def test_sem_a_renovacao_de_inscricoes_fica_o_ritmo_manual(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        os.environ.pop(ENV_INSC)
        for minutos in (2, 5, 9, 13):
            self.assertIsNone(self.decide("inscricoes", T0 + minutos * MIN))

    def test_sem_espacamento_nada_muda(self) -> None:
        self.falhar_insc(T0, _FALHA_TELA)
        os.environ.pop(FLAG)
        for minutos in (2, 5, 9):
            self.assertIsNone(self.decide("inscricoes", T0 + minutos * MIN))
