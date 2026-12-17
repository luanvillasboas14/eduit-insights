"""Limite de autenticação por queda entre execuções (A1) e pedido contraditório (A2). Só simulação.

Nenhuma ação real: a máquina de estados é exercitada com resultados de coleta e de login injetados.
O registro durável é simulado por um dicionário "em disco" que pode falhar na gravação.
"""
from __future__ import annotations

import random
import unittest

from canvas_remote import recuperacao_seletiva as rs


class Disco:
    def __init__(self) -> None:
        self.conteudo: dict = {}
        self.falhar = 0

    def persistir(self, dados: dict) -> None:
        if self.falhar:
            self.falhar -= 1
            raise OSError(28, "No space left on device")
        self.conteudo = dados

    def registro(self) -> rs.RegistroN1:
        """Reinício: o registro volta do que foi gravado, não da memória."""
        return rs.RegistroN1(self.conteudo, self.persistir)


def _ctx(disco, ex="rn-1", alvos=("financeiro",), saudaveis=("academico",), evidencia=None, **kw):
    ev = evidencia if evidencia is not None else {m: "queda1" for m in alvos}
    p = rs.Pedido(alvos={m: "sessao_expirada" for m in alvos}, evidencia=ev, saudaveis=frozenset(saudaveis),
                  execucao_id=ex, **kw)
    return rs.Contexto(p, registro=disco.registro() if disco is not None else None)


def _ate_login(c, classe=rs.PROBE_302):
    rs.iniciar(c, True)
    estado = rs.apos_coleta(c, {"financeiro": classe}, restante_s=400)
    if estado in (rs.N1_ENCERRAR, rs.N1_LOGOFF_SIAA):
        rs.apos_encerrar(c, True)
    return c.estado


def _n1_sem_progresso(disco, ex="rn-1"):
    c = _ctx(disco, ex)
    assert _ate_login(c) == rs.N1_LOGIN
    rs.apos_login(c, credencial_enviada=True, ok=True)
    rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=200)
    return c


class EntreExecucoesTest(unittest.TestCase):
    def test_sem_progresso_bloqueia_a_mesma_queda_na_execucao_seguinte(self):
        d = Disco()
        c1 = _n1_sem_progresso(d)
        self.assertEqual(c1.resultado["financeiro"], "sem_progresso_autenticado")
        c2 = _ctx(d, "rn-2")
        self.assertEqual(_ate_login(c2), rs.CONCLUIDO)
        self.assertEqual(c2.resultado["financeiro"], "bloqueio_humano_sem_progresso")
        self.assertFalse(c2.credencial_enviada)

    def test_pessoa_libera_e_a_queda_volta_a_poder_autenticar(self):
        d = Disco()
        _n1_sem_progresso(d)
        d.registro().liberar_por_pessoa(("financeiro", "queda1"))
        self.assertEqual(_ate_login(_ctx(d, "rn-3")), rs.N1_LOGIN)

    def test_queda_nova_pode_autenticar(self):
        d = Disco()
        _n1_sem_progresso(d)
        c = _ctx(d, "rn-2", evidencia={"financeiro": "queda2"})
        self.assertEqual(_ate_login(c), rs.N1_LOGIN)

    def test_falha_de_login_com_credencial_tambem_conta_para_a_queda(self):
        d = Disco()
        c1 = _ctx(d)
        _ate_login(c1)
        rs.apos_login(c1, credencial_enviada=True, ok=False)
        c2 = _ctx(d, "rn-2")
        self.assertEqual(_ate_login(c2), rs.CONCLUIDO)
        self.assertEqual(c2.resultado["financeiro"], "n1_ja_tentado_nesta_queda")

    def test_queda_ja_tentada_informada_pela_api(self):
        c = _ctx(Disco(), n1_ja_tentados=frozenset({("financeiro", "queda1")}))
        self.assertEqual(_ate_login(c), rs.CONCLUIDO)
        self.assertEqual(c.resultado["financeiro"], "n1_ja_tentado_nesta_queda")


class ReinicioReentregaTest(unittest.TestCase):
    def test_reinicio_depois_da_reserva_e_antes_da_credencial_nao_repete(self):
        d = Disco()
        c1 = _ctx(d)
        self.assertEqual(_ate_login(c1), rs.N1_LOGIN)   # reserva gravada; processo morre aqui
        c1b = _ctx(d, "rn-1")                          # reentrega do mesmo pedido após reinício
        self.assertEqual(_ate_login(c1b), rs.CONCLUIDO)
        self.assertEqual(c1b.resultado["financeiro"], "n1_ja_tentado_nesta_queda")
        self.assertFalse(c1b.credencial_enviada)

    def test_reinicio_depois_da_credencial_sem_desfecho_nao_repete(self):
        d = Disco()
        c1 = _ctx(d)
        _ate_login(c1)
        rs.apos_login(c1, credencial_enviada=True, ok=True)   # morre antes da coleta
        c2 = _ctx(d, "rn-2")
        self.assertEqual(_ate_login(c2), rs.CONCLUIDO)

    def test_concorrente_que_passou_da_checagem_perde_na_reserva(self):
        d = Disco()
        r = d.registro()
        c1, c2 = _ctx(None, "rn-1"), _ctx(None, "rn-2")
        c1.registro = c2.registro = r
        rs.iniciar(c1, True)
        rs.iniciar(c2, True)
        c2.ir(rs.N0)
        self.assertEqual(rs.apos_coleta(c1, {"financeiro": rs.PROBE_302}, restante_s=400), rs.N1_ENCERRAR)
        self.assertEqual(rs.guarda_n1(c2, restante_s=400), rs.PARADO)
        self.assertEqual(c2.motivo_parada, "n1_negado_ja_tentado_concorrente")


class PersistenciaTest(unittest.TestCase):
    def test_reserva_nao_gravada_nega_credencial(self):
        d = Disco()
        d.falhar = 1
        c = _ctx(d)
        self.assertEqual(_ate_login(c), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_registro_indisponivel")
        self.assertEqual(d.conteudo, {})
        self.assertIsNone(c.registro.situacao(("financeiro", "queda1")))

    def test_desfecho_nao_gravado_mantem_a_reserva(self):
        d = Disco()
        c1 = _ctx(d)
        _ate_login(c1)
        rs.apos_login(c1, credencial_enviada=True, ok=True)
        d.falhar = 1
        rs.apos_coleta(c1, {"financeiro": rs.PROBE_302}, restante_s=200)
        self.assertEqual(d.conteudo["financeiro|queda1"]["estado"], "reservada")
        self.assertEqual(_ate_login(_ctx(d, "rn-2")), rs.CONCLUIDO)

    def test_sem_registro_nao_ha_n1(self):
        c = _ctx(None)
        self.assertEqual(_ate_login(c), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_registro_ausente")

    def test_sem_evidencia_nao_ha_n1(self):
        c = _ctx(Disco(), evidencia={})
        self.assertEqual(_ate_login(c), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_sem_identidade_da_queda")

    def test_parada_sem_credencial_solta_a_reserva(self):
        for parar in ("encerrar", "login", "cancelar"):
            d = Disco()
            c = _ctx(d)
            rs.iniciar(c, True)
            rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
            if parar == "encerrar":
                rs.apos_encerrar(c, False)
            elif parar == "login":
                rs.apos_encerrar(c, True)
                rs.apos_login(c, credencial_enviada=False, ok=False)
            else:
                rs.cancelar(c)
            self.assertEqual(d.conteudo, {}, parar)
            self.assertEqual(_ate_login(_ctx(d, "rn-2")), rs.N1_LOGIN, parar)

    def test_soltar_que_falha_deixa_a_reserva(self):
        d = Disco()
        c = _ctx(d)
        rs.iniciar(c, True)
        rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400)
        d.falhar = 1
        rs.apos_encerrar(c, False)
        self.assertIn("financeiro|queda1", d.conteudo)


class ContraditorioTest(unittest.TestCase):
    def test_alvo_tambem_saudavel_fica_registrado_e_nao_e_tocado(self):
        c = _ctx(Disco(), alvos=("academico", "financeiro"), saudaveis=("academico",))
        rs.iniciar(c, True)
        self.assertEqual(c.resultado["academico"], rs.CONTRADITORIO)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_302}, restante_s=400), rs.PARADO)
        self.assertEqual(c.motivo_parada, "n1_negado_pedido_contraditorio")
        self.assertFalse(c.credencial_enviada)
        self.assertNotIn("academico", rs.modulos_tocados(c))
        self.assertEqual(set(c.resultado), {"academico", "financeiro"})

    def test_n0_continua_valendo_para_o_outro_alvo(self):
        c = _ctx(Disco(), alvos=("academico", "financeiro"), saudaveis=("academico",))
        rs.iniciar(c, True)
        self.assertEqual(rs.apos_coleta(c, {"financeiro": rs.PROBE_200}, restante_s=400), rs.CONCLUIDO)
        self.assertEqual(c.resultado, {"academico": rs.CONTRADITORIO, "financeiro": "publicado"})

    def test_so_contraditorio_para_com_motivo(self):
        c = _ctx(Disco(), alvos=("academico",), saudaveis=("academico",))
        self.assertEqual(rs.iniciar(c, True), rs.PARADO)
        self.assertEqual(c.motivo_parada, rs.CONTRADITORIO)
        self.assertEqual(c.resultado, {"academico": rs.CONTRADITORIO})


class AleatorioTest(unittest.TestCase):
    """5.000 sequências de execuções da mesma queda com reinício, reentrega, falhas de gravação e
    resultados variados: nunca há duas autenticações para a mesma queda sem liberação humana."""

    def test_no_maximo_uma_credencial_por_queda(self):
        classes = (rs.PROBE_302, rs.PROBE_200, rs.AVISO_EXPIRADA, rs.INDETERMINADA, rs.INTERFACE_COM_SESSAO_VIVA)
        violacoes = 0
        for semente in range(5000):
            rnd = random.Random(semente)
            d = Disco()
            credenciais = 0
            for n in range(rnd.randint(2, 6)):
                ex = f"rn-{n if rnd.random() > 0.2 else max(0, n - 1)}"  # 20% reentrega do id anterior
                d.falhar = 1 if rnd.random() < 0.1 else 0
                c = _ctx(d, ex)
                rs.iniciar(c, True)
                if rnd.random() < 0.05:
                    rs.cancelar(c)
                    continue
                if rs.apos_coleta(c, {"financeiro": rnd.choice(classes)}, restante_s=rnd.choice((100, 400))) \
                        not in (rs.N1_ENCERRAR,):
                    continue
                d.falhar = 1 if rnd.random() < 0.1 else 0
                if rs.apos_encerrar(c, rnd.random() > 0.1) != rs.N1_LOGIN:
                    continue
                enviou = rnd.random() > 0.05
                credenciais += enviou
                if rnd.random() < 0.15:
                    continue  # reinício logo depois da credencial (sem desfecho)
                d.falhar = 1 if rnd.random() < 0.1 else 0
                if rs.apos_login(c, credencial_enviada=enviou, ok=rnd.random() > 0.2) == rs.N1_COLETA:
                    rs.apos_coleta(c, {"financeiro": rnd.choice(classes)}, restante_s=200)
            violacoes += credenciais > 1
        self.assertEqual(violacoes, 0)


if __name__ == "__main__":
    unittest.main()
