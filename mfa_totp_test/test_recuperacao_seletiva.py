"""Máquina de estados da recuperação seletiva com etapas simuladas (nenhuma ação real)."""
from __future__ import annotations

import unittest

from canvas_remote import recuperacao_seletiva as rs


def _ctx(alvos=("financeiro",), saudaveis=("academico",), registro=None, **kw):
    pedido = rs.Pedido(alvos={m: "sessao_expirada" for m in alvos}, evidencia={m: "h" + m[:3] for m in alvos},
                       saudaveis=frozenset(saudaveis), **kw)
    return rs.Contexto(pedido, registro=registro if registro is not None else rs.RegistroN1())


class EntradaTest(unittest.TestCase):
    def test_portal_nao_autenticado_usa_login_normal(self):
        c = _ctx()
        self.assertEqual(rs.iniciar(c, portal_autenticado=False), rs.LOGIN_NORMAL)

    def test_portal_autenticado_comeca_sem_credencial(self):
        c = _ctx()
        self.assertEqual(rs.iniciar(c, portal_autenticado=True), rs.N0)
        self.assertFalse(c.credencial_enviada)

    def test_agenda_fechada_para(self):
        c = _ctx(agenda_aberta=False)
        self.assertEqual(rs.iniciar(c, True), rs.PARADO)

    def test_saudavel_nunca_e_alvo(self):
        c = _ctx(alvos=("financeiro", "academico"), saudaveis=("academico",))
        rs.iniciar(c, True)
        self.assertEqual(c.pendentes, ["financeiro"])


class EscadaTest(unittest.TestCase):
    def test_n0_publica_sem_autenticar(self):
        c = _ctx()
        rs.iniciar(c, True)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_200}, restante_s=400), rs.CONCLUIDO)
        self.assertEqual(c.resultado, {"financeiro": "publicado"})
        self.assertFalse(c.credencial_enviada)

    def test_probe_302_leva_ao_n1_preservando_o_saudavel(self):
        c = _ctx()
        rs.iniciar(c, True)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400), rs.N1_ENCERRAR)
        self.assertEqual(rs.apos_encerrar(c, True), rs.N1_LOGIN)
        self.assertEqual(rs.apos_login(c, credencial_enviada=True, ok=True), rs.N1_COLETA)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_200}, restante_s=200), rs.CONCLUIDO)
        self.assertEqual(c.resultado, {"financeiro": "publicado"})
        self.assertNotIn("academico", rs.modulos_tocados(c))
        self.assertNotIn(rs.N1_LOGOFF_SIAA, [h[1] for h in c.historico])

    def test_logoff_do_siaa_so_sem_saudavel(self):
        c = _ctx(alvos=("academico", "financeiro"), saudaveis=())
        rs.iniciar(c, True)
        self.assertEqual(rs.apos_coleta(c, {"academico": rs.AVISO_INDISPONIVEL, "financeiro": rs.PROBE_302},
                                        restante_s=400), rs.N1_LOGOFF_SIAA)

    def test_interface_com_sessao_viva_nao_autentica(self):
        c = _ctx()
        rs.iniciar(c, True)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.INTERFACE_COM_SESSAO_VIVA}, restante_s=400),
                         rs.CONCLUIDO)
        self.assertEqual(c.resultado["financeiro"], "falha_interface")
        self.assertFalse(c.credencial_enviada)

    def test_302_depois_de_autenticar_nao_repete(self):
        c = _ctx()
        rs.iniciar(c, True)
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        rs.apos_encerrar(c, True)
        rs.apos_login(c, credencial_enviada=True, ok=True)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=200), rs.CONCLUIDO)
        self.assertEqual(c.resultado["financeiro"], "sem_progresso_autenticado")
        with self.assertRaises(ValueError):  # não há segundo N1 nesta execução
            rs.apos_login(c, credencial_enviada=True, ok=True)

    def test_mesma_evidencia_nao_gera_segundo_n1(self):
        c = _ctx()
        rs.iniciar(c, True)
        c.n1_usados.add(("financeiro", rs.PROBE_302, "hfin"))
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400), rs.CONCLUIDO)
        self.assertEqual(c.resultado["financeiro"], "sem_progresso")


class GuardaTest(unittest.TestCase):
    def _ate_guarda(self, **kw):
        c = _ctx(**kw)
        rs.iniciar(c, True)
        return c

    def test_limite_de_autenticacao_nega_n1(self):
        c = self._ate_guarda(credencial_permitida=False)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_limite_de_autenticacao")
        self.assertFalse(c.credencial_enviada)

    def test_sem_tempo_nega_n1(self):
        c = self._ate_guarda()
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.INDETERMINADA}, restante_s=100), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_sem_tempo")

    def test_credencial_ja_enviada_nega_n1(self):
        c = self._ate_guarda()
        c.credencial_enviada = True
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        self.assertEqual(c.motivo_parada, "n1_negado_credencial_ja_enviada")

    def test_encerramento_falho_para_sem_credencial(self):
        c = self._ate_guarda()
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        self.assertEqual(rs.apos_encerrar(c, False), rs.PARADO)
        self.assertFalse(c.credencial_enviada)

    def test_falha_de_login_com_credencial_bloqueia(self):
        c = self._ate_guarda()
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        rs.apos_encerrar(c, True)
        self.assertEqual(rs.apos_login(c, credencial_enviada=True, ok=False), rs.PARADO)
        self.assertEqual(c.resultado["financeiro"], "falha_login")


class InterrupcaoTest(unittest.TestCase):
    def test_cancelamento_antes_de_credencial_interrompe(self):
        c = _ctx()
        rs.iniciar(c, True)
        self.assertEqual(rs.cancelar(c), rs.PARADO)
        self.assertEqual(c.resultado["financeiro"], "cancelada")

    def test_cancelamento_depois_de_credencial_nao_interrompe(self):
        c = _ctx()
        rs.iniciar(c, True)
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        rs.apos_encerrar(c, True)
        rs.apos_login(c, credencial_enviada=True, ok=True)
        self.assertEqual(rs.cancelar(c), rs.N1_COLETA)

    def test_modulo_nao_publicado_nao_some_do_relato(self):
        c = _ctx(alvos=("academico", "financeiro"), saudaveis=())
        rs.iniciar(c, True)
        rs.apos_coleta(c, {"academico": rs.PROBE_200, "financeiro": rs.PROBE_302}, restante_s=400)
        self.assertEqual(c.resultado["academico"], "publicado")
        self.assertEqual(c.pendentes, ["financeiro"])


if __name__ == "__main__":
    unittest.main()
