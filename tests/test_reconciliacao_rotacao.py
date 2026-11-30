"""Reconciliação da recuperação com rotação de cookies (30/11/2026).

Em produção o TS01 rotaciona a cada sonda 200: a versão testada pela sonda nunca era a gravada
depois dela, e o episódio de Inscrições (ep-9d4eb5a4) continuou bloqueado com cinco sondas
autenticadas em ciclos distintos. A sonda passa a levar a versão testada e a persistida (commit
CAS), e a renovação encadeia as duas sem aceitar publicação concorrente nem sonda antiga.

Offline, com os auxiliares de ``test_renovacao``/``test_keepalive_jsf``; cookies fictícios.
"""

from __future__ import annotations

from datetime import timedelta

from src import conexao, renovacao, session_keepalive as ka, session_store
from tests.test_keepalive_jsf import _Base as _KaBase, _COOKIE as _KA_COOKIE
from tests.test_renovacao import T0
from tests.test_renovacao_repeticao import MIN, _mods, _Repeticao

_FALHA_COLETA = {"coleta": "falhou", "http": None, "publicacao": "nao_executada"}


class _Rotacao(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self.ativar()
        self._n = 0

    def rotacionar(self, m: str) -> tuple[str, str]:
        """O que o keepalive faz numa sonda 200: grava a versão com TS01 novo por CAS."""
        self._n += 1
        antes = session_store.read_module_cookies(m)
        novo = "; ".join(
            f"TS01abcd=ts-rot-{self._n}" if parte.strip().startswith("TS01abcd=") else parte.strip()
            for parte in antes.split(";")
        )
        gravada = session_store.commit_probe_result(m, novo, antes)
        self.assertTrue(gravada)
        return session_store.hash_cookie(antes), gravada

    def sonda(self, em, m: str = "financeiro", *, testada: str, persistida: str | None,
              inicio=None) -> None:
        self.ka({}, em, inicio=inicio)
        st = conexao.ler_status()
        st["sondas"][m]["hash_versao"] = testada
        if persistida is None:
            st["sondas"][m].pop("hash_persistido", None)
        else:
            st["sondas"][m]["hash_persistido"] = persistida
        conexao.gravar_status(st)

    def ciclo(self, em, m: str = "financeiro") -> None:
        testada, persistida = self.rotacionar(m)
        self.sonda(em, m, testada=testada, persistida=persistida)

    def bloquear(self) -> dict:
        """Como em produção: execução automática que falhou na coleta, episódio bloqueado."""
        ex = self.iniciar(T0)
        self.falhar(ex, T0 + MIN, "coleta_falhou", login="ok", cred=False,
                    mods=_mods(["financeiro"], financeiro=_FALHA_COLETA))
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["bloqueado"])
        return ep

    def estado_mod(self, agora, m: str = "financeiro") -> dict | None:
        ep = self.ep(agora)
        return None if ep is None else ep["modulos_estado"][m]


class DuasSondasComRotacaoTest(_Rotacao):
    def test_duas_sondas_de_ciclos_distintos_com_ts01_rotacionado_encerram(self) -> None:
        ep = self.bloquear()
        orcamento = dict(ep["orcamento"])
        self.ciclo(T0 + 3 * MIN)
        d = self.estado_mod(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertIsNotNone(d["recuperacao_vista_em"])
        self.assertEqual(d["recuperacao_hash"], session_store.read_module_state("financeiro")[1]["hash"])
        self.ciclo(T0 + 9 * MIN)
        self.assertIsNone(self.ep(T0 + 9 * MIN + timedelta(seconds=1)))
        # Nenhuma execução nova, nenhuma liberação: o orçamento do episódio não foi tocado.
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)
        self.assertEqual(orcamento["execucoes"], 1)

    def test_mesma_sonda_vista_de_novo_nao_confirma(self) -> None:
        self.bloquear()
        testada, persistida = self.rotacionar("financeiro")
        inicio = T0 + 3 * MIN - timedelta(seconds=1)
        self.sonda(T0 + 3 * MIN, testada=testada, persistida=persistida, inicio=inicio)
        self.status(T0 + 3 * MIN + timedelta(seconds=1))
        self.sonda(T0 + 3 * MIN, testada=testada, persistida=persistida, inicio=inicio)
        self.assertIsNotNone(self.ep(T0 + 5 * MIN))

    def test_sem_hash_persistido_com_rotacao_nao_e_evidencia(self) -> None:
        # Keepalive anterior: só a versão testada, que já não é a atual depois da rotação.
        self.bloquear()
        for minuto in (3, 9, 15):
            testada, _ = self.rotacionar("financeiro")
            self.sonda(T0 + minuto * MIN, testada=testada, persistida=None)
        d = self.estado_mod(T0 + 15 * MIN + timedelta(seconds=1))
        self.assertIsNone(d["recuperacao_vista_em"])

    def test_sem_rotacao_continua_como_antes(self) -> None:
        self.bloquear()
        atual = session_store.read_module_state("financeiro")[1]["hash"]
        self.sonda(T0 + 3 * MIN, testada=atual, persistida=None)
        self.status(T0 + 3 * MIN + timedelta(seconds=1))
        self.sonda(T0 + 9 * MIN, testada=atual, persistida=None)
        self.assertIsNone(self.ep(T0 + 9 * MIN + timedelta(seconds=1)))


class PublicacaoConcorrenteTest(_Rotacao):
    def test_publicacao_depois_da_sonda_invalida_a_evidencia_antiga(self) -> None:
        self.bloquear()
        testada, persistida = self.rotacionar("financeiro")
        self.sonda(T0 + 3 * MIN, testada=testada, persistida=persistida)
        self.status(T0 + 3 * MIN + timedelta(seconds=1))
        # Publicação concorrente troca a versão; o status ainda traz a sonda anterior.
        session_store.save_module_cookies("financeiro", "JSESSIONID=outra-publicacao; TS01abcd=ts-pub",
                                          publicacao_id="f" * 32)
        self.sonda(T0 + 9 * MIN, testada=testada, persistida=persistida)
        d = self.estado_mod(T0 + 9 * MIN + timedelta(seconds=1))
        self.assertIsNotNone(d, "a sonda antiga não pode confirmar a publicação concorrente")
        self.assertFalse(d["resolvido"])

    def test_sonda_seguinte_na_publicacao_reinicia_a_cadeia(self) -> None:
        self.bloquear()
        self.ciclo(T0 + 3 * MIN)
        self.status(T0 + 3 * MIN + timedelta(seconds=1))
        primeira = self.estado_mod(T0 + 3 * MIN + timedelta(seconds=1))["recuperacao_hash"]
        session_store.save_module_cookies("financeiro", "JSESSIONID=outra-publicacao; TS01abcd=ts-pub",
                                          publicacao_id="f" * 32)
        self.ciclo(T0 + 9 * MIN)  # testou a publicação, não a versão gravada pela primeira sonda
        d = self.estado_mod(T0 + 9 * MIN + timedelta(seconds=1))
        self.assertFalse(d["resolvido"])
        self.assertNotEqual(d["recuperacao_hash"], primeira)
        self.ciclo(T0 + 15 * MIN)  # segunda sonda na nova linhagem
        self.assertIsNone(self.ep(T0 + 15 * MIN + timedelta(seconds=1)))

    def test_persistida_diferente_da_atual_nao_vale(self) -> None:
        self.bloquear()
        testada, _ = self.rotacionar("financeiro")
        self.sonda(T0 + 3 * MIN, testada=testada, persistida="a" * 64)
        d = self.estado_mod(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertIsNone(d["recuperacao_vista_em"])


class ReexpiracaoTest(_Rotacao):
    def test_reexpiracao_entre_as_sondas_recomeca(self) -> None:
        self.bloquear()
        self.ciclo(T0 + 3 * MIN)
        self.assertIsNotNone(self.estado_mod(T0 + 3 * MIN + timedelta(seconds=1))["recuperacao_vista_em"])
        self.expira("financeiro", em=T0 + 9 * MIN)
        self.assertIsNone(self.estado_mod(T0 + 9 * MIN + timedelta(seconds=1))["recuperacao_vista_em"])
        self.ciclo(T0 + 15 * MIN)
        self.assertIsNotNone(self.ep(T0 + 15 * MIN + timedelta(seconds=1)))
        self.ciclo(T0 + 21 * MIN)
        self.assertIsNone(self.ep(T0 + 21 * MIN + timedelta(seconds=1)))
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)


class KeepaliveRegistraVersoesTest(_KaBase):
    """O worker registra, da mesma sonda, a versão testada e a gravada pelo CAS."""

    def _executar(self) -> dict:
        teste = self

        def get(sessao, url, **kw):
            return teste._get(sessao, url, **kw)

        def post(sessao, url, **kw):
            return teste._post(sessao, url, **kw)

        from unittest.mock import patch

        import requests

        with patch.object(requests.Session, "get", get), patch.object(requests.Session, "post", post):
            return {r["module"]: r for r in ka.executar_ciclo(modo="jsf", jitter=lambda: 0)}

    def test_rotacao_registra_testada_e_persistida(self) -> None:
        self.publicar("academico")
        self.publicar("financeiro")
        self._executar()  # GET inicial abre as visões
        antes = session_store.hash_cookie(self.cookie("academico"))
        self.set_cookie_post = [("TS01aaaa", "ts-novo")]
        r = self._executar()["academico"]
        depois = session_store.read_module_state("academico")[1]["hash"]
        self.assertNotEqual(antes, depois)
        self.assertEqual((r["versao_hash"], r["versao_persistida_hash"]), (antes, depois))

    def test_publicacao_durante_o_ping_nao_tem_persistida(self) -> None:
        self.publicar("academico")
        self.publicar("financeiro")
        self._executar()
        antes = session_store.hash_cookie(self.cookie("academico"))
        self.set_cookie_post = [("TS01aaaa", "ts-novo")]
        self.durante_post = lambda: session_store.save_module_cookies(
            "academico", "JSESSIONID=publicada-no-meio; TS01aaaa=ts-pub", publicacao_id="b" * 32)
        r = self._executar()["academico"]
        self.assertEqual(r["versao_hash"], antes)
        self.assertIsNone(r["versao_persistida_hash"])

    def test_expirada_nao_tem_persistida(self) -> None:
        from tests.test_conexao_status import _EXPIRADA

        self.publicar("academico")
        self.publicar("financeiro")
        self.resposta_get = _EXPIRADA
        r = self._executar()["academico"]
        self.assertEqual(r["versao_hash"], session_store.hash_cookie(_KA_COOKIE))
        self.assertIsNone(r["versao_persistida_hash"])

    def test_commit_devolve_o_hash_gravado_ou_vazio(self) -> None:
        self.publicar("academico")
        novo = _KA_COOKIE.replace("ts-antigo", "ts-novo")
        gravada = session_store.commit_probe_result("academico", novo, _KA_COOKIE)
        self.assertEqual(gravada, session_store.read_module_state("academico")[1]["hash"])
        self.assertEqual(session_store.commit_probe_result("academico", novo, _KA_COOKIE), "")
        self.assertEqual(session_store.commit_jsf_result("academico", "", "outra", None), "")
