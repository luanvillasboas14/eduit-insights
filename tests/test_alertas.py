"""Alertas operacionais: regras, deduplicação e recuperação com transporte simulado.

Nada sai do processo: o transporte é uma lista em memória. Nenhuma requisição ao SIAA
(``requests`` é bloqueado nos testes de leitura real).
"""

from __future__ import annotations

import json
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
    def __init__(self, falhar: int = 0) -> None:
        self.mensagens: list[dict] = []
        self.falhar = falhar

    def enviar(self, mensagem: dict) -> bool:
        if self.falhar:
            self.falhar -= 1
            return False
        self.mensagens.append(mensagem)
        return True


def _inst(agora=T0, *, executor_s=20, worker_s=5, ultima=None, episodio=None, execucoes=None, ilegivel=False,
          agenda=AGENDA) -> dict:
    estado = None if ilegivel else {
        "executor": {"visto_em": iso(agora - timedelta(seconds=executor_s)) if executor_s is not None else None,
                     "trava_livre": True},
        "ultima_execucao": ultima,
        "episodio": episodio,
        "execucao_atual": None,
    }
    return {
        "renovacao": estado,
        "execucoes": execucoes or [],
        "status": {"worker": {"visto_em": iso(agora - timedelta(seconds=worker_s)) if worker_s is not None else None},
                   "estado_worker": "ativo"},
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


class RegrasTest(unittest.TestCase):
    def test_tudo_normal_nao_alerta(self) -> None:
        self.assertEqual(alertas.condicoes(_inst(), T0, CFG), {})

    def test_falha_com_episodio_aberto_alerta(self) -> None:
        ultima = _exec("falhou", T0 - timedelta(minutes=1), erro="coleta_falhou")
        c = alertas.condicoes(_inst(ultima=ultima, episodio=_ep(T0 - timedelta(minutes=5))), T0, CFG)
        (chave, cond), = c.items()
        self.assertTrue(chave.startswith("renovacao:"))
        self.assertIn("falhou (coleta_falhou)", cond.texto)
        self.assertIn("Agenda aberta", cond.texto)

    def test_incerta_e_interrompida_alertam(self) -> None:
        for estado, palavra in (("incerta", "ficou incerta"), ("interrompida", "foi interrompida")):
            c = alertas.condicoes(_inst(ultima=_exec(estado, T0), episodio=_ep(T0 - timedelta(minutes=5))), T0, CFG)
            self.assertIn(palavra, next(iter(c.values())).texto)

    def test_episodio_bloqueado_alerta_mesmo_sem_falha_recente(self) -> None:
        c = alertas.condicoes(_inst(episodio=_ep(T0 - timedelta(hours=1), True, "falha_login")), T0, CFG)
        self.assertIn("Bloqueado: Acadêmico (falha_login)", next(iter(c.values())).texto)

    def test_falha_com_episodio_ja_fechado_nao_alerta(self) -> None:
        """21/11 22:22: a coleta falhou, mas a sessão voltou e o episódio fechou às 22:27."""
        self.assertEqual(alertas.condicoes(_inst(ultima=_exec("falhou", T0)), T0, CFG), {})

    def test_executor_sem_sinal_com_agenda_fechada_ainda_alerta(self) -> None:
        c = alertas.condicoes(_inst(DOMINGO, executor_s=600), DOMINGO, CFG)
        self.assertIn("executor", c)
        self.assertIn("Agenda fechada", c["executor"].texto)
        self.assertIn("mesmo com a agenda fechada", c["executor"].texto)

    def test_agenda_fechada_com_sinais_vivos_nao_alerta(self) -> None:
        self.assertEqual(alertas.condicoes(_inst(DOMINGO), DOMINGO, CFG), {})

    def test_keepalive_sem_sinal(self) -> None:
        c = alertas.condicoes(_inst(worker_s=400), T0, CFG)
        self.assertEqual(set(c), {"keepalive"})
        self.assertIn("há 6 min", c["keepalive"].texto)

    def test_limite_configurado(self) -> None:
        self.assertEqual(alertas.condicoes(_inst(executor_s=170), T0, CFG), {})
        self.assertIn("executor", alertas.condicoes(_inst(executor_s=190), T0, CFG))
        self.assertEqual(alertas.condicoes(_inst(executor_s=190), T0, alertas.Config(executor_max_s=300)), {})

    def test_estado_ilegivel(self) -> None:
        self.assertIn("estado_ilegivel", alertas.condicoes(_inst(ilegivel=True), T0, CFG))

    def test_mensagens_sem_dado_sensivel(self) -> None:
        inst = _inst(executor_s=900, worker_s=900, ultima=_exec("falhou", T0, erro="login_falhou"),
                     episodio=_ep(T0 - timedelta(minutes=5), True, "falha_login"))
        for cond in alertas.condicoes(inst, T0, CFG).values():
            for proibido in SENSIVEIS:
                self.assertNotIn(proibido, cond.texto)


class DeduplicacaoTest(unittest.TestCase):
    def test_um_aviso_por_incidente_e_uma_recuperacao(self) -> None:
        t, estado = Simulado(), {}
        falha = dict(ultima=_exec("falhou", T0), episodio=_ep(T0 - timedelta(minutes=5)))
        for i in range(5):  # cinco ciclos com a mesma falha
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), **falha), T0 + timedelta(minutes=i), CFG, t, estado)
        self.assertEqual([m["evento"] for m in t.mensagens], ["alerta"])
        # nova falha no MESMO episódio: nada de novo
        falha2 = dict(ultima=_exec("incerta", T0 + timedelta(minutes=10)), episodio=_ep(T0 - timedelta(minutes=5)))
        alertas.ciclo(_inst(T0 + timedelta(minutes=11), **falha2), T0 + timedelta(minutes=11), CFG, t, estado)
        self.assertEqual(len(t.mensagens), 1)
        # renovação concluiu e o episódio fechou: uma recuperação
        ok = dict(ultima=_exec("concluida", T0 + timedelta(minutes=20)))
        for i in range(3):
            alertas.ciclo(_inst(T0 + timedelta(minutes=21 + i), **ok), T0 + timedelta(minutes=21 + i), CFG, t, estado)
        self.assertEqual([m["evento"] for m in t.mensagens], ["alerta", "recuperado"])
        self.assertIn("renovação normalizado", t.mensagens[1]["texto"])
        self.assertEqual(estado["incidentes"], {})

    def test_falha_de_envio_reenvia_sem_duplicar(self) -> None:
        t, estado = Simulado(falhar=2), {}
        for i in range(4):
            alertas.ciclo(_inst(T0 + timedelta(minutes=i), executor_s=600), T0 + timedelta(minutes=i), CFG, t, estado)
        self.assertEqual([m["tipo"] for m in t.mensagens], ["executor"])

    def test_incidente_que_some_antes_do_aviso_e_descartado(self) -> None:
        t, estado = Simulado(falhar=1), {}
        alertas.ciclo(_inst(executor_s=600), T0, CFG, t, estado)  # envio falha
        alertas.ciclo(_inst(T0 + timedelta(minutes=1)), T0 + timedelta(minutes=1), CFG, t, estado)  # voltou
        self.assertEqual(t.mensagens, [])
        self.assertEqual(estado["incidentes"], {})

    def test_servico_parado_e_recuperado(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(DOMINGO, worker_s=900), DOMINGO, CFG, t, estado)
        alertas.ciclo(_inst(DOMINGO + timedelta(minutes=5), worker_s=1200), DOMINGO + timedelta(minutes=5), CFG, t, estado)
        alertas.ciclo(_inst(DOMINGO + timedelta(minutes=10)), DOMINGO + timedelta(minutes=10), CFG, t, estado)
        self.assertEqual([(m["evento"], m["tipo"]) for m in t.mensagens],
                         [("alerta", "keepalive"), ("recuperado", "keepalive")])
        self.assertIn("Agenda fechada", t.mensagens[0]["texto"])

    def test_episodio_novo_gera_novo_incidente(self) -> None:
        t, estado = Simulado(), {}
        alertas.ciclo(_inst(episodio=_ep(T0, True, "falha_login")), T0, CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(hours=1)), T0 + timedelta(hours=1), CFG, t, estado)
        alertas.ciclo(_inst(T0 + timedelta(hours=2), episodio=_ep(T0 + timedelta(hours=2), True, "falha_execucao")),
                      T0 + timedelta(hours=2), CFG, t, estado)
        self.assertEqual([m["evento"] for m in t.mensagens], ["alerta", "recuperado", "alerta"])


class TransporteTest(unittest.TestCase):
    def test_padrao_e_registro(self) -> None:
        with patch.dict("os.environ", {}, clear=False):
            for k in ("SIAA_ALERTAS_MODO", "SIAA_ALERTAS_WEBHOOK_URL"):
                __import__("os").environ.pop(k, None)
            self.assertIsInstance(alertas.transporte_de(alertas.Config.do_ambiente()), alertas.TransporteRegistro)

    def test_webhook_sem_url_continua_registro(self) -> None:
        with patch.dict("os.environ", {"SIAA_ALERTAS_MODO": "webhook", "SIAA_ALERTAS_WEBHOOK_URL": ""}):
            self.assertIsInstance(alertas.transporte_de(alertas.Config.do_ambiente()), alertas.TransporteRegistro)

    def test_webhook_simulado(self) -> None:
        chamadas = []

        class R:
            status_code = 200

        t = alertas.TransporteWebhook("https://exemplo.invalid/webhook/x",
                                      post=lambda url, json, timeout: chamadas.append((url, json)) or R())
        self.assertTrue(t.enviar({"evento": "alerta", "texto": "x"}))
        self.assertEqual(chamadas[0][1]["evento"], "alerta")

    def test_webhook_com_erro_devolve_falso(self) -> None:
        def falha(*_a, **_k):
            raise ConnectionError("x")

        self.assertFalse(alertas.TransporteWebhook("https://exemplo.invalid/w", post=falha).enviar({"evento": "a"}))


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
                t = Simulado()
                alertas.executar_uma_vez(CFG, t, T0)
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
