"""Renovação automática de Inscrições (SIAA_RENOVACAO_INSCRICOES, desligada por padrão).

Offline: relógio injetado, status do keepalive fictício, nenhum cookie real. Com a configuração
desligada, tudo segue como antes (o isolamento continua coberto por ``test_inscricoes``).
"""

from __future__ import annotations

import json
import os
from datetime import timedelta

from src import conexao, renovacao, session_store
from tests import test_renovacao as tr
from tests.test_inscricoes import _EXPIRADA, _Insc

ENV = session_store.INSCRICOES_RENOVACAO_ENV
MIN = timedelta(minutes=1)
_OK = {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao", "sessao_validada": True}


class _Base(tr._Base):
    LIGADA = True
    CONFIGURADA = True

    def setUp(self) -> None:
        self._env_insc = os.environ.get(ENV)
        if self.LIGADA:
            os.environ[ENV] = "1"
        else:
            os.environ.pop(ENV, None)
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        if self._env_insc is None:
            os.environ.pop(ENV, None)
        else:
            os.environ[ENV] = self._env_insc

    def _novo_dir(self) -> None:
        super()._novo_dir()
        session_store.COOKIE_FILES["inscricoes"] = session_store.COOKIES_DIR / "inscricoes.txt"
        if self.CONFIGURADA:
            session_store.save_module_cookies("inscricoes", tr._COOKIE, publicacao_id="f" * 32)

    def ka3(self, classes: dict, em) -> None:
        """Status do keepalive com os três módulos (Inscrições com a evidência da versão atual)."""
        self.ka({m: c for m, c in classes.items() if m != "inscricoes"}, em)
        if not self.CONFIGURADA:
            return
        status = conexao.ler_status()
        c = classes.get("inscricoes", "disponivel")
        insc = json.loads(json.dumps(status["modulos"]["academico"]))
        insc["precisa_renovacao"] = c == "sessao_expirada"
        insc["ultimo_resultado"].update(classe=c, motivo=c, status_http=302 if c == "sessao_expirada" else 200)
        status["modulos"]["inscricoes"] = insc
        sonda = dict(status["sondas"]["academico"])
        sonda["hash_versao"] = session_store.read_module_state("inscricoes")[1]["hash"]
        status["sondas"]["inscricoes"] = sonda
        conexao.gravar_status(status)

    def iniciar(self, agora, **classes) -> dict:
        self.ka3(classes, agora - timedelta(seconds=2))
        return self.sondar(agora)


class DesligadaTest(_Base):
    LIGADA = False

    def test_padrao_desligado_mantem_dois_modulos(self) -> None:
        self.assertFalse(session_store.inscricoes_renovaveis())
        self.assertEqual(renovacao.modulos_ativos(), ("academico", "financeiro"))
        self.assertEqual(renovacao.MODULOS, ("academico", "financeiro"))

    def test_inscricoes_expirada_nao_dispara(self) -> None:
        self.ativar()
        self.assertEqual(self.iniciar(tr.T0, inscricoes="sessao_expirada"), {"acao": "nenhuma"})
        self.assertIsNone(self.status(tr.T0)["episodio"])


class SemSessaoCadastradaTest(_Base):
    CONFIGURADA = False

    def test_ligada_sem_sessao_nao_entra(self) -> None:
        self.assertEqual(renovacao.modulos_ativos(), ("academico", "financeiro"))
        self.ativar()
        r = self.iniciar(tr.T0, financeiro="sessao_expirada")
        self.assertEqual(r["acao"], "renovar")
        ex = self.status(tr.T0)["execucao_atual"]
        self.assertEqual(ex["modulos_solicitados"], ["financeiro"])
        self.assertNotIn("inscricoes", ex["modulos"])


class LigadaTest(_Base):
    def test_lista_inclui_inscricoes(self) -> None:
        self.assertEqual(renovacao.modulos_ativos(), ("academico", "financeiro", "inscricoes"))
        self.assertIn("coleta_inscricoes", renovacao.ETAPAS)

    def test_so_inscricoes_expirada_renova_so_inscricoes(self) -> None:
        self.ativar()
        r = self.iniciar(tr.T0, inscricoes="sessao_expirada")
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r.get("modulos"), ["inscricoes"])
        st = self.status(tr.T0)
        self.assertEqual(st["execucao_atual"]["gatilho"]["modulos"], ["inscricoes"])
        self.assertEqual(st["execucao_atual"]["modulos_solicitados"], ["inscricoes"])
        self.assertEqual(st["episodio"]["modulos"], ["inscricoes"])

    def test_concluir_inscricoes_resolve_e_os_outros_nao_sao_tocados(self) -> None:
        self.ativar()
        ex_id = self.iniciar(tr.T0, inscricoes="sessao_expirada")["execucao_id"]
        renovacao.progresso(ex_id, {"etapa": "coleta_inscricoes"}, tr.T0 + MIN)
        corpo = renovacao.concluir(ex_id, {"estado": "concluida", "login": "ok", "modulos": {"inscricoes": _OK},
                                           "erro": None, "credenciais_enviadas": True, "duracao_ms": 1},
                                   tr.T0 + 2 * MIN)
        ex = corpo["execucao"]
        self.assertEqual(ex["estado"], "concluida")
        self.assertEqual(ex["modulos"]["inscricoes"]["situacao"], "ok")
        for m in ("academico", "financeiro"):
            self.assertEqual(ex["modulos"][m]["situacao"], "nao_solicitado")
        # sessão nova autenticada nos três: episódio encerra
        self.ka3({}, tr.T0 + 4 * MIN)
        self.assertIsNone(self.status(tr.T0 + 4 * MIN + timedelta(seconds=1))["episodio"])

    def test_falha_de_inscricoes_bloqueia_so_inscricoes(self) -> None:
        self.ativar()
        ex_id = self.iniciar(tr.T0, inscricoes="sessao_expirada")["execucao_id"]
        renovacao.concluir(ex_id, {"estado": "falhou", "login": "ok",
                                   "modulos": {"inscricoes": {"coleta": "falhou", "http": 302,
                                                              "publicacao": "nao_executada", "vinculo": None,
                                                              "sessao_validada": None}},
                                   "erro": "coleta_falhou", "credenciais_enviadas": True, "duracao_ms": 1},
                           tr.T0 + MIN)
        st = self.status(tr.T0 + 2 * MIN)
        self.assertTrue(st["episodio"]["modulos_estado"]["inscricoes"]["bloqueado"])
        self.assertNotIn("inscricoes", st["alvos"]["automatica"])
        # acadêmico expira depois: tentativa própria, sem esperar a liberação de Inscrições
        self.ka3({"academico": "sessao_expirada", "inscricoes": "sessao_expirada"}, tr.T0 + 5 * MIN)
        r = self.sondar(tr.T0 + 5 * MIN + timedelta(seconds=2))
        self.assertEqual((r["acao"], r.get("modulos")), ("renovar", ["academico"]))

    def test_executor_antigo_sem_inscricoes_no_relato_nao_publica_nada_de_inscricoes(self) -> None:
        self.ativar()
        ex_id = self.iniciar(tr.T0, inscricoes="sessao_expirada", financeiro="sessao_expirada")["execucao_id"]
        corpo = renovacao.concluir(ex_id, {"estado": "concluida", "login": "ok", "modulos": {"financeiro": _OK},
                                           "erro": None, "credenciais_enviadas": True, "duracao_ms": 1},
                                   tr.T0 + MIN)
        ex = corpo["execucao"]
        self.assertEqual(ex["modulos"]["financeiro"]["situacao"], "ok")
        self.assertNotEqual(ex["modulos"]["inscricoes"]["situacao"], "ok")
        self.assertNotEqual(ex["estado"], "concluida")


class FuncoesEContratoTest(_Base):
    def test_status_expoe_a_configuracao(self) -> None:
        self.assertIs(self.status(tr.T0)["funcoes"]["renovacao_inscricoes"], True)
        os.environ.pop(ENV, None)
        self.assertIs(self.status(tr.T0)["funcoes"]["renovacao_inscricoes"], False)

    def test_curl_minimo_do_executor_e_aceito_e_idempotente(self) -> None:
        """Formato montado pelo executor (``inscricoes_flow.curl_minimo``): URL exata + Cookie."""
        from src import sessao_inscricoes

        header = "JSESSIONID=a; TS01x=b; INGRESSCOOKIE=\"c\"; _ga_X=GS2.1.s1$o1"
        curl = f"curl '{sessao_inscricoes.URL}' -H 'Cookie: {header}'"
        self.assertEqual(sessao_inscricoes.interpretar_curl(curl).cookie_header, header)


class EstadoGravadoTest(_Base):
    def test_execucao_com_dois_modulos_continua_legivel_ao_ligar(self) -> None:
        os.environ.pop(ENV, None)
        self.ativar()
        ex_id = self.iniciar(tr.T0, financeiro="sessao_expirada")["execucao_id"]
        self.concluir(ex_id, "concluida", tr.T0 + MIN)
        os.environ[ENV] = "1"
        estado, legivel = renovacao.ler_estado()[0], True
        self.assertIsNotNone(estado)
        st = self.status(tr.T0 + 2 * MIN)
        self.assertEqual(sorted(st["ultima_execucao"]["modulos"]), ["academico", "financeiro", "inscricoes"])
        self.assertTrue(legivel)

    def test_episodio_com_inscricoes_continua_legivel_ao_desligar(self) -> None:
        self.ativar()
        self.iniciar(tr.T0, inscricoes="sessao_expirada")
        os.environ.pop(ENV, None)
        st = self.status(tr.T0 + MIN)
        self.assertEqual(st["episodio"]["modulos"], ["inscricoes"])
        self.assertEqual(st["execucao_atual"]["modulos_solicitados"], ["inscricoes"])


class KeepaliveLigadaTest(_Insc):
    def setUp(self) -> None:
        super().setUp()  # a base fixa o modo manual; liga a renovação de Inscrições depois
        os.environ[ENV] = "1"

    def test_expirada_vira_evidencia_sem_tocar_os_outros(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA
        self.relogio.avancar(seconds=180)
        self.tick(w)
        self._gravado_antes()
        st = self.status_em(self.relogio())
        m = st["modulos"]["inscricoes"]
        self.assertEqual((m["estado"], m["precisa_renovacao"]), ("expirada", True))
        self.assertIn("inscricoes", w.sondas)
        self.assertEqual(len(w.sondas["inscricoes"]["hash_versao"] or ""), 64)
        for o in ("academico", "financeiro"):
            self.assertEqual(st["modulos"][o]["estado"], "valida")
        self.assertEqual(st["disponibilidade"]["estado"], "disponivel")
