"""Reexpiração de módulo resolvido no mesmo episódio (incidente de 24/11/2026).

Estado reproduzido: execução automática parcial (acadêmico publicado e resolvido, financeiro com
coleta 302 e bloqueado); depois o acadêmico expira de novo sobre o cookie publicado. Antes da
correção, "Renovar agora" e "Liberar" só atingiam o financeiro e o episódio ficava preso.

Sem rede e sem SIAA: status do keepalive fictício e relógio injetado.
"""
from __future__ import annotations

from datetime import timedelta

from src import renovacao, session_store
from tests.test_renovacao import PEDIDO, T0
from tests.test_renovacao_seletiva import FALHOU, OK, _Sel


class _Estado24(_Sel):
    """Monta o estado de 24/11: acadêmico resolvido; financeiro bloqueado."""

    def montar(self) -> str:
        r = self.atribuir("academico", "financeiro")
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        self.resolvido_em = self.t
        return r["execucao_id"]

    def reexpirar(self, minutos: int = 10, **kw) -> None:
        self.avancar(minutes=minutos)
        self.expira("academico", "financeiro", em=self.t, **kw)

    def me(self) -> dict:
        return self.ep()["modulos_estado"]

    def publicar(self, m: str, valor: str) -> None:
        session_store.write_module_cookie(m, valor)

    def versao(self) -> int:
        return self.status(self.t)["config"]["versao"]


class RegressaoEstadoAtualTest(_Estado24):
    def test_estado_de_24_11_volta_a_atingir_os_dois_modulos(self) -> None:
        self.montar()
        st = self.status(self.t)
        self.assertEqual(st["alvos"]["renovar_agora"], ["financeiro"])  # antes da reexpiração: como antes
        self.reexpirar()
        me = self.me()
        self.assertFalse(me["academico"]["resolvido"])
        self.assertIsNotNone(me["academico"]["reexpirado_em"])
        self.assertEqual(me["academico"]["tentativas_automaticas"], 1)  # consumida: sem automática
        self.assertTrue(me["financeiro"]["bloqueado"])  # bloqueio preservado
        st = self.status(self.t)
        self.assertEqual(st["alvos"]["renovar_agora"], ["academico", "financeiro"])
        self.assertEqual(st["alvos"]["liberar"], ["academico", "financeiro"])
        self.assertEqual(st["alvos"]["automatica"], [])
        self.assertEqual(st["proxima_acao"], "revisar_e_liberar")
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # reexpiração não dispara execução

    def test_reexpiracao_nao_se_repete_nem_muda_a_cada_status(self) -> None:
        self.montar()
        self.reexpirar()
        primeiro = dict(self.me()["academico"])
        for _ in range(3):
            self.reexpirar(minutos=6)
        self.assertEqual(self.me()["academico"], primeiro)  # nada acumula (sem tentativas novas)


class EvidenciaTest(_Estado24):
    def test_ciclo_iniciado_antes_da_resolucao_nao_reabre(self) -> None:
        self.montar()
        self.reexpirar(inicio=self.resolvido_em - timedelta(seconds=30))
        self.assertTrue(self.me()["academico"]["resolvido"])
        self.assertEqual(self.status(self.t)["alvos"]["renovar_agora"], ["financeiro"])

    def test_evidencia_anterior_a_resolucao_nao_reabre(self) -> None:
        self.montar()
        self.expira("academico", "financeiro", em=self.resolvido_em - timedelta(seconds=5))
        self.assertTrue(self.me()["academico"]["resolvido"])

    def test_evidencia_de_outra_versao_do_cookie_nao_reabre(self) -> None:
        self.montar()
        antigo = {m: "0" * 64 for m in renovacao.MODULOS}  # sonda de uma versão que não é a atual
        self.reexpirar(hashes=antigo)
        self.assertTrue(self.me()["academico"]["resolvido"])

    def test_ciclo_iniciado_exatamente_na_resolucao_nao_reabre(self) -> None:
        self.montar()
        self.reexpirar(inicio=self.resolvido_em)  # fronteira: precisa ser estritamente depois
        self.assertTrue(self.me()["academico"]["resolvido"])

    def test_publicacao_concorrente_nao_reabre(self) -> None:
        self.montar()
        # execução manual em andamento (publicação pode estar acontecendo)
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        self.assertEqual(http, 201)
        self.reexpirar()
        self.assertTrue(self.me()["academico"]["resolvido"])

    def test_reinicio_mantem_o_estado_reaberto(self) -> None:
        self.montar()
        self.reexpirar()
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # status() e sondar() gravam o estado reaberto
        bruto = renovacao.ler_estado()[0]  # releitura do disco (= processo novo)
        self.assertFalse(bruto["episodio"]["modulos_estado"]["academico"]["resolvido"])
        self.assertEqual(bruto["episodio"]["modulos_estado"]["academico"]["tentativas_automaticas"], 1)
        self.assertEqual(self.status(self.t)["alvos"]["renovar_agora"], ["academico", "financeiro"])


class LiberarTest(_Estado24):
    def test_liberar_confirmado_da_uma_tentativa_aos_dois(self) -> None:
        self.montar()
        self.reexpirar()
        ep = self.ep()
        d = renovacao.liberar({"episodio_id": ep["id"], "versao": self.versao(),
                               "modulos": ["financeiro", "academico"]}, self.t)
        self.assertEqual(d["modulos_liberados"], ["academico", "financeiro"])
        me = self.me()
        for m in ("academico", "financeiro"):
            self.assertEqual((me[m]["tentativas_automaticas"], me[m]["bloqueado"]), (0, False))
        # uma única execução automática atinge os dois
        self.reexpirar(minutos=3)
        r = self.sondar(self.t)
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico", "financeiro"]))
        self.assertEqual(self.sondar(self.t, executor="ff" * 6)["acao"], "nenhuma")
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": FALHOU, "financeiro": FALHOU},
                           erro="coleta_falhou")
        # falhou de novo: bloqueados, sem nova tentativa automática
        self.reexpirar(minutos=3)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
        me = self.me()
        self.assertTrue(me["academico"]["bloqueado"] and me["financeiro"]["bloqueado"])

    def test_liberar_com_alvos_diferentes_dos_mostrados_e_recusado(self) -> None:
        self.montar()
        self.reexpirar()
        ep, antes = self.ep(), self.me()
        with self.assertRaises(renovacao.Recusa) as e:
            renovacao.liberar({"episodio_id": ep["id"], "versao": self.versao(), "modulos": ["financeiro"]}, self.t)
        self.assertEqual((e.exception.http, e.exception.corpo["error"]), (409, "alvos_mudaram"))
        self.assertEqual(e.exception.corpo["atual"], ["academico", "financeiro"])
        self.assertEqual(self.me(), antes)

    def test_liberar_com_execucao_ativa_e_recusado(self) -> None:
        self.montar()
        self.reexpirar()
        renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        with self.assertRaises(renovacao.Recusa) as e:
            renovacao.liberar({"episodio_id": self.ep()["id"], "versao": self.versao()}, self.t)
        self.assertEqual(e.exception.corpo["error"], "execucao_ativa")

    def test_modulos_invalidos_recusados(self) -> None:
        self.montar()
        for ruim in ([], ["inscricoes"], ["academico", "academico"], "academico"):
            with self.assertRaises(renovacao.Recusa) as e:
                renovacao.liberar({"episodio_id": self.ep()["id"], "versao": self.versao(), "modulos": ruim}, self.t)
            self.assertEqual(e.exception.http, 400)


class RevisaoTest(_Estado24):
    """Achados da revisão independente."""

    def test_liberar_nao_e_oferecido_com_execucao_em_andamento(self) -> None:
        self.montar()
        self.reexpirar()
        renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        self.assertEqual(self.status(self.t)["alvos"]["liberar"], [])

    def test_reexpirado_em_e_limpo_ao_liberar_e_ao_resolver(self) -> None:
        self.montar()
        self.reexpirar()
        renovacao.liberar({"episodio_id": self.ep()["id"], "versao": self.versao(),
                           "modulos": ["academico", "financeiro"]}, self.t)
        self.assertIsNone(self.me()["academico"]["reexpirado_em"])
        self.reexpirar(minutos=3)
        r = self.sondar(self.t)
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        self.assertIsNone(self.me()["academico"]["reexpirado_em"])
        self.assertTrue(self.me()["academico"]["resolvido"])

    def test_mesmo_pedido_com_modulos_diferentes_devolve_a_execucao_original(self) -> None:
        self.montar()
        self.reexpirar()
        h1, c1 = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes",
                                      "modulos": ["academico", "financeiro"]}, self.t)
        h2, c2 = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes",
                                      "modulos": ["financeiro"]}, self.t)
        self.assertEqual((h1, h2), (201, 200))
        self.assertEqual(c1["execucao"]["id"], c2["execucao"]["id"])

    def test_cancelamentos_apos_liberar_respeitam_o_teto(self) -> None:
        self.montar()
        self.reexpirar()
        renovacao.liberar({"episodio_id": self.ep()["id"], "versao": self.versao(),
                           "modulos": ["academico", "financeiro"]}, self.t)
        for _ in range(renovacao.CANCELADAS_MAX + 2):
            self.avancar(seconds=renovacao.ESPERA_APOS_CANCELADA_S + 5)
            self.expira("academico", "financeiro", em=self.t)
            r = self.sondar(self.t)
            if r["acao"] != "renovar":
                break
            renovacao.concluir(r["execucao_id"], {"estado": "cancelada", "erro": "prova_ja_ativa",
                                                  "credenciais_enviadas": False}, self.t)
        me = self.me()
        self.assertTrue(me["academico"]["bloqueado"] and me["financeiro"]["bloqueado"])
        self.assertEqual(self.ep()["canceladas_automaticas"], renovacao.CANCELADAS_MAX)
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")


class RenovarAgoraTest(_Estado24):
    def test_manual_confirmada_atinge_os_dois_sem_automatica_duplicada(self) -> None:
        self.montar()
        self.reexpirar()
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes",
                                           "modulos": ["academico", "financeiro"]}, self.t)
        self.assertEqual(http, 201)
        self.assertEqual(corpo["execucao"]["modulos_solicitados"], ["academico", "financeiro"])
        r = self.sondar(self.t)
        self.assertEqual((r["acao"], r["execucao_id"]), ("renovar", corpo["execucao"]["id"]))
        self.assertEqual(self.sondar(self.t, executor="ff" * 6)["acao"], "nenhuma")  # sem 2ª execução
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": OK})
        self.assertIsNone(self.ep())  # os dois resolvidos: episódio encerrado
        # evidência de antes da conclusão (ciclo em voo) não abre episódio novo
        self.expira("academico", "financeiro", em=self.t - timedelta(seconds=5))
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")

    def test_manual_com_alvos_diferentes_dos_mostrados_e_recusada(self) -> None:
        self.montar()
        self.reexpirar()
        with self.assertRaises(renovacao.Recusa) as e:
            renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes",
                                 "modulos": ["financeiro"]}, self.t)
        self.assertEqual((e.exception.http, e.exception.corpo["error"]), (409, "alvos_mudaram"))
        self.assertIsNone(self.status(self.t)["execucao_atual"])

    def test_cliente_antigo_sem_modulos_continua_funcionando(self) -> None:
        self.montar()
        self.reexpirar()
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        self.assertEqual((http, corpo["execucao"]["modulos_solicitados"]), (201, ["academico", "financeiro"]))


class ResolvidoPorManualTest(_Sel):
    def test_resolvido_sem_tentativa_automatica_nao_ganha_tentativa_ao_reexpirar(self) -> None:
        # episódio aberto; manual resolve só o acadêmico (tentativas 0); depois ele expira de novo
        self.expira("academico", "financeiro", em=self.t)
        self.status(self.t)
        http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
        r = self.sondar(self.t)
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
        self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
        me = self.ep()["modulos_estado"]
        self.assertTrue(me["academico"]["resolvido"])
        self.assertEqual(me["academico"]["tentativas_automaticas"], 0)
        self.avancar(minutes=10)
        self.expira("academico", "financeiro", em=self.t)
        me = self.ep()["modulos_estado"]
        self.assertFalse(me["academico"]["resolvido"])
        self.assertEqual(me["academico"]["tentativas_automaticas"], 1)  # não vira automática
        self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")


if __name__ == "__main__":
    import unittest

    unittest.main()
