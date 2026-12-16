"""Alertas operacionais: regras, deduplicação, recuperação e robustez, com transporte simulado.

Nada sai do processo: o transporte é uma lista em memória. Nenhuma requisição ao SIAA.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src import alertas, conexao, session_store

T0 = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # segunda 12:00 em São Paulo (agenda aberta)
DOMINGO = datetime(2026, 11, 22, 15, 0, tzinfo=timezone.utc)
AGENDA = {"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51", "versao": 1}
CFG = alertas.Config()
iso = conexao.iso
SENSIVEIS = ("JSESSIONID", "TS01", "cookie", "token", "ViewState", "curl", "rn-", "ep-", "Bearer")


class Simulado:
    """Transporte em memória. ``falhar``: n envios sem confirmação. ``aceita_e_falha``: o destino
    recebe a mensagem, mas a confirmação se perde (timeout depois do POST aceito)."""

    def __init__(self, falhar: int = 0, aceita_e_falha: int = 0, excecao: int = 0) -> None:
        self.recebidas: list[dict] = []   # o que o destino recebeu (inclui duplicatas)
        self.falhar, self.aceita_e_falha, self.excecao = falhar, aceita_e_falha, excecao

    def enviar(self, mensagem: dict) -> bool:
        if self.excecao:
            self.excecao -= 1
            raise RuntimeError("erro inesperado")
        if self.falhar:
            self.falhar -= 1
            return False
        self.recebidas.append(mensagem)
        if self.aceita_e_falha:
            self.aceita_e_falha -= 1
            return False
        return True

    def eventos(self):
        return [(m["evento"], m["tipo"]) for m in self.recebidas]


def _inst(agora=T0, *, executor_s=20, worker_s=5, ultima=None, episodio=None, execucoes=None, ilegivel=False,
          status_ilegivel=False, agenda=AGENDA, executor_visto=None, worker_visto=None) -> dict:
    ex_v = executor_visto or (iso(agora - timedelta(seconds=executor_s)) if executor_s is not None else None)
    wk_v = worker_visto or (iso(agora - timedelta(seconds=worker_s)) if worker_s is not None else None)
    estado = None if ilegivel else {
        "executor": {"visto_em": ex_v, "trava_livre": True},
        "ultima_execucao": ultima, "episodio": episodio, "execucao_atual": None,
    }
    return {
        "renovacao": estado,
        "execucoes": execucoes or [],
        "status": None if status_ilegivel else {"worker": {"visto_em": wk_v}, "estado_worker": "ativo"},
        "agenda": agenda,
    }


def _exec(estado: str, fim: datetime, erro=None, mods=("academico",)) -> dict:
    return {"id": "rn-" + "a" * 32, "estado": estado, "erro": erro, "criada_em": iso(fim - timedelta(minutes=3)),
            "fim": iso(fim, ms=True), "modulos_solicitados": list(mods),
            "modulos": {m: {"publicacao": "nao_executada" if estado != "concluida" else "ok"} for m in mods}}


def _ep(desde: datetime, bloqueado=False, motivo=None) -> dict:
    me = {"academico": {"bloqueado": bloqueado, "bloqueio_motivo": motivo, "tentativas_automaticas": 1}}
    return {"id": "ep-" + "b" * 16, "desde": iso(desde, ms=True), "modulos": ["academico"], "bloqueado": bloqueado,
            "bloqueio_motivo": motivo, "modulos_estado": me}


def _tipos(ativas: dict) -> set[str]:
    return {c.tipo for c in ativas.values()}


class RegrasTest(unittest.TestCase):
    def cond(self, inst, agora=T0, cfg=CFG):
        return alertas.condicoes(inst, agora, cfg)[0]

    def test_tudo_normal_nao_alerta(self) -> None:
        self.assertEqual(self.cond(_inst()), {})

    def test_falha_com_episodio_aberto_alerta(self) -> None:
        c = self.cond(_inst(ultima=_exec("falhou", T0, erro="coleta_falhou"), episodio=_ep(T0 - timedelta(minutes=5))))
        cond, = c.values()
        self.assertEqual(cond.tipo, "renovacao")
        self.assertIn("falhou (coleta_falhou)", cond.texto)
        self.assertIn("Agenda aberta", cond.texto)

    def test_incerta_e_interrompida_alertam(self) -> None:
        for estado, palavra in (("incerta", "ficou incerta"), ("interrompida", "foi interrompida")):
            c = self.cond(_inst(ultima=_exec(estado, T0), episodio=_ep(T0 - timedelta(minutes=5))))
            self.assertIn(palavra, next(iter(c.values())).texto)

    def test_episodio_bloqueado_alerta(self) -> None:
        c = self.cond(_inst(episodio=_ep(T0 - timedelta(hours=1), True, "falha_login")))
        self.assertIn("Bloqueado: Acadêmico (falha_login)", next(iter(c.values())).texto)

    def test_falha_com_episodio_ja_fechado_nao_alerta(self) -> None:
        """21/11 22:22: a coleta falhou, mas a sessão voltou e o episódio fechou às 22:27."""
        self.assertEqual(self.cond(_inst(ultima=_exec("falhou", T0))), {})

    def test_agenda_fechada_com_sinais_vivos_nao_alerta(self) -> None:
        self.assertEqual(self.cond(_inst(DOMINGO), DOMINGO), {})

    def test_executor_sem_sinal_com_agenda_fechada_alerta(self) -> None:
        c = self.cond(_inst(DOMINGO, executor_s=600), DOMINGO)
        cond, = c.values()
        self.assertEqual(cond.tipo, "executor")
        self.assertIn("Agenda fechada", cond.texto)
        self.assertIn("mesmo com a agenda fechada", cond.texto)

    def test_keepalive_sem_sinal(self) -> None:
        cond, = self.cond(_inst(worker_s=400)).values()
        self.assertEqual(cond.tipo, "keepalive")
        self.assertIn("há 6 min", cond.texto)

    def test_limite_configurado(self) -> None:
        self.assertEqual(self.cond(_inst(executor_s=170)), {})
        self.assertEqual(_tipos(self.cond(_inst(executor_s=190))), {"executor"})
        self.assertEqual(self.cond(_inst(executor_s=190), cfg=alertas.Config(executor_max_s=300)), {})

    def test_fontes_ilegiveis(self) -> None:
        ativas, fontes = alertas.condicoes(_inst(ilegivel=True, status_ilegivel=True), T0, CFG)
        self.assertEqual(_tipos(ativas), {"estado_ilegivel", "status_ilegivel"})
        self.assertEqual(fontes, set())

    def test_mensagens_sem_dado_sensivel(self) -> None:
        inst = _inst(executor_s=900, worker_s=900, ultima=_exec("falhou", T0, erro="login_falhou"),
                     episodio=_ep(T0 - timedelta(minutes=5), True, "falha_login"))
        for cond in self.cond(inst).values():
            for proibido in SENSIVEIS:
                self.assertNotIn(proibido, cond.texto)


class DeduplicacaoTest(unittest.TestCase):
    def test_um_aviso_por_incidente_e_uma_recuperacao(self) -> None:
        t, estado = Simulado(), {}
        falha = dict(ultima=_exec("falhou", T0), episodio=_ep(T0 - timedelta(minutes=5)))
        for i in range(5):
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), **falha), T0 + timedelta(minutes=i), CFG, t, estado)
        falha2 = dict(ultima=_exec("incerta", T0 + timedelta(minutes=10)), episodio=_ep(T0 - timedelta(minutes=5)))
        alertas.ciclo(_inst(T0 + timedelta(minutes=11), **falha2), T0 + timedelta(minutes=11), CFG, t, estado)
        self.assertEqual(t.eventos(), [("alerta", "renovacao")])  # mesmo episódio: nada de novo
        ok = dict(ultima=_exec("concluida", T0 + timedelta(minutes=20)))
        for i in range(3):
            alertas.ciclo(_inst(T0 + timedelta(minutes=21 + i), **ok), T0 + timedelta(minutes=21 + i), CFG, t, estado)
        self.assertEqual(t.eventos(), [("alerta", "renovacao"), ("recuperado", "renovacao")])
        self.assertEqual(estado["incidentes"], {})

    def test_ids_de_entrega_distintos_por_evento_e_estaveis(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(executor_s=600), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(minutes=1)), T0 + timedelta(minutes=1), CFG, t, estado)
        abre, fecha = (m["id_entrega"] for m in t.recebidas)
        self.assertNotEqual(abre, fecha)
        visto = iso(T0 - timedelta(seconds=600))
        self.assertEqual(abre, alertas.id_entrega("executor", visto, "alerta"))
        self.assertEqual(fecha, alertas.id_entrega("executor", visto, "recuperado"))

    def test_nova_queda_e_nova_ocorrencia(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(executor_s=600), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(minutes=1)), T0 + timedelta(minutes=1), CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(minutes=20), executor_s=600), T0 + timedelta(minutes=20), CFG, t, estado)
        ids = [m["id_entrega"] for m in t.recebidas]
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual([e for e, _ in t.eventos()], ["alerta", "recuperado", "alerta"])

    def test_episodio_novo_gera_novo_incidente(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(episodio=_ep(T0, True, "falha_login")), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(hours=1)), T0 + timedelta(hours=1), CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(hours=2), episodio=_ep(T0 + timedelta(hours=2), True, "falha_execucao")),
                      T0 + timedelta(hours=2), CFG, t, estado)
        self.assertEqual([e for e, _ in t.eventos()], ["alerta", "recuperado", "alerta"])


class RevisaoTest(unittest.TestCase):
    """Achados da revisão independente de 24c6ad4."""

    def test_falha_de_episodio_anterior_nao_conta_para_o_novo(self) -> None:
        velha = _exec("falhou", T0 - timedelta(hours=2))
        velha["episodio_id"] = "ep-" + "c" * 16  # outro episódio
        ep = _ep(T0 - timedelta(minutes=5))       # id "ep-bbbb..."
        self.assertEqual(alertas.condicoes(_inst(ultima=velha, episodio=ep), T0, CFG)[0], {})
        sem_id = _exec("falhou", T0 - timedelta(hours=2))  # criada antes do episódio, sem episodio_id
        self.assertEqual(alertas.condicoes(_inst(ultima=sem_id, episodio=ep), T0, CFG)[0], {})
        do_ep = _exec("falhou", T0)
        do_ep["episodio_id"] = ep["id"]
        self.assertEqual(_tipos(alertas.condicoes(_inst(ultima=do_ep, episodio=ep), T0, CFG)[0]), {"renovacao"})

    def test_ocorrencias_sem_identidade_nos_dados_tem_ids_distintos(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(status_ilegivel=True), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(minutes=1)), T0 + timedelta(minutes=1), CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(days=2), status_ilegivel=True), T0 + timedelta(days=2), CFG, t, estado)
        ids = [m["id_entrega"] for m in t.recebidas if m["evento"] == "alerta"]
        self.assertEqual(len(ids), 2)
        self.assertNotEqual(ids[0], ids[1])  # 2ª ocorrência não colide com a 1ª
        # e, durante a mesma ocorrência, o id não muda (referência guardada no incidente)
        t2, estado2 = Simulado(aceita_e_falha=1), {}
        for i in range(2):
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), executor_s=None), T0 + timedelta(minutes=i), CFG, t2, estado2)
        self.assertEqual(len({m["id_entrega"] for m in t2.recebidas}), 1)

    def test_agenda_ilegivel_nao_vira_fechada(self) -> None:
        cond, = alertas.condicoes(_inst(executor_s=900, agenda=None), T0, CFG)[0].values()
        self.assertIn("Agenda ilegível", cond.texto)


class RobustezTest(unittest.TestCase):
    """Cenários pedidos na revisão: timeout aceito, reinício, estado ausente/corrompido, transporte."""

    def test_timeout_depois_do_post_aceito_reenvia_com_o_mesmo_id(self) -> None:
        t, estado = Simulado(aceita_e_falha=1), {}
        for i in range(3):
            alertas.ciclo(_inst(T0 + timedelta(seconds=i), executor_visto=iso(T0 - timedelta(minutes=10))),
                          T0 + timedelta(seconds=i), CFG, t, estado)
        # O destino recebeu duas vezes (entrega pelo menos uma vez), com o MESMO id: deduplicável.
        self.assertEqual(len(t.recebidas), 2)
        self.assertEqual(t.recebidas[0]["id_entrega"], t.recebidas[1]["id_entrega"])
        self.assertEqual(len({m["id_entrega"] for m in t.recebidas}), 1)

    def test_reinicio_nao_reabre_nem_recupera_falso(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            t = Simulado()
            inst = _inst(executor_visto=iso(T0 - timedelta(minutes=10)))
            with patch.object(alertas, "coletar", return_value=inst):
                alertas.executar_uma_vez(CFG, t, T0, path)
            # "reinício": novo processo, estado lido do arquivo, mesma condição
            t2 = Simulado()
            with patch.object(alertas, "coletar", return_value=_inst(T0 + timedelta(minutes=5),
                                                                     executor_visto=iso(T0 - timedelta(minutes=10)))):
                alertas.executar_uma_vez(CFG, t2, T0 + timedelta(minutes=5), path)
            self.assertEqual(t.eventos(), [("alerta", "executor")])
            self.assertEqual(t2.recebidas, [])

    def test_reinicio_com_fonte_ilegivel_nao_recupera(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            t = Simulado()
            with patch.object(alertas, "coletar", return_value=_inst(worker_s=900, executor_s=900)):
                alertas.executar_uma_vez(CFG, t, T0, path)
            # Depois do reinício, as duas fontes estão ilegíveis: nada é dado como recuperado.
            with patch.object(alertas, "coletar", return_value=_inst(ilegivel=True, status_ilegivel=True)):
                alertas.executar_uma_vez(CFG, t, T0 + timedelta(minutes=1), path)
            eventos = t.eventos()
            self.assertNotIn("recuperado", [e for e, _ in eventos])
            self.assertEqual(sorted(tp for _, tp in eventos),
                             ["estado_ilegivel", "executor", "keepalive", "status_ilegivel"])
            incidentes = json.loads(path.read_text(encoding="utf-8"))["incidentes"]
            self.assertEqual({v["tipo"] for v in incidentes.values()},
                             {"executor", "keepalive", "estado_ilegivel", "status_ilegivel"})

    def test_estado_dos_alertas_ausente(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(alertas.ler_incidentes(Path(d) / "nao_existe.json"), {"incidentes": {}})

    def test_estado_dos_alertas_corrompido_reenvia_abertura_com_mesmo_id_e_nao_recupera(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            t = Simulado()
            inst = _inst(executor_visto=iso(T0 - timedelta(minutes=10)))
            with patch.object(alertas, "coletar", return_value=inst):
                alertas.executar_uma_vez(CFG, t, T0, path)
            path.write_text("{corrompido", encoding="utf-8")
            with patch.object(alertas, "coletar", return_value=_inst(T0 + timedelta(minutes=2),
                                                                     executor_visto=iso(T0 - timedelta(minutes=10)))):
                alertas.executar_uma_vez(CFG, t, T0 + timedelta(minutes=2), path)
            self.assertEqual(t.eventos(), [("alerta", "executor"), ("alerta", "executor")])
            self.assertEqual(t.recebidas[0]["id_entrega"], t.recebidas[1]["id_entrega"])
            # e, com o estado corrompido, um incidente que já tinha acabado não vira "recuperado"
            path.write_text("[]", encoding="utf-8")
            with patch.object(alertas, "coletar", return_value=_inst(T0 + timedelta(minutes=3))):
                alertas.executar_uma_vez(CFG, t, T0 + timedelta(minutes=3), path)
            self.assertEqual(len(t.recebidas), 2)

    def test_fonte_ilegivel_nao_fecha_incidente(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(worker_s=900), T0, CFG, t, estado)
        for i in range(1, 4):  # status ilegível por três ciclos
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), status_ilegivel=True), T0 + timedelta(minutes=i), CFG, t, estado)
        self.assertNotIn("recuperado", [e for e, _ in t.eventos()])
        self.assertIn("keepalive", {v["tipo"] for v in estado["incidentes"].values()})
        # status volta legível e o keepalive está vivo: aí sim, recuperação (do keepalive e da leitura)
        alertas.ciclo(_inst(T0 + timedelta(minutes=5)), T0 + timedelta(minutes=5), CFG, t, estado)
        self.assertIn(("recuperado", "keepalive"), t.eventos())
        self.assertIn(("recuperado", "status_ilegivel"), t.eventos())

    def test_renovacao_ilegivel_nao_fecha_executor_nem_renovacao(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(executor_s=900, episodio=_ep(T0, True, "falha_login")), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(minutes=1), ilegivel=True), T0 + timedelta(minutes=1), CFG, t, estado)
        self.assertEqual({v["tipo"] for v in estado["incidentes"].values()},
                         {"executor", "renovacao", "estado_ilegivel"})
        self.assertNotIn("recuperado", [e for e, _ in t.eventos()])

    def test_falha_do_transporte_nao_fecha_nem_perde_estado(self) -> None:
        t, estado = Simulado(falhar=3), {}
        for i in range(3):
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), executor_visto=iso(T0 - timedelta(minutes=10))),
                          T0 + timedelta(minutes=i), CFG, t, estado)
        self.assertEqual(t.recebidas, [])
        inc, = estado["incidentes"].values()
        self.assertFalse(inc["avisado"])
        alertas.ciclo(_inst(T0 + timedelta(minutes=4), executor_visto=iso(T0 - timedelta(minutes=10))),
                      T0 + timedelta(minutes=4), CFG, t, estado)
        self.assertEqual(t.eventos(), [("alerta", "executor")])

    def test_recuperacao_sem_confirmacao_fica_pendente(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(executor_s=900), T0, CFG, t, estado)
        t.falhar = 2
        for i in range(1, 3):
            alertas.ciclo(_inst(T0 + timedelta(minutes=i)), T0 + timedelta(minutes=i), CFG, t, estado)
        self.assertEqual(len(estado["incidentes"]), 1)  # recuperação ainda não confirmada
        alertas.ciclo(_inst(T0 + timedelta(minutes=3)), T0 + timedelta(minutes=3), CFG, t, estado)
        self.assertEqual(t.eventos(), [("alerta", "executor"), ("recuperado", "executor")])
        self.assertEqual(estado["incidentes"], {})

    def test_excecao_no_transporte_nao_derruba_o_ciclo(self) -> None:
        t, estado = Simulado(excecao=1), {}
        alertas.ciclo(_inst(executor_s=900, worker_s=900), T0, CFG, t, estado)
        self.assertEqual(len(estado["incidentes"]), 2)
        self.assertEqual(len(t.recebidas), 1)  # o segundo envio saiu; o primeiro fica para o próximo ciclo

    def test_persiste_logo_apos_cada_entrega(self) -> None:
        gravacoes: list[int] = []
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(executor_s=900, worker_s=900), T0, CFG, t, estado,
                      persistir=lambda e: gravacoes.append(sum(1 for v in e["incidentes"].values() if v["avisado"])))
        self.assertEqual(gravacoes, [1, 2])


class PainelTest(unittest.TestCase):
    """Visão pública para os Avisos do painel (GET /alertas)."""

    def _rodar(self, insts, path):
        t = Simulado()
        for agora, inst in insts:
            with patch.object(alertas, "coletar", return_value=inst):
                alertas.executar_uma_vez(CFG, t, agora=agora, path=path)
        return alertas.publico(path)

    def test_registro_padrao_sem_webhook(self) -> None:
        self.assertFalse(hasattr(alertas, "TransporteWebhook"))
        self.assertFalse(hasattr(alertas.Config(), "webhook_url"))

    def test_aberto_tem_campos_estruturados_e_ocorrencia_estavel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            ep = _ep(T0 - timedelta(minutes=10), bloqueado=True, motivo="mfa_herdado_ou_ambiguo")
            ult = _exec("falhou", T0 - timedelta(minutes=2), erro="prazo_excedido")
            ult["episodio_id"] = ep["id"]
            dados, st = self._rodar([(T0, _inst(ultima=ult, episodio=ep))], path)
            self.assertEqual(st, 200)
            ab, = dados["abertos"]
            self.assertEqual(ab["tipo"], "renovacao")
            self.assertEqual(ab["titulo"], "Renovação SIAA bloqueada")
            self.assertEqual(ab["modulo"], "Acadêmico")
            self.assertIn("passou do prazo", ab["motivo"])
            self.assertIn("MFA", ab["motivo"])
            self.assertIn("23/11 11:58", ab["motivo"])  # horário de Brasília (T0 - 2 min = 11:58 BRT)
            self.assertEqual(set(ab), {"ocorrencia", "tipo", "titulo", "modulo", "motivo", "aberto_em",
                                       "atualizado_em", "motivo_inicial"})
            self.assertIsNone(ab["atualizado_em"])
            self.assertEqual(ab["motivo_inicial"], ab["motivo"])
            # ciclos seguintes, reinício: mesma ocorrência, campos não mudam
            dados2, _ = self._rodar([(T0 + timedelta(minutes=i), _inst(T0 + timedelta(minutes=i), ultima=ult, episodio=ep))
                                     for i in (1, 5)], path)
            self.assertEqual(dados2["abertos"], dados["abertos"])
            # perda do arquivo: referência dos dados -> mesma ocorrência
            path.unlink()
            dados3, _ = self._rodar([(T0 + timedelta(minutes=9), _inst(T0 + timedelta(minutes=9), ultima=ult, episodio=ep))], path)
            self.assertEqual(dados3["abertos"][0]["ocorrencia"], ab["ocorrencia"])

    def test_texto_acompanha_o_episodio_sem_novo_aviso(self) -> None:
        """16/12/2026: o incidente do episódio de 15/12 ainda dizia "Acadêmico bloqueado, 1 de 3"
        depois de o Acadêmico ser resolvido e o Financeiro bloquear com 3 de 3."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            t = Simulado()
            ep = _ep(T0 - timedelta(minutes=10), bloqueado=True, motivo="falha_execucao")
            ep["orcamento"] = {"execucoes": 1, "limite": 3}
            ult = _exec("falhou", T0 - timedelta(minutes=2), erro="coleta_falhou")
            ult["episodio_id"] = ep["id"]
            with patch.object(alertas, "_politica_ativa", return_value=True):
                with patch.object(alertas, "coletar", return_value=_inst(ultima=ult, episodio=ep)):
                    alertas.executar_uma_vez(CFG, t, agora=T0, path=path)
                antes, _ = alertas.publico(path)
                ab0, = antes["abertos"]
                self.assertIn("Acadêmico", ab0["modulo"])
                self.assertIn("1 de 3", ab0["motivo"])
                # O mesmo episódio muda por dentro: Acadêmico resolvido, Financeiro bloqueado, 3 de 3.
                ep2 = dict(ep, orcamento={"execucoes": 3, "limite": 3}, modulos_estado={
                    "academico": {"bloqueado": False, "bloqueio_motivo": None, "tentativas_automaticas": 1},
                    "financeiro": {"bloqueado": True, "bloqueio_motivo": "falha_execucao", "tentativas_automaticas": 2}})
                ult2 = _exec("falhou", T0 + timedelta(minutes=30), erro="coleta_falhou", mods=("academico", "financeiro"))
                ult2["episodio_id"] = ep["id"]
                agora = T0 + timedelta(minutes=31)
                with patch.object(alertas, "coletar", return_value=_inst(agora, ultima=ult2, episodio=ep2)):
                    alertas.executar_uma_vez(CFG, t, agora=agora, path=path)
            depois, _ = alertas.publico(path)
            ab1, = depois["abertos"]
            self.assertEqual(ab1["ocorrencia"], ab0["ocorrencia"])  # o mesmo aviso
            self.assertEqual(ab1["aberto_em"], ab0["aberto_em"])
            self.assertIn("3 de 3", ab1["motivo"])
            self.assertIn("Financeiro (", ab1["motivo"])
            self.assertNotIn("Acadêmico (", ab1["motivo"])
            self.assertEqual(ab1["motivo_inicial"], ab0["motivo"])
            self.assertEqual(ab1["atualizado_em"], alertas.conexao.iso(agora))
            self.assertEqual(len([m for m in t.recebidas if m["evento"] == "alerta"]), 1)  # sem aviso novo

    def test_recuperacao_explicita_com_mesma_ocorrencia(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            parado = iso(T0 - timedelta(minutes=20))
            dados, _ = self._rodar([(T0, _inst(executor_visto=parado))], path)
            oc = dados["abertos"][0]["ocorrencia"]
            self.assertEqual(dados["abertos"][0]["titulo"], "Executor SIAA sem sinal")
            dados, _ = self._rodar([(T0 + timedelta(minutes=2), _inst(T0 + timedelta(minutes=2)))], path)
            self.assertEqual(dados["abertos"], [])
            rec, = dados["recuperados"]
            self.assertEqual(rec["ocorrencia"], oc)
            self.assertEqual(rec["recuperado_em"], iso(T0 + timedelta(minutes=2)))
            # recuperação não se repete nem some nos ciclos seguintes
            dados, _ = self._rodar([(T0 + timedelta(minutes=3), _inst(T0 + timedelta(minutes=3)))], path)
            self.assertEqual(len(dados["recuperados"]), 1)

    def test_nova_falha_no_mesmo_episodio_depois_de_normalizar_tem_outra_ocorrencia(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            ep = _ep(T0 - timedelta(minutes=30))
            f1 = _exec("falhou", T0 - timedelta(minutes=1), erro="prazo_excedido")
            ok = _exec("concluida", T0 + timedelta(minutes=9))
            f2 = _exec("falhou", T0 + timedelta(minutes=19), erro="login_falhou")
            for f in (f1, ok, f2):
                f["episodio_id"] = ep["id"]
            seq = [(T0, _inst(ultima=f1, episodio=ep)),
                   (T0 + timedelta(minutes=10), _inst(T0 + timedelta(minutes=10), ultima=ok, episodio=ep)),
                   (T0 + timedelta(minutes=20), _inst(T0 + timedelta(minutes=20), ultima=f2, episodio=ep))]
            dados, _ = self._rodar(seq, path)
            rec, = dados["recuperados"]
            ab, = dados["abertos"]
            self.assertNotEqual(ab["ocorrencia"], rec["ocorrencia"])
            self.assertIn("login não foi concluído", ab["motivo"])
            # ciclos seguintes mantêm o novo id e não o recuperam por engano
            dados2, _ = self._rodar([(T0 + timedelta(minutes=21), _inst(T0 + timedelta(minutes=21), ultima=f2, episodio=ep))], path)
            self.assertEqual(dados2["abertos"][0]["ocorrencia"], ab["ocorrencia"])
            self.assertEqual(len(dados2["recuperados"]), 1)

    def test_fonte_ilegivel_nao_gera_recuperado(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            self._rodar([(T0, _inst(worker_visto=iso(T0 - timedelta(minutes=30))))], path)
            dados, _ = self._rodar([(T0 + timedelta(minutes=1), _inst(T0 + timedelta(minutes=1), status_ilegivel=True))], path)
            self.assertEqual(dados["recuperados"], [])
            self.assertIn("keepalive", {a["tipo"] for a in dados["abertos"]})

    def test_recuperados_limitados(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            seq = []
            for i in range(alertas.RECUPERADOS_MAX + 5):
                t = T0 + timedelta(hours=i)
                seq += [(t, _inst(t, executor_visto=iso(t - timedelta(minutes=20)))),
                        (t + timedelta(minutes=1), _inst(t + timedelta(minutes=1)))]
            dados, _ = self._rodar(seq, path)
            self.assertEqual(len(dados["recuperados"]), alertas.RECUPERADOS_MAX)
            self.assertEqual(len({r["ocorrencia"] for r in dados["recuperados"]}), alertas.RECUPERADOS_MAX)

    def test_arquivo_ausente_e_ilegivel(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            dados, st = alertas.publico(path)
            self.assertEqual((st, dados["existe"], dados["abertos"]), (200, False, []))
            path.write_text("{corrompido", encoding="utf-8")
            dados, st = alertas.publico(path)
            self.assertEqual((st, dados["ok"]), (503, False))
            self.assertNotIn("abertos", dados)  # sem lista: o painel não fecha nada

    def test_avaliado_em_gravado(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            dados, _ = self._rodar([(T0, _inst())], path)
            self.assertEqual(dados["avaliado_em"], iso(T0))
            self.assertEqual(dados["abertos"], [])

    def test_sem_dados_sensiveis_na_visao_publica(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "alertas_estado.json"
            ep = _ep(T0 - timedelta(minutes=10), bloqueado=True, motivo="conta_divergente")
            dados, _ = self._rodar([(T0, _inst(ultima=_exec("incerta", T0, erro="publicacao_incerta"), episodio=ep,
                                                 worker_visto=iso(T0 - timedelta(hours=1))))], path)
            txt = json.dumps(dados, ensure_ascii=False)
            for s in SENSIVEIS:
                self.assertNotIn(s, txt)

    def test_rota_alertas_exige_token(self) -> None:
        from src import session_service
        with tempfile.TemporaryDirectory() as d, \
                patch.object(alertas, "estado_path", return_value=Path(d) / "alertas_estado.json"), \
                patch.dict(os.environ, {"SIAA_SESSION_TOKEN": "t" * 32}):
            c = session_service.app.test_client()
            self.assertEqual(c.get("/alertas").status_code, 401)
            r = c.get("/alertas", headers={"Authorization": "Bearer " + "t" * 32})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["abertos"], [])


class LeituraRealTest(unittest.TestCase):
    """coletar() sobre arquivos reais num diretório temporário: só lê; grava apenas o próprio estado."""

    def test_so_le_e_grava_apenas_o_proprio_arquivo(self) -> None:
        antigo = session_store.COOKIES_DIR
        with tempfile.TemporaryDirectory() as d, patch("requests.Session.request",
                                                       side_effect=AssertionError("sem SIAA")):
            session_store.COOKIES_DIR = Path(d)
            try:
                conexao.salvar_agenda({"ativa": True, "versao": 0, "dias": [0, 1, 2, 3, 4, 5],
                                       "inicio": "07:30", "fim": "23:51"})
                antes = {p.name: p.read_bytes() for p in Path(d).iterdir() if p.is_file()}
                alertas.executar_uma_vez(CFG, Simulado(), T0)
                depois = {p.name: p.read_bytes() for p in Path(d).iterdir() if p.is_file()}
                # A trava de leitura (.renovacao.lock) é criada vazia se ainda não existe (em produção já
                # existe); nenhum arquivo de dados da API/keepalive/executor muda.
                dados = {k: v for k, v in depois.items() if k != "alertas_estado.json" and not k.endswith(".lock")}
                self.assertEqual(dados, {k: v for k, v in antes.items() if not k.endswith(".lock")})
                self.assertIn("alertas_estado.json", depois)
                json.loads(depois["alertas_estado.json"])
            finally:
                session_store.COOKIES_DIR = antigo


if __name__ == "__main__":
    unittest.main()
