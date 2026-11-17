"""Intervalo aleatório do keepalive: agenda, agendamento, status e evidência da renovação.

Relógio e aleatoriedade injetados, HTTP ao SIAA simulado (Session.get/post),
sem dormir de verdade e sem rede. Contrato: docs/CONTRATO-INTERVALO-DIAGNOSTICO.md.
"""

from __future__ import annotations

import json
import random
import unittest
from contextlib import redirect_stdout
from datetime import timedelta

from src import conexao, renovacao, session_store
from src import session_keepalive as ka
from tests.test_conexao_agenda import _Dir, sp
from tests.test_conexao_status import _EXPIRADA, _TOKEN, _Worker
from tests.test_renovacao import EXECUTOR, T0, _Base as _BaseRenovacao

SAB = 21          # 2026-11-21 é sábado
SEG_SEGUINTE = 23  # 2026-11-23 é segunda


class Sorteio:
    """Fonte de aleatoriedade controlada: devolve valores da fila (ou o mínimo) e conta chamadas."""

    def __init__(self, *valores: int) -> None:
        self.fila = list(valores)
        self.chamadas: list[tuple[int, int]] = []

    def randint(self, a: int, b: int) -> int:
        self.chamadas.append((a, b))
        return self.fila.pop(0) if self.fila else a


class _Intervalo(_Worker):
    def worker(self, intervalo: int = 180, modo: str = "get", sorteio=None) -> ka.Agendador:
        with redirect_stdout(self.saida):
            return ka.Agendador(intervalo, modo, relogio=self.relogio, aleatorio=sorteio or Sorteio())

    def aleatorio(self, minimo: int = 5, maximo: int = 8, **campos) -> dict:
        base = {"ativa": False, "dias": [], "inicio": None, "fim": None, "intervalo_modo": "aleatorio",
                "intervalo_min_min": minimo, "intervalo_max_min": maximo}
        base.update(campos)
        return self.agenda(**base)

    def agendamento(self) -> dict | None:
        return (conexao.ler_status() or {}).get("worker", {}).get("agendamento")

    def proxima(self) -> str | None:
        return self.status_em(self.relogio())["worker"]["proxima_execucao"]


# ---------------------------------------------------------------------------
# Configuração na agenda
# ---------------------------------------------------------------------------

class AgendaIntervaloTest(_Dir):
    BASE = {"ativa": False, "dias": [], "inicio": None, "fim": None, "intervalo_s": None, "versao": 0}

    def test_validacao(self) -> None:
        a = {**self.BASE, "intervalo_modo": "aleatorio", "intervalo_min_min": 5, "intervalo_max_min": 8}
        invalidos = {
            "modo": {**a, "intervalo_modo": "sorteado"},
            "sem_min": {**a, "intervalo_min_min": None},
            "sem_max": {k: v for k, v in a.items() if k != "intervalo_max_min"},
            "min_zero": {**a, "intervalo_min_min": 0},
            "max_31": {**a, "intervalo_max_min": 31},
            "texto": {**a, "intervalo_min_min": "5"},
            "bool": {**a, "intervalo_max_min": True},
            "real": {**a, "intervalo_max_min": 8.0},
            "min_maior": {**a, "intervalo_min_min": 9},
            "fixo_fora_da_faixa": {**self.BASE, "intervalo_min_min": 40},
        }
        for nome, corpo in invalidos.items():
            with self.subTest(nome):
                with self.assertRaises(conexao.EntradaInvalida) as ctx:
                    conexao.salvar_agenda(corpo)
                self.assertRegex(str(ctx.exception), r"^[a-z_]+: .+")
        # Bordas válidas e min == max.
        for minimo, maximo in ((1, 30), (1, 1), (30, 30), (5, 8)):
            versao = conexao.ler_agenda()[0]["versao"]
            nova = conexao.salvar_agenda({**a, "intervalo_min_min": minimo, "intervalo_max_min": maximo,
                                          "versao": versao})
            self.assertEqual((nova["intervalo_min_min"], nova["intervalo_max_min"]), (minimo, maximo))
        # Fixo aceita null ou valores guardados (ignorados).
        versao = conexao.ler_agenda()[0]["versao"]
        fixo = conexao.salvar_agenda({**self.BASE, "intervalo_modo": "fixo", "intervalo_min_min": 5,
                                      "intervalo_max_min": 8, "versao": versao})
        self.assertEqual(conexao.limites_intervalo(fixo, 180), {"modo": "fixo", "fixo_s": 180, "min_s": 180,
                                                                "max_s": 180})

    def test_arquivo_de_producao_sem_os_campos_e_fixo(self) -> None:
        producao = {"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51",
                    "fuso": "America/Sao_Paulo", "intervalo_s": None, "versao": 4,
                    "atualizada_em": "2026-11-16T10:00:00Z"}
        conexao.agenda_path().write_text(json.dumps(producao), encoding="utf-8")
        agenda, ilegivel = conexao.ler_agenda()
        self.assertFalse(ilegivel)
        self.assertEqual((agenda["intervalo_modo"], agenda["intervalo_min_min"], agenda["intervalo_max_min"]),
                         ("fixo", None, None))
        self.assertEqual(conexao.limites_intervalo(agenda, 180)["max_s"], 180)
        # PUT sem os campos novos (painel antigo) continua válido e fica fixo.
        nova = conexao.salvar_agenda({k: v for k, v in producao.items() if k not in ("fuso", "atualizada_em")})
        self.assertEqual((nova["versao"], nova["intervalo_modo"]), (5, "fixo"))

    def test_rotas(self) -> None:
        corpo = {**self.BASE, "intervalo_modo": "aleatorio", "intervalo_min_min": 5, "intervalo_max_min": 8}
        r = self.client.put("/conexao/agenda", json=corpo, headers=self.auth())
        self.assertEqual(r.status_code, 200)
        ag = r.get_json()["agenda"]
        self.assertEqual((ag["intervalo_modo"], ag["intervalo_min_min"], ag["intervalo_max_min"], ag["versao"]),
                         ("aleatorio", 5, 8, 1))
        ruim = self.client.put("/conexao/agenda", json={**corpo, "versao": 1, "intervalo_max_min": 4},
                               headers=self.auth())
        self.assertEqual(ruim.status_code, 400)
        self.assertTrue(ruim.get_json()["error"].startswith("intervalo_max_min: "))
        conflito = self.client.put("/conexao/agenda", json=corpo, headers=self.auth())
        self.assertEqual((conflito.status_code, conflito.get_json()), (409, {"error": "versao", "atual": 1}))
        st = self.client.get("/conexao/status", headers=self.auth()).get_json()
        self.assertEqual((st["agenda"]["intervalo_modo"], st["agenda"]["intervalo_min_min"],
                          st["agenda"]["intervalo_max_min"]), ("aleatorio", 5, 8))


# ---------------------------------------------------------------------------
# Agendamento no worker
# ---------------------------------------------------------------------------

class SorteioTest(_Intervalo):
    def test_sorteio_dentro_dos_limites_e_bordas(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        for valor in (300, 480, 412):
            with self.subTest(valor=valor):
                s = Sorteio(valor)
                w = self.worker(sorteio=s)
                self.relogio.avancar(hours=1)  # agendamento anterior já vencido
                self.assertEqual(self.tick(w)["acao"], "ciclo")
                self.assertEqual(s.chamadas, [(300, 480)])
                fim = self.relogio()
                ag = self.agendamento()
                self.assertEqual(ag["intervalo_sorteado_s"], valor)
                self.assertEqual(ag["modo"], "aleatorio")
                self.assertEqual(conexao.parse_iso(ag["proxima_execucao"]), fim + timedelta(seconds=valor))
                self.assertEqual(conexao.parse_iso(ag["base"]), fim)
                self.assertEqual(ag["config_versao"], conexao.ler_agenda()[0]["versao"])
                st = self.status_em(fim)
                self.assertEqual(st["worker"]["proxima_execucao"], conexao.iso(fim + timedelta(seconds=valor)))
                self.assertEqual((st["worker"]["intervalo_s"], st["worker"]["intervalo_sorteado_s"]), (valor, valor))
                self.assertEqual((st["worker"]["intervalo_modo"], st["worker"]["intervalo_min_s"],
                                  st["worker"]["intervalo_max_s"]), ("aleatorio", 300, 480))
                for m in session_store.VALID_MODULES:
                    self.assertEqual(st["modulos"][m]["proxima_execucao"], st["worker"]["proxima_execucao"])
        # Valor fora da faixa vindo da fonte nunca escapa dos limites.
        s = Sorteio(10_000)
        w = self.worker(sorteio=s)
        self.relogio.avancar(hours=1)
        self.tick(w)
        self.assertEqual(self.agendamento()["intervalo_sorteado_s"], 480)

    def test_min_igual_max_e_fonte_real(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(7, 7)
        w = self.worker(sorteio=random.SystemRandom())
        sorteados = []
        for _ in range(5):
            r = self.tick(w)
            self.assertEqual(r["acao"], "ciclo")
            sorteados.append(self.agendamento()["intervalo_sorteado_s"])
            self.relogio.avancar(seconds=420)
        self.assertEqual(set(sorteados), {420})
        self.aleatorio(1, 30)
        w = self.worker(sorteio=random.Random(1234))
        for _ in range(30):
            self.relogio.avancar(hours=1)
            self.tick(w)
            self.assertTrue(60 <= self.agendamento()["intervalo_sorteado_s"] <= 1800)

    def test_padrao_usa_system_random(self) -> None:
        with redirect_stdout(self.saida):
            w = ka.Agendador(180, "get", relogio=self.relogio)
        self.assertIsInstance(w._aleatorio, random.SystemRandom)

    def test_um_sorteio_por_ciclo_e_leituras_nao_reagendam(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        s = Sorteio(400, 300, 480)
        w = self.worker(sorteio=s)
        h = {"Authorization": f"Bearer {_TOKEN}"}
        ciclos = 0
        for _ in range(130):  # 1300 s em ticks de 10 s
            r = self.tick(w)
            if r["acao"] == "ciclo":
                ciclos += 1
            antes = self.agendamento()
            # Polling do painel e leituras da API: nada muda e nada é sorteado.
            self.client.get("/conexao/status", headers=h)
            self.client.get("/conexao/agenda", headers=h)
            self.client.get("/conexao/diagnostico", headers=h)
            conexao.status_publico(self.relogio())
            renovacao.status(self.relogio())
            self.assertEqual(self.agendamento(), antes)
            self.relogio.avancar(seconds=10)
        self.assertEqual(len(s.chamadas), ciclos)
        self.assertEqual(ciclos, 4)  # 0, 400, 700, 1180
        self.assertEqual(len(self.gets), 2 * ciclos)
        origens = [e["origem"] for e in self.eventos() if e["modulo"] == "academico"]
        self.assertEqual(origens, ["inicio", "agendada", "agendada", "agendada"])

    def test_espera_sem_ping_ate_a_agendada(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(450))
        self.tick(w)
        n = self.requisicoes()
        for _ in range(44):
            self.relogio.avancar(seconds=10)
            r = self.tick(w)
            self.assertEqual(r["acao"], "aguardando")
            self.assertLessEqual(r["dormir"], ka.TICK_MAX_S)
        self.assertEqual(self.requisicoes(), n)
        self.relogio.avancar(seconds=10)  # 450 s
        self.assertEqual(self.tick(w)["acao"], "ciclo")


class ReinicioTest(_Intervalo):
    def test_reinicio_preserva_o_agendamento(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w1 = self.worker(sorteio=Sorteio(470))
        self.tick(w1)
        ag = self.agendamento()
        proxima = conexao.parse_iso(ag["proxima_execucao"])
        self.relogio.avancar(seconds=200)
        s2 = Sorteio(300)
        w2 = self.worker(sorteio=s2)  # processo novo
        n = self.requisicoes()
        for _ in range(26):
            self.assertEqual(self.tick(w2)["acao"], "aguardando")
            self.assertEqual(self.agendamento()["proxima_execucao"], ag["proxima_execucao"])  # não adia
            self.relogio.avancar(seconds=10)
        self.assertEqual((s2.chamadas, self.requisicoes()), ([], n))  # não sorteia de novo
        self.relogio.t = proxima
        r = self.tick(w2)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "inicio"))
        self.assertEqual(len(s2.chamadas), 1)

    def test_agendada_no_passado_executa_ja(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        self.tick(self.worker(sorteio=Sorteio(300)))
        self.relogio.avancar(minutes=20)  # worker ficou parado
        w2 = self.worker()
        self.assertEqual(self.tick(w2)["acao"], "ciclo")

    def test_agendada_distante_e_limitada(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        self.tick(self.worker(sorteio=Sorteio(300)))
        bruto = conexao.ler_status()
        agora = self.relogio()
        bruto["worker"]["agendamento"]["proxima_execucao"] = conexao.iso(agora + timedelta(hours=5), ms=True)
        conexao.gravar_status(bruto)
        s = Sorteio()
        w2 = self.worker(sorteio=s)
        self.assertEqual(self.tick(w2)["acao"], "aguardando")
        limite = agora + timedelta(seconds=480)
        self.assertEqual(conexao.parse_iso(self.agendamento()["proxima_execucao"]), limite)
        self.assertEqual(self.proxima(), conexao.iso(limite))
        self.relogio.t = limite - timedelta(seconds=1)
        self.assertEqual(self.tick(w2)["acao"], "aguardando")  # o limite não anda junto com o relógio
        self.relogio.t = limite
        self.assertEqual(self.tick(w2)["acao"], "ciclo")
        self.assertEqual(len(s.chamadas), 1)

    def test_relogio_regressivo_no_reinicio_nao_espera_o_passado(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        self.tick(self.worker(sorteio=Sorteio(480)))
        self.relogio.avancar(hours=-1)
        self.assertEqual(self.tick(self.worker())["acao"], "ciclo")

    def test_fixo_reinicio_mantem_a_cadencia(self) -> None:
        self.publicar_os_dois()
        self.tick(self.worker(180))
        self.relogio.avancar(seconds=60)
        w2 = self.worker(180)
        self.assertEqual(self.tick(w2)["acao"], "aguardando")
        self.relogio.avancar(seconds=120)
        self.assertEqual(self.tick(w2)["acao"], "ciclo")
        ag = self.agendamento()
        self.assertEqual((ag["modo"], ag["intervalo_sorteado_s"]), ("fixo", 180))


class MudancaDeConfigTest(_Intervalo):
    def test_encurtar_limita_sem_novo_sorteio_e_aumentar_nao_adia(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        s = Sorteio(480, 120)
        w = self.worker(sorteio=s)
        self.tick(w)
        fim = self.relogio()
        self.relogio.avancar(seconds=60)
        self.aleatorio(1, 2)  # máximo novo 120 s
        self.assertEqual(self.tick(w)["acao"], "aguardando")
        self.assertEqual(len(s.chamadas), 1)
        limite = self.relogio() + timedelta(seconds=120)
        self.assertEqual(conexao.parse_iso(self.agendamento()["proxima_execucao"]), limite)
        self.assertEqual(self.agendamento()["intervalo_sorteado_s"], 480)  # o sorteio não muda
        self.relogio.avancar(seconds=30)
        self.aleatorio(20, 30)  # aumentar não adia
        self.tick(w)
        self.assertEqual(conexao.parse_iso(self.agendamento()["proxima_execucao"]), limite)
        self.relogio.t = limite
        self.assertEqual(self.tick(w)["acao"], "ciclo")
        self.assertEqual(s.chamadas, [(300, 480), (1200, 1800)])  # sorteio novo só no fim do ciclo
        self.assertGreater(limite, fim)

    def test_aleatorio_para_fixo_e_volta(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(180, sorteio=Sorteio(480))
        self.tick(w)
        self.relogio.avancar(seconds=30)
        self.agenda(ativa=False, intervalo_modo="fixo", intervalo_min_min=5, intervalo_max_min=8)
        self.assertEqual(self.tick(w)["acao"], "aguardando")
        self.assertEqual(conexao.parse_iso(self.agendamento()["proxima_execucao"]),
                         self.relogio() + timedelta(seconds=180))
        self.relogio.avancar(seconds=180)
        self.assertEqual(self.tick(w)["acao"], "ciclo")
        self.assertEqual(self.agendamento()["modo"], "fixo")
        self.assertEqual(self.status_em(self.relogio())["worker"]["intervalo_s"], 180)


class JanelaEPausaTest(_Intervalo):
    def test_sabado_2351_ate_segunda_0730(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8, ativa=True, dias=[0, 1, 2, 3, 4, 5], inicio="07:30", fim="23:51")
        self.relogio.t = sp(2026, 11, SAB, 23, 45)
        s = Sorteio(480, 300)
        w = self.worker(sorteio=s)
        self.assertEqual(self.tick(w)["acao"], "ciclo")  # agendada para 23:53, depois do fechamento
        n = self.requisicoes()
        self.relogio.t = sp(2026, 11, SAB, 23, 51)
        self.assertEqual(self.tick(w)["acao"], "fora_da_agenda")
        self.assertIsNone(self.agendamento())
        st = self.status_em(self.relogio())
        self.assertIsNone(st["worker"]["proxima_execucao"])
        self.assertEqual({m["proxima_execucao"] for m in st["modulos"].values()}, {None})
        # Domingo inteiro e madrugada de segunda: nenhum ping, nenhum sorteio.
        while self.relogio() < sp(2026, 11, SEG_SEGUINTE, 7, 30) - timedelta(minutes=7):
            self.relogio.avancar(minutes=7)
            self.assertEqual(self.tick(w)["acao"], "fora_da_agenda")
        self.assertEqual((self.requisicoes(), len(s.chamadas)), (n, 1))
        self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "fora_da_agenda")
        # Reabertura: verificação imediata, sem esperar intervalo; o sorteio vem depois.
        self.relogio.t = sp(2026, 11, SEG_SEGUINTE, 7, 30)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "reabertura"))
        self.assertEqual(len(s.chamadas), 2)
        self.assertEqual(self.proxima(), conexao.iso(self.relogio() + timedelta(seconds=300)))

    def test_reinicio_com_janela_fechada_reabre_imediato(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8, ativa=True, dias=[0, 1, 2, 3, 4, 5], inicio="07:30", fim="23:51")
        self.relogio.t = sp(2026, 11, SAB, 23, 50)
        self.tick(self.worker(sorteio=Sorteio(480)))
        self.relogio.t = sp(2026, 11, 22, 12, 0)  # domingo
        w2 = self.worker()
        self.assertEqual(self.tick(w2)["acao"], "fora_da_agenda")
        self.assertIsNone(self.agendamento())
        self.relogio.t = sp(2026, 11, SEG_SEGUINTE, 7, 30)
        self.assertEqual(self.tick(w2)["origem"], "reabertura")

    def test_pausa_manual(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        s = Sorteio(480, 300)
        w = self.worker(sorteio=s)
        self.tick(w)
        n = self.requisicoes()
        self.relogio.avancar(seconds=20)
        self.pausa(True)
        for _ in range(100):
            self.assertEqual(self.tick(w)["acao"], "pausa_manual")
            self.relogio.avancar(seconds=10)
        self.assertIsNone(self.agendamento())
        self.assertIsNone(self.status_em(self.relogio())["worker"]["proxima_execucao"])
        self.assertEqual((self.requisicoes(), len(s.chamadas)), (n, 1))
        self.pausa(False)
        r = self.tick(w)
        self.assertEqual((r["acao"], r["origem"]), ("ciclo", "reabertura"))
        self.assertEqual(len(s.chamadas), 2)


# ---------------------------------------------------------------------------
# desatualizada
# ---------------------------------------------------------------------------

class DesatualizadaTest(_Intervalo):
    def test_espera_legitima_de_8_min_nao_e_desatualizada(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(480))
        self.tick(w)
        for _ in range(47):
            self.relogio.avancar(seconds=10)
            self.assertEqual(self.tick(w)["acao"], "aguardando")
            self.assertEqual(self.status_em(self.relogio())["modulos"]["academico"]["estado"], "valida")

    def test_passou_da_agendada_mais_folga(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(480))
        self.tick(w)
        agendada = conexao.parse_iso(self.agendamento()["proxima_execucao"])
        bruto = conexao.ler_status()

        def visto(momento) -> None:
            # Worker vivo (visto recente) que não verificou depois da agendada.
            bruto["worker"]["visto_em"] = conexao.iso(momento)
            conexao.gravar_status(bruto)

        folga = conexao.FOLGA_AGENDADA_S
        visto(agendada + timedelta(seconds=folga - 5))
        self.assertEqual(self.status_em(agendada + timedelta(seconds=folga))["modulos"]["academico"]["estado"],
                         "valida")
        self.assertEqual(self.status_em(agendada + timedelta(seconds=folga + 1))["modulos"]["academico"]["estado"],
                         "desatualizada")

    def test_worker_parado(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(480))
        self.tick(w)
        self.relogio.avancar(seconds=60)
        self.tick(w)
        visto = self.relogio()
        # Agendada a 480 s: só o visto_em (VISTO_MAX_S) acusa o worker parado.
        limite = conexao.VISTO_MAX_S
        self.assertEqual(self.status_em(visto + timedelta(seconds=limite))["modulos"]["academico"]["estado"], "valida")
        self.assertEqual(self.status_em(visto + timedelta(seconds=limite + 1))["modulos"]["academico"]["estado"],
                         "desatualizada")

    def test_ciclos_so_adiados_viram_desatualizada(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(480, 300, 300, 300))
        self.tick(w)
        w._ciclo = lambda: [ka._adiado(m, "desconhecido") for m in session_store.VALID_MODULES]
        estados = []
        limite = 480 + conexao.FOLGA_AGENDADA_S  # maior espera + folga, a partir da verificação real em t0
        for _ in range(limite // 10 + 20):
            self.relogio.avancar(seconds=10)
            self.tick(w)
            estados.append(self.status_em(self.relogio())["modulos"]["academico"]["estado"])
        self.assertEqual(estados[: limite // 10], ["valida"] * (limite // 10))
        self.assertIn("desatualizada", estados[limite // 10:])


# ---------------------------------------------------------------------------
# Renovação: evidência fresca com o maior intervalo do modo em vigor
# ---------------------------------------------------------------------------

class EvidenciaFrescaAleatoriaTest(_BaseRenovacao):
    def preparar(self, modo: str) -> None:
        versao = conexao.ler_agenda()[0]["versao"]
        corpo = {"ativa": False, "versao": versao, "intervalo_modo": modo,
                 "intervalo_min_min": 5, "intervalo_max_min": 8}
        conexao.salvar_agenda(corpo)
        self.ativar()
        self.expira("financeiro", intervalo=180)
        bruto = conexao.ler_status()
        if modo == "aleatorio":
            bruto["worker"].update({"intervalo_modo": "aleatorio", "intervalo_min_s": 300, "intervalo_max_s": 480,
                                    "intervalo_s": 310})
        else:
            bruto["worker"].update({"intervalo_modo": "fixo", "intervalo_min_s": 180, "intervalo_max_s": 180})
        conexao.gravar_status(bruto)

    def test_aleatorio_5_a_8_min(self) -> None:
        self.preparar("aleatorio")
        limite = 2 * 480 + 60
        self.assertEqual(self.sondar(T0 + timedelta(seconds=limite + 1)), {"acao": "nenhuma"})
        self.assertEqual(self.status(T0 + timedelta(seconds=limite + 1))["motivo_estado"], "evidencia_nao_fresca")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=limite))["acao"], "renovar")

    def test_fixo_continua_com_o_fixo(self) -> None:
        self.preparar("fixo")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=2 * 180 + 61)), {"acao": "nenhuma"})
        self.assertEqual(self.sondar(T0 + timedelta(seconds=2 * 180 + 60), EXECUTOR)["acao"], "renovar")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Casos da revisão independente (ciclo lento, fim de pausa, troca de modo)
# ---------------------------------------------------------------------------

class RevisaoDesatualizadaTest(_Intervalo):
    def test_ciclo_lento_no_fixo_nao_vira_desatualizada(self) -> None:
        # Produção: fixo 180 s. Um ciclo de 250 s (timeouts do SIAA) em andamento:
        # agendada vencida há 250 s e visto_em com 250 s, sem verificação nova ainda.
        self.publicar_os_dois()
        w = self.worker(180)
        self.tick(w)
        agendada = conexao.parse_iso(self.agendamento()["proxima_execucao"])
        momento = agendada + timedelta(seconds=250)
        bruto = conexao.ler_status()
        bruto["worker"]["visto_em"] = conexao.iso(agendada)  # último tick antes de o ciclo começar
        conexao.gravar_status(bruto)
        self.assertEqual(self.status_em(momento)["modulos"]["academico"]["estado"], "valida")

    def test_fim_de_pausa_de_disponibilidade_no_aleatorio_nao_acusa_atraso(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(5, 8)
        w = self.worker(sorteio=Sorteio(480, 480, 480, 480, 480, 480, 480, 480, 480))
        self.tick(w)
        # 45 min de ciclos adiados por pausa de disponibilidade (rodam no prazo, sem sondar).
        w._ciclo = lambda: [ka._adiado(m, "pausa") for m in session_store.VALID_MODULES]
        for _ in range(45 * 6):
            self.relogio.avancar(seconds=10)
            self.tick(w)
        # A pausa termina; até o próximo ciclo agendado o módulo não fica "desatualizada".
        st = self.status_em(self.relogio())
        self.assertNotEqual(st["modulos"]["academico"]["estado"], "desatualizada")
        self.assertIsNotNone((conexao.ler_status() or {}).get("ultimo_adiado_pausa"))

    def test_troca_de_aleatorio_para_fixo_nao_alarga_a_evidencia(self) -> None:
        self.publicar_os_dois()
        self.aleatorio(25, 30)
        w = self.worker(sorteio=Sorteio(1800))
        self.tick(w)
        self.assertEqual(conexao.espera_maxima_s(conexao.status_publico(self.relogio())["worker"],
                                                 conexao.ler_agenda()[0]), 1800)
        self.agenda(ativa=False, dias=[], inicio=None, fim=None, intervalo_s=180, intervalo_modo="fixo",
                    intervalo_min_min=None, intervalo_max_min=None)
        st = conexao.status_publico(self.relogio())
        self.assertEqual(conexao.espera_maxima_s(st["worker"], conexao.ler_agenda()[0]), 180)
