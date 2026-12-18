"""Prontidão matinal (proposta, desligada por padrão): offline, relógio injetado, transporte simulado."""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone

from src import alertas, conexao
from src.alertas_escalonados import ConfigEscalonada
from src.prontidao import ConfigProntidao
from tests.test_alertas import SENSIVEIS
from tests.test_alertas_escalonados import _Base, _i

iso = conexao.iso
# Segunda-feira 23/11/2026, horário de São Paulo (UTC-3).
D = datetime(2026, 11, 23, tzinfo=timezone.utc)


def L(h: int, m: int = 0, dia: int = 0) -> datetime:
    """Horário local -> UTC."""
    return D + timedelta(days=dia, hours=h + 3, minutes=m)


PRONT = alertas.Config(pront=ConfigProntidao(ativo=True))
PRONT_ESC = alertas.Config(pront=ConfigProntidao(ativo=True), esc=ConfigEscalonada(ativo=True))
OBS = alertas.Config(pront=ConfigProntidao(observar=True))
EM_CURSO = {"estado": "em_execucao", "criada_em": None}
ESGOTADO = {"id": "ep-x", "desde": "2026-11-21T23:00:00Z", "modulos": ["academico", "financeiro"],
            "bloqueado": True, "bloqueio_motivo": "orcamento_esgotado", "orcamento": {"limite": 3, "execucoes": 3},
            "modulos_estado": {"academico": {"bloqueado": True, "bloqueio_motivo": "orcamento_esgotado"},
                               "financeiro": {"bloqueado": True, "bloqueio_motivo": "orcamento_esgotado"}}}


class _P(_Base):
    def prontas(self):
        return [m for m in self.t.recebidas if m["tipo"] == "prontidao"]


class ConfigTest(_P):
    def test_padrao_desligado_e_horarios(self) -> None:
        c = ConfigProntidao.do_ambiente({})
        self.assertFalse(c.liga)
        self.assertEqual([h.strftime("%H:%M") for h in c.horarios], ["07:50", "08:00", "08:20"])
        self.assertEqual((c.inicio.strftime("%H:%M"), c.fim.strftime("%H:%M")), ("08:30", "22:30"))
        self.assertTrue(ConfigProntidao.do_ambiente({"SIAA_PRONTIDAO": "observar"}).observar)
        self.assertTrue(ConfigProntidao.do_ambiente({"SIAA_PRONTIDAO": "1"}).ativo)
        ruim = ConfigProntidao.do_ambiente({"SIAA_PRONTIDAO_HORARIOS": "08:20,07:50,08:00"})
        self.assertEqual(ruim.horarios, ConfigProntidao().horarios)

    def test_desligada_nao_avalia(self) -> None:
        self.correr(L(7, 30), 60, lambda a: _i(a, {"academico": "expirada"}), cfg=alertas.Config())
        self.assertEqual(self.prontas(), [])
        self.assertNotIn("prontidao", self.estado)


class CenariosTest(_P):
    def test_dia_normal_pronto_nao_avisa(self) -> None:
        self.correr(L(7, 30), 70, lambda a: _i(a), cfg=PRONT)
        self.assertEqual(self.prontas(), [])

    def test_execucao_em_andamento_so_conta_na_ultima_verificacao(self) -> None:
        self.correr(L(7, 40), 35, lambda a: _i(a, {"academico": "expirada"}, execucao=EM_CURSO), cfg=PRONT)
        self.assertEqual(self.prontas(), [])  # 07:50 e 08:00: a automática ainda pode resolver
        self.correr(L(8, 20), 2, lambda a: _i(a, {"academico": "expirada"}, execucao=EM_CURSO), cfg=PRONT)
        msgs = self.prontas()
        self.assertEqual([(m["evento"], m["nivel"]) for m in msgs], [("alerta", "critico")])
        self.assertIn("Acadêmico: expirada", msgs[0]["texto"])

    def test_orcamento_esgotado_sobe_de_nivel_e_recupera_uma_vez(self) -> None:
        fab = lambda a: _i(a, {"academico": "expirada", "financeiro": "expirada"}, episodio=ESGOTADO)  # noqa: E731
        self.correr(L(7, 45), 40, fab, cfg=PRONT)  # 07:45 -> 08:25
        p = self.prontas()
        self.assertEqual([(m["evento"], m["nivel"]) for m in p],
                         [("alerta", "aviso"), ("escalado", "atencao"), ("escalado", "critico")])
        self.assertEqual(len({m["id_entrega"].rsplit(":", 1)[0] for m in p[:1]}), 1)
        self.assertIn("orçamento automático esgotado", p[0]["texto"])
        self.assertIn("faltam 40 min", p[0]["texto"])
        corpo = self.publico()
        self.assertEqual([a["nivel"] for a in corpo["abertos"] if a["tipo"] == "prontidao"], ["critico"])
        self.correr(L(8, 26), 30, lambda a: _i(a), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas()], ["alerta", "escalado", "escalado", "recuperado"])
        self.assertIn("prontidão normalizada", self.prontas()[-1]["texto"])

    def test_so_financeiro_nunca_passa_de_atencao(self) -> None:
        self.correr(L(7, 45), 40, lambda a: _i(a, {"financeiro": "expirada"}), cfg=PRONT)
        self.assertEqual([(m["evento"], m["nivel"]) for m in self.prontas()],
                         [("alerta", "aviso"), ("escalado", "atencao")])

    def test_causas_ja_alertadas_ficam_cobertas(self) -> None:
        # Só o executor sem sinal, módulos válidos: o alerta "executor" já avisa.
        self.correr(L(7, 45), 40, lambda a: _i(a) | {"renovacao": {**_i(a)["renovacao"],
                                                                    "executor": {"visto_em": iso(L(7, 0))}}},
                    cfg=PRONT)
        self.assertEqual(self.prontas(), [])
        self.assertEqual([m["tipo"] for m in self.t.recebidas if m["evento"] == "alerta"], ["executor"])
        self.assertEqual([c["tipo"] for c in self.publico().get("cobertos", [])], ["prontidao"])

    def test_suspensa_e_falha_de_abertura(self) -> None:
        falha = {"tipo": "automatica", "estado": "falhou", "criada_em": iso(L(7, 31)), "fim": iso(L(7, 35)),
                 "modulos_solicitados": ["academico", "financeiro"], "erro": "coleta_falhou"}
        fab = lambda a: _i(a, {"academico": "expirada"}, config={"ativa": True, "suspensa": True}) \
            | {"execucoes": [falha]}  # noqa: E731
        self.correr(L(7, 49), 2, fab, cfg=PRONT)
        texto = self.prontas()[0]["texto"]
        self.assertIn("desativada ou suspensa", texto)
        self.assertIn("abertura terminou em falhou", texto)
        self.assertNotIn("coleta_falhou", texto)

    def test_nao_nasce_depois_das_0830_e_sai_sem_aviso_as_2230(self) -> None:
        self.correr(L(8, 35), 30, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual(self.prontas(), [])
        self.correr(L(8, 20), 1, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual(len(self.prontas()), 1)
        self.correr(L(22, 29), 3, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas()], ["alerta"])  # sem "recuperado"
        self.assertFalse(any(i.get("tipo") == "prontidao" for i in self.estado["incidentes"].values()))

    def test_dia_seguinte_e_outro_incidente(self) -> None:
        fab = lambda a: _i(a, {"academico": "expirada"})  # noqa: E731
        self.correr(L(8, 20), 1, fab, cfg=PRONT)
        self.correr(L(8, 20, dia=1), 1, fab, cfg=PRONT)
        ids = {m["id_entrega"] for m in self.prontas()}
        self.assertEqual(len(ids), 2)

    def test_domingo_sem_agenda_nao_avalia(self) -> None:
        self.correr(L(7, 45, dia=-1), 40, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual(self.prontas(), [])


class SemDuplicarTest(_P):
    def test_modulo_indisponivel_espera_e_fica_coberto(self) -> None:
        fab = lambda a: _i(a, {"academico": "expirada"})  # noqa: E731
        self.correr(L(7, 30), 120, fab, cfg=PRONT_ESC)  # 07:30 -> 09:30
        tipos = [m["tipo"] for m in self.t.recebidas if m["evento"] == "alerta"]
        self.assertEqual(tipos, ["prontidao"])
        self.assertIn("modulo_indisponivel", [c["tipo"] for c in self.publico().get("cobertos", [])])

    def test_sem_prontidao_o_modulo_indisponivel_segue_como_antes(self) -> None:
        self.correr(L(7, 30), 20, lambda a: _i(a, {"academico": "expirada"}),
                    cfg=alertas.Config(esc=ConfigEscalonada(ativo=True)))
        self.assertEqual([m["tipo"] for m in self.t.recebidas if m["evento"] == "alerta"], ["modulo_indisponivel"])


class IncidentesReaisTest(_P):
    """Três defeitos achados ao reproduzir 16 a 18/12/2026 minuto a minuto com os dados da API."""

    def test_aviso_da_vespera_nao_vira_recuperacao_falsa_na_abertura(self) -> None:
        # 16/12 07:31: "Acadêmico disponível — recuperação confirmada", com a sessão ainda expirada.
        fab = lambda a: _i(a, {"academico": "expirada"})  # noqa: E731
        self.correr(L(17, 0), 30, fab, cfg=PRONT_ESC)
        self.assertIn("modulo_indisponivel", [m["tipo"] for m in self.t.recebidas])
        self.correr(L(7, 30, dia=1), 19, fab, cfg=PRONT_ESC)
        self.assertEqual([m for m in self.t.recebidas if m["evento"] == "recuperado"], [])
        self.correr(L(7, 50, dia=1), 5, lambda a: _i(a), cfg=PRONT_ESC)
        self.assertEqual([m["tipo"] for m in self.t.recebidas if m["evento"] == "recuperado"], ["modulo_indisponivel"])

    def test_nova_queda_do_academico_nao_fica_coberta_pela_prontidao_da_manha(self) -> None:
        # 16/12: Acadêmico voltou 12:59 e caiu 15:42; o Financeiro seguia fora desde a manhã e escondia o aviso.
        ruim = {"academico": "expirada", "financeiro": "expirada"}
        self.correr(L(7, 45), 60, lambda a: _i(a, ruim), cfg=PRONT_ESC)
        self.correr(L(12, 59), 30, lambda a: _i(a, {"financeiro": "expirada"}), cfg=PRONT_ESC)
        antes = len(self.t.recebidas)
        self.correr(L(15, 42), 25, lambda a: _i(a, ruim), cfg=PRONT_ESC)
        novos = [(m["evento"], m["tipo"]) for m in self.t.recebidas[antes:]]
        self.assertIn(("alerta", "modulo_indisponivel"), novos)
        self.assertNotIn("Financeiro indisponível", " ".join(m["texto"] for m in self.t.recebidas[antes:]))

    def test_recuperada_no_expediente_nao_renasce_a_tarde(self) -> None:
        # 17/12 12:52, 19:28 e 21:24 e 18/12 12:34: "prontidão" crítica em quedas resolvidas em ~7 min.
        self.correr(L(7, 45), 60, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.correr(L(9, 0), 5, lambda a: _i(a), cfg=PRONT)
        self.correr(L(12, 34), 8, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas() if m["evento"] != "escalado"], ["alerta", "recuperado"])


class ObservacaoTest(_P):
    def test_observacao_so_no_log(self) -> None:
        saida = io.StringIO()
        with redirect_stdout(saida):
            self.correr(L(7, 45), 40, lambda a: _i(a, {"academico": "expirada"}), cfg=OBS)
        self.assertEqual(self.t.recebidas, [])
        self.assertEqual(self.estado.get("incidentes"), {})
        self.assertIn("[alerta-observacao:alerta:prontidao:aviso]", saida.getvalue())
        self.assertIn("[alerta-observacao:escalado:prontidao:critico]", saida.getvalue())

    def test_sem_dado_sensivel(self) -> None:
        fab = lambda a: _i(a, {"academico": "expirada"}, episodio=ESGOTADO)  # noqa: E731
        self.correr(L(7, 45), 40, fab, cfg=PRONT)
        texto = json.dumps(self.t.recebidas + [self.publico()], ensure_ascii=False)
        for s in SENSIVEIS:
            self.assertNotIn(s, texto)


FALHA_0731 = {"tipo": "automatica", "estado": "falhou", "criada_em": iso(L(7, 31)), "fim": iso(L(7, 35)),
              "modulos_solicitados": ["academico", "financeiro"], "erro": "coleta_falhou"}
MANUAL_0805 = {"tipo": "manual", "estado": "concluida", "criada_em": iso(L(7, 58)), "fim": iso(L(8, 5)),
               "modulos_solicitados": ["academico", "financeiro"]}


class FalhaAntigaTest(_P):
    """Ponto 1: a automática das 07:30 falha e uma manual recupera antes das 08:20."""

    def fab(self, a):
        if a < L(8, 5):
            return _i(a, {"academico": "expirada", "financeiro": "expirada"}) | {"execucoes": [FALHA_0731]}
        return _i(a) | {"execucoes": [FALHA_0731, MANUAL_0805]}

    def test_recuperacao_manual_fecha_uma_vez_e_nao_reabre(self) -> None:
        self.correr(L(7, 45), 60, self.fab, cfg=PRONT)  # 07:45 -> 08:45
        self.assertEqual([(m["evento"], m.get("nivel")) for m in self.prontas()],
                         [("alerta", "aviso"), ("escalado", "atencao"), ("recuperado", None)])
        self.assertFalse(any(i.get("tipo") == "prontidao" for i in self.estado["incidentes"].values()))

    def test_falha_antiga_com_modulos_validos_nao_abre(self) -> None:
        self.correr(L(8, 6), 20, lambda a: _i(a) | {"execucoes": [FALHA_0731, MANUAL_0805]}, cfg=PRONT)
        self.assertEqual(self.prontas(), [])

    def test_falha_antiga_sem_manual_mas_modulos_validos_nao_abre(self) -> None:
        # Ex.: a sessão voltou por publicação de outra origem; os módulos estão válidos.
        self.correr(L(7, 49), 40, lambda a: _i(a) | {"execucoes": [FALHA_0731]}, cfg=PRONT)
        self.assertEqual(self.prontas(), [])


def _sem(inst, modulo=None, *, estado=None, tudo=False):
    st = inst["status_publico"]
    if tudo:
        inst["status_publico"] = None
    elif estado is not None:
        st["modulos"][modulo] = {"estado": estado}
    elif modulo is not None:
        st["modulos"].pop(modulo)
    return inst


class StatusIlegivelTest(_P):
    """Ponto 2: status ausente, incompleto ou ilegível não é sessão saudável nem recuperação."""

    def abrir(self):
        self.correr(L(8, 20), 1, lambda a: _i(a, {"academico": "expirada"}), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas()], ["alerta"])

    def test_sem_status_nao_fecha(self) -> None:
        self.abrir()
        self.correr(L(8, 22), 30, lambda a: _sem(_i(a), tudo=True), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas()], ["alerta"])

    def test_modulo_ausente_ou_estado_desconhecido_nao_fecha(self) -> None:
        for kw in ({"modulo": "academico"}, {"modulo": "academico", "estado": "???"},
                   {"modulo": "academico", "estado": None}):
            with self.subTest(**kw):
                self.setUp()
                self.abrir()
                self.correr(L(8, 22), 30, lambda a, kw=kw: _sem(_i(a), **kw), cfg=PRONT)
                self.assertEqual([m["evento"] for m in self.prontas()], ["alerta"])

    def test_modulo_ilegivel_nao_conta_como_pronto(self) -> None:
        # Sem leitura do Acadêmico às 08:20 e nenhuma outra causa: não abre como "pronto" nem como queda.
        self.correr(L(8, 19), 3, lambda a: _sem(_i(a), "academico"), cfg=PRONT)
        self.assertEqual(self.prontas(), [])
        self.assertNotIn("recuperacoes", self.estado.get("escalonados", {}))

    def test_volta_da_leitura_valida_fecha_normalmente(self) -> None:
        self.abrir()
        self.correr(L(8, 22), 5, lambda a: _sem(_i(a), "academico"), cfg=PRONT)
        self.correr(L(8, 28), 2, lambda a: _i(a), cfg=PRONT)
        self.assertEqual([m["evento"] for m in self.prontas()], ["alerta", "recuperado"])
