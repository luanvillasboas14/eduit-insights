"""Compatibilidade do renovador com o código da session-api IMPLANTADA.

O ``post`` do ``ApiRenovacao`` vai para o cliente Flask da ``session_service`` real (rotas, token,
JSON e códigos HTTP de verdade), com o relógio falso dos testes da API. Sem rede e sem volumes.

Roda só com ``src`` e ``tests`` da imagem da API no PYTHONPATH (copiados do contêiner, só leitura):
    PYTHONPATH=<api>:<repo>/mfa_totp_test:<repo> python -m unittest test_compat_api_implantada
Sem eles, os testes são pulados. 26/12/2026: candidato 4/4 OK; base 9039eae falha os dois fantasmas.
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

try:
    from src import renovacao
    from tests.test_renovacao import EXECUTOR, T0, _TOKEN, _Base
    _API = True
except Exception:  # noqa: BLE001 - código da API ausente neste checkout (ou sem flask)
    _API = False
    _Base = unittest.TestCase

from canvas_remote import renovador as rv
from test_renovador import _P10_OK, ProcessoFalso

S = timedelta(seconds=1)


class _Resp:
    def __init__(self, r):
        self.status_code = r.status_code
        self._corpo = r.get_json(silent=True)

    def json(self):
        return self._corpo


@unittest.skipUnless(_API, "código da session-api implantada fora do PYTHONPATH")
class CompatTest(_Base):
    def setUp(self) -> None:
        super().setUp()
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.dir_exec = Path(pasta.name) / "renovacao"
        self.dir_exec.mkdir()
        self.rotas: list[tuple[str, int]] = []
        self.iniciados = 0
        self.ativar()
        self.expira("academico", "financeiro", em=T0 - 2 * S)

    def _post(self, url, json=None, headers=None, **_k):
        caminho = url.split("http://api.test", 1)[1]
        r = self.client.post(caminho, json=json, headers=headers)
        self.rotas.append((caminho.rsplit("/", 1)[-1], r.status_code))
        return _Resp(r)

    def renovador(self, processo):
        def iniciar(argv, env):
            self.iniciados += 1
            return processo

        api = rv.ApiRenovacao("http://api.test", _TOKEN, post=self._post)
        dep = rv.Dependencias(api=api, diretorio=self.dir_exec, executor_id=EXECUTOR,
                              trava_livre=lambda: True, iniciar=iniciar,
                              env_base={"PATH": "/usr/bin", "SIAA_SESSION_PUBLISH": "0", "SIAA_RENOVACAO": "1"})
        return rv.Renovador(dep)

    def execucao(self, ex_id):
        est = renovacao.ler_estado()[0]
        for ex in (est.get("execucao_atual"), est.get("ultima_execucao")):
            if ex and ex.get("id") == ex_id:
                return ex
        return renovacao._ler_execucoes_registradas().get(ex_id)

    def test_execucao_normal_igual_a_de_hoje(self):
        r = self.renovador(ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.ciclo(), "concluida")
        self.assertEqual(self.iniciados, 1)
        ex_id = [c for c in self.rotas if c[0] == "sondar"] and renovacao.ler_estado()[0]["ultima_execucao"]["id"]
        self.assertEqual(self.execucao(ex_id)["estado"], "concluida")
        self.assertTrue(all(200 <= c < 300 for _r, c in self.rotas), self.rotas)

    def test_fantasma_409_da_api_implantada_nao_cria_prova(self):
        resp = self.sondar(T0)
        ex_id = resp["execucao_id"]
        # Sem progresso nenhum: a API implantada interrompe por lease/heartbeat.
        renovacao.status(T0 + 900 * S)
        self.assertNotEqual(self.execucao(ex_id)["estado"], "em_execucao")
        r = self.renovador(ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.executar(ex_id), "cancelada")
        self.assertEqual(self.iniciados, 0)
        self.assertEqual(self.rotas[0], ("progresso", 409))
        self.assertIn(("concluir", 409), self.rotas)
        self.assertFalse((self.dir_exec / "atual.json").exists())
        self.assertTrue(r.ja_executada(ex_id))

    def test_fantasma_404_da_api_implantada_nao_cria_prova(self):
        r = self.renovador(ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.executar("rn-00112233445566778899aabbccddeeff"), "cancelada")
        self.assertEqual(self.iniciados, 0)
        self.assertEqual(self.rotas[0], ("progresso", 404))

    def test_estado_ilegivel_503_segue_como_hoje(self):
        resp = self.sondar(T0)
        renovacao.estado_path().write_text("{ilegivel", encoding="utf-8")
        r = self.renovador(ProcessoFalso(_P10_OK, 0))
        r.executar(resp["execucao_id"])
        self.assertEqual(self.rotas[0], ("progresso", 503))
        self.assertEqual(self.iniciados, 1)
