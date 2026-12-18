"""Alertas escalonados (proposta, desligada por padrão): offline, relógio injetado, transporte simulado.

Nenhuma notificação real: o transporte é ``tests.test_alertas.Simulado`` (memória). O estado dos
alertas passa por JSON entre ciclos para provar que reinício não duplica.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src import alertas, conexao, renovacao
from src.alertas_escalonados import ConfigEscalonada
from tests.test_alertas import AGENDA, SENSIVEIS, T0, Simulado, _inst

iso = conexao.iso
LIGADA = alertas.Config(esc=ConfigEscalonada(ativo=True))
CONF = iso(T0 - timedelta(hours=1))  # última confirmação válida antes da queda


def _st(mods: dict | None = None, *, pausa=False, disp="disponivel", conf=CONF) -> dict:
    mods = mods or {}
    return {"modulos": {m: {"estado": mods.get(m, "valida"),
                            "ultima_confirmacao": conf if mods.get(m, "valida") != "valida" else None}
                        for m in ("academico", "financeiro")},
            "pausa_manual": {"ativa": pausa}, "disponibilidade": {"estado": disp}}


def _i(agora, mods=None, *, pausa=False, episodio=None, execucao=None, config=None, agenda=AGENDA, conf=CONF):
    inst = _inst(agora, episodio=episodio, agenda=agenda)
    inst["status_publico"] = _st(mods, pausa=pausa, conf=conf)
    if execucao is not None:
        inst["renovacao"]["execucao_atual"] = execucao
    if config is not None:
        inst["renovacao"]["config"] = config
    return inst


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        p = patch.object(renovacao, "modulos_ativos", return_value=("academico", "financeiro"))
        p.start()
        self.addCleanup(p.stop)
        self.t = Simulado()
        self.estado: dict = {}

    def ciclo(self, inst, agora, cfg=LIGADA):
        # Reinício a cada ciclo: o estado passa pelo disco (JSON) como no serviço.
        self.estado = json.loads(json.dumps(self.estado))
        return alertas.ciclo(inst, agora, cfg, self.t, self.estado)

    def correr(self, inicio, minutos, fab, passo_s=60, cfg=LIGADA):
        for k in range(int(minutos * 60 // passo_s) + 1):
            agora = inicio + timedelta(seconds=k * passo_s)
            self.ciclo(fab(agora), agora, cfg)
        return inicio + timedelta(minutes=minutos)

    def publico(self) -> dict:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            path.write_text(json.dumps(self.estado), encoding="utf-8")
            corpo, codigo = alertas.publico(path)
        self.assertEqual(codigo, 200)
        return corpo

    def ev(self, tipo=None):
        return [(m["evento"], m["tipo"]) for m in self.t.recebidas if tipo is None or m["tipo"] == tipo]


class ConfigTest(unittest.TestCase):
    def test_padrao_desligado_e_limites_propostos(self) -> None:
        c = ConfigEscalonada.do_ambiente({})
        self.assertFalse(c.ativo)
        self.assertEqual((c.modulo_min, c.episodio_min, c.recorrencia_min, c.pendente_min, c.prazo_s,
                          c.suspensa_min, c.recuperacao), (15, 30, 60, 5, 600, 240, True))
        self.assertFalse(alertas.Config().esc.ativo)

    def test_ambiente_configura_e_ignora_lixo(self) -> None:
        c = ConfigEscalonada.do_ambiente({"SIAA_ALERTAS_ESCALONADOS": "1", "SIAA_ESC_MODULO_MIN": "20",
                                          "SIAA_ESC_PRAZO_S": "5", "SIAA_ESC_EPISODIO_MIN": "x",
                                          "SIAA_ESC_DESLIGADOS": "recorrencia, inexistente",
                                          "SIAA_ESC_RECUPERACAO": "0"})
        self.assertTrue(c.ativo)
        self.assertEqual((c.modulo_min, c.prazo_s, c.episodio_min, c.recuperacao), (20, 60, 30, False))
        self.assertEqual(c.desligados, frozenset({"recorrencia"}))
        self.assertFalse(c.liga("recorrencia"))


class DesligadoTest(_Base):
    def test_desligado_nada_muda(self) -> None:
        cfg = alertas.Config()
        self.correr(T0, 90, lambda a: _i(a, {"academico": "expirada"}), cfg=cfg)
        self.assertEqual(self.t.recebidas, [])
        self.assertNotIn("escalonados", self.estado)

    def test_desligar_depois_de_aberto_some_sem_aviso(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])
        self.ciclo(_i(T0 + timedelta(minutes=17), {"academico": "expirada"}), T0 + timedelta(minutes=17),
                   alertas.Config())
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])
        self.assertEqual(self.estado["incidentes"], {})


class ModuloTest(_Base):
    def test_abre_aos_15_min_uma_vez_e_so_no_modulo_caido(self) -> None:
        self.correr(T0, 14, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual(self.t.recebidas, [])
        self.correr(T0 + timedelta(minutes=15), 30, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])
        msg = self.t.recebidas[0]
        self.assertEqual(msg["nivel"], "aviso")
        self.assertIn("Acadêmico", msg["texto"])

    def test_dois_modulos_dois_incidentes_com_identidades_distintas(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada", "financeiro": "indisponivel"}))
        ids = {m["id_entrega"] for m in self.t.recebidas}
        self.assertEqual(len(ids), 2)
        pub = self.publico()
        self.assertEqual(sorted(a["modulo"] for a in pub["abertos"]), ["Acadêmico", "Financeiro"])
        self.assertEqual({a["nivel"] for a in pub["abertos"]}, {"aviso"})

    def test_tempo_de_agenda_fechada_nao_conta(self) -> None:
        # 23:40 BRT de segunda: 11 min até fechar às 23:51; a noite não conta; volta às 07:30.
        noite = datetime(2026, 11, 24, 2, 40, tzinfo=timezone.utc)
        self.correr(noite, 11, lambda a: _i(a, {"academico": "expirada"}))
        self.correr(noite + timedelta(minutes=12), 60, lambda a: _i(a, {"academico": "fora_da_agenda"}))
        manha = datetime(2026, 11, 24, 10, 30, tzinfo=timezone.utc)  # 07:30 BRT
        self.ciclo(_i(manha, {"academico": "expirada"}), manha)
        self.assertEqual(self.t.recebidas, [], "não abre na reabertura com o tempo da noite")
        self.correr(manha + timedelta(minutes=1), 4, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])

    def test_pausa_manual_congela_sem_abrir_nem_fechar(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        fim = self.correr(T0 + timedelta(minutes=17), 120, lambda a: _i(a, {"academico": "pausa_manual"}, pausa=True))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])
        self.assertEqual(len(self.estado["incidentes"]), 1)
        # Status com "expirada" mas pausa ativa: também não acumula nem abre nada novo.
        self.correr(fim, 30, lambda a: _i(a, {"academico": "pausa_manual", "financeiro": "expirada"}, pausa=True))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])

    def test_recuperacao_so_com_sessao_valida(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        for neutro in ("desatualizada", "sem_dados", "fora_da_agenda"):
            self.ciclo(_i(T0 + timedelta(minutes=17), {"academico": neutro}), T0 + timedelta(minutes=17))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])
        self.ciclo(_i(T0 + timedelta(minutes=20)), T0 + timedelta(minutes=20))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel"), ("recuperado", "modulo_indisponivel")])
        self.assertIn("recuperação confirmada", self.t.recebidas[-1]["texto"])

    def test_status_ilegivel_nao_fecha(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        inst = _i(T0 + timedelta(minutes=17))
        inst["status_publico"] = None
        self.ciclo(inst, T0 + timedelta(minutes=17))
        self.assertEqual(len(self.estado["incidentes"]), 1)

    def test_memoria_perdida_reenvia_com_o_mesmo_id(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        primeiro = self.t.recebidas[0]["id_entrega"]
        self.estado = {}
        self.correr(T0 + timedelta(minutes=17), 16, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual([m["id_entrega"] for m in self.t.recebidas], [primeiro, primeiro])

    def test_falha_de_transporte_repete_o_mesmo_id_sem_duplicar(self) -> None:
        self.t.falhar = 2
        self.correr(T0, 18, lambda a: _i(a, {"academico": "expirada"}))
        self.assertEqual(self.ev(), [("alerta", "modulo_indisponivel")])


class RecorrenciaTest(_Base):
    def cair_e_voltar(self):
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}))
        self.ciclo(_i(T0 + timedelta(minutes=17)), T0 + timedelta(minutes=17))
        return T0 + timedelta(minutes=17)

    def test_nova_queda_ate_60_min_abre_recorrencia_sem_repetir_indisponivel(self) -> None:
        volta = self.cair_e_voltar()
        conf2 = iso(volta)
        self.correr(volta + timedelta(minutes=30), 30, lambda a: _i(a, {"academico": "expirada"}, conf=conf2))
        self.assertEqual(self.ev()[2:], [("alerta", "recorrencia")])
        self.assertEqual(self.t.recebidas[2]["nivel"], "atencao")
        self.ciclo(_i(volta + timedelta(minutes=61)), volta + timedelta(minutes=61))
        self.assertEqual(self.ev()[-1], ("recuperado", "recorrencia"))

    def test_nova_queda_depois_de_60_min_nao_e_recorrencia(self) -> None:
        volta = self.cair_e_voltar()
        self.correr(volta + timedelta(minutes=61), 16, lambda a: _i(a, {"academico": "expirada"}, conf=iso(volta)))
        self.assertEqual(self.ev()[2:], [("alerta", "modulo_indisponivel")])

    def test_oscilacao_inconclusiva_nao_e_recorrencia(self) -> None:
        volta = self.cair_e_voltar()
        self.ciclo(_i(volta + timedelta(minutes=5), {"academico": "inconclusiva"}, conf=iso(volta)),
                   volta + timedelta(minutes=5))
        self.assertEqual(len(self.t.recebidas), 2)


def _ep(desde, execucoes=1, limite=3):
    return {"id": "ep-" + "b" * 16, "desde": iso(desde, ms=True), "modulos": ["academico"], "bloqueado": False,
            "modulos_estado": {"academico": {"bloqueado": False}},
            "orcamento": {"limite": limite, "execucoes": execucoes}}


class EpisodioTest(_Base):
    def test_30_min_depois_orcamento_esgotado_sobe_de_nivel_na_mesma_ocorrencia(self) -> None:
        desde = T0
        self.correr(T0, 29, lambda a: _i(a, episodio=_ep(desde)))
        self.assertEqual(self.ev("episodio"), [])
        self.correr(T0 + timedelta(minutes=30), 5, lambda a: _i(a, episodio=_ep(desde)))
        self.assertEqual(self.ev("episodio"), [("alerta", "episodio")])
        self.correr(T0 + timedelta(minutes=40), 20, lambda a: _i(a, episodio=_ep(desde, execucoes=3)))
        self.assertEqual(self.ev("episodio"), [("alerta", "episodio"), ("escalado", "episodio")])
        abert, esc = [m for m in self.t.recebidas if m["tipo"] == "episodio"]
        self.assertEqual((abert["nivel"], esc["nivel"]), ("atencao", "critico"))
        self.assertNotEqual(abert["id_entrega"], esc["id_entrega"])
        oc = {i["ocorrencia"] for i in self.estado["incidentes"].values()}
        self.assertEqual(len(oc), 1)
        self.assertEqual([a["nivel"] for a in self.publico()["abertos"]], ["critico"])
        self.ciclo(_i(T0 + timedelta(minutes=61)), T0 + timedelta(minutes=61))
        self.assertEqual(self.ev("episodio")[-1], ("recuperado", "episodio"))

    def test_orcamento_esgotado_antes_de_30_min_abre_critico(self) -> None:
        self.ciclo(_i(T0, episodio=_ep(T0 - timedelta(minutes=5), execucoes=3)), T0)
        self.assertEqual([m["nivel"] for m in self.t.recebidas], ["critico"])

    def test_agenda_fechada_congela_episodio(self) -> None:
        noite = datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc)  # 00:00 BRT, fora da agenda
        self.correr(noite, 60, lambda a: _i(a, episodio=_ep(noite - timedelta(hours=2))))
        self.assertEqual(self.ev("episodio"), [])


class ExecucaoTest(_Base):
    def ex(self, estado, criada, inicio=None):
        return {"estado": estado, "criada_em": iso(criada, ms=True),
                "inicio": iso(inicio, ms=True) if inicio else None}

    def test_pendente_sem_executor_5_min(self) -> None:
        self.ciclo(_i(T0, execucao=self.ex("pendente", T0 - timedelta(minutes=4))), T0)
        self.assertEqual(self.t.recebidas, [])
        self.ciclo(_i(T0 + timedelta(minutes=1), execucao=self.ex("pendente", T0 - timedelta(minutes=4))),
                   T0 + timedelta(minutes=1))
        self.assertEqual(self.ev(), [("alerta", "execucao_pendente")])
        self.ciclo(_i(T0 + timedelta(minutes=2)), T0 + timedelta(minutes=2))
        self.assertEqual(self.ev()[-1], ("recuperado", "execucao_pendente"))

    def test_acima_do_prazo(self) -> None:
        ex = self.ex("em_execucao", T0 - timedelta(seconds=620), T0 - timedelta(seconds=600))
        self.ciclo(_i(T0, execucao=ex), T0)
        self.assertEqual(self.t.recebidas, [])
        self.ciclo(_i(T0 + timedelta(seconds=30), execucao=ex), T0 + timedelta(seconds=30))
        self.assertEqual([(m["evento"], m["tipo"], m["nivel"]) for m in self.t.recebidas],
                         [("alerta", "execucao_prazo", "critico")])


class SuspensaTest(_Base):
    def test_ciclo_perdido_nao_vira_tempo_de_suspensao(self) -> None:
        cfg = {"ativa": True, "suspensa": True, "versao": 3, "atualizada_em": iso(T0)}
        self.correr(T0, 300, lambda a: _i(a, config=cfg), passo_s=600)  # ciclos de 10 min: no máximo 2 min cada
        self.assertEqual(self.t.recebidas, [])

    def test_suspensa_conta_so_agenda_aberta(self) -> None:
        cfg = {"ativa": True, "suspensa": True, "versao": 3, "atualizada_em": iso(T0)}
        self.correr(T0, 239, lambda a: _i(a, config=cfg))
        self.assertEqual(self.t.recebidas, [])
        self.correr(T0 + timedelta(minutes=240), 10, lambda a: _i(a, config=cfg))
        self.assertEqual(self.ev(), [("alerta", "renovacao_suspensa")])
        self.ciclo(_i(T0 + timedelta(minutes=251), config=dict(cfg, suspensa=False)), T0 + timedelta(minutes=251))
        self.assertEqual(self.ev()[-1], ("recuperado", "renovacao_suspensa"))

    def test_noite_nao_conta(self) -> None:
        noite = datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc)  # 00:00 BRT
        cfg = {"ativa": True, "suspensa": True, "versao": 3, "atualizada_em": iso(noite)}
        self.correr(noite, 400, lambda a: _i(a, config=cfg), passo_s=120)
        self.assertEqual(self.t.recebidas, [])


class TextosTest(_Base):
    def test_sem_dado_sensivel(self) -> None:
        self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}, episodio=_ep(T0 - timedelta(minutes=40), 3)))
        texto = json.dumps(self.t.recebidas, ensure_ascii=False) + json.dumps(self.publico(), ensure_ascii=False)
        for s in SENSIVEIS:
            self.assertNotIn(s, texto)
        self.assertNotIn("b" * 16, texto)


if __name__ == "__main__":
    unittest.main()


class CoberturaTest(_Base):
    """Executor sem sinal e execução pendente: mesma causa provável, uma notificação só."""

    def i(self, agora, executor_s, pendente_desde=None):
        inst = _i(agora)
        # Parado (> 180 s): visto_em fixo, como no serviço real; vivo: recente.
        visto = T0 - timedelta(seconds=400) if executor_s > 180 else agora - timedelta(seconds=executor_s)
        inst["renovacao"]["executor"]["visto_em"] = iso(visto)
        if pendente_desde is not None:
            inst["renovacao"]["execucao_atual"] = {"estado": "pendente", "criada_em": iso(pendente_desde, ms=True),
                                                   "inicio": None}
        return inst

    def test_executor_parado_cobre_a_pendente(self) -> None:
        criada = T0 - timedelta(minutes=6)
        self.ciclo(self.i(T0, 400, criada), T0)
        self.assertEqual(self.ev(), [("alerta", "executor")])
        pend = [i for i in self.estado["incidentes"].values() if i["tipo"] == "execucao_pendente"]
        self.assertEqual((len(pend), pend[0]["avisado"], pend[0]["coberto_por"]), (1, False, "executor"))
        cob = self.publico()["cobertos"]
        self.assertEqual([(c["tipo"], c["coberto_por"]) for c in cob], [("execucao_pendente", "executor")])
        self.assertNotIn("execucao_pendente", [a["tipo"] for a in self.publico()["abertos"]])

    def test_executor_volta_e_a_pendencia_continua_entao_avisa(self) -> None:
        criada = T0 - timedelta(minutes=6)
        self.ciclo(self.i(T0, 400, criada), T0)
        self.ciclo(self.i(T0 + timedelta(minutes=1), 10, criada), T0 + timedelta(minutes=1))
        self.assertEqual(self.ev(), [("alerta", "executor"), ("alerta", "execucao_pendente"),
                                     ("recuperado", "executor")])

    def test_pendencia_resolvida_enquanto_coberta_some_sem_aviso(self) -> None:
        self.ciclo(self.i(T0, 400, T0 - timedelta(minutes=6)), T0)
        self.ciclo(self.i(T0 + timedelta(minutes=1), 400), T0 + timedelta(minutes=1))
        self.assertEqual(self.ev(), [("alerta", "executor")])
        self.assertNotIn("execucao_pendente", [i["tipo"] for i in self.estado["incidentes"].values()])
        self.assertNotIn("cobertos", self.publico())

    def test_pendente_ja_avisada_nao_e_recolhida_pela_cobertura(self) -> None:
        criada = T0 - timedelta(minutes=6)
        self.ciclo(self.i(T0, 10, criada), T0)          # executor vivo: a pendência é causa própria
        self.ciclo(self.i(T0 + timedelta(minutes=4), 400, criada), T0 + timedelta(minutes=4))
        self.assertEqual(self.ev(), [("alerta", "execucao_pendente"), ("alerta", "executor")])
        self.assertEqual(len(self.t.recebidas), 2)      # nenhuma repetição

    def test_sem_escalonados_o_executor_segue_como_hoje(self) -> None:
        self.ciclo(self.i(T0, 400, T0 - timedelta(minutes=6)), T0, alertas.Config())
        self.assertEqual(self.ev(), [("alerta", "executor")])
        self.assertNotIn("cobertos", self.publico())


class ObservacaoTest(_Base):
    OBS = alertas.Config(esc=ConfigEscalonada(observar=True))

    def test_ambiente_observar(self) -> None:
        c = ConfigEscalonada.do_ambiente({"SIAA_ALERTAS_ESCALONADOS": "observar"})
        self.assertEqual((c.ativo, c.observar), (False, True))

    def test_so_log_nada_no_painel_nem_no_transporte(self) -> None:
        import contextlib
        import io

        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            self.correr(T0, 16, lambda a: _i(a, {"academico": "expirada"}, episodio=_ep(T0 - timedelta(minutes=40), 3)),
                        cfg=self.OBS)
            self.ciclo(_i(T0 + timedelta(minutes=17)), T0 + timedelta(minutes=17), self.OBS)
        log = saida.getvalue()
        self.assertEqual(self.t.recebidas, [])                      # transporte real: nada
        self.assertEqual(self.estado.get("incidentes"), {})         # painel: nada
        self.assertEqual(self.publico()["abertos"], [])
        self.assertEqual(log.count("[alerta-observacao:alerta:modulo_indisponivel"), 1)
        self.assertEqual(log.count("[alerta-observacao:alerta:episodio:critico]"), 1)
        self.assertEqual(log.count("[alerta-observacao:recuperado:modulo_indisponivel"), 1)
        self.assertIn("incidentes", self.estado["escalonados_observacao"])

    def test_observacao_nao_mexe_nos_alertas_legados(self) -> None:
        inst = _inst(T0, executor_s=400)
        inst["status_publico"] = _st()
        self.ciclo(inst, T0, self.OBS)
        self.assertEqual(self.ev(), [("alerta", "executor")])
