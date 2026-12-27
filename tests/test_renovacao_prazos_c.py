"""Prazos C na API (desligados por padrão). Offline, com os auxiliares de ``test_renovacao``.

Desligada: resposta, execução gravada e expiração idênticas às anteriores (480 + 120).
Ligada: execuções NOVAS levam ``_prazo_s`` = 660 (expira em 660 + 120); a execução guarda o prazo
com que começou, então ligar/desligar no meio não muda uma execução em andamento.
"""

from __future__ import annotations

import json
import os
from datetime import timedelta

from src import renovacao
from tests.test_renovacao import T0, _Base

S = timedelta(seconds=1)


class _Prazos(_Base):
    def setUp(self) -> None:
        super().setUp()
        self._env_c = os.environ.pop(renovacao.PRAZOS_C_ENV, None)
        self.addCleanup(self._restaurar)
        self.ativar()

    def _restaurar(self) -> None:
        os.environ.pop(renovacao.PRAZOS_C_ENV, None)
        if self._env_c is not None:
            os.environ[renovacao.PRAZOS_C_ENV] = self._env_c

    def ligar(self, ligada: bool = True) -> None:
        if ligada:
            os.environ[renovacao.PRAZOS_C_ENV] = "1"
        else:
            os.environ.pop(renovacao.PRAZOS_C_ENV, None)

    def iniciar(self) -> dict:
        self.expira("financeiro", em=T0 - 2 * S)
        r = self.sondar(T0)
        self.assertEqual(r["acao"], "renovar", r)
        return r

    def batidas(self, ex_id: str, ate_s: int) -> None:
        """Heartbeat a cada 60 s (a API interrompe com 120 s sem progresso)."""
        for t in range(10, ate_s + 1, 60):
            renovacao.progresso(ex_id, {"etapa": "login_local"}, T0 + t * S)

    def estado_ex(self, agora) -> dict:
        renovacao.status(agora)
        est = renovacao.ler_estado()[0]
        return est.get("execucao_atual") or est.get("ultima_execucao")


class DesligadaTest(_Prazos):
    def test_resposta_e_execucao_identicas_as_anteriores(self) -> None:
        r = self.iniciar()
        self.assertEqual(r["prazo_s"], 480)
        gravada = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))["execucao_atual"]
        self.assertNotIn("_prazo_s", gravada)
        self.assertNotIn("prazo_s", renovacao.execucao_publica(gravada))

    def test_expira_em_600(self) -> None:
        r = self.iniciar()
        self.batidas(r["execucao_id"], 590)
        renovacao.progresso(r["execucao_id"], {"etapa": "login_local"}, T0 + 599 * S)
        self.assertEqual(self.estado_ex(T0 + 600 * S)["estado"], "em_execucao")
        ex = self.estado_ex(T0 + 601 * S)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "prazo_excedido"))


class LigadaTest(_Prazos):
    def test_resposta_660_e_expira_em_780(self) -> None:
        self.ligar()
        r = self.iniciar()
        self.assertEqual(r["prazo_s"], 660)
        self.batidas(r["execucao_id"], 770)
        renovacao.progresso(r["execucao_id"], {"etapa": "coleta_financeiro"}, T0 + 779 * S)
        self.assertEqual(self.estado_ex(T0 + 780 * S)["estado"], "em_execucao")
        ex = self.estado_ex(T0 + 781 * S)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "prazo_excedido"))

    def test_desligar_no_meio_nao_encurta_a_execucao(self) -> None:
        self.ligar()
        r = self.iniciar()
        self.ligar(False)
        self.batidas(r["execucao_id"], 700)
        self.assertEqual(self.estado_ex(T0 + 700 * S)["estado"], "em_execucao")
        # Reentrega da atribuição (resposta perdida) mantém o prazo gravado.
        self.assertEqual(renovacao._prazo_da_execucao(renovacao.ler_estado()[0]["execucao_atual"]), 660)

    def test_ligar_no_meio_nao_alonga_a_execucao(self) -> None:
        r = self.iniciar()
        self.ligar()
        self.batidas(r["execucao_id"], 590)
        renovacao.progresso(r["execucao_id"], {"etapa": "login_local"}, T0 + 599 * S)
        ex = self.estado_ex(T0 + 601 * S)
        self.assertEqual((ex["estado"], ex["erro"]), ("interrompida", "prazo_excedido"))

    def test_reentrega_do_sondar_devolve_o_mesmo_prazo(self) -> None:
        self.ligar()
        r1 = self.iniciar()
        r2 = self.sondar(T0 + 5 * S)
        self.assertEqual((r2["execucao_id"], r2["prazo_s"]), (r1["execucao_id"], 660))

    def test_valores_da_opcao_diferentes_de_1_nao_ligam(self) -> None:
        for valor in ("0", "sim", "true", ""):
            with self.subTest(valor=valor):
                self._novo_dir()
                self.ativar()
                os.environ[renovacao.PRAZOS_C_ENV] = valor
                self.assertEqual(self.iniciar()["prazo_s"], 480)

    def test_prazo_gravado_invalido_torna_o_estado_ilegivel(self) -> None:
        self.ligar()
        self.iniciar()
        caminho = renovacao.estado_path()
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        for invalido in (999, "660", True):
            dados["execucao_atual"]["_prazo_s"] = invalido
            caminho.write_text(json.dumps(dados), encoding="utf-8")
            self.assertTrue(renovacao.ler_estado()[1], invalido)

    def test_estado_da_versao_anterior_continua_legivel(self) -> None:
        self.iniciar()  # desligada: sem o campo, como a versão anterior grava
        self.ligar()
        estado, ilegivel = renovacao.ler_estado()
        self.assertFalse(ilegivel)
        self.assertEqual(renovacao._prazo_da_execucao(estado["execucao_atual"]), 480)
