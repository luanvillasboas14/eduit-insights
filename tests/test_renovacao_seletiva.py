"""Renovação seletiva por módulo (contrato: seção "Renovação seletiva por módulo").

Sem rede e sem SIAA: status do keepalive fictício, relógio injetado, cookies fictícios.
"""
from __future__ import annotations

import json
import unittest
from datetime import timedelta

from src import renovacao, session_store
from tests.test_renovacao import EXECUTOR, PEDIDO, T0, _Base

OK = {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao", "sessao_validada": True}
FALHOU = {"coleta": "falhou", "http": None, "publicacao": "nao_executada", "vinculo": None, "sessao_validada": False}
INCERTO = {"coleta": "ok", "http": 200, "publicacao": "incerto", "vinculo": None, "sessao_validada": True}


class _Sel(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.ativar()
        self.t = T0

    def avancar(self, **kw) -> None:
        self.t = self.t + timedelta(**kw)

    def atribuir(self, *expirados: str) -> dict:
        self.expira(*expirados, em=self.t)
        r = self.sondar(self.t)
        self.assertEqual(r["acao"], "renovar")
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        return r

    def concluir_mods(self, ex_id: str, estado: str, mods: dict, *, erro=None, login: str = "ok") -> dict:
        return renovacao.concluir(ex_id, {"estado": estado, "login": login, "modulos": mods, "erro": erro,
                                          "credenciais_enviadas": True, "duracao_ms": 1000}, self.t)["execucao"]

    def ep(self) -> dict | None:
        return self.status(self.t)["episodio"]


class AlvoTest(_Sel):
    def test_so_academico(self) -> None:
        r = self.atribuir("academico")
        self.assertEqual(r["modulos"], ["academico"])
        ex = self.status(self.t)["execucao_atual"]
        self.assertEqual(ex["modulos_solicitados"], ["academico"])
        self.assertEqual(ex["modulos"]["financeiro"]["situacao"], "nao_solicitado")
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})
        self.assertEqual((fim["estado"], fim["resultado"]), ("concluida", "completo"))
        self.assertEqual(fim["modulos"]["academico"]["situacao"], "ok")
        self.assertEqual(fim["modulos"]["financeiro"]["situacao"], "nao_solicitado")
        self.assertIsNone(self.ep())  # único módulo do episódio resolvido: episódio encerrado
        self.assertIsNotNone(self.status(self.t)["ultima_renovacao_ok"])

    def test_so_financeiro(self) -> None:
        r = self.atribuir("financeiro")
        self.assertEqual(r["modulos"], ["financeiro"])
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"financeiro": OK})
        self.assertEqual(fim["resultado"], "completo")
        self.assertEqual(fim["modulos"]["academico"]["situacao"], "nao_solicitado")

    def test_ambos_numa_execucao(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        self.assertEqual(self.sondar(self.t, executor="ff" * 6)["acao"], "nenhuma")
        me = self.ep()["modulos_estado"]
        self.assertEqual((me["academico"]["tentativas_automaticas"], me["financeiro"]["tentativas_automaticas"]), (1, 1))
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": OK})
        self.assertEqual(fim["resultado"], "completo")
        self.assertIsNone(self.ep())

    def test_inscricoes_nunca_e_alvo(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.assertNotIn("inscricoes", r["modulos"])
        self.assertNotIn("inscricoes", renovacao.MODULOS)
        st = self.status(self.t)
        for lista in st["alvos"].values():
            self.assertNotIn("inscricoes", lista)


class ParcialTest(_Sel):
    def test_primeiro_passa_segundo_falha(self) -> None:
        r = self.atribuir("academico", "financeiro")
        fim = self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU},
                                 erro="coleta_falhou")
        self.assertEqual((fim["estado"], fim["resultado"]), ("falhou", "parcial"))
        self.assertEqual((fim["modulos"]["academico"]["situacao"], fim["modulos"]["financeiro"]["situacao"]),
                         ("ok", "falhou"))
        me = self.ep()["modulos_estado"]
        self.assertTrue(me["academico"]["resolvido"])
        self.assertFalse(me["academico"]["bloqueado"])
        self.assertEqual((me["financeiro"]["bloqueado"], me["financeiro"]["bloqueio_motivo"]), (True, "falha_execucao"))
        st = self.status(self.t)
        self.assertEqual(st["alvos"]["liberar"], ["financeiro"])
        self.assertEqual(st["alvos"]["renovar_agora"], ["financeiro"])
        self.assertIsNone(st["ultima_renovacao_ok"])  # parcial não conta como renovação completa
        # nova evidência dos dois: acadêmico resolvido (sem confirmação) e financeiro bloqueado -> nada
        self.avancar(minutes=3)
        self.expira("academico", "financeiro", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_primeiro_falha_segundo_passa(self) -> None:
        r = self.atribuir("academico", "financeiro")
        fim = self.concluir_mods(r["execucao_id"], "falhou", {"academico": FALHOU, "financeiro": OK},
                                 erro="coleta_falhou")
        self.assertEqual(fim["resultado"], "parcial")
        me = self.ep()["modulos_estado"]
        self.assertTrue(me["academico"]["bloqueado"])
        self.assertTrue(me["financeiro"]["resolvido"])

    def test_publicacao_incerta_bloqueia_so_o_modulo_e_nao_reenvia(self) -> None:
        r = self.atribuir("academico", "financeiro")
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": INCERTO})
        self.assertEqual((fim["estado"], fim["erro"], fim["resultado"]), ("incerta", "publicacao_incerta", "parcial"))
        me = self.ep()["modulos_estado"]
        self.assertEqual(me["financeiro"]["bloqueio_motivo"], "resultado_incerto")
        self.assertTrue(me["academico"]["resolvido"])
        self.avancar(minutes=3)
        self.expira("financeiro", em=self.t)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # sem nova tentativa automática

    def test_falha_compartilhada_de_login_bloqueia_os_solicitados(self) -> None:
        r = self.atribuir("academico", "financeiro")
        fim = self.concluir_mods(r["execucao_id"], "falhou", {}, erro="login_falhou", login="falhou")
        self.assertEqual(fim["resultado"], "falha")
        me = self.ep()["modulos_estado"]
        self.assertEqual({m: d["bloqueio_motivo"] for m, d in me.items()},
                         {"academico": "falha_login", "financeiro": "falha_login"})

    def test_interrompida_bloqueia_so_os_solicitados(self) -> None:
        r = self.atribuir("academico")
        renovacao.interrompida(r["execucao_id"], {"motivo": "reinicio_executor"}, self.t)
        me = self.ep()["modulos_estado"]
        self.assertEqual(me["academico"]["bloqueio_motivo"], "execucao_interrompida")
        self.assertNotIn("financeiro", me)


class NaoExecutadoTest(_Sel):
    def test_segundo_nao_tentado_aparece_como_nao_executado_e_fica_bloqueado(self) -> None:
        r = self.atribuir("academico", "financeiro")
        nao = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
               "sessao_validada": None}
        fim = self.concluir_mods(r["execucao_id"], "falhou", {"academico": FALHOU, "financeiro": nao},
                                 erro="coleta_falhou")
        self.assertEqual(fim["modulos"]["academico"]["situacao"], "falhou")
        self.assertEqual((fim["modulos"]["financeiro"]["situacao"], fim["modulos"]["financeiro"]["motivo_situacao"]),
                         ("nao_executado", "falha_anterior"))
        me = self.ep()["modulos_estado"]
        self.assertEqual(me["academico"]["bloqueio_motivo"], "falha_execucao")
        self.assertEqual((me["financeiro"]["bloqueado"], me["financeiro"]["bloqueio_motivo"]), (True, "nao_executado"))

    def test_falha_de_login_nenhum_tentado(self) -> None:
        r = self.atribuir("academico", "financeiro")
        fim = self.concluir_mods(r["execucao_id"], "falhou", {}, erro="login_falhou", login="falhou")
        for m in ("academico", "financeiro"):
            self.assertEqual((fim["modulos"][m]["situacao"], fim["modulos"][m]["motivo_situacao"]),
                             ("nao_executado", "falha_antes_da_coleta"))
        me = self.ep()["modulos_estado"]
        self.assertEqual({m: d["bloqueio_motivo"] for m, d in me.items()},
                         {"academico": "falha_login", "financeiro": "falha_login"})

    def test_situacoes_que_nao_sao_nao_executado(self) -> None:
        r = self.atribuir("academico")
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK})
        self.assertIsNone(fim["modulos"]["academico"]["motivo_situacao"])
        self.assertIsNone(fim["modulos"]["financeiro"]["motivo_situacao"])  # nao_solicitado


class RevisaoFinalTest(_Sel):
    def test_interrompida_nao_afirma_nao_executado(self) -> None:
        r = self.atribuir("academico", "financeiro")
        renovacao.interrompida(r["execucao_id"], {"motivo": "reinicio_executor"}, self.t)
        ult = self.status(self.t)["ultima_execucao"]
        self.assertEqual({m: d["situacao"] for m, d in ult["modulos"].items()},
                         {"academico": "incerto", "financeiro": "incerto"})

    def test_historico_republica_situacao(self) -> None:
        r = self.atribuir("academico", "financeiro")
        nao = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
               "sessao_validada": None}
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": FALHOU, "financeiro": nao}, erro="coleta_falhou")
        # uma segunda execução empurra a primeira para fora do estado: ela vem só do registro
        estado = renovacao.ler_estado()[0]
        estado["ultima_execucao"] = None
        renovacao._gravar_estado(estado)
        itens = renovacao.execucoes(limite=5, agora=self.t)["itens"]
        ex = next(i for i in itens if i["id"] == r["execucao_id"])
        self.assertEqual((ex["modulos"]["academico"]["situacao"], ex["modulos"]["financeiro"]["situacao"],
                          ex["modulos"]["financeiro"]["motivo_situacao"]), ("falhou", "nao_executado", "falha_anterior"))


class LiberarTest(_Sel):
    def test_libera_so_o_pendente_e_nova_tentativa_so_dele(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        ep = self.ep()
        versao = self.status(self.t)["config"]["versao"]
        corpo = renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, self.t)
        self.assertEqual(corpo["modulos_liberados"], ["financeiro"])
        me = corpo["episodio"]["modulos_estado"]
        self.assertTrue(me["academico"]["resolvido"])
        self.assertEqual(me["financeiro"]["tentativas_automaticas"], 0)
        self.avancar(minutes=3)
        self.expira("academico", "financeiro", em=self.t)
        r2 = self.sondar(self.t)
        self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["financeiro"]))

    def test_resolvido_reexpirado_volta_a_pendente_sem_tentativa_automatica(self) -> None:
        # 24/11: acadêmico resolvido e depois expirado sobre o cookie publicado; financeiro bloqueado.
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        self.avancar(minutes=2)
        self.ka({"financeiro": "sessao_expirada"}, self.t)  # acadêmico disponível
        self.status(self.t)
        self.avancar(minutes=5)
        self.expira("academico", "financeiro", em=self.t)  # acadêmico expira de novo
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # reexpiração não dá tentativa automática
        st = self.status(self.t)
        self.assertEqual(st["alvos"]["renovar_agora"], ["academico", "financeiro"])
        self.assertEqual(st["alvos"]["liberar"], ["academico", "financeiro"])
        self.assertEqual(st["alvos"]["automatica"], [])

class ManualSeletivoTest(_Sel):
    def test_manual_atinge_os_nao_resolvidos(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        self.assertEqual(http, 201)
        self.assertEqual(corpo["execucao"]["modulos_solicitados"], ["financeiro"])
        r2 = self.sondar(self.t)
        self.assertEqual(r2["modulos"], ["financeiro"])

    def test_manual_sem_episodio_atinge_os_dois(self) -> None:
        self.ka({}, self.t)
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        self.assertEqual(corpo["execucao"]["modulos_solicitados"], ["academico", "financeiro"])


class NaoSolicitadoTest(_Sel):
    def test_publicacao_de_modulo_nao_solicitado_vira_incerta(self) -> None:
        r = self.atribuir("academico")
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": OK})
        self.assertEqual((fim["estado"], fim["erro"]), ("incerta", "publicacao_incerta"))
        self.assertEqual(fim["modulos"]["financeiro"]["situacao"], "nao_solicitado")
        self.assertEqual(fim["modulos"]["financeiro"]["publicacao"], "ok")  # evidência preservada
        self.assertNotIn("financeiro", (self.ep() or {}).get("modulos_estado", {}))

    def test_atividade_sem_publicacao_no_nao_solicitado_e_ignorada(self) -> None:
        r = self.atribuir("academico")
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": FALHOU})
        self.assertEqual((fim["estado"], fim["resultado"]), ("concluida", "completo"))
        self.assertEqual(fim["modulos"]["financeiro"]["coleta"], "nao_executada")

    def test_cancelada_devolve_so_a_tentativa_dos_solicitados(self) -> None:
        self.expira("academico", em=self.t)
        r = self.sondar(self.t)
        renovacao.concluir(r["execucao_id"], {"estado": "cancelada", "credenciais_enviadas": False,
                                              "erro": "prova_ja_ativa"}, self.t)
        me = self.ep()["modulos_estado"]
        self.assertEqual(me["academico"]["tentativas_automaticas"], 0)
        self.assertNotIn("financeiro", me)


class RevisaoTest(_Sel):
    def test_concluida_sem_sessao_validada_vira_incerta(self) -> None:
        r = self.atribuir("academico")
        sem_validar = dict(OK, sessao_validada=None)
        fim = self.concluir_mods(r["execucao_id"], "concluida", {"academico": sem_validar})
        self.assertEqual(fim["estado"], "incerta")
        self.assertTrue(self.ep()["modulos_estado"]["academico"]["bloqueado"])

    def test_renovar_agora_atinge_so_os_nao_resolvidos(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        self.avancar(minutes=3)
        self.expira("academico", "financeiro", em=self.t)
        st = self.status(self.t)
        # O acadêmico reexpirou sobre o cookie publicado: volta a ser alvo da ação manual.
        self.assertEqual(st["alvos"]["renovar_agora"], ["academico", "financeiro"])
        self.assertEqual(st["alvos"]["automatica"], [])

    def test_cancelamentos_nao_apagam_bloqueio_anterior(self) -> None:
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="login_falhou",
                           login="falhou")
        ep = self.ep()
        self.assertEqual(ep["modulos_estado"]["financeiro"]["bloqueio_motivo"], "falha_login")
        estado = renovacao.ler_estado()[0]
        estado["episodio"]["canceladas_automaticas"] = renovacao.CANCELADAS_MAX - 1
        renovacao._gravar_estado(estado)
        ex = renovacao._nova_execucao("automatica", ["academico"], "sessao_expirada", self.t, ep["id"])
        renovacao._atribuir(ex, EXECUTOR, self.t)
        estado = renovacao.ler_estado()[0]
        estado["execucao_atual"] = ex
        renovacao._finalizar(estado, ex, "cancelada", "prova_ja_ativa", self.t)
        self.assertEqual(estado["episodio"]["modulos_estado"]["financeiro"]["bloqueio_motivo"], "falha_login")

    def test_estado_por_modulo_incompleto_e_ilegivel(self) -> None:
        self.expira("academico", em=self.t)
        self.status(self.t)
        bruto = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))
        bruto["episodio"]["modulos_estado"]["academico"].pop("bloqueio_motivo")
        renovacao.estado_path().write_text(json.dumps(bruto), encoding="utf-8")
        st = self.status(self.t)
        self.assertEqual(st["motivo_estado"], "estado_ilegivel")


class ReinicioEvidenciaTest(_Sel):
    def test_reentrega_nao_duplica_tentativa(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        r1 = self.sondar(self.t)
        r2 = self.sondar(self.t + timedelta(seconds=5))
        self.assertEqual((r1["execucao_id"], r1["modulos"]), (r2["execucao_id"], r2["modulos"]))
        me = self.ep()["modulos_estado"]
        self.assertEqual({m: d["tentativas_automaticas"] for m, d in me.items()}, {"academico": 1, "financeiro": 1})

    def test_evidencia_de_cookie_antigo_nao_dispara(self) -> None:
        self.expira("academico", em=self.t, hashes={"academico": "0" * 64})
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        self.assertIsNone(self.ep())

    def test_estado_da_versao_anterior(self) -> None:
        self.expira("academico", "financeiro", em=self.t)
        self.status(self.t)
        bruto = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))
        ep = bruto["episodio"]
        ep.pop("modulos_estado")
        ep.update(bloqueado=True, bloqueio_motivo="falha_login", tentativas_automaticas=1)
        renovacao.estado_path().write_text(json.dumps(bruto), encoding="utf-8")
        st = self.status(self.t)
        me = st["episodio"]["modulos_estado"]
        self.assertEqual({m: (d["bloqueado"], d["tentativas_automaticas"]) for m, d in me.items()},
                         {"academico": (True, 1), "financeiro": (True, 1)})
        self.assertEqual(st["alvos"]["liberar"], ["academico", "financeiro"])
        corpo = renovacao.liberar({"episodio_id": st["episodio"]["id"], "versao": st["config"]["versao"]}, self.t)
        self.assertEqual(corpo["modulos_liberados"], ["academico", "financeiro"])

    def test_execucao_antiga_sem_campos_novos(self) -> None:
        antiga = renovacao._nova_execucao("automatica", ["academico"], "sessao_expirada", self.t, None)
        antiga.pop("modulos_solicitados")
        antiga.pop("resultado")
        antiga.update(estado="falhou", fim=renovacao.iso(self.t, ms=True), proxima_acao="revisar_e_liberar")
        antiga["modulos"]["academico"] = dict(OK)
        pub = renovacao.execucao_publica(antiga)
        self.assertEqual(pub["modulos_solicitados"], ["academico", "financeiro"])  # antiga atingia os dois
        self.assertEqual(pub["resultado"], "parcial")
        self.assertEqual(pub["modulos"]["financeiro"]["situacao"], "nao_executado")
        self.assertEqual(pub["modulos"]["financeiro"]["motivo_situacao"], "falha_anterior")


if __name__ == "__main__":
    unittest.main()
