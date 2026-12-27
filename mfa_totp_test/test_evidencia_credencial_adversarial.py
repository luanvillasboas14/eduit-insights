"""Revisão adversarial de 27/12/2026: uma falha técnica nunca pode virar repetição de credencial.

- B1: "desafio expirado" reinicia a transação e a credencial sai DEPOIS da primeira parada; o relato
  dizia ``credencial_na_etapa=nao`` e a API repetia.
- N1: "autenticação local concluída" vinha de qualquer URL fora da Microsoft (``chrome-error://``).
- B3: a etapa ``credenciais_enviadas`` nunca chegava à API depois de ``login_remoto``.

As linhas saem das funções reais (``_finish_local``/``complete_local``) com página e credencial fictícias.
"""

from __future__ import annotations

import os
import time
import unittest
from unittest import mock

import test_renovador as tr
from canvas_remote import local_microsoft as lm
from canvas_remote import login_actions as la
from canvas_remote import renovador as rv

_MS = "https://login.microsoftonline.com/x"
_AVD = "https://windows.cloud.microsoft/webclient/avd/x"
_NADA = dict(account="confirmada", denied=False, expired=False, rejected=False, rejected_password=False,
             rejected_code=False, locked=False, code=False, email="ausente", password=False, filled=False,
             pick=False, stay=False, use_password=False, use_my_password=False, other_method=False,
             verification=False, approve=False)
_TELAS = {"expirada": dict(expired=True), "senha": dict(password=True), "codigo": dict(code=True),
          "recusa": dict(rejected=True)}


class _Pagina:
    def __init__(self, seq):
        self.seq = list(seq)

    @property
    def url(self):
        return self.seq[0] if "://" in self.seq[0] else _MS

    def goto(self, *_a, **_k):
        self.seq.pop(0)

    def evaluate(self, _js, *a):
        if a:
            return {**_NADA, **_TELAS[self.seq[0]]}
        self.seq.pop(0)
        return True

    def locator(self, _sel):
        campo = mock.Mock()
        campo.first = campo
        return campo


def _linhas(seq, *depois) -> list[str]:
    linhas = ["login remoto", la.INSTRUMENTACAO_CREDENCIAL]
    with mock.patch.object(la, "_load_password", return_value="FICTICIA"), \
            mock.patch.object(la, "_load_code", return_value="000000"), \
            mock.patch.object(la.time, "sleep"), mock.patch.object(lm.time, "sleep"):
        la._finish_local(_Pagina(seq), "x@y", _AVD, time.monotonic() + 20, linhas.append, sinal=la.SinalLogin())
    return [*linhas, *depois, "termino_execucao x", "parado login nao concluido"]


def _relato(linhas) -> rv.Resultado:
    with mock.patch.dict(os.environ, {rv.CLASSIFICACAO_TECNICA_ENV: "1"}):
        return rv.resultado_da_prova(linhas, 1, oferta_tecnica=True)


class DesafioExpiradoTest(unittest.TestCase):
    def _nao_repete(self, r):
        self.assertTrue(r.credenciais_enviadas)
        self.assertNotEqual(r.erro, "desafio_expirado")
        self.assertNotEqual(r.evidencia["credencial_na_etapa"], "nao")
        self.assertNotIn("falha_tecnica", r.evidencia)

    def test_recusa_generica_depois_do_reinicio(self):
        self._nao_repete(_relato(_linhas(["expirada", "senha", "recusa"])))

    def test_recusa_do_recurso_depois_do_reinicio(self):
        self._nao_repete(_relato(_linhas(
            ["expirada", "senha", "codigo", _AVD], "intencao credencial entrar recurso",
            "acao clicar entrar no recurso", "parado login do recurso rejeitado")))

    def test_totp_remoto_sem_resposta_depois_do_reinicio(self):
        r = _relato(_linhas(
            ["expirada", "senha", "codigo", _AVD], "observado remoto estado=insira_senha ambiguo=nao canvas=sim",
            "intencao credencial totp remoto", "acao totp codigo", "parado ausencia de resposta acoes 4"))
        self._nao_repete(r)
        self.assertEqual(r.evidencia["etapa"], "login_remoto")

    def test_desafio_expirado_sem_credencial_continua_transitorio(self):
        linhas = ["login remoto", la.INSTRUMENTACAO_CREDENCIAL, "parado desafio expirado",
                  "parado transacao expirada sem reinicio disponivel", "termino_execucao x"]
        r = _relato(linhas)
        self.assertEqual((r.erro, r.evidencia["credencial_na_etapa"]), ("desafio_expirado", "nao"))

    def test_credencial_depois_de_qualquer_parada_nunca_e_nao(self):
        linhas = ["login remoto", la.INSTRUMENTACAO_CREDENCIAL, "parado qualquer", "intencao credencial senha local",
                  "acao senha x", "termino_execucao x"]
        self.assertEqual(rv.evidencia_da_etapa(linhas, 1)[0]["credencial_na_etapa"], "sim")


class RetornoAoClienteTest(unittest.TestCase):
    _PARADA = "parado desconectado persistente apos reconectar"

    def test_retorno_ao_cliente_e_tecnica(self):
        for url in (_AVD, "https://windows.cloud.microsoft/"):
            r = _relato(_linhas(["senha", "codigo", url], self._PARADA))
            self.assertEqual(r.evidencia.get("falha_tecnica"), "desconectado", url)

    def test_fora_do_cliente_ou_com_erro_nao_comprova(self):
        for url in ("chrome-error://chromewebdata/", "about:blank://x", "https://device.login.microsoftonline.com/",
                    "https://windows.cloud.microsoft/?error=access_denied",
                    "https://windows.cloud.microsoft/#error=login_required&x=1"):
            for seq in (["senha", "codigo", url], ["senha", url]):
                r = _relato(_linhas(seq, self._PARADA))
                self.assertNotIn("falha_tecnica", r.evidencia, url)
                self.assertEqual(r.erro, "login_falhou", url)

    def test_novo_pedido_de_login_depois_do_retorno_nao_comprova(self):
        for linha in ("observado autenticacao do windows app local sem nova credencial",
                      "observado autenticacao do windows app local durante a conexao",
                      "observado local=senha_vazia conta=confirmada"):
            r = _relato(_linhas(["senha", "codigo", _AVD], linha, self._PARADA))
            self.assertNotIn("falha_tecnica", r.evidencia, linha)


class EtapaCredencialNaApiTest(tr.Base):
    _LOGIN = ["login remoto", "canvas remoto ja visivel", "observado remoto estado=insira_senha ambiguo=nao canvas=sim",
              "intencao credencial senha remoto", "acao senha senha", "parado ausencia de resposta acoes 1",
              "termino_execucao x"]

    def _rodar(self, api):
        self.renovador(api, tr.ProcessoFalso(self._LOGIN, rc=1)).ciclo()
        return api.etapas()

    def test_credencial_so_no_remoto_chega_a_api(self):
        etapas = self._rodar(tr.ApiFalsa(sondar={"acao": "renovar", "execucao_id": tr._EXEC, "prazo_s": 480}))
        self.assertEqual(etapas.count("credenciais_enviadas"), 1)
        self.assertLess(etapas.index("login_remoto"), etapas.index("credenciais_enviadas"))

    def test_envio_perdido_e_repetido(self):
        class Perde(tr.ApiFalsa):
            def progresso(self, execucao_id, etapa):
                super().progresso(execucao_id, etapa)
                return "falha" if self.etapas().count("credenciais_enviadas") == 1 and etapa == "credenciais_enviadas" else "ok"

        self.assertGreaterEqual(self._rodar(Perde(
            sondar={"acao": "renovar", "execucao_id": tr._EXEC, "prazo_s": 480})).count("credenciais_enviadas"), 2)


class TracebackNoRemotoTest(unittest.TestCase):
    def test_etapa_remota_identificada_sem_parada(self):
        base = ["login remoto", la.INSTRUMENTACAO_CREDENCIAL, "observado remoto estado=codigo ambiguo=nao canvas=sim"]
        fim = ["Traceback (most recent call last):"]
        ev = _relato([*base, "intencao credencial totp remoto", "acao totp codigo", *fim]).evidencia
        self.assertEqual((ev["credencial_na_etapa"], ev["etapa"]), ("sim", "login_remoto"))
        ev = _relato([*base, *fim]).evidencia
        self.assertEqual((ev["credencial_na_etapa"], ev["etapa"]), ("desconhecido", "login_remoto"))


if __name__ == "__main__":
    unittest.main()
