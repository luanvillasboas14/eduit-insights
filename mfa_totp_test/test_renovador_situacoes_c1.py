"""C1 (#94), validação de 17/12 antes da aprovação: quatro situações de falha.

1. Credencial enviada e falha de supervisão antes de o renovador processar a linha que a comprova.
2. Falha no próprio encerramento do filho: nenhuma execução nova enquanto ele estiver vivo.
3. Reinício abrupto do renovador com o relato final só na memória.
(4. Acadêmico publicado e falha durante o Financeiro: a parte do executor está aqui; a da API em
   ops/verificar_c1_contra_api.py.)

Puro: sem navegador, rede nem cv2.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_AQUI = Path(__file__).resolve().parent
for _p in (str(_AQUI), str(_AQUI.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from canvas_remote import renovador as rv  # noqa: E402
from test_renovador import _EXEC, _P10_OK, ApiFalsa, Base, ProcessoFalso  # noqa: E402
from test_renovador_falha_disco import FalhaNaFase  # noqa: E402

_RENOVAR = {"acao": "renovar", "execucao_id": _EXEC, "prazo_s": 480}
_RAPIDO = dict(heartbeat_s=0.0, espera_sigint_s=0.05, espera_sigterm_s=0.05, espera_sigkill_s=0.05)


class ApiQuebraNaEtapa(ApiFalsa):
    """`progresso` explode (bug inesperado) ao chegar na etapa pedida."""

    def __init__(self, etapa, **kw):
        super().__init__(**kw)
        self.etapa_quebra = etapa

    def progresso(self, execucao_id, etapa):
        if etapa == self.etapa_quebra:
            self.chamadas.append(("progresso", execucao_id, etapa))
            raise RuntimeError("bug inesperado")
        return super().progresso(execucao_id, etapa)


class ProcessoTeimoso(ProcessoFalso):
    """Ignora SIGINT, SIGTERM e SIGKILL (ex.: processo em D-state): continua vivo."""

    def send_signal(self, _sinal):
        self.sinais.append("SIGINT")

    def terminate(self):
        self.sinais.append("SIGTERM")

    def kill(self):
        self.sinais.append("SIGKILL")

    def morrer_de_verdade(self):
        self._rc = -9
        self._fim.set()


class Situacao1CredencialSemLinhaTest(Base):
    def test_linha_de_credencial_ainda_na_fila_entra_no_resultado(self):
        """Falha ao processar `login remoto`; as linhas de credencial ainda não foram tratadas."""
        api = ApiQuebraNaEtapa("login_local", sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK[:12], travar=True)
        r = self.renovador(api, proc, **_RAPIDO)
        self.assertEqual(r.ciclo(), "incerta")
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"], corpo["credenciais_enviadas"]),
                         ("incerta", "saida_inesperada", True))
        self.assertIsNone(r._filho)

    def test_falha_logo_depois_de_ler_a_linha_de_credencial(self):
        api = ApiFalsa(sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK[:12], travar=True)
        r = self.renovador(api, proc, **_RAPIDO)
        original = rv.etapa_da_linha

        def quebra(linha):
            if "acao preencher senha" in linha:
                raise RuntimeError("bug ao classificar")
            return original(linha)

        with patch.object(rv, "etapa_da_linha", quebra):
            self.assertEqual(r.ciclo(), "incerta")
        self.assertTrue(api.conclusao()["credenciais_enviadas"])

    def test_copia_em_arquivo_quebrada_nao_apaga_a_evidencia(self):
        class ArquivoQuebrado:
            def write(self, texto):
                if "acao" in texto:
                    raise ValueError("I/O operation on closed file")
                return len(texto)

            def flush(self):
                pass

            def close(self):
                pass

        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        real_init = rv._LogDaProva.__init__

        def init(self_log, caminho, execucao_id):
            real_init(self_log, caminho, execucao_id)
            self_log._arquivo = ArquivoQuebrado()

        with patch.object(rv._LogDaProva, "__init__", init):
            self.assertEqual(r.ciclo(), "concluida")
        corpo = api.conclusao()
        self.assertTrue(corpo["credenciais_enviadas"])
        self.assertIn("falha_gravacao log_da_prova operacao=escrever falha=ValueError", self.saida.getvalue())

    def test_sem_linha_alguma_e_sem_instrumentacao_no_login_vira_incerta(self):
        """Prova não instrumentada já no login: sem a linha, não dá para afirmar que nada saiu."""
        api = ApiQuebraNaEtapa("login_local", sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK[:4], travar=True)
        r = self.renovador(api, proc, **_RAPIDO)
        self.assertEqual(r.ciclo(), "incerta")
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["credenciais_enviadas"]), ("incerta", False))

    def test_instrumentada_sem_intencao_continua_falhou(self):
        """Com a instrumentação, a intenção sai antes de cada envio: sem ela, nada saiu."""
        linhas = _P10_OK[:3] + ["instrumentacao credencial ativa"] + _P10_OK[3:4]
        api = ApiQuebraNaEtapa("login_local", sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(linhas, travar=True), **_RAPIDO)
        self.assertEqual(r.ciclo(), "falhou")
        self.assertFalse(api.conclusao()["credenciais_enviadas"])

    def test_intencao_sem_acao_conta_como_credencial(self):
        linhas = _P10_OK[:3] + ["instrumentacao credencial ativa", "intencao credencial senha local"]
        api = ApiQuebraNaEtapa("credenciais_enviadas", sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(linhas, travar=True), **_RAPIDO)
        self.assertEqual(r.ciclo(), "incerta")
        self.assertTrue(api.conclusao()["credenciais_enviadas"])


class Situacao2FilhoNaoMorreTest(Base):
    def test_filho_vivo_bloqueia_novas_execucoes_ate_morrer(self):
        api = ApiQuebraNaEtapa("navegador", sondar=_RENOVAR)
        proc = ProcessoTeimoso(_P10_OK[:2], travar=True)
        r = self.renovador(api, proc, **_RAPIDO)
        self.assertEqual(r.ciclo(), "incerta")   # vivo depois do encerramento: nada a afirmar
        self.assertIn("SIGKILL", proc.sinais)
        self.assertIs(r._filho, proc)
        self.assertEqual(api.conclusao()["estado"], "incerta")
        sondagens = api.nomes().count("sondar")
        for _ in range(3):
            self.assertEqual(r.ciclo(), "filho_vivo")
        self.assertEqual(api.nomes().count("sondar"), sondagens)   # nem pede trabalho
        self.assertEqual(len(self.iniciados), 1)
        proc.morrer_de_verdade()
        api._sondar = {"acao": "nenhuma"}
        self.assertEqual(r.ciclo(), "nenhuma")
        self.assertIsNone(r._filho)
        self.assertIn("filho_vivo depois do encerramento; resultado incerto", self.saida.getvalue())

    def test_prazo_excedido_com_filho_teimoso(self):
        api = ApiFalsa(sondar=_RENOVAR)
        proc = ProcessoTeimoso(_P10_OK[:3], travar=True)
        self.addCleanup(proc.morrer_de_verdade)  # solta a thread de leitura, mesmo se o teste falhar
        r = self.renovador(api, proc, prazo_total_s=0.2, **_RAPIDO)
        self.assertEqual(r.ciclo(), "incerta")
        self.assertIs(r._filho, proc)
        self.assertEqual(r.ciclo(), "filho_vivo")

    def test_laco_nao_solta_orfao_vivo(self):
        r = self.renovador(ApiFalsa(), None)
        teimoso = ProcessoTeimoso([], travar=True)
        r._filho = teimoso
        r._encerrar_filho_orfao()
        self.assertIs(r._filho, teimoso)
        teimoso.morrer_de_verdade()
        r._encerrar_filho_orfao()
        self.assertIsNone(r._filho)

    def test_trava_ocupada_tambem_impede(self):
        """Mesmo que a vigilância se perca (reinício), a prova viva segura prova.lock."""
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0), livre=False)
        self.assertEqual(r.ciclo(), "nenhuma")
        self.assertEqual(self.iniciados, [])


class Situacao3ReinicioComRelatoNaMemoriaTest(Base):
    def test_reinicio_abrupto_informa_interrompida_e_nao_reexecuta(self):
        api = ApiFalsa(sondar=_RENOVAR, concluir="tentar")
        r1 = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        FalhaNaFase(r1, {"concluindo"})
        r1.ciclo()
        self.assertIsNotNone(r1._conclusao_em_memoria)       # relato só na memória
        self.assertTrue((self.dir / "atual.json").exists())   # com a fase anterior (em_execucao)
        # Reinício abrupto: a memória some; a API volta e reentrega a mesma atribuição.
        api._concluir = "ok"
        r2 = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        self.assertIsNone(r2._conclusao_em_memoria)
        r2.ciclo()
        self.assertIn(("interrompida", _EXEC, "reinicio_executor"), api.chamadas)
        self.assertFalse((self.dir / "atual.json").exists())
        r2.ciclo()                                            # reentrega do mesmo id
        self.assertEqual(len(self.iniciados), 1)
        self.assertIn("reentregue; ja iniciada, ignorada", self.saida.getvalue())

    def test_reinicio_sem_api_nao_pede_trabalho(self):
        api = ApiFalsa(sondar=_RENOVAR, concluir="tentar")
        r1 = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        FalhaNaFase(r1, {"concluindo"})
        r1.ciclo()
        api.disponivel = False
        r2 = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r2.ciclo(), "pendente")
        self.assertEqual(len(self.iniciados), 1)
        self.assertTrue((self.dir / "atual.json").exists())


class Situacao4AcademicoPublicadoTest(Base):
    def test_falha_no_financeiro_relata_o_academico_publicado(self):
        """Linhas até a publicação do Acadêmico; a supervisão quebra na coleta do Financeiro."""
        linhas = _P10_OK[:18] + ["publicacao academico ok http=200",
                                 "confirmacao modulo=financeiro formulario=sim aba=financeiro"]
        api = ApiQuebraNaEtapa("coleta_financeiro", sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(linhas, travar=True), **_RAPIDO)
        original = rv.etapa_da_linha

        def etapa(linha):
            if linha.startswith("confirmacao modulo=financeiro"):
                return "coleta_financeiro"
            return original(linha)

        with patch.object(rv, "etapa_da_linha", etapa):
            self.assertEqual(r.ciclo(), "incerta")
        corpo = api.conclusao()
        self.assertTrue(corpo["credenciais_enviadas"])
        self.assertEqual(corpo["modulos"]["academico"]["publicacao"], "ok")
        self.assertNotEqual(corpo["modulos"]["financeiro"]["publicacao"], "ok")


if __name__ == "__main__":
    unittest.main()
