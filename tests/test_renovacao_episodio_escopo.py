"""Fechamento do episódio só pelos módulos ativos (05/12/2026).

Estado real reproduzido: episódio de 02/12 aberto com Acadêmico, Financeiro e Inscrições; Inscrições
ficou bloqueada (``nao_executado``) e depois a renovação automática dela foi desligada
(``SIAA_RENOVACAO_INSCRICOES=0``). Acadêmico e Financeiro foram renovados e validados, mas o episódio
continuou aberto: status "bloqueada / orçamento esgotado", "Renovar agora" oferecendo os dois já
recuperados e o alerta "Renovação SIAA bloqueada — Inscrições" aberto.

O fechamento não marca Inscrições como recuperada, não zera contadores e não cria tentativa nova.
"""

from __future__ import annotations

import os
from datetime import timedelta

from src import alertas, renovacao, session_store
from tests import test_renovacao as tr
from tests import test_renovacao_inscricoes as ti

ENV = session_store.INSCRICOES_RENOVACAO_ENV
MIN = timedelta(minutes=1)
DESDE = tr.T0 - timedelta(days=3)


def _me(resolvido: bool, *, bloqueado=False, motivo=None, tentativas=1, resolvido_em=None) -> dict:
    d = renovacao._modulo_estado_vazio()
    d.update(resolvido=resolvido, resolvido_em=resolvido_em, bloqueado=bloqueado, bloqueio_motivo=motivo,
             tentativas_automaticas=tentativas, reexpirado_em=None)
    return d


class _Base(ti._Base):
    POLITICA = True
    LIGADA = True

    def gravar_episodio(self, modulos_estado: dict, *, execucoes: int = 3) -> dict:
        """Grava um episódio como o de produção (orçamento esgotado), sem execução em andamento."""
        estado = renovacao.ler_estado()[0]
        orc = renovacao._orcamento_vazio()
        orc.update(execucoes=execucoes, coleta_302=1, ultima_falha="coleta_falhou",
                   proxima_em=renovacao.iso(DESDE + timedelta(hours=14), ms=True))
        estado["episodio"] = {
            "id": renovacao._episodio_id(DESDE), "desde": renovacao.iso(DESDE, ms=True),
            "modulos": sorted(modulos_estado), "motivo": "sessao_expirada", "tentativas_automaticas": 2,
            "bloqueado": False, "bloqueio_motivo": None, "liberado_em": None, "canceladas_automaticas": 0,
            "ultima_cancelada_em": None, "orcamento": orc, "modulos_estado": modulos_estado,
        }
        estado["execucao_atual"] = None
        estado["corte_evidencia"] = renovacao.iso(DESDE - timedelta(minutes=16), ms=True)
        renovacao._gravar_estado(estado)
        return estado

    def producao(self) -> None:
        self.ativar()
        self.gravar_episodio({
            "academico": _me(True, tentativas=2, resolvido_em=renovacao.iso(tr.T0 - 10 * MIN, ms=True)),
            "financeiro": _me(True, resolvido_em=renovacao.iso(tr.T0 - 6 * MIN, ms=True)),
            "inscricoes": _me(False, bloqueado=True, motivo="nao_executado"),
        })

    def desligar(self) -> None:
        os.environ.pop(ENV, None)

    def execucoes_registradas(self) -> int:
        p = renovacao.execucoes_path()
        return sum(1 for _ in open(p, encoding="utf-8")) if p.exists() else 0


class InscricoesDesligadaFechaTest(_Base):
    def test_ativos_resolvidos_fecham_o_episodio_sem_tentativa_nova(self) -> None:
        self.producao()
        self.desligar()
        self.ka3({"inscricoes": "sessao_expirada"}, tr.T0 - 5 * MIN)
        registradas = self.execucoes_registradas()
        st = self.status(tr.T0)
        self.assertIsNone(st["episodio"])
        self.assertNotEqual(st["motivo_estado"], "orcamento_esgotado")
        self.assertNotEqual(st["estado"], "bloqueada")
        self.assertIsNone(st["execucao_atual"])
        self.assertEqual(st["alvos"]["automatica"], [])
        self.assertEqual(st["alvos"]["liberar"], [])
        self.assertEqual(self.sondar(tr.T0 + MIN), {"acao": "nenhuma"})
        self.assertEqual(self.execucoes_registradas(), registradas)

    def test_fechamento_preserva_contadores_e_nao_recupera_inscricoes(self) -> None:
        self.producao()
        antes = renovacao.ler_estado()[0]["episodio"]
        self.desligar()
        self.status(tr.T0)
        estado = renovacao.ler_estado()[0]
        fechado = estado["episodio_encerrado"]
        self.assertEqual(fechado["id"], antes["id"])
        self.assertEqual(fechado["desde"], antes["desde"])
        self.assertEqual(fechado["orcamento"], antes["orcamento"])
        self.assertEqual(fechado["modulos_estado"], antes["modulos_estado"])
        insc = fechado["modulos_estado"]["inscricoes"]
        self.assertFalse(insc["resolvido"])
        self.assertTrue(insc["bloqueado"])
        self.assertEqual(insc["bloqueio_motivo"], "nao_executado")
        self.assertEqual(fechado["fora_do_escopo"], ["inscricoes"])
        # O arquivo continua legível (e uma versão anterior simplesmente ignora o resumo).
        self.assertIs(renovacao.ler_estado()[1], False)

    def test_renovar_agora_concluido_fecha_no_final(self) -> None:
        """Caminho do ``concluir``: o Acadêmico pendente é renovado e o episódio fecha na hora."""
        self.ativar()
        self.gravar_episodio({
            "academico": _me(False, tentativas=2),
            "financeiro": _me(True, resolvido_em=renovacao.iso(tr.T0 - 6 * MIN, ms=True)),
            "inscricoes": _me(False, bloqueado=True, motivo="nao_executado"),
        })
        self.desligar()
        cod, corpo = renovacao.solicitar({"pedido_id": "a" * 32, "confirmacao": renovacao.CONFIRMACAO,
                                          "modulos": ["academico"]}, tr.T0)
        self.assertIn(cod, (200, 201, 202))
        ex_id = self.sondar(tr.T0 + MIN)["execucao_id"]
        renovacao.progresso(ex_id, {"etapa": "coleta_academico"}, tr.T0 + 2 * MIN)
        self.concluir(ex_id, "concluida", tr.T0 + 3 * MIN)
        estado = renovacao.ler_estado()[0]
        self.assertIsNone(estado["episodio"])
        self.assertFalse(estado["episodio_encerrado"]["modulos_estado"]["inscricoes"]["resolvido"])

    def test_alerta_nao_fica_aberto_por_modulo_desligado(self) -> None:
        self.producao()
        self.desligar()
        estado = renovacao.ler_estado()[0]  # episódio ainda gravado (antes de qualquer status)
        inst = {"agenda": None, "status": {"worker": {"visto_em": renovacao.iso(tr.T0)}},
                "renovacao": dict(estado, executor={"visto_em": renovacao.iso(tr.T0)}), "execucoes": []}
        ativas, _ = alertas.condicoes(inst, tr.T0, alertas.Config.do_ambiente())
        self.assertNotIn("renovacao", {c.tipo for c in ativas.values()})


class SemMudancaTest(_Base):
    def test_inscricoes_ligada_mantem_episodio_e_bloqueio(self) -> None:
        self.producao()
        self.ka3({"inscricoes": "sessao_expirada"}, tr.T0 - 5 * MIN)
        st = self.status(tr.T0)
        self.assertIsNotNone(st["episodio"])
        self.assertTrue(st["episodio"]["modulos_estado"]["inscricoes"]["bloqueado"])
        self.assertFalse(st["episodio"]["modulos_estado"]["inscricoes"]["resolvido"])
        self.assertEqual(st["alvos"]["liberar"], ["inscricoes"])

    def test_ativo_bloqueado_continua_bloqueado(self) -> None:
        self.ativar()
        self.gravar_episodio({
            "academico": _me(True, resolvido_em=renovacao.iso(tr.T0 - 10 * MIN, ms=True)),
            "financeiro": _me(False, bloqueado=True, motivo="falha_execucao"),
            "inscricoes": _me(False, bloqueado=True, motivo="nao_executado"),
        })
        self.desligar()
        self.ka3({"financeiro": "sessao_expirada"}, tr.T0 - 5 * MIN)
        st = self.status(tr.T0)
        self.assertIsNotNone(st["episodio"])
        self.assertEqual(st["estado"], "bloqueada")
        self.assertEqual(st["alvos"]["automatica"], [])
        self.assertEqual(st["alvos"]["liberar"], ["financeiro"])
        self.assertIsNone(renovacao.ler_estado()[0].get("episodio_encerrado"))

    def test_episodio_so_com_modulo_desligado_nao_fecha(self) -> None:
        self.ativar()
        self.gravar_episodio({"inscricoes": _me(False, bloqueado=True, motivo="nao_executado")})
        self.desligar()
        self.status(tr.T0)
        self.assertIsNotNone(renovacao.ler_estado()[0]["episodio"])


if __name__ == "__main__":  # pragma: no cover
    import unittest

    unittest.main()
