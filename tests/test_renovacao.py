"""Renovação automática: decisão, estado, execuções e rotas da session-api.

Tudo offline: diretório temporário, relógio injetado, status do keepalive
fictício gravado direto em ``conexao_status.json``. Nenhuma requisição ao SIAA
nem ao executor; nenhum cookie real.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src import conexao, renovacao, session_store
from src.session_service import app
from tests.test_conexao_status import _EXPIRADA, _TOKEN as _TOKEN_KA, _Worker

_TOKEN = "segredo-teste-renovacao"
_COOKIE = "JSESSIONID=jsid-ficticio-renov; TS01abcd=ts-ficticio-renov"
_RAIZ = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)  # segunda 12:00 em São Paulo
EXECUTOR = "ab12cd34ef56"
PEDIDO = "0123456789abcdef0123456789abcdef"
iso = conexao.iso


class Relogio:
    def __init__(self, inicio: datetime) -> None:
        self.t = inicio

    def __call__(self) -> datetime:
        return self.t


class _Base(unittest.TestCase):
    # Comportamento antigo (política de repetição desligada) por padrão, independente do ambiente.
    # As subclasses de ``test_renovacao_politica_cenarios`` ligam a política com POLITICA = True.
    POLITICA = False

    def setUp(self) -> None:
        self._env_politica = os.environ.get(renovacao.REPETICAO_ENV)
        if self.POLITICA:
            os.environ[renovacao.REPETICAO_ENV] = "1"
        else:
            os.environ.pop(renovacao.REPETICAO_ENV, None)
        self._old_dir = session_store.COOKIES_DIR
        self._old_files = dict(session_store.COOKIE_FILES)
        self._tmp = None
        self._novo_dir()
        self._env = {k: os.environ.get(k) for k in ("SIAA_SESSION_TOKEN", "SIAA_SESSION_ALLOW_UNAUTHENTICATED")}
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()
        self.relogio = Relogio(T0)
        self._patch = patch.object(renovacao, "agora_utc", self.relogio)
        self._patch.start()

    def _novo_dir(self) -> None:
        if self._tmp is not None:
            self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {"academico": root / "academico.txt", "financeiro": root / "financeiro.txt"}
        for m in session_store.VALID_MODULES:  # versão atual fictícia (a evidência é amarrada a ela)
            session_store.save_module_cookies(m, _COOKIE, publicacao_id="e" * 32)

    def tearDown(self) -> None:
        if self._env_politica is None:
            os.environ.pop(renovacao.REPETICAO_ENV, None)
        else:
            os.environ[renovacao.REPETICAO_ENV] = self._env_politica
        self._patch.stop()
        session_store.COOKIES_DIR = self._old_dir
        session_store.COOKIE_FILES = self._old_files
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    # --- auxiliares -----------------------------------------------------------

    @property
    def dir(self) -> Path:
        return Path(session_store.COOKIES_DIR)

    def ka(self, classes: dict, em: datetime, *, ativo_desde: datetime | None = None, intervalo: int = 180,
           estado_worker: str = "ativo", hashes: dict | None = None, inicio: datetime | None = None) -> None:
        """Status do keepalive fictício (mesma forma que o ``Agendador`` grava).

        ``hashes``: hash da versão sondada por módulo (padrão: a versão atual do
        arquivo); ``inicio``: início do ciclo (padrão: ``em`` - 1 s).
        """
        ativo_desde = ativo_desde or (T0 - timedelta(hours=1))
        modulos = {}
        sondas = {}
        for m in session_store.VALID_MODULES:
            c = classes.get(m, "disponivel")
            atual = session_store.read_module_state(m)[1]["hash"]
            sondas[m] = {"hash_versao": (hashes or {}).get(m, atual),
                         "inicio_ciclo": iso(inicio or (em - timedelta(seconds=1)), ms=True),
                         "em": iso(em, ms=True)}
            modulos[m] = {
                "ultima_confirmacao": None, "ultima_verificacao": iso(em), "proxima_execucao": None,
                "modo_usado": "get", "precisa_renovacao": c == "sessao_expirada",
                "ultimo_resultado": {
                    "em": iso(em, ms=True), "classe": c, "motivo": c, "etapa": "get", "modo": "get",
                    "status_http": {"sessao_expirada": 302, "disponivel": 200, "indisponivel_siaa": 503}.get(c),
                    "duracao_ms": 12, "origem": "agendada",
                },
            }
        conexao.gravar_status({
            "worker": {"visto_em": iso(em), "iniciado_em": iso(ativo_desde), "modo": "get",
                       "intervalo_s": intervalo, "avisos": []},
            "estado_worker": estado_worker,
            "ativo_desde": iso(ativo_desde),
            "modulos": modulos,
            "sondas": sondas,
        })

    def expira(self, *modulos: str, em: datetime | None = None, **kw) -> None:
        self.ka({m: "sessao_expirada" for m in (modulos or ("financeiro",))}, em or T0, **kw)

    def ativar(self, ativa: bool = True) -> dict:
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        return renovacao.salvar_config({"ativa": ativa, "versao": versao}, T0)

    def sondar(self, agora: datetime, executor: str = EXECUTOR, trava: bool = True) -> dict:
        return renovacao.sondar({"executor_id": executor, "trava_livre": trava}, agora)

    def concluir(self, ex_id: str, estado: str, agora: datetime, *, cred: bool = True, pub: str = "ok",
                 login: str = "ok", erro=None) -> dict:
        # Só os módulos solicitados pela execução (renovação seletiva); o não solicitado fica ausente.
        atual = renovacao.ler_estado()[0].get("execucao_atual") or {}
        solicitados = atual.get("modulos_solicitados") or list(session_store.VALID_MODULES)
        mods = {m: {"coleta": "ok", "http": 200, "publicacao": pub, "vinculo": "publicacao", "sessao_validada": True}
                for m in solicitados}
        return renovacao.concluir(ex_id, {"estado": estado, "login": login, "modulos": mods, "erro": erro,
                                          "credenciais_enviadas": cred, "duracao_ms": 1000}, agora)

    def status(self, agora: datetime) -> dict:
        return renovacao.status(agora)

    def agenda(self, inicio: str, fim: str) -> None:
        versao = conexao.ler_agenda()[0]["versao"]
        conexao.salvar_agenda({"ativa": True, "dias": [0, 1, 2, 3, 4, 5, 6], "inicio": inicio, "fim": fim,
                               "intervalo_s": None, "versao": versao})

    def pausa(self, ativa: bool) -> None:
        conexao.salvar_pausa({"ativa": ativa, "versao": conexao.ler_pausa()[0]["versao"]})

    def linhas_execucoes(self) -> list[dict]:
        path = renovacao.execucoes_path()
        if not path.is_file():
            return []
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]

    def h(self) -> dict:
        return {"Authorization": f"Bearer {_TOKEN}"}


class DecisaoTest(_Base):
    def test_padrao_sem_arquivo(self) -> None:
        st = self.status(T0)
        self.assertEqual(st["config"], {"ativa": False, "suspensa": False, "versao": 0, "atualizada_em": None})
        self.assertEqual(st["estado"], "desativada")
        self.assertEqual(self.sondar(T0), {"acao": "nenhuma"})

    def test_sessao_valida_nao_renova(self) -> None:
        self.ativar()
        self.ka({}, T0)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=5)), {"acao": "nenhuma"})
        st = self.status(T0 + timedelta(seconds=5))
        self.assertEqual((st["estado"], st["motivo_estado"], st["proxima_acao"]), ("monitorando", "sem_evidencia", "nenhuma"))
        self.assertIsNone(st["episodio"])

    def test_expiracao_confirmada_inicia_uma_vez_e_nao_repete_apos_falha(self) -> None:
        self.ativar()
        self.expira("financeiro")
        r = self.sondar(T0 + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r["prazo_s"], 480)
        self.assertRegex(r["execucao_id"], r"^rn-[0-9a-f]{32}$")
        ep = self.status(T0 + timedelta(seconds=5))["episodio"]
        self.assertEqual((ep["modulos"], ep["tentativas_automaticas"], ep["bloqueado"]), (["financeiro"], 1, False))
        self.assertRegex(ep["id"], r"^ep-[0-9a-f]{16}$")
        # Outra sondagem durante a execução: nada.
        self.assertEqual(self.sondar(T0 + timedelta(seconds=6), "ffff0000")["acao"], "nenhuma")
        renovacao.progresso(r["execucao_id"], {"etapa": "preparacao"}, T0 + timedelta(seconds=10))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=20))
        corpo = self.concluir(r["execucao_id"], "falhou", T0 + timedelta(seconds=30), login="falhou",
                              pub="nao_executada", erro="conta_divergente")
        self.assertEqual(corpo["execucao"]["estado"], "falhou")
        self.assertEqual(corpo["execucao"]["proxima_acao"], "intervencao_humana")
        # Evidência fresca de novo: bloqueado, nada novo.
        self.expira("financeiro", em=T0 + timedelta(seconds=200))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=210))["acao"], "nenhuma")
        st = self.status(T0 + timedelta(seconds=210))
        self.assertEqual((st["estado"], st["proxima_acao"]), ("bloqueada", "intervencao_humana"))
        self.assertEqual(st["episodio"]["id"], ep["id"])
        self.assertEqual(st["episodio"]["bloqueio_motivo"], "falha_login")
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_dois_modulos_expirados_uma_execucao(self) -> None:
        self.ativar()
        self.expira("academico", "financeiro")
        r = self.sondar(T0 + timedelta(seconds=1))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=2), "0000aaaa")["acao"], "nenhuma")
        st = self.status(T0 + timedelta(seconds=2))
        self.assertEqual(st["execucao_atual"]["gatilho"], {"modulos": ["academico", "financeiro"], "motivo": "sessao_expirada"})
        self.assertEqual(st["episodio"]["modulos"], ["academico", "financeiro"])
        self.assertEqual(st["estado"], "em_execucao")

    def test_segundo_modulo_entra_no_mesmo_episodio(self) -> None:
        self.ativar(False)
        self.expira("financeiro")
        ep1 = self.status(T0)["episodio"]
        self.expira("academico", "financeiro", em=T0 + timedelta(seconds=180))
        ep2 = self.status(T0 + timedelta(seconds=181))["episodio"]
        self.assertEqual(ep1["id"], ep2["id"])
        self.assertEqual(ep2["modulos"], ["academico", "financeiro"])

    def test_evidencias_que_nao_disparam(self) -> None:
        casos = {
            "rede": dict(classes={"financeiro": "falha"}),
            "5xx": dict(classes={"financeiro": "indisponivel_siaa"}),
            "visao_expirada": dict(classes={"financeiro": "visao_expirada"}),
            "inconclusivo": dict(classes={"financeiro": "inconclusivo"}),
            "http_403": dict(classes={"financeiro": "http_403"}),
            "status_antigo": dict(classes={"financeiro": "sessao_expirada"}, em=T0 - timedelta(seconds=421)),
            "antes_da_abertura": dict(classes={"financeiro": "sessao_expirada"}, ativo_desde=T0 + timedelta(seconds=1)),
            "worker_fora_da_agenda": dict(classes={"financeiro": "sessao_expirada"}, estado_worker="fora_da_agenda"),
        }
        for nome, caso in casos.items():
            with self.subTest(caso=nome):
                self._novo_dir()
                self.ativar()
                em = caso.pop("em", T0)
                self.ka(caso.pop("classes"), em, **caso)
                self.assertEqual(self.sondar(T0 + timedelta(seconds=1)), {"acao": "nenhuma"})
                self.assertEqual(self.linhas_execucoes(), [])
        # No limite do frescor ainda dispara (2*180 + 60 = 420 s).
        self._novo_dir()
        self.ativar()
        self.expira(em=T0 - timedelta(seconds=419))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=1))["acao"], "renovar")

    def test_agenda_fechada_pausa_suspensao_disponibilidade(self) -> None:
        casos = ("agenda_fechada", "pausa_manual", "suspensa", "inativa", "disp_pausa", "disp_desconhecida",
                 "agenda_ilegivel", "trava_ocupada")
        for nome in casos:
            with self.subTest(caso=nome):
                self._novo_dir()
                self.ativar(nome != "inativa")
                self.expira()
                trava = True
                if nome == "agenda_fechada":
                    self.agenda("13:00", "14:00")
                elif nome == "pausa_manual":
                    self.pausa(True)
                elif nome == "suspensa":
                    renovacao.salvar_suspensao({"suspensa": True, "versao": 1}, T0)
                elif nome == "disp_pausa":
                    session_store.iniciar_pausa(int(T0.timestamp() * 1000))
                elif nome == "disp_desconhecida":
                    (self.dir / "disponibilidade.json").write_text("{x", encoding="utf-8")
                elif nome == "agenda_ilegivel":
                    conexao.agenda_path().write_text("{x", encoding="utf-8")
                elif nome == "trava_ocupada":
                    trava = False
                self.assertEqual(self.sondar(T0 + timedelta(seconds=1), trava=trava), {"acao": "nenhuma"})
                st = self.status(T0 + timedelta(seconds=1))
                self.assertIsNone(st["execucao_atual"])
                esperado = {"agenda_fechada": "aguardando_agenda", "suspensa": "desativada", "inativa": "desativada"}
                self.assertEqual(st["estado"], esperado.get(nome, "monitorando"))
                if nome == "trava_ocupada":
                    self.assertTrue(st["executor"]["ocupado"])
                    # Liberou a trava: agora atribui.
                    self.assertEqual(self.sondar(T0 + timedelta(seconds=2))["acao"], "renovar")

    def test_janela_fecha_antes_de_atribuir_e_durante(self) -> None:
        self.ativar()
        self.agenda("07:00", "22:00")
        self.expira()
        self.agenda("13:00", "14:00")  # fecha antes da sondagem
        self.assertEqual(self.sondar(T0 + timedelta(seconds=1))["acao"], "nenhuma")
        self.agenda("07:00", "22:00")  # reabre; a evidência ainda é fresca e posterior a ativo_desde
        r = self.sondar(T0 + timedelta(seconds=2))
        self.assertEqual(r["acao"], "renovar")
        renovacao.progresso(r["execucao_id"], {"etapa": "login_local"}, T0 + timedelta(seconds=5))
        self.agenda("13:00", "14:00")  # fecha durante
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=20))
        ex = self.concluir(r["execucao_id"], "concluida", T0 + timedelta(seconds=60))["execucao"]
        self.assertEqual(ex["estado"], "concluida")  # segue até concluir
        self.assertTrue(ex["janela_fechou_durante"])
        self.assertTrue(any(x["janela_fechou_durante"] and x["estado"] == "em_execucao" for x in self.linhas_execucoes()))

    def test_concluida_encerra_episodio_e_evidencia_velha_nao_reabre(self) -> None:
        self.ativar()
        self.expira("academico", "financeiro")
        r = self.sondar(T0 + timedelta(seconds=1))
        renovacao.progresso(r["execucao_id"], {"etapa": "preparacao"}, T0 + timedelta(seconds=2))
        self.concluir(r["execucao_id"], "concluida", T0 + timedelta(seconds=100))
        st = self.status(T0 + timedelta(seconds=101))
        self.assertIsNone(st["episodio"])
        self.assertEqual((st["estado"], st["motivo_estado"]), ("concluida", "renovacao_ok"))
        self.assertEqual(st["ultima_renovacao_ok"], st["ultima_execucao"]["fim"])
        self.assertEqual(self.sondar(T0 + timedelta(seconds=102))["acao"], "nenhuma")
        # Keepalive confirma; depois expira de novo: episódio novo, nova tentativa.
        self.ka({}, T0 + timedelta(seconds=200))
        self.assertEqual(self.status(T0 + timedelta(seconds=201))["estado"], "concluida")
        self.expira(em=T0 + timedelta(hours=8))
        r2 = self.sondar(T0 + timedelta(hours=8, seconds=1))
        self.assertEqual(r2["acao"], "renovar")
        self.assertNotEqual(r2["execucao_id"], r["execucao_id"])
        self.assertEqual(self.status(T0 + timedelta(hours=8, seconds=40))["estado"], "em_execucao")

    def test_episodio_termina_com_os_dois_disponiveis(self) -> None:
        self.ativar(False)
        self.expira()
        ep = self.status(T0)["episodio"]
        self.ka({"academico": "disponivel", "financeiro": "disponivel"}, T0 + timedelta(seconds=180))
        self.assertIsNone(self.status(T0 + timedelta(seconds=181))["episodio"])
        self.expira(em=T0 + timedelta(seconds=360))
        novo = self.status(T0 + timedelta(seconds=361))["episodio"]
        self.assertNotEqual(novo["id"], ep["id"])


class ExecucaoTest(_Base):
    def _atribuida(self) -> str:
        self.ativar()
        self.expira()
        r = self.sondar(T0)
        self.assertEqual(r["acao"], "renovar")
        return r["execucao_id"]

    def test_lease_vencido_interrompe_e_bloqueia(self) -> None:
        ex_id = self._atribuida()
        self.assertEqual(self.status(T0 + timedelta(seconds=90))["estado"], "em_execucao")
        st = self.status(T0 + timedelta(seconds=91))
        self.assertIsNone(st["execucao_atual"])
        self.assertEqual((st["ultima_execucao"]["estado"], st["ultima_execucao"]["erro"]), ("interrompida", "lease_expirado"))
        self.assertEqual((st["estado"], st["episodio"]["bloqueio_motivo"]), ("bloqueada", "execucao_interrompida"))
        self.assertEqual(st["proxima_acao"], "revisar_e_liberar")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=92))["acao"], "nenhuma")
        with self.assertRaises(renovacao.Recusa) as ctx:
            renovacao.progresso(ex_id, {"etapa": "preparacao"}, T0 + timedelta(seconds=93))
        self.assertEqual((ctx.exception.http, ctx.exception.corpo), (409, {"error": "execucao_encerrada", "estado": "interrompida"}))

    def test_heartbeat_perdido_e_prazo_total(self) -> None:
        ex_id = self._atribuida()
        renovacao.progresso(ex_id, {"etapa": "preparacao"}, T0 + timedelta(seconds=10))
        self.assertEqual(self.status(T0 + timedelta(seconds=130))["estado"], "em_execucao")
        st = self.status(T0 + timedelta(seconds=131))
        self.assertEqual(st["ultima_execucao"]["erro"], "sem_heartbeat")
        self.assertTrue(st["episodio"]["bloqueado"])

        self._novo_dir()
        ex_id = self._atribuida()
        t = T0
        while t < T0 + timedelta(seconds=600):
            t += timedelta(seconds=30)
            renovacao.progresso(ex_id, {"etapa": "coleta_academico"}, t)
        st = self.status(T0 + timedelta(seconds=601))
        self.assertEqual((st["ultima_execucao"]["estado"], st["ultima_execucao"]["erro"]), ("interrompida", "prazo_excedido"))

    def test_executor_informa_interrompida_apos_reinicio(self) -> None:
        ex_id = self._atribuida()
        renovacao.progresso(ex_id, {"etapa": "navegador"}, T0 + timedelta(seconds=5))
        ex = renovacao.interrompida(ex_id, {"motivo": "reinicio_executor"}, T0 + timedelta(seconds=40))["execucao"]
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "reinicio_executor"))
        self.assertTrue(self.status(T0 + timedelta(seconds=41))["episodio"]["bloqueado"])

    def test_incerta_bloqueia(self) -> None:
        ex_id = self._atribuida()
        renovacao.progresso(ex_id, {"etapa": "publicacao"}, T0 + timedelta(seconds=5))
        ex = self.concluir(ex_id, "concluida", T0 + timedelta(seconds=50), pub="incerto")["execucao"]
        self.assertEqual((ex["estado"], ex["erro"]), ("incerta", "publicacao_incerta"))
        st = self.status(T0 + timedelta(seconds=51))
        self.assertEqual((st["estado"], st["episodio"]["bloqueio_motivo"]), ("bloqueada", "resultado_incerto"))
        self.assertIsNone(st["ultima_renovacao_ok"])

    def test_cancelada_sem_credenciais_nao_bloqueia_nem_consome(self) -> None:
        ex_id = self._atribuida()
        ex = self.concluir(ex_id, "cancelada", T0 + timedelta(seconds=5), cred=False, login="nao_executado",
                           pub="nao_executada", erro="prova_ja_ativa")["execucao"]
        self.assertEqual(ex["estado"], "cancelada")
        ep = self.status(T0 + timedelta(seconds=6))["episodio"]
        self.assertEqual((ep["bloqueado"], ep["tentativas_automaticas"], ep["canceladas_automaticas"]), (False, 0, 1))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=7))["acao"], "nenhuma")  # espera mínima
        self.assertEqual(self.status(T0 + timedelta(seconds=7))["motivo_estado"], "espera_apos_cancelamento")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=306))["acao"], "renovar")

    def test_cancelada_depois_das_credenciais_vira_incerta(self) -> None:
        ex_id = self._atribuida()
        renovacao.progresso(ex_id, {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=5))
        ex = self.concluir(ex_id, "cancelada", T0 + timedelta(seconds=6), cred=False, pub="nao_executada")["execucao"]
        self.assertEqual(ex["estado"], "incerta")
        self.assertTrue(self.status(T0 + timedelta(seconds=7))["episodio"]["bloqueado"])

    def test_relato_tardio_fica_registrado(self) -> None:
        ex_id = self._atribuida()
        self.status(T0 + timedelta(seconds=91))  # lease vence
        with self.assertRaises(renovacao.Recusa):
            self.concluir(ex_id, "concluida", T0 + timedelta(seconds=95))
        ult = self.status(T0 + timedelta(seconds=96))["ultima_execucao"]
        self.assertEqual((ult["estado"], ult["relato_tardio"]), ("interrompida", "concluida"))

    def test_liberar_reabre_so_aquele_episodio(self) -> None:
        ex_id = self._atribuida()
        self.concluir(ex_id, "falhou", T0 + timedelta(seconds=30), login="falhou", pub="nao_executada", erro="login_falhou")
        st = self.status(T0 + timedelta(seconds=31))
        ep_id, versao = st["episodio"]["id"], st["config"]["versao"]
        for corpo, esperado in (
            ({"episodio_id": "ep-" + "0" * 16, "versao": versao}, {"error": "episodio", "atual": ep_id}),
            ({"episodio_id": ep_id, "versao": versao + 5}, {"error": "versao", "atual": versao}),
        ):
            with self.assertRaises(renovacao.Recusa) as ctx:
                renovacao.liberar(corpo, T0 + timedelta(seconds=32))
            self.assertEqual((ctx.exception.http, ctx.exception.corpo), (409, esperado))
        corpo = renovacao.liberar({"episodio_id": ep_id, "versao": versao}, T0 + timedelta(seconds=33))
        self.assertEqual((corpo["episodio"]["bloqueado"], corpo["episodio"]["tentativas_automaticas"]), (False, 0))
        # Liberar não inicia nada sozinho; a próxima sondagem com evidência fresca sim.
        self.assertIsNone(self.status(T0 + timedelta(seconds=34))["execucao_atual"])
        self.expira(em=T0 + timedelta(seconds=180))
        r = self.sondar(T0 + timedelta(seconds=181))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(self.status(T0 + timedelta(seconds=182))["episodio"]["id"], ep_id)
        # Falha de novo: bloqueia de novo; liberar duas vezes não é aceito.
        self.concluir(r["execucao_id"], "falhou", T0 + timedelta(seconds=200), login="falhou", pub="nao_executada")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=201))["acao"], "nenhuma")
        renovacao.liberar({"episodio_id": ep_id, "versao": versao + 1}, T0 + timedelta(seconds=202))
        with self.assertRaises(renovacao.Recusa) as ctx:
            renovacao.liberar({"episodio_id": ep_id, "versao": versao + 2}, T0 + timedelta(seconds=203))
        self.assertEqual(ctx.exception.corpo, {"error": "episodio_nao_bloqueado"})

    def test_reentrega_ao_mesmo_executor_sem_progresso(self) -> None:
        ex_id = self._atribuida()
        r = self.sondar(T0 + timedelta(seconds=3))
        self.assertEqual(r["execucao_id"], ex_id)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=4), "99990000")["acao"], "nenhuma")
        renovacao.progresso(ex_id, {"etapa": "preparacao"}, T0 + timedelta(seconds=5))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=6))["acao"], "nenhuma")

    def test_validacao_estrita(self) -> None:
        ex_id = self._atribuida()
        ruins = [
            lambda: renovacao.sondar({"executor_id": "XYZ", "trava_livre": True}, T0),
            lambda: renovacao.sondar({"executor_id": EXECUTOR, "trava_livre": "sim"}, T0),
            lambda: renovacao.sondar({"executor_id": EXECUTOR, "trava_livre": True, "extra": 1}, T0),
            lambda: renovacao.progresso(ex_id, {"etapa": "qualquer"}, T0),
            lambda: renovacao.progresso("rn-123", {"etapa": "preparacao"}, T0),
            lambda: renovacao.concluir(ex_id, {"estado": "ok", "credenciais_enviadas": False}, T0),
            lambda: renovacao.concluir(ex_id, {"estado": "falhou", "credenciais_enviadas": False, "erro": "texto livre"}, T0),
            lambda: renovacao.concluir(ex_id, {"estado": "falhou", "credenciais_enviadas": False,
                                               "modulos": {"academico": {"cookie": "x"}}}, T0),
            lambda: renovacao.concluir(ex_id, {"estado": "falhou", "credenciais_enviadas": False,
                                               "modulos": {"academico": {"http": "200"}}}, T0),
            lambda: renovacao.interrompida(ex_id, {"motivo": "porque sim"}, T0),
            lambda: renovacao.salvar_config({"ativa": 1, "versao": 1}, T0),
            lambda: renovacao.salvar_config([], T0),
            lambda: renovacao.solicitar({"pedido_id": "abc", "confirmacao": "substituir_sessoes"}, T0),
            lambda: renovacao.solicitar({"pedido_id": PEDIDO}, T0),
            lambda: renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "sim"}, T0),
        ]
        for i, chamada in enumerate(ruins):
            with self.subTest(i=i):
                with self.assertRaises(renovacao.Recusa) as ctx:
                    chamada()
                self.assertEqual(ctx.exception.http, 400)
                self.assertRegex(ctx.exception.corpo["error"], r"^[a-z_.]+: ")
        # Nada disso mudou a execução.
        self.assertEqual(self.status(T0 + timedelta(seconds=1))["execucao_atual"]["estado"], "atribuida")

    def test_pendente_esquecida_e_cancelada(self) -> None:
        corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, T0)[1]
        self.assertEqual(corpo["execucao"]["estado"], "pendente")
        st = self.status(T0 + timedelta(seconds=601))
        self.assertEqual((st["ultima_execucao"]["estado"], st["ultima_execucao"]["erro"]), ("cancelada", "nao_atribuida"))

    def test_execucoes_paginadas(self) -> None:
        self.ativar()
        ids = []
        for i in range(5):
            t = T0 + timedelta(hours=i)
            pedido = f"{i:032x}"
            renovacao.solicitar({"pedido_id": pedido, "confirmacao": "substituir_sessoes"}, t)
            r = self.sondar(t + timedelta(seconds=1))
            ids.append(r["execucao_id"])
            self.concluir(r["execucao_id"], "cancelada", t + timedelta(seconds=2), cred=False, pub="nao_executada")
        pag = renovacao.execucoes(limite=2, agora=T0 + timedelta(hours=6))
        self.assertEqual([x["id"] for x in pag["itens"]], [ids[4], ids[3]])
        vistos = [x["id"] for x in pag["itens"]]
        while pag["proximo_antes"]:
            pag = renovacao.execucoes(limite=2, antes=conexao.parse_iso(pag["proximo_antes"]), agora=T0 + timedelta(hours=6))
            vistos += [x["id"] for x in pag["itens"]]
        self.assertEqual(vistos, list(reversed(ids)))
        self.assertTrue(all(x["estado"] == "cancelada" for x in renovacao.execucoes(limite=100)["itens"]))


class ManualTest(_Base):
    def solicitar(self, agora: datetime = T0, pedido: str = PEDIDO):
        return renovacao.solicitar({"pedido_id": pedido, "confirmacao": "substituir_sessoes"}, agora)

    def test_manual_ignora_ativa_suspensa_agenda_e_bloqueio(self) -> None:
        renovacao.salvar_suspensao({"suspensa": True, "versao": 0}, T0)
        self.agenda("13:00", "14:00")
        self.expira()
        http, corpo = self.solicitar()
        self.assertEqual(http, 201)
        ex = corpo["execucao"]
        self.assertEqual((ex["tipo"], ex["estado"], ex["gatilho"]["motivo"]), ("manual", "pendente", "manual"))
        r = self.sondar(T0 + timedelta(seconds=1))
        # manual atinge os módulos não resolvidos do episódio (aqui só o financeiro expirou)
        self.assertEqual(r, {"acao": "renovar", "execucao_id": ex["id"], "prazo_s": 480,
                             "modulos": ex["modulos_solicitados"]})
        st = self.status(T0 + timedelta(seconds=2))
        self.assertEqual(st["episodio"]["tentativas_automaticas"], 0)  # manual não conta
        self.assertEqual(st["config"]["suspensa"], True)

    def test_suspensao_bloqueia_so_automatico(self) -> None:
        self.ativar()
        renovacao.salvar_suspensao({"suspensa": True, "versao": 1}, T0)
        self.expira()
        self.assertEqual(self.sondar(T0 + timedelta(seconds=1))["acao"], "nenhuma")
        self.assertEqual(self.solicitar(T0 + timedelta(seconds=2))[0], 201)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=3))["acao"], "renovar")

    def test_suspender_nao_mata_execucao_em_andamento(self) -> None:
        self.ativar()
        self.expira()
        r = self.sondar(T0)
        renovacao.salvar_suspensao({"suspensa": True, "versao": 1}, T0 + timedelta(seconds=1))
        renovacao.progresso(r["execucao_id"], {"etapa": "preparacao"}, T0 + timedelta(seconds=2))
        self.assertEqual(self.status(T0 + timedelta(seconds=3))["execucao_atual"]["estado"], "em_execucao")

    def test_manual_respeita_pausa_disponibilidade_e_execucao_ativa(self) -> None:
        self.pausa(True)
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.solicitar()
        self.assertEqual((ctx.exception.http, ctx.exception.corpo), (409, {"error": "pausa_manual"}))
        self.pausa(False)
        (self.dir / "disponibilidade.json").write_text("{x", encoding="utf-8")
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.solicitar()
        self.assertEqual(ctx.exception.corpo, {"error": "disponibilidade_desconhecida"})
        (self.dir / "disponibilidade.json").unlink()
        self.assertEqual(self.solicitar()[0], 201)
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.solicitar(pedido="f" * 32)
        self.assertEqual(ctx.exception.corpo, {"error": "execucao_ativa"})

    def test_pendente_cancelada_se_pausa_chega_antes_da_atribuicao(self) -> None:
        self.solicitar()
        self.pausa(True)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=1))["acao"], "nenhuma")
        ult = self.status(T0 + timedelta(seconds=2))["ultima_execucao"]
        self.assertEqual((ult["estado"], ult["erro"]), ("cancelada", "pausa_manual"))

    def test_pedido_id_idempotente(self) -> None:
        http1, c1 = self.solicitar()
        http2, c2 = self.solicitar(T0 + timedelta(seconds=1))
        self.assertEqual((http1, http2), (201, 200))
        self.assertEqual(c1["execucao"]["id"], c2["execucao"]["id"])
        r = self.sondar(T0 + timedelta(seconds=2))
        self.concluir(r["execucao_id"], "concluida", T0 + timedelta(seconds=60))
        http3, c3 = self.solicitar(T0 + timedelta(seconds=61))
        self.assertEqual((http3, c3["execucao"]["id"], c3["execucao"]["estado"]), (200, c1["execucao"]["id"], "concluida"))

    def test_manual_com_falha_bloqueia_o_episodio_aberto(self) -> None:
        self.ativar()
        self.expira()
        self.solicitar()
        r = self.sondar(T0 + timedelta(seconds=1))
        self.concluir(r["execucao_id"], "falhou", T0 + timedelta(seconds=30), login="falhou", pub="nao_executada")
        self.assertEqual(self.sondar(T0 + timedelta(seconds=31))["acao"], "nenhuma")
        self.assertTrue(self.status(T0 + timedelta(seconds=32))["episodio"]["bloqueado"])


class ConcorrenciaTest(_Base):
    def _em_threads(self, funcoes) -> list:
        resultados = [None] * len(funcoes)
        barreira = threading.Barrier(len(funcoes))

        def rodar(i, f):
            barreira.wait()
            try:
                resultados[i] = f()
            except renovacao.Recusa as exc:
                resultados[i] = exc

        threads = [threading.Thread(target=rodar, args=(i, f)) for i, f in enumerate(funcoes)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        return resultados

    def test_sondagens_simultaneas_uma_atribuicao(self) -> None:
        self.ativar()
        self.expira("academico", "financeiro")
        res = self._em_threads([lambda i=i: self.sondar(T0 + timedelta(seconds=1), f"{i:08x}") for i in range(8)])
        self.assertEqual(sum(1 for r in res if r["acao"] == "renovar"), 1)
        self.assertEqual(self.status(T0 + timedelta(seconds=2))["episodio"]["tentativas_automaticas"], 1)
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_manual_contra_automatico(self) -> None:
        self.ativar()
        self.expira()
        res = self._em_threads([
            lambda: self.sondar(T0 + timedelta(seconds=1)),
            lambda: renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, T0 + timedelta(seconds=1)),
        ])
        st = self.status(T0 + timedelta(seconds=2))
        self.assertIsNotNone(st["execucao_atual"])
        sondagem, pedido = res
        if isinstance(pedido, renovacao.Recusa):
            self.assertEqual(pedido.corpo, {"error": "execucao_ativa"})
            self.assertEqual(st["execucao_atual"]["tipo"], "automatica")
        else:
            # O pedido chegou primeiro: a sondagem pegou a manual (ou a pegará na próxima).
            self.assertEqual(st["execucao_atual"]["tipo"], "manual")
            self.assertEqual(st["episodio"]["tentativas_automaticas"], 0)
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_pedidos_simultaneos(self) -> None:
        res = self._em_threads([
            lambda i=i: renovacao.solicitar({"pedido_id": f"{i:032x}", "confirmacao": "substituir_sessoes"}, T0)
            for i in range(6)
        ] + [lambda: renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, T0)] * 2)
        criadas = [r for r in res if isinstance(r, tuple) and r[0] == 201]
        self.assertEqual(len(criadas), 1)
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)


class PersistenciaTest(_Base):
    def _processo_novo(self, agora: datetime, executor: str = EXECUTOR) -> dict:
        script = (
            "import json, sys\n"
            "from pathlib import Path\n"
            "from src import session_store\n"
            "session_store.COOKIES_DIR = Path(sys.argv[1])\n"
            "from src import conexao, renovacao\n"
            "agora = conexao.parse_iso(sys.argv[2])\n"
            "r = renovacao.sondar({'executor_id': sys.argv[3], 'trava_livre': True}, agora)\n"
            "print(json.dumps({'sondar': r, 'status': renovacao.status(agora)}))\n"
        )
        saida = subprocess.run(
            [sys.executable, "-c", script, str(self.dir), iso(agora, ms=True), executor],
            cwd=str(_RAIZ), capture_output=True, text=True, timeout=60, check=True,
        )
        return json.loads(saida.stdout.strip().splitlines()[-1])

    def test_reinicio_preserva_bloqueio_e_nao_duplica(self) -> None:
        self.ativar()
        self.expira()
        r = self.sondar(T0)
        # Processo novo com execução atribuída: não cria outra; mesmo executor recebe a mesma.
        out = self._processo_novo(T0 + timedelta(seconds=5))
        self.assertEqual(out["sondar"]["execucao_id"], r["execucao_id"])
        out = self._processo_novo(T0 + timedelta(seconds=6), "11112222")
        self.assertEqual(out["sondar"], {"acao": "nenhuma"})
        self.concluir(r["execucao_id"], "falhou", T0 + timedelta(seconds=30), login="falhou", pub="nao_executada")
        ep_id = self.status(T0 + timedelta(seconds=31))["episodio"]["id"]
        self.expira(em=T0 + timedelta(seconds=180))
        out = self._processo_novo(T0 + timedelta(seconds=181))
        self.assertEqual(out["sondar"], {"acao": "nenhuma"})
        self.assertEqual((out["status"]["estado"], out["status"]["episodio"]["id"]), ("bloqueada", ep_id))
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_arquivo_corrompido_falha_fechado(self) -> None:
        for conteudo in ("{corrompido", json.dumps({"config": {"ativa": "sim"}})):
            with self.subTest(conteudo=conteudo[:12]):
                self._novo_dir()
                self.expira()
                renovacao.estado_path().write_text(conteudo, encoding="utf-8")
                self.assertEqual(self.sondar(T0 + timedelta(seconds=1)), {"acao": "nenhuma"})
                st = self.status(T0 + timedelta(seconds=1))
                self.assertEqual((st["estado"], st["motivo_estado"], st["proxima_acao"]),
                                 ("bloqueada", "estado_ilegivel", "intervencao_humana"))
                self.assertTrue(st["config"]["ilegivel"])
                self.assertEqual(renovacao.estado_path().read_text(encoding="utf-8"), conteudo)  # não sobrescreve
                with self.assertRaises(renovacao.Recusa) as ctx:
                    renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, T0)
                self.assertEqual((ctx.exception.http, ctx.exception.corpo), (503, {"error": "estado_ilegivel"}))
                # Reparo explícito (qualquer versao): evidência anterior ao reparo não dispara.
                cfg = renovacao.salvar_config({"ativa": True, "versao": 7}, T0 + timedelta(seconds=2))["config"]
                self.assertEqual((cfg["ativa"], cfg["versao"]), (True, 8))
                self.assertEqual(self.sondar(T0 + timedelta(seconds=3))["acao"], "nenhuma")
                self.expira(em=T0 + timedelta(seconds=10))
                self.assertEqual(self.sondar(T0 + timedelta(seconds=11))["acao"], "renovar")

    def test_versao_409(self) -> None:
        renovacao.salvar_config({"ativa": True, "versao": 0}, T0)
        with self.assertRaises(renovacao.Recusa) as ctx:
            renovacao.salvar_config({"ativa": False, "versao": 0}, T0)
        self.assertEqual((ctx.exception.http, ctx.exception.corpo), (409, {"error": "versao", "atual": 1}))
        with self.assertRaises(renovacao.Recusa):
            renovacao.salvar_suspensao({"suspensa": True, "versao": 0}, T0)
        self.assertEqual(renovacao.salvar_suspensao({"suspensa": True, "versao": 1}, T0)["config"]["versao"], 2)


class RotasTest(_Base):
    ROTAS = [
        ("get", "/renovacao/status"), ("get", "/renovacao/execucoes"), ("put", "/renovacao/config"),
        ("post", "/renovacao/suspensao"), ("post", "/renovacao/solicitar"), ("post", "/renovacao/liberar"),
        ("post", "/renovacao/executor/sondar"),
        ("post", "/renovacao/executor/rn-" + "a" * 32 + "/progresso"),
        ("post", "/renovacao/executor/rn-" + "a" * 32 + "/concluir"),
        ("post", "/renovacao/executor/rn-" + "a" * 32 + "/interrompida"),
    ]

    def test_401_sem_token(self) -> None:
        for metodo, rota in self.ROTAS:
            for headers in ({}, {"Authorization": "Bearer errado"}):
                with self.subTest(rota=rota, h=bool(headers)):
                    r = getattr(self.client, metodo)(rota, json={}, headers=headers)
                    self.assertEqual(r.status_code, 401)
        self.assertFalse(renovacao.estado_path().exists())

    def test_fluxo_pelas_rotas_e_sem_segredos(self) -> None:
        session_store.save_module_cookies("academico", _COOKIE, publicacao_id="c" * 32)
        session_store.save_module_cookies("financeiro", _COOKIE, publicacao_id="d" * 32)
        capturado = []

        class _Coletor(logging.Handler):
            def emit(self, record):
                capturado.append(self.format(record))

        coletor = _Coletor(level=logging.DEBUG)
        raiz = logging.getLogger()
        nivel = raiz.level
        raiz.addHandler(coletor)
        raiz.setLevel(logging.DEBUG)
        try:
            h = self.h()
            respostas = []

            def chamar(metodo, rota, corpo=None, esperado=200):
                r = getattr(self.client, metodo)(rota, json=corpo, headers=h)
                self.assertEqual(r.status_code, esperado, (rota, r.get_json()))
                respostas.append(r.get_data(as_text=True))
                return r.get_json()

            self.assertEqual(chamar("put", "/renovacao/config", {"ativa": True, "versao": 0})["config"]["versao"], 1)
            chamar("put", "/renovacao/config", {"ativa": True, "versao": 0}, 409)
            chamar("put", "/renovacao/config", {"ativa": True, "versao": 1, "x": 1}, 400)
            self.expira("academico", "financeiro")
            self.relogio.t = T0 + timedelta(seconds=2)
            r = chamar("post", "/renovacao/executor/sondar", {"executor_id": EXECUTOR, "trava_livre": True})
            ex_id = r["execucao_id"]
            chamar("post", f"/renovacao/executor/{ex_id}/progresso", {"etapa": "preparacao"})
            chamar("post", f"/renovacao/executor/{ex_id}/progresso", {"etapa": "credenciais_enviadas"})
            chamar("post", "/renovacao/executor/rn-123/progresso", {"etapa": "preparacao"}, 400)
            chamar("post", "/renovacao/executor/rn-" + "b" * 32 + "/progresso", {"etapa": "preparacao"}, 404)
            chamar("post", "/renovacao/solicitar", {"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, 409)
            st = chamar("get", "/renovacao/status")
            self.assertEqual(st["estado"], "em_execucao")
            self.relogio.t = T0 + timedelta(seconds=60)
            mods = {m: {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao",
                        "sessao_validada": True} for m in ("academico", "financeiro")}
            fim = chamar("post", f"/renovacao/executor/{ex_id}/concluir",
                         {"estado": "concluida", "login": "ok", "modulos": mods, "erro": None,
                          "credenciais_enviadas": True, "duracao_ms": 58000})
            self.assertEqual(fim["execucao"]["estado"], "concluida")
            chamar("post", f"/renovacao/executor/{ex_id}/concluir",
                   {"estado": "concluida", "credenciais_enviadas": True}, 409)
            st = chamar("get", "/renovacao/status")
            self.assertEqual(set(st), {"gerado_em", "estado", "motivo_estado", "config", "executor", "episodio",
                                       "execucao_atual", "ultima_execucao", "ultima_renovacao_ok", "proxima_acao", "alvos",
                                       "funcoes"})
            self.assertIn(st["estado"], renovacao.ESTADOS_STATUS)
            self.assertIn(st["proxima_acao"], renovacao.PROXIMAS_ACOES)
            ult = st["ultima_execucao"]
            self.assertFalse([k for k in ult if k.startswith("_")])
            self.assertNotIn("pedido_id", json.dumps(ult))
            lista = chamar("get", "/renovacao/execucoes?limite=5")
            self.assertEqual([x["id"] for x in lista["itens"]], [ex_id])
            chamar("get", "/renovacao/execucoes?limite=0", esperado=400)
            chamar("get", "/renovacao/execucoes?antes=ontem", esperado=400)
            chamar("get", "/renovacao/execucoes?rgm=123", esperado=400)
            chamar("post", "/renovacao/suspensao", {"suspensa": True, "versao": 1})
        finally:
            raiz.removeHandler(coletor)
            raiz.setLevel(nivel)
        texto = "\n".join(respostas + capturado)
        texto += renovacao.estado_path().read_text(encoding="utf-8")
        texto += renovacao.execucoes_path().read_text(encoding="utf-8")
        for proibido in (_TOKEN, "jsid-ficticio-renov", "ts-ficticio-renov", "JSESSIONID", "TS01abcd", "c" * 32,
                         "Bearer", "Traceback"):
            self.assertNotIn(proibido, texto)


class RevisaoTest(_Base):
    """Defeitos apontados na revisão independente (A–F e defesa do cancelamento)."""

    def _hash(self, m: str) -> str:
        return session_store.read_module_state(m)[1]["hash"]

    def _publicar(self, m: str, valor: str) -> None:
        session_store.save_module_cookies(m, f"JSESSIONID={valor}; TS01abcd=ts-{valor}", publicacao_id="f" * 32)

    def test_A_ciclo_em_voo_durante_concluir_nao_reabre(self) -> None:
        self.ativar()
        self.expira("academico", "financeiro", em=T0)
        antigos = {m: self._hash(m) for m in session_store.VALID_MODULES}
        r = self.sondar(T0 + timedelta(seconds=10))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=20))
        for k in (100, 190):
            renovacao.progresso(r["execucao_id"], {"etapa": "publicacao"}, T0 + timedelta(seconds=k))
        for m in session_store.VALID_MODULES:  # o executor publica em T0+200
            self._publicar(m, f"novo-{m}")
        self.concluir(r["execucao_id"], "concluida", T0 + timedelta(seconds=205))
        # Ciclo que leu a versão ANTIGA em T0+195 termina em T0+208.
        self.expira("academico", "financeiro", em=T0 + timedelta(seconds=208), hashes=antigos,
                    inicio=T0 + timedelta(seconds=195))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=230)), {"acao": "nenhuma"})
        self.assertIsNone(self.status(T0 + timedelta(seconds=231))["episodio"])
        # Ciclo sobre a versão nova, mas iniciado antes do corte (concluir): também não.
        self.expira("financeiro", em=T0 + timedelta(seconds=209), inicio=T0 + timedelta(seconds=202))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=232)), {"acao": "nenhuma"})
        self.assertIsNone(self.status(T0 + timedelta(seconds=233))["episodio"])
        # Evidência sobre a versão atual, de ciclo posterior: dispara (episódio novo).
        self.expira("financeiro", em=T0 + timedelta(seconds=400), inicio=T0 + timedelta(seconds=399))
        r2 = self.sondar(T0 + timedelta(seconds=401))
        self.assertEqual(r2["acao"], "renovar")
        self.assertNotEqual(r2["execucao_id"], r["execucao_id"])

    def test_B_ressemeadura_e_liberar_nao_atribui_antes_de_evidencia_nova(self) -> None:
        self.ativar()
        self.expira("financeiro", em=T0)
        ex = self.sondar(T0 + timedelta(seconds=10))["execucao_id"]
        renovacao.progresso(ex, {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=20))
        self.concluir(ex, "falhou", T0 + timedelta(seconds=60), pub="nao_executada", erro="coleta_falhou")
        self._publicar("financeiro", "ressemeado")  # humano re-semeia em T0+120
        st = renovacao.ler_estado()[0]
        renovacao.liberar({"episodio_id": st["episodio"]["id"], "versao": st["config"]["versao"]},
                          T0 + timedelta(seconds=150))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=170)), {"acao": "nenhuma"})
        self.assertEqual(self.status(T0 + timedelta(seconds=171))["motivo_estado"], "evidencia_nao_fresca")
        # Desativar/ativar e suspender/retomar também não bastam.
        renovacao.salvar_suspensao({"suspensa": True, "versao": renovacao.ler_estado()[0]["config"]["versao"]}, T0)
        renovacao.salvar_suspensao({"suspensa": False, "versao": renovacao.ler_estado()[0]["config"]["versao"]}, T0)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=172)), {"acao": "nenhuma"})
        # O keepalive sonda a versão nova e ela também está expirada: agora sim.
        self.expira("financeiro", em=T0 + timedelta(seconds=200))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=201))["acao"], "renovar")

    def test_evidencia_sem_registro_da_sonda_nao_dispara(self) -> None:
        self.ativar()
        self.expira()
        bruto = conexao.ler_status()
        bruto.pop("sondas")  # keepalive antigo, sem o hash da versão
        conexao.gravar_status(bruto)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=1)), {"acao": "nenhuma"})
        self.assertIsNone(self.status(T0 + timedelta(seconds=1))["episodio"])
        # Registro de outro ciclo (em diferente) também não vale.
        self.expira()
        bruto = conexao.ler_status()
        bruto["sondas"]["financeiro"]["em"] = iso(T0 - timedelta(seconds=180), ms=True)
        conexao.gravar_status(bruto)
        self.assertEqual(self.sondar(T0 + timedelta(seconds=2)), {"acao": "nenhuma"})

    def test_D_canceladas_repetidas_tem_espera_e_teto(self) -> None:
        self.ativar()
        t = T0
        atribuidas = 0
        for i in range(6):
            self.expira(em=t)
            r = self.sondar(t + timedelta(seconds=1))
            if r["acao"] == "renovar":
                atribuidas += 1
                renovacao.progresso(r["execucao_id"], {"etapa": "preparacao"}, t + timedelta(seconds=2))
                renovacao.concluir(r["execucao_id"], {"estado": "cancelada", "erro": "disponibilidade_bloqueia",
                                                      "credenciais_enviadas": False}, t + timedelta(seconds=3))
                # Logo em seguida: espera.
                self.assertEqual(self.sondar(t + timedelta(seconds=30))["acao"], "nenhuma")
            t += timedelta(seconds=310)
        self.assertEqual(atribuidas, 3)
        st = self.status(t)
        self.assertEqual((st["estado"], st["motivo_estado"], st["proxima_acao"]),
                         ("bloqueada", "cancelamentos_repetidos", "revisar_e_liberar"))
        self.assertEqual(st["episodio"]["bloqueio_motivo"], "cancelamentos_repetidos")
        ep = renovacao.liberar({"episodio_id": st["episodio"]["id"], "versao": st["config"]["versao"]}, t)["episodio"]
        self.assertEqual((ep["canceladas_automaticas"], ep["ultima_cancelada_em"]), (0, None))
        self.expira(em=t)
        self.assertEqual(self.sondar(t + timedelta(seconds=1))["acao"], "renovar")

    def test_E_reentrega_reinicia_inicio_e_lease(self) -> None:
        self.ativar()
        self.expira()
        r = self.sondar(T0)
        r2 = self.sondar(T0 + timedelta(seconds=80))
        self.assertEqual(r2["execucao_id"], r["execucao_id"])
        st = self.status(T0 + timedelta(seconds=160))  # lease original (90 s) teria vencido
        self.assertEqual(st["execucao_atual"]["estado"], "atribuida")
        self.assertEqual(st["execucao_atual"]["inicio"], iso(T0 + timedelta(seconds=80), ms=True))
        self.assertEqual(self.status(T0 + timedelta(seconds=171))["ultima_execucao"]["erro"], "lease_expirado")

    def test_F_evidencia_no_futuro_recusada(self) -> None:
        self.ativar()
        self.expira(em=T0 + timedelta(hours=1))
        self.assertEqual(self.sondar(T0), {"acao": "nenhuma"})
        self.assertIsNone(self.status(T0)["episodio"])
        self.expira(em=T0 + timedelta(seconds=59))  # tolerância de relógio
        self.assertEqual(self.sondar(T0)["acao"], "renovar")

    def test_cancelada_depois_de_autenticado_nao_devolve_tentativa(self) -> None:
        self.ativar()
        self.expira()
        r = self.sondar(T0)
        renovacao.progresso(r["execucao_id"], {"etapa": "autenticado"}, T0 + timedelta(seconds=5))
        renovacao.progresso(r["execucao_id"], {"etapa": "preparacao"}, T0 + timedelta(seconds=6))  # máx. vale
        ex = self.concluir(r["execucao_id"], "cancelada", T0 + timedelta(seconds=7), cred=False,
                           pub="nao_executada")["execucao"]
        self.assertEqual((ex["estado"], ex["erro"]), ("falhou", "saida_inesperada"))
        ep = self.status(T0 + timedelta(seconds=8))["episodio"]
        self.assertEqual((ep["bloqueado"], ep["tentativas_automaticas"]), (True, 1))
        self.assertFalse(any(k.startswith("_") for k in ex))


class ErroCanvasTest(_Base):
    """Falha de 17/11 07:30: canvas do recurso não ficou pronto. Não é credencial recusada."""

    def _falha(self, erro: str) -> tuple[dict, dict]:
        self.ativar()
        self.expira("academico", "financeiro")
        r = self.sondar(T0)
        renovacao.progresso(r["execucao_id"], {"etapa": "login_local"}, T0 + timedelta(seconds=5))
        ex = self.concluir(r["execucao_id"], "falhou", T0 + timedelta(seconds=40), cred=False,
                           pub="nao_executada", login="falhou", erro=erro)["execucao"]
        return ex, self.status(T0 + timedelta(seconds=41))

    def test_canvas_indisponivel_bloqueia_como_falha_de_execucao(self) -> None:
        ex, st = self._falha("canvas_indisponivel")
        self.assertEqual((ex["estado"], ex["erro"], ex["proxima_acao"]), ("falhou", "canvas_indisponivel", "revisar_e_liberar"))
        self.assertEqual((st["episodio"]["bloqueado"], st["episodio"]["bloqueio_motivo"]), (True, "falha_execucao"))
        self.assertEqual(self.sondar(T0 + timedelta(seconds=60))["acao"], "nenhuma")

    def test_saida_inesperada_tambem_nao_e_falha_de_login(self) -> None:
        _ex, st = self._falha("saida_inesperada")
        self.assertEqual(st["episodio"]["bloqueio_motivo"], "falha_execucao")

    def test_credencial_recusada_continua_falha_de_login(self) -> None:
        ex, st = self._falha("autenticacao_recusada")
        self.assertEqual(st["episodio"]["bloqueio_motivo"], "falha_login")
        self.assertEqual(ex["proxima_acao"], "intervencao_humana")


class KeepaliveSondaTest(_Worker):
    """Keepalive real (modo GET): hash da versão sondada só no status interno; /conexao/* intacto."""

    def test_get_registra_versao_sondada_e_formato_publico_intacto(self) -> None:
        self.publicar_os_dois()
        self.resposta_get = _EXPIRADA
        w = self.worker(180)  # modo get
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        bruto = conexao.ler_status()
        hashes = []
        for m in session_store.VALID_MODULES:
            sonda = bruto["sondas"][m]
            hashes.append(sonda["hash_versao"])
            self.assertEqual(sonda["hash_versao"], session_store.read_module_state(m)[1]["hash"])
            self.assertEqual(sonda["em"], bruto["modulos"][m]["ultimo_resultado"]["em"])
            self.assertIsNotNone(conexao.parse_iso(sonda["inicio_ciclo"]))
        h = {"Authorization": f"Bearer {_TOKEN_KA}"}
        st = self.client.get("/conexao/status", headers=h)
        hist = self.client.get("/conexao/historico?limite=200", headers=h)
        corpo = st.get_json()
        self.assertEqual(set(corpo), {"gerado_em", "worker", "agenda", "pausa_manual", "disponibilidade",
                                      "modulos", "fora_da_agenda"})
        self.assertEqual(set(corpo["worker"]), {"visto_em", "iniciado_em", "modo", "intervalo_s", "intervalo_modo",
                                                "intervalo_min_s", "intervalo_max_s", "intervalo_sorteado_s",
                                                "proxima_execucao"})
        for proibido in ("agendamento", "base", "config_versao"):
            self.assertNotIn(proibido, corpo["worker"])
        for m in session_store.VALID_MODULES:
            self.assertEqual(set(corpo["modulos"][m]), {"estado", *conexao.modulo_vazio()})
            self.assertEqual(conexao.status_publico(self.relogio())["modulos"][m]["estado"], "expirada")
        self.assertTrue(all(set(e) == set(conexao._CAMPOS_EVENTO) for e in hist.get_json()["itens"]))
        texto = st.get_data(as_text=True) + hist.get_data(as_text=True)
        texto += conexao.eventos_path().read_text(encoding="utf-8")
        for proibido in hashes + ["sondas", "hash_versao", "inicio_ciclo"]:
            self.assertNotIn(proibido, texto)
        # A renovação aceita a evidência sobre a versão atual...
        agora = self.relogio() + timedelta(seconds=1)
        renovacao.salvar_config({"ativa": True, "versao": 0}, agora)
        self.assertEqual(renovacao.sondar({"executor_id": EXECUTOR, "trava_livre": True}, agora)["acao"], "renovar")

    def test_publicacao_no_meio_do_ciclo_nao_vale_como_evidencia(self) -> None:
        self.publicar_os_dois()
        self.resposta_get = _EXPIRADA
        w = self.worker(180)
        ciclo_real = w._ciclo
        teste = self

        def ciclo_com_publicacao():
            resultados = ciclo_real()
            # Publicação chega depois da leitura da versão e antes do registro.
            for m in session_store.VALID_MODULES:
                session_store.save_module_cookies(m, f"JSESSIONID=pub-{m}; TS01aaaa=x", publicacao_id="9" * 32)
            return resultados

        w._ciclo = ciclo_com_publicacao
        self.tick(w)
        agora = self.relogio() + timedelta(seconds=1)
        renovacao.salvar_config({"ativa": True, "versao": 0}, agora)
        self.assertEqual(renovacao.sondar({"executor_id": EXECUTOR, "trava_livre": True}, agora),
                         {"acao": "nenhuma"})
        self.assertIsNone(renovacao.status(agora)["episodio"])


if __name__ == "__main__":
    unittest.main()
