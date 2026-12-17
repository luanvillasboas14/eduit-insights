"""#90: o diagnóstico de quedas (#87) nunca impede o keepalive de subir nem muda decisão.

Falhas cobertas: importação do módulo, construção do rastreador, leitura e persistência do estado,
sinais da resposta e validação do evento. O registro técnico só traz etapa e tipo da exceção.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import src
from src import classificacao_quedas as cq
from src import conexao
from src import session_keepalive as ka
from tests.test_classificacao_quedas import AgendadorTest, T, ident

_SEGREDO = "JSESSIONID=segredo-que-nao-pode-vazar"


@contextlib.contextmanager
def sem_modulo_diagnostico():
    """Faz ``from src import classificacao_quedas`` falhar com ImportError."""
    attr = src.__dict__.pop("classificacao_quedas", None)
    try:
        with unittest.mock.patch.dict(sys.modules, {"src.classificacao_quedas": None}):
            yield
    finally:
        if attr is not None:
            src.classificacao_quedas = attr


def _limpar_avisos():
    ka._AVISOS_DIAGNOSTICO.clear()
    cq._AVISADOS.clear()


class _Base(AgendadorTest):
    def setUp(self) -> None:
        super().setUp()
        _limpar_avisos()

    def _rodar(self, seq, rastreador=None):
        """Mesma sequência pelo Agendador; devolve eventos do Acadêmico e as decisões por tick."""
        self.publicar_os_dois()
        w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo(seq))
        if rastreador is not None:
            w._rastreador = rastreador
        decisoes = []
        with unittest.mock.patch.object(cq, "execucoes_entre", return_value=0):
            for _ in seq:
                self.tick(w)
                m = w.modulos["academico"]
                decisoes.append((m.get("precisa_renovacao"), m.get("estado"), m.get("classe")))
                self.relogio.avancar(minutes=8)
        evs = [e for e in self.eventos() if e["modulo"] == "academico"]
        return w, evs, decisoes


_SEQ = [("disponivel", ident()), ("sessao_expirada", ident()), ("disponivel", ident()),
        ("sessao_expirada", ident()), ("sessao_expirada", ident())]
_NOVOS = {"ping_marca", "ping_familia", "ping_caminho", "ping_vs_formato", "get_marca", "get_familia",
          "get_caminho", "queda_sinal", "retorno", "queda_s"}


def _sem_novos(evs):
    return [{k: v for k, v in e.items() if k not in _NOVOS and k != "em"} for e in evs]


class InicializacaoTest(_Base):
    def test_import_falho_sobe_com_rastreador_inerte_e_registra_so_o_tipo(self) -> None:
        with sem_modulo_diagnostico(), self.assertLogs("session_keepalive", logging.WARNING) as logs:
            w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo([("disponivel", ident())]))
        self.assertTrue(getattr(w._rastreador, "inerte", False))
        self.assertEqual(logs.output, ["WARNING:session_keepalive:diagnostico_quedas indisponivel etapa=import "
                                       "erro=ModuleNotFoundError (keepalive segue sem ele)"])

    def test_construcao_falha_sobe_com_rastreador_inerte(self) -> None:
        with unittest.mock.patch.object(cq, "Rastreador", side_effect=RuntimeError(_SEGREDO)), \
                self.assertLogs("session_keepalive", logging.WARNING) as logs:
            w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo([("disponivel", ident())]))
        self.assertTrue(getattr(w._rastreador, "inerte", False))
        self.assertNotIn("segredo", "\n".join(logs.output))
        self.assertIn("etapa=construcao erro=RuntimeError", logs.output[0])

    def test_aviso_uma_vez_por_etapa(self) -> None:
        with self.assertLogs("session_keepalive", logging.WARNING) as logs:
            for _ in range(3):
                ka.aviso_diagnostico("observar", ValueError(_SEGREDO))
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("segredo", logs.output[0])


class DecisoesIguaisTest(_Base):
    def test_sem_diagnostico_as_decisoes_e_eventos_sao_os_originais(self) -> None:
        _w, com, dec_com = self._rodar(_SEQ, cq.Rastreador(execucoes=lambda a, b: 0, caminho=False))
        self.tearDown()
        self.setUp()
        with sem_modulo_diagnostico(), self.assertLogs("session_keepalive", logging.WARNING):
            _w, sem, dec_sem = self._rodar(_SEQ)
        self.assertEqual(dec_com, dec_sem)
        self.assertEqual(_sem_novos(com), _sem_novos(sem))
        self.assertTrue(all(e[k] is None for e in sem for k in _NOVOS))
        self.assertTrue(any(e.get("retorno") for e in com))  # o diagnóstico de fato funcionava com ele

    def test_observar_com_erro_mantem_decisoes(self) -> None:
        class _Quebrado:
            def observar(self, *a, **k):
                raise OSError(_SEGREDO)

        _w, com, dec_com = self._rodar(_SEQ, cq.Rastreador(execucoes=lambda a, b: 0, caminho=False))
        self.tearDown()
        self.setUp()
        with self.assertLogs("session_keepalive", logging.WARNING) as logs:
            _w, sem, dec_sem = self._rodar(_SEQ, _Quebrado())
        self.assertEqual(dec_com, dec_sem)
        self.assertEqual(_sem_novos(com), _sem_novos(sem))
        self.assertNotIn("segredo", "\n".join(logs.output))


class EventoTest(unittest.TestCase):
    def test_evento_sem_modulo_de_diagnostico_anula_so_os_campos_novos(self) -> None:
        campos = dict(em="2026-12-16T10:00:00Z", modulo="academico", classe="sessao_expirada",
                      motivo="login_confirmado_get", etapa="get_inicial", modo="jsf", status_http=302,
                      duracao_ms=10, origem="agendada", ping_marca="query", queda_sinal="acesso_negado",
                      retorno="mesma_sessao", queda_s=60)
        com = conexao.evento(**campos)
        with sem_modulo_diagnostico():
            sem = conexao.evento(**campos)
        self.assertEqual({k: v for k, v in com.items() if k not in _NOVOS},
                         {k: v for k, v in sem.items() if k not in _NOVOS})
        self.assertTrue(all(sem[k] is None for k in _NOVOS - {"queda_s"}))
        self.assertEqual(com["retorno"], "mesma_sessao")


class SinaisTest(unittest.TestCase):
    def setUp(self) -> None:
        _limpar_avisos()

    def test_sinais_com_erro_mantem_os_campos_do_85(self) -> None:
        with unittest.mock.patch.object(cq, "sinais_resposta", side_effect=KeyError(_SEGREDO)), \
                self.assertLogs("session_keepalive", logging.WARNING) as logs:
            d = ka.diagnostico_resposta(302, {"Location": "/my.policy"}, "", {}, module="academico")
        self.assertTrue(d["sinais_falha"])
        self.assertIn("destino", d)
        self.assertNotIn("segredo", "\n".join(logs.output))

    def test_sinais_sem_modulo(self) -> None:
        with sem_modulo_diagnostico(), self.assertLogs("session_keepalive", logging.WARNING):
            d = ka.diagnostico_resposta(302, {"Location": "/my.policy"}, "", {}, module="academico")
        self.assertTrue(d["sinais_falha"])


class PersistenciaTest(unittest.TestCase):
    def setUp(self) -> None:
        _limpar_avisos()
        self.dir = tempfile.TemporaryDirectory()
        self.p = Path(self.dir.name) / ".classificacao_quedas.json"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_leitura_ilegivel_comeca_vazio_e_avisa(self) -> None:
        self.p.write_text("{nao json", encoding="utf-8")
        with self.assertLogs("classificacao_quedas", logging.WARNING) as logs:
            r = cq.Rastreador(execucoes=lambda a, b: 0, caminho=self.p)
        self.assertEqual(r.observar("academico", "disponivel", T("2026-12-16T10:00:00Z"), ident(), {}), {})
        self.assertIn("etapa=leitura erro=JSONDecodeError", logs.output[0])
        self.assertNotIn(str(self.p), logs.output[0])

    def test_leitura_com_erro_de_disco(self) -> None:
        self.p.write_text("{}", encoding="utf-8")
        with unittest.mock.patch.object(Path, "read_text", side_effect=OSError(5, _SEGREDO)), \
                self.assertLogs("classificacao_quedas", logging.WARNING) as logs:
            cq.Rastreador(execucoes=lambda a, b: 0, caminho=self.p)
        self.assertNotIn("segredo", logs.output[0])

    def test_gravacao_com_disco_falho_nao_interrompe(self) -> None:
        r = cq.Rastreador(execucoes=lambda a, b: 0, caminho=self.p)
        r.observar("academico", "disponivel", T("2026-12-16T10:00:00Z"), ident(), {})
        with unittest.mock.patch.object(cq.os, "replace", side_effect=OSError(28, _SEGREDO)), \
                self.assertLogs("classificacao_quedas", logging.WARNING) as logs:
            t = r.observar("academico", "sessao_expirada", T("2026-12-16T10:06:00Z"), ident(), {})
            t2 = r.observar("academico", "disponivel", T("2026-12-16T10:12:00Z"), ident(), {})
        self.assertIn("queda_sinal", t)
        self.assertEqual(t2.get("retorno"), "mesma_sessao")  # segue em memória
        self.assertEqual(len(logs.output), 1)
        self.assertIn("etapa=persistencia erro=OSError", logs.output[0])
        self.assertNotIn("segredo", logs.output[0])

    def test_diretorio_inexistente(self) -> None:
        r = cq.Rastreador(execucoes=lambda a, b: 0, caminho=Path(self.dir.name) / "nao" / "existe.json")
        with self.assertLogs("classificacao_quedas", logging.WARNING):
            r.observar("academico", "disponivel", T("2026-12-16T10:00:00Z"), ident(), {})
            r.observar("academico", "sessao_expirada", T("2026-12-16T10:06:00Z"), ident(), {})


del AgendadorTest  # não reexecutar a suíte importada

if __name__ == "__main__":
    unittest.main()
