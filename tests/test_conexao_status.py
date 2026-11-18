"""Laço do keepalive com agenda/pausa, status estruturado, eventos e rotas.

Relógio injetável, sem dormir de verdade. HTTP ao SIAA simulado com patch de
``requests.Session.get/post``; cookies e ViewStates fictícios. Sem rede.
"""

from __future__ import annotations

import io
import json
import logging
import os
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import requests

from src import conexao
from src import session_keepalive as ka
from src import session_store
from src.session_service import app
from tests.test_conexao_agenda import SEG, TER, sp
from tests.test_keepalive_jsf import _ID, _VALORES, _VIEW_EXPIRED, _Base, _Resp

_TOKEN = "segredo-teste-status"
_EXPIRADA = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})


class Relogio:
    def __init__(self, inicio: datetime) -> None:
        self.t = inicio

    def __call__(self) -> datetime:
        return self.t

    def avancar(self, **kw) -> None:
        self.t = self.t + timedelta(**kw)


class _Worker(_Base):
    def setUp(self) -> None:
        super().setUp()
        teste = self

        def get(sessao, url, **kw):
            return teste._get(sessao, url, **kw)

        def post(sessao, url, **kw):
            return teste._post(sessao, url, **kw)

        self._patches = [patch.object(requests.Session, "get", get), patch.object(requests.Session, "post", post)]
        for p in self._patches:
            p.start()
        self._env = {k: os.environ.get(k) for k in ("SIAA_SESSION_TOKEN", "SIAA_SESSION_ALLOW_UNAUTHENTICATED")}
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()
        self.relogio = Relogio(sp(2026, 11, SEG, 12, 0))
        self.saida = io.StringIO()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    # --- auxiliares -----------------------------------------------------------

    def publicar_os_dois(self) -> None:
        self.publicar("academico")
        self.publicar("financeiro", cookie="JSESSIONID=outro-jsid; TS01aaaa=ts-antigo", publicacao_id="d" * 32)

    def worker(self, intervalo: int = 180, modo: str = "get") -> ka.Agendador:
        with redirect_stdout(self.saida):
            return ka.Agendador(intervalo, modo, relogio=self.relogio)

    def tick(self, w: ka.Agendador) -> dict:
        with redirect_stdout(self.saida):
            return w.tick()

    def requisicoes(self) -> int:
        return len(self.gets) + len(self.posts)

    def agenda(self, **campos) -> dict:
        atual = conexao.ler_agenda()[0]
        corpo = {"ativa": True, "dias": [0, 1, 2, 3, 4], "inicio": "07:00", "fim": "22:00",
                 "intervalo_s": None, "versao": atual["versao"]}
        corpo.update(campos)
        return conexao.salvar_agenda(corpo)

    def pausa(self, ativa: bool) -> dict:
        return conexao.salvar_pausa({"ativa": ativa, "versao": conexao.ler_pausa()[0]["versao"]})

    def status(self) -> dict:
        r = self.client.get("/conexao/status", headers={"Authorization": f"Bearer {_TOKEN}"})
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def status_em(self, agora: datetime) -> dict:
        return conexao.status_publico(agora)

    def eventos(self) -> list[dict]:
        return conexao.ler_eventos()


class LacoTest(_Worker):
    def test_sem_agenda_comportamento_atual(self) -> None:
        self.publicar_os_dois()
        w = self.worker(180)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "inicio"))
        self.assertEqual(len(self.gets), 2)
        self.assertLessEqual(r["dormir"], ka.TICK_MAX_S)
        self.relogio.avancar(seconds=179)
        self.assertEqual(self.tick(w)["acao"], "aguardando")
        self.assertEqual(len(self.gets), 2)
        self.relogio.avancar(seconds=1)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "agendada"))
        self.assertEqual(len(self.gets), 4)
        # O TSV continua com o mesmo cabeçalho e uma linha por módulo por ciclo.
        linhas = ka._HISTORY_FILE.read_text(encoding="utf-8").splitlines()
        self.assertEqual(linhas[0], ka._HISTORY_HEADER)
        self.assertEqual(len(linhas), 5)
        self.assertTrue(ka._STATUS_FILE.exists())
        st = self.status_em(self.relogio())
        for mod in ("academico", "financeiro"):
            m = st["modulos"][mod]
            self.assertEqual(m["estado"], "valida")
            self.assertEqual(m["modo_usado"], "get")
            self.assertEqual(m["ultimo_resultado"]["origem"], "agendada")
            self.assertEqual(m["ultimo_resultado"]["classe"], "disponivel")
            self.assertEqual(m["ultimo_resultado"]["motivo"], "get_ok")
            self.assertIsInstance(m["ultimo_resultado"]["duracao_ms"], int)
            self.assertEqual(m["proxima_execucao"], conexao.iso(self.relogio() + timedelta(seconds=180)))
        self.assertEqual(st["worker"]["intervalo_s"], 180)
        self.assertEqual(st["worker"]["modo"], "get")

    def test_relogio_que_volta_nao_trava_o_worker(self) -> None:
        self.publicar_os_dois()
        w = self.worker(180)
        self.tick(w)
        self.relogio.avancar(hours=-1)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self.assertEqual(len(self.gets), 4)

    def test_excecao_no_ciclo_nao_repete_a_cada_tick(self) -> None:
        self.publicar_os_dois()
        chamadas = []

        def ciclo_que_falha():
            chamadas.append(1)
            raise RuntimeError("falha ficticia")

        with redirect_stdout(self.saida):
            w = ka.Agendador(180, "get", relogio=self.relogio, ciclo=ciclo_que_falha)
        with self.assertRaises(RuntimeError):
            self.tick(w)
        for _ in range(5):
            self.relogio.avancar(seconds=10)
            self.assertEqual(self.tick(w)["acao"], "aguardando")
        self.assertEqual(len(chamadas), 1)
        self.relogio.avancar(seconds=130)
        with self.assertRaises(RuntimeError):
            self.tick(w)
        self.assertEqual(len(chamadas), 2)

    def test_intervalo_da_agenda_vale_no_tick_seguinte(self) -> None:
        self.publicar_os_dois()
        w = self.worker(300)
        self.tick(w)
        self.agenda(ativa=False, intervalo_s=60)
        self.relogio.avancar(seconds=60)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self.assertEqual(self.status_em(self.relogio())["worker"]["intervalo_s"], 60)

    def test_fechado_nenhuma_requisicao_e_evento_so_na_mudanca(self) -> None:
        self.publicar_os_dois()
        self.agenda(inicio="13:00", fim="14:00")  # agora: segunda 12:00 (fechada)
        w = self.worker()
        for _ in range(30):
            r = self.tick(w)
            self.assertEqual(r["acao"], "fora_da_agenda")
            self.relogio.avancar(seconds=10)
        self.assertEqual(self.requisicoes(), 0)
        ev = self.eventos()
        self.assertEqual([(e["modulo"], e["classe"], e["motivo"]) for e in ev],
                         [("academico", "fora_da_agenda", "janela_fechada"),
                          ("financeiro", "fora_da_agenda", "janela_fechada")])
        st = self.status_em(self.relogio())
        self.assertEqual({m["estado"] for k, m in st["modulos"].items() if k != "inscricoes"}, {"fora_da_agenda"})
        self.assertEqual({m["proxima_execucao"] for m in st["modulos"].values()}, {None})
        self.assertFalse(st["agenda"]["aberta_agora"])
        self.assertEqual(st["agenda"]["proxima_mudanca"], "2026-11-16T16:00:00Z")
        self.assertEqual(st["worker"]["visto_em"], conexao.iso(self.relogio() - timedelta(seconds=10)))
        self.assertEqual(st["fora_da_agenda"], conexao.FORA_DA_AGENDA)

    def test_reabertura_uma_verificacao_e_precisa_renovacao(self) -> None:
        self.publicar_os_dois()
        self.agenda(inicio="12:30", fim="14:00")
        w = self.worker()
        self.tick(w)
        self.assertEqual(self.requisicoes(), 0)
        self.resposta_get = _EXPIRADA
        self.relogio.t = sp(2026, 11, SEG, 12, 30)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "reabertura"))
        n = self.requisicoes()
        self.assertGreaterEqual(n, 1)
        for _ in range(5):
            self.relogio.avancar(seconds=10)
            self.assertEqual(self.tick(w)["acao"], "aguardando")
        self.assertEqual(self.requisicoes(), n)  # exatamente uma verificação
        st = self.status_em(self.relogio())
        aca = st["modulos"]["academico"]
        self.assertEqual(aca["estado"], "expirada")
        self.assertTrue(aca["precisa_renovacao"])
        self.assertEqual(aca["ultimo_resultado"]["origem"], "reabertura")
        self.assertIsNone(aca["ultima_confirmacao"])
        origens = [e["origem"] for e in self.eventos()
                   if e["classe"] == "sessao_expirada" and e["modulo"] == "academico"]
        self.assertEqual(origens, ["reabertura"])

    def test_pausa_manual_fim_da_pausa_e_reabertura(self) -> None:
        self.publicar_os_dois()
        w = self.worker()
        self.tick(w)
        n = self.requisicoes()
        self.pausa(True)
        for _ in range(40):
            self.relogio.avancar(seconds=10)
            self.assertEqual(self.tick(w)["acao"], "pausa_manual")
        self.assertEqual(self.requisicoes(), n)
        st = self.status_em(self.relogio())
        self.assertEqual({m["estado"] for k, m in st["modulos"].items() if k != "inscricoes"}, {"pausa_manual"})
        self.assertTrue(st["pausa_manual"]["ativa"])
        self.assertEqual(st["disponibilidade"]["estado"], "disponivel")  # /availability intacto
        # Cookies não foram apagados.
        self.assertTrue(session_store.read_module_cookies("academico"))
        self.pausa(False)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "reabertura"))
        self.assertEqual(self.requisicoes(), n + 2)

    def test_pausa_manual_vence_a_agenda_e_os_estados_sao_distintos(self) -> None:
        self.publicar_os_dois()
        w = self.worker()
        self.tick(w)
        agora_ms = int(time.time() * 1000)
        session_store.iniciar_pausa(agora_ms)  # SIAA fora: pausa por indisponibilidade
        self.relogio.avancar(seconds=180)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self.assertTrue(all(x.get("adiado") for x in r["resultados"]))
        st = self.status_em(self.relogio())
        self.assertEqual({m["estado"] for k, m in st["modulos"].items() if k != "inscricoes"}, {"pausa_indisponibilidade"})
        adiados = [e for e in self.eventos() if e["classe"] == "adiado"]
        self.assertEqual(len(adiados), 2)
        self.relogio.avancar(seconds=180)
        self.tick(w)
        self.assertEqual(len([e for e in self.eventos() if e["classe"] == "adiado"]), 2)  # só na mudança
        # Bem depois, ainda em pausa: não vira desatualizada (adiamento é por desenho).
        self.relogio.avancar(seconds=1500)
        self.tick(w)
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "pausa_indisponibilidade")

        self.agenda(inicio="20:00", fim="21:00")
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "fora_da_agenda")
        self.pausa(True)
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "pausa_manual")

    def test_mudanca_durante_o_ciclo_vale_no_tick_seguinte(self) -> None:
        self.publicar_os_dois()
        w = self.worker()
        ciclo_real = w._ciclo
        teste = self

        def ciclo_que_pausa():
            teste.pausa(True)  # chega durante o ciclo
            return ciclo_real()

        w._ciclo = ciclo_que_pausa
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")  # o ciclo em andamento termina
        self.assertEqual(len(self.gets), 2)
        self.relogio.avancar(seconds=10)
        self.assertEqual(self.tick(w)["acao"], "pausa_manual")
        self.relogio.avancar(seconds=400)
        self.tick(w)
        self.assertEqual(len(self.gets), 2)

    def test_reinicio_estado_persiste_e_worker_novo_le_a_config(self) -> None:
        self.publicar_os_dois()
        w1 = self.worker()
        self.tick(w1)
        confirmado = self.status_em(self.relogio())["modulos"]["academico"]["ultima_confirmacao"]
        self.assertIsNotNone(confirmado)
        self.agenda(inicio="13:00", fim="14:00")
        self.relogio.avancar(seconds=30)
        w2 = self.worker()  # processo novo
        self.assertEqual(self.tick(w2)["acao"], "fora_da_agenda")
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["academico"]["ultima_confirmacao"], confirmado)
        self.assertEqual(st["worker"]["iniciado_em"], conexao.iso(self.relogio()))
        self.assertEqual(len(self.gets), 2)
        # Fechado na subida e depois reabre: é reabertura.
        self.relogio.t = sp(2026, 11, SEG, 13, 0)
        self.assertEqual(self.tick(w2)["origem"], "reabertura")

    def test_virada_de_dia_fecha_e_reabre_no_dia_seguinte(self) -> None:
        self.publicar_os_dois()
        self.agenda(inicio="07:00", fim="22:00")
        self.relogio.t = sp(2026, 11, SEG, 21, 59)
        w = self.worker()
        self.assertEqual(self.tick(w)["origem"], "inicio")
        self.relogio.t = sp(2026, 11, SEG, 22, 0)
        self.assertEqual(self.tick(w)["acao"], "fora_da_agenda")
        n = self.requisicoes()
        self.relogio.t = sp(2026, 11, TER, 6, 59)
        self.assertEqual(self.tick(w)["acao"], "fora_da_agenda")
        self.assertEqual(self.requisicoes(), n)
        self.relogio.t = sp(2026, 11, TER, 7, 0)
        self.assertEqual(self.tick(w)["origem"], "reabertura")

    def test_desatualizada_com_relogio_injetado(self) -> None:
        self.publicar_os_dois()
        w = self.worker(180)
        self.tick(w)
        agora = self.relogio()
        # Regra do CONTRATO-INTERVALO-DIAGNOSTICO: o worker grava visto_em a cada tick (≤10 s).
        self.assertEqual(self.status_em(agora + timedelta(seconds=290))["modulos"]["academico"]["estado"], "valida")
        # Agendada (180 s) + 120 s vencida e visto_em mais velho que VISTO_MAX_S (300 s).
        self.assertEqual(
            self.status_em(agora + timedelta(seconds=conexao.VISTO_MAX_S + 1))["modulos"]["academico"]["estado"],
            "desatualizada",
        )
        # Worker vivo (ticks) mas sem verificar depois da agendada + 120 s.
        w._ciclo = lambda: [ka._adiado(m, "desconhecido") for m in session_store.VALID_MODULES]
        for _ in range(50):
            self.relogio.avancar(seconds=10)
            self.tick(w)
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "desatualizada")

    def test_sem_dados_sem_worker(self) -> None:
        st = self.status()
        self.assertEqual({m["estado"] for k, m in st["modulos"].items() if k != "inscricoes"}, {"sem_dados"})
        self.assertIsNone(st["worker"]["visto_em"])
        self.assertTrue(st["agenda"]["aberta_agora"])
        self.assertIsNone(st["agenda"]["proxima_mudanca"])

    def test_agenda_corrompida_nao_para_o_keepalive(self) -> None:
        self.publicar_os_dois()
        conexao.agenda_path().write_text("{corrompido", encoding="utf-8")
        w = self.worker()
        self.assertEqual(self.tick(w)["acao"], "ciclo")
        salvo = conexao.ler_status()
        self.assertEqual(salvo["worker"]["avisos"], ["agenda_ilegivel"])
        st = self.status()
        self.assertTrue(st["agenda"]["ilegivel"])
        self.assertFalse(st["agenda"]["ativa"])
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "valida")

    def test_modo_jsf_modo_usado(self) -> None:
        self.publicar_os_dois()
        w = self.worker(180, "jsf")
        self.tick(w)
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["academico"]["modo_usado"], "get_fallback")
        self.assertEqual(st["modulos"]["academico"]["ultimo_resultado"]["etapa"], "get_inicial")
        self.relogio.avancar(seconds=180)
        self.tick(w)
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["academico"]["modo_usado"], "jsf")
        self.assertEqual(st["modulos"]["academico"]["ultimo_resultado"]["motivo"], "ping_ok")
        self.resposta_post = _Resp(200, _VIEW_EXPIRED)
        self.relogio.avancar(seconds=180)
        self.tick(w)
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["academico"]["modo_usado"], "get_fallback")  # revalidação por GET

    def test_run_forever_usa_ticks_curtos(self) -> None:
        self.publicar_os_dois()
        dormidas = []

        def dormir(s):
            dormidas.append(s)
            self.relogio.avancar(seconds=s)

        with redirect_stdout(self.saida):
            ka.run_forever(180, "get", relogio=self.relogio, dormir=dormir, max_ticks=40)
        self.assertTrue(all(0 < s <= ka.TICK_MAX_S for s in dormidas))
        self.assertEqual(len(self.gets), 6)  # ciclos em 0, 180 e 360 s (2 módulos cada)


class HistoricoTest(_Worker):
    def _gerar(self, n_ciclos: int) -> None:
        self.publicar_os_dois()
        w = self.worker(60)
        for _ in range(n_ciclos):
            self.tick(w)
            self.relogio.avancar(seconds=60)

    def get(self, query: str):
        return self.client.get("/conexao/historico" + query, headers={"Authorization": f"Bearer {_TOKEN}"})

    def test_paginacao_e_filtro(self) -> None:
        self._gerar(5)  # 10 eventos
        r = self.get("?limite=3")
        corpo = r.get_json()
        # Empate de horário no corte: os dois módulos do mesmo ciclo vêm juntos.
        self.assertEqual(len(corpo["itens"]), 4)
        emissoes = [e["em"] for e in corpo["itens"]]
        self.assertEqual(emissoes, sorted(emissoes, reverse=True))
        vistos = list(corpo["itens"])
        while corpo["proximo_antes"]:
            corpo = self.get(f"?limite=3&antes={corpo['proximo_antes']}").get_json()
            vistos.extend(corpo["itens"])
        self.assertEqual(len(vistos), 10)
        self.assertEqual(set(vistos[0]), set(conexao._CAMPOS_EVENTO))
        so_aca = self.get("?modulo=academico&limite=200").get_json()
        self.assertEqual(len(so_aca["itens"]), 5)
        self.assertEqual({e["modulo"] for e in so_aca["itens"]}, {"academico"})
        self.assertIsNone(so_aca["proximo_antes"])
        self.assertEqual(so_aca["itens"][-1]["origem"], "inicio")

    def test_parametros_invalidos(self) -> None:
        for q in ("?limite=0", "?limite=201", "?limite=abc", "?modulo=x", "?antes=ontem", "?antes=2026-11-16T12:00:00"):
            with self.subTest(q=q):
                r = self.get(q)
                self.assertEqual(r.status_code, 400)
                self.assertRegex(r.get_json()["error"], r"^[a-z_]+: ")

    def test_corte_dos_eventos(self) -> None:
        with patch.object(conexao, "EVENTOS_MAX_LINHAS", 6), patch.object(ka, "_EVENTOS_CORTE_A_CADA", 2):
            self._gerar(8)
        linhas = conexao.eventos_path().read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(linhas), 6)  # 16 eventos, corte no 8º anexo


class SemSegredosConexaoTest(_Worker):
    def test_status_eventos_respostas_e_logs_sem_valores(self) -> None:
        saida = io.StringIO()
        with self.assertLogs(level=logging.DEBUG) as logs, redirect_stdout(saida):
            logging.getLogger("session_keepalive").debug("inicio")
            self.publicar_os_dois()
            w = ka.Agendador(180, "jsf", relogio=self.relogio)
            for resposta in (None, _Resp(200, _VIEW_EXPIRED), requests.Timeout("vs-um-ficticio jsid-ficticio")):
                if resposta is not None:
                    self.resposta_post = resposta
                w.tick()
                self.relogio.avancar(seconds=180)
            self.resposta_get = _EXPIRADA
            self.publicar_os_dois()
            w.tick()
            conexao.salvar_pausa({"ativa": True, "motivo": "manutencao", "versao": 0})
            self.relogio.avancar(seconds=10)
            w.tick()
            h = {"Authorization": f"Bearer {_TOKEN}"}
            respostas = [
                self.client.get(r, headers=h).get_data(as_text=True)
                for r in ("/conexao/status", "/conexao/historico?limite=200", "/conexao/agenda")
            ]
        texto = "\n".join(logs.output) + saida.getvalue() + "".join(respostas)
        texto += conexao.status_path().read_text(encoding="utf-8")
        texto += conexao.eventos_path().read_text(encoding="utf-8")
        for valor in _VALORES + (_ID, _TOKEN, "d" * 32):
            self.assertNotIn(valor, texto)
        self.assertNotIn("JSESSIONID", texto.replace("JSESSIONID novo", ""))


if __name__ == "__main__":
    unittest.main()
