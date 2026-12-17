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
