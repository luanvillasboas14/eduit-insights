"""Extensão F na API (desligada por padrão). Offline, com os auxiliares de ``test_renovacao``.

Sincronização: o executor informa um total ABSOLUTO; a API guarda max(anterior, min(novo, teto)).
Repetição, atraso, reordenação e perda de mensagens não duplicam nem encurtam nada.
"""

from __future__ import annotations

import json
import os
from datetime import timedelta

from src import renovacao
from tests.test_renovacao import T0, _Base

S = timedelta(seconds=1)
_ENVS = (renovacao.EXTENSAO_VM_ENV, renovacao.PRAZOS_C_ENV)


class _Ext(_Base):
    def setUp(self) -> None:
        super().setUp()
        self._salvos = {k: os.environ.pop(k, None) for k in _ENVS}
        self.addCleanup(self._restaurar)
        self.ativar()

    def _restaurar(self) -> None:
        for k, v in self._salvos.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def ligar(self, *, ext: bool = True, c: bool = True) -> None:
        for chave, valor in ((renovacao.EXTENSAO_VM_ENV, ext), (renovacao.PRAZOS_C_ENV, c)):
            if valor:
                os.environ[chave] = "1"
            else:
                os.environ.pop(chave, None)

    def iniciar(self) -> dict:
        self.expira("financeiro", em=T0 - 2 * S)
        r = self.sondar(T0)
        self.assertEqual(r["acao"], "renovar", r)
        return r

    def prog(self, ex_id: str, t: float, etapa: str = "login_local", **extra) -> dict:
        return renovacao.progresso(ex_id, {"etapa": etapa, **extra}, T0 + timedelta(seconds=t))

    def batidas(self, ex_id: str, de: int, ate: int, etapa: str = "login_local") -> None:
        for t in range(de, ate + 1, 60):
            self.prog(ex_id, t, etapa)

    def estado_ex(self, t: float) -> dict:
        renovacao.status(T0 + timedelta(seconds=t))
        est = renovacao.ler_estado()[0]
        return est.get("execucao_atual") or est.get("ultima_execucao")

    def gravada(self) -> dict:
        return json.loads(renovacao.estado_path().read_text(encoding="utf-8"))["execucao_atual"]


class DesligadaTest(_Ext):
    def test_renovar_sem_oferta_e_execucao_identica(self) -> None:
        r = self.iniciar()
        self.assertNotIn("extensao_max_s", r)
        self.assertEqual(r["prazo_s"], 480)
        g = self.gravada()
        self.assertNotIn("_extensao_max_s", g)
        self.assertNotIn("_extensao_s", g)

    def test_extensao_no_progresso_continua_400(self) -> None:
        r = self.iniciar()
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(r["execucao_id"], 10, extensao_s=60)
        self.assertEqual((ctx.exception.http, str(ctx.exception)), (400, "extensao_s: campo nao permitido"))

    def test_resposta_do_progresso_identica(self) -> None:
        r = self.iniciar()
        self.assertEqual(self.prog(r["execucao_id"], 10), {"ok": True, "estado": "em_execucao"})



class DependenciaDaCTest(_Ext):
    """A F só existe sobre a C negociada NA EXECUÇÃO (``_prazo_s`` = 660 gravado)."""

    def test_f_ligada_sem_c_nao_oferece_e_fica_identica_a_a(self) -> None:
        self.ligar(ext=True, c=False)
        r = self.iniciar()
        self.assertEqual(r["prazo_s"], 480)
        self.assertNotIn("extensao_max_s", r)
        g = self.gravada()
        self.assertNotIn("_extensao_max_s", g)
        self.assertNotIn("_prazo_s", g)
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(r["execucao_id"], 10, extensao_s=60)
        self.assertEqual((ctx.exception.http, str(ctx.exception)), (400, "extensao_s: campo nao permitido"))
        self.assertEqual(self.prog(r["execucao_id"], 20), {"ok": True, "estado": "em_execucao"})
        self.batidas(r["execucao_id"], 30, 570)
        self.prog(r["execucao_id"], 599)
        self.assertEqual(self.estado_ex(600)["estado"], "em_execucao")  # 480 + 120
        self.assertEqual(self.estado_ex(601)["erro"], "prazo_excedido")

    def test_c_sem_f_e_so_a_c(self) -> None:
        self.ligar(ext=False, c=True)
        r = self.iniciar()
        self.assertEqual(r["prazo_s"], 660)
        self.assertNotIn("extensao_max_s", r)
        self.assertNotIn("_extensao_max_s", self.gravada())

    def test_desligar_a_c_no_meio_mantem_c_e_f_da_execucao_em_andamento(self) -> None:
        self.ligar()
        r = self.iniciar()  # C + F
        self.ligar(ext=True, c=False)
        nova = self.sondar(T0 + 5 * S)  # reentrega da mesma atribuição
        self.assertEqual((nova["prazo_s"], nova.get("extensao_max_s")), (660, 240))
        self.assertEqual(self.prog(r["execucao_id"], 10, extensao_s=100)["extensao_s"], 100)

    def test_rollback_da_c_a_proxima_execucao_volta_a_a_sem_f(self) -> None:
        self.ligar()
        r = self.iniciar()  # C + F
        self.prog(r["execucao_id"], 10)
        self.ligar(ext=True, c=False)
        ex = renovacao._nova_execucao("manual", ["academico"], "manual", T0, None)
        self.assertNotIn("_prazo_s", ex)
        self.assertNotIn("_extensao_max_s", ex)
        self.assertEqual(renovacao._resposta_renovar(ex).get("extensao_max_s"), None)

    def test_extensao_gravada_em_execucao_de_perfil_a_e_ignorada_sem_ilegivel(self) -> None:
        # Estado editado à mão ou versão misturada: F gravada numa execução sem prazo 660.
        self.ligar(ext=True, c=False)
        r = self.iniciar()
        caminho = renovacao.estado_path()
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        dados["execucao_atual"].update(_extensao_max_s=240, _extensao_s=200)
        caminho.write_text(json.dumps(dados), encoding="utf-8")
        self.assertFalse(renovacao.ler_estado()[1])  # legível
        self.assertNotIn("extensao_max_s", renovacao._resposta_renovar(self.gravada()))
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(r["execucao_id"], 10, extensao_s=240)
        self.assertEqual(ctx.exception.http, 400)
        self.assertEqual(self.prog(r["execucao_id"], 20), {"ok": True, "estado": "em_execucao"})
        self.batidas(r["execucao_id"], 30, 570)
        self.prog(r["execucao_id"], 599)
        self.assertEqual(self.estado_ex(600)["estado"], "em_execucao")
        ex = self.estado_ex(601)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "prazo_excedido"), ex)  # os 200 s não contam

    def test_todas_as_combinacoes(self) -> None:
        esperado = {(False, False): (480, None), (True, False): (480, None),
                    (False, True): (660, None), (True, True): (660, 240)}
        for (ext, c), (prazo, oferta) in esperado.items():
            with self.subTest(ext=ext, c=c):
                self.ligar(ext=ext, c=c)
                ex = renovacao._nova_execucao("automatica", ["academico"], "sessao_expirada", T0, None)
                resp = renovacao._resposta_renovar(ex)
                self.assertEqual((resp["prazo_s"], resp.get("extensao_max_s")), (prazo, oferta))

class LigadaTest(_Ext):
    def test_oferta_e_expiracao_com_o_total_confirmado(self) -> None:
        self.ligar(c=True)
        r = self.iniciar()
        self.assertEqual((r["prazo_s"], r["extensao_max_s"]), (660, 240))
        ex_id = r["execucao_id"]
        self.assertEqual(self.prog(ex_id, 10, extensao_s=0)["extensao_s"], 0)
        self.assertEqual(self.prog(ex_id, 70, extensao_s=120)["extensao_s"], 120)
        self.batidas(ex_id, 130, 890)
        self.prog(ex_id, 899)
        self.assertEqual(self.estado_ex(900)["estado"], "em_execucao")  # 660 + 120 + 120
        ex = self.estado_ex(901)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "prazo_excedido"))

    def test_sem_comprovacao_expira_como_c(self) -> None:
        self.ligar(c=True)
        r = self.iniciar()
        self.batidas(r["execucao_id"], 10, 770)
        self.prog(r["execucao_id"], 779)
        self.assertEqual(self.estado_ex(780)["estado"], "em_execucao")
        self.assertEqual(self.estado_ex(781)["erro"], "prazo_excedido")

    def test_absoluto_monotonico_repetido_atrasado_e_teto(self) -> None:
        self.ligar()
        r = self.iniciar()
        ex_id = r["execucao_id"]
        for t, pedido, esperado in ((10, 30, 30), (11, 30, 30), (12, 20, 30), (13, 90, 90),
                                    (14, 60, 90), (15, 240, 240), (16, 240, 240)):
            with self.subTest(t=t, pedido=pedido):
                self.assertEqual(self.prog(ex_id, t, extensao_s=pedido)["extensao_s"], esperado)
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(ex_id, 17, extensao_s=241)
        self.assertEqual(ctx.exception.http, 400)
        for invalido in (-1, "60", 60.0, True, None):
            with self.subTest(invalido=invalido), self.assertRaises(renovacao.Recusa):
                self.prog(ex_id, 18, extensao_s=invalido)
        self.assertEqual(self.gravada()["_extensao_s"], 240)

    def test_sem_aumento_depois_de_autenticado(self) -> None:
        self.ligar()
        r = self.iniciar()
        ex_id = r["execucao_id"]
        self.prog(ex_id, 10, extensao_s=60)
        self.prog(ex_id, 20, "autenticado")
        self.assertEqual(self.prog(ex_id, 30, "autenticado", extensao_s=200)["extensao_s"], 60)
        # Mensagem atrasada com etapa anterior, chegando depois de autenticado: também ignorada.
        self.assertEqual(self.prog(ex_id, 31, "login_local", extensao_s=200)["extensao_s"], 60)

    def test_desligar_a_opcao_no_meio_mantem_a_oferta_da_execucao(self) -> None:
        self.ligar()
        r = self.iniciar()
        self.ligar(ext=False)
        nova = self.sondar(T0 + 5 * S)  # reentrega da mesma atribuição (resposta perdida)
        self.assertEqual((nova["execucao_id"], nova.get("extensao_max_s")), (r["execucao_id"], 240))
        self.assertEqual(self.prog(r["execucao_id"], 10, extensao_s=50)["extensao_s"], 50)

    def test_ligar_no_meio_nao_oferece_a_execucao_em_andamento(self) -> None:
        r = self.iniciar()
        self.ligar()
        with self.assertRaises(renovacao.Recusa):
            self.prog(r["execucao_id"], 10, extensao_s=60)
        self.batidas(r["execucao_id"], 20, 590)
        self.prog(r["execucao_id"], 599)
        self.assertEqual(self.estado_ex(601)["erro"], "prazo_excedido")

    def test_execucao_encerrada_recusa_e_nao_muda_o_total(self) -> None:
        self.ligar()
        r = self.iniciar()
        ex_id = r["execucao_id"]
        self.prog(ex_id, 10, extensao_s=40)
        self.concluir(ex_id, "concluida", T0 + 20 * S)
        antes = json.dumps(renovacao.ler_estado()[0], sort_keys=True)
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(ex_id, 30, extensao_s=200)
        self.assertEqual(ctx.exception.http, 409)
        # A execução já encerrada não aceita aumento (o total que a API guardou não muda).
        self.assertNotIn('"_extensao_s": 200', json.dumps(renovacao.ler_estado()[0], sort_keys=True))
        self.assertIn('"_extensao_s": 40', antes)

    def test_execucao_desconhecida_com_extensao_e_404(self) -> None:
        self.ligar()
        self.iniciar()
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog("rn-" + "f" * 32, 10, extensao_s=60)
        self.assertEqual(ctx.exception.http, 404)

    def test_execucao_encerrada_sem_oferta_tambem_e_409(self) -> None:
        r = self.iniciar()  # desligada: sem oferta
        self.concluir(r["execucao_id"], "concluida", T0 + 20 * S)
        self.ligar()
        with self.assertRaises(renovacao.Recusa) as ctx:
            self.prog(r["execucao_id"], 30, extensao_s=10)
        self.assertEqual(ctx.exception.http, 409)

    def test_sem_heartbeat_continua_interrompendo(self) -> None:
        self.ligar()
        r = self.iniciar()
        self.prog(r["execucao_id"], 10, extensao_s=240)
        ex = self.estado_ex(10 + renovacao.HEARTBEAT_MAX_S + 2)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "sem_heartbeat"))

    def test_estado_invalido_fica_ilegivel(self) -> None:
        self.ligar()
        self.iniciar()
        caminho = renovacao.estado_path()
        base = json.loads(caminho.read_text(encoding="utf-8"))
        for campo, valor in (("_extensao_s", 241), ("_extensao_s", "10"), ("_extensao_max_s", 300), ("_extensao_s", None)):
            with self.subTest(campo=campo, valor=valor):
                dados = json.loads(json.dumps(base))
                dados["execucao_atual"][campo] = valor
                caminho.write_text(json.dumps(dados), encoding="utf-8")
                self.assertTrue(renovacao.ler_estado()[1])
        dados = json.loads(json.dumps(base))
        del dados["execucao_atual"]["_extensao_s"]
        caminho.write_text(json.dumps(dados), encoding="utf-8")
        self.assertTrue(renovacao.ler_estado()[1])

    def test_publico_nao_expoe_campos_internos(self) -> None:
        self.ligar()
        self.iniciar()
        publica = renovacao.execucao_publica(self.gravada())
        self.assertFalse([k for k in publica if "extensao" in k])
