"""C1: falhas de disco e de supervisão no renovador nunca deixam o executor preso.

Reproduz o defeito da revisão adversarial de 17/12 (F5, parte C): ``gravar_atual`` falhava logo
depois do ``Popen``; a exceção escapava, a prova ficava viva sem leitor de saída, nenhum relato
era enviado e o ciclo seguinte ficava "aguardando prova anterior".

Puro: sem navegador, rede nem cv2. Rodar: python -m unittest mfa_totp_test.test_renovador_falha_disco
"""

from __future__ import annotations

import errno
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

_AQUI = Path(__file__).resolve().parent
for _p in (str(_AQUI), str(_AQUI.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from canvas_remote import renovador as rv  # noqa: E402
from test_renovador import _EXEC, _P10_OK, ApiFalsa, Base, ProcessoFalso  # noqa: E402

_RENOVAR = {"acao": "renovar", "execucao_id": _EXEC, "prazo_s": 480}


def _sem_espaco() -> OSError:
    return OSError(errno.ENOSPC, "No space left on device")


class FalhaNaFase:
    """Envolve ``gravar_atual``: falha (ENOSPC) só nas fases pedidas, conta as tentativas."""

    def __init__(self, renovador, fases):
        self._original = renovador.gravar_atual
        self.fases = set(fases)
        self.tentativas: list[str] = []
        renovador.gravar_atual = self

    def __call__(self, dados):
        fase = dados.get("fase")
        self.tentativas.append(fase)
        if fase in self.fases:
            raise _sem_espaco()
        return self._original(dados)


class ArquivoQueEnche:
    """Arquivo de log que aceita ``limite`` escritas e depois falha com ENOSPC."""

    def __init__(self, limite: int):
        self.limite = limite
        self.escritas = 0
        self.fechado = False

    def write(self, texto):
        if self.escritas >= self.limite:
            raise _sem_espaco()
        self.escritas += 1
        return len(texto)

    def flush(self):
        if self.escritas >= self.limite:
            raise _sem_espaco()

    def close(self):
        self.fechado = True


class DefeitoC1Test(Base):
    def test_falha_ao_gravar_em_execucao_nao_abandona_a_prova(self):
        """O caso exato da revisão: Popen ok, gravação de `em_execucao` falha."""
        api = ApiFalsa(sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK, 0)
        r = self.renovador(api, proc)
        falha = FalhaNaFase(r, {"em_execucao"})
        estado = r.ciclo()  # antes: OSError escapava daqui
        self.assertEqual(estado, "concluida")
        self.assertIn("em_execucao", falha.tentativas)
        self.assertEqual(len(self.iniciados), 1)
        corpo = api.conclusao()
        self.assertEqual(corpo["estado"], "concluida")
        self.assertEqual(corpo["modulos"]["academico"]["publicacao"], "ok")
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertIsNone(r._filho)
        self.assertIn("falha_gravacao atual.json fase=em_execucao falha=OSError/ENOSPC", self.saida.getvalue())
        # O ciclo seguinte está livre para pedir trabalho (antes: "aguardando prova anterior").
        api._sondar = {"acao": "nenhuma"}
        self.assertEqual(r.ciclo(), "nenhuma")

    def test_leitor_drena_o_pipe_mesmo_com_gravacao_falhando(self):
        """Prova com saída longa: sem leitor o pipe encheria. Todas as linhas chegam ao resultado."""
        longa = _P10_OK[:15] + [f"filtro estrutura captura={i} caixa=(1,1)-(2,2)" for i in range(5000)] + _P10_OK[15:]
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(longa, 0))
        FalhaNaFase(r, {"em_execucao"})
        self.assertEqual(r.ciclo(), "concluida")
        self.assertEqual(api.conclusao()["estado"], "concluida")

    def test_reinicio_depois_da_falha_reconcilia_sem_reexecutar(self):
        """Processo morre entre a falha e o fim: o atual.json `iniciando` reconcilia no boot."""
        (self.dir / "atual.json").write_text(json.dumps(
            {"execucao_id": _EXEC, "pid": None, "inicio": "2026-12-17T12:00:00Z", "fase": "iniciando"}),
            encoding="utf-8")
        api = ApiFalsa(sondar=_RENOVAR)
        # Prova anterior ainda viva (trava ocupada): espera, sem relatar e sem rodar.
        ocupado = self.renovador(api, ProcessoFalso(_P10_OK), livre=False)
        self.assertEqual(ocupado.ciclo(), "pendente")
        self.assertEqual(api.chamadas, [])
        # Trava livre: `interrompida` uma vez; a reentrega do mesmo id é ignorada.
        livre = self.renovador(api, ProcessoFalso(_P10_OK))
        livre.registrar_executada(_EXEC)
        self.assertEqual(livre.ciclo(), "reentrega")
        self.assertEqual(api.chamadas[0], ("interrompida", _EXEC, "reinicio_executor"))
        self.assertEqual(self.iniciados, [])


class AntesDaProvaTest(Base):
    def test_sem_registro_de_inicio_a_prova_nao_roda_e_o_relato_sai(self):
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        FalhaNaFase(r, {"iniciando", "concluindo"})
        self.assertEqual(r.ciclo(), "falhou")
        self.assertEqual(self.iniciados, [])
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["login"], corpo["erro"]), ("falhou", "nao_executado", "saida_inesperada"))
        self.assertFalse(corpo["credenciais_enviadas"])
        self.assertIn("falha_gravacao antes_da_prova falha=OSError/ENOSPC; prova nao iniciada", self.saida.getvalue())

    def test_reentrega_depois_da_falha_nao_roda_mesmo_sem_registro_em_disco(self):
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        falha = FalhaNaFase(r, {"iniciando", "concluindo"})
        r.ciclo()
        falha.fases.clear()  # disco volta; a API reentrega o mesmo id
        self.assertEqual(r.ciclo(), "reentrega")
        self.assertEqual(self.iniciados, [])
        self.assertEqual(len([c for c in api.chamadas if c[0] == "concluir"]), 1)

    def test_falha_ao_registrar_executada_tambem_nao_roda(self):
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        with patch.object(r, "registrar_executada", side_effect=_sem_espaco()):
            self.assertEqual(r.ciclo(), "falhou")
        self.assertEqual(self.iniciados, [])
        self.assertFalse((self.dir / "atual.json").exists())


class LogDaProvaTest(Base):
    def test_log_que_nao_abre_nao_derruba_a_execucao(self):
        (self.dir / f"{_EXEC}.log").mkdir()  # abrir um diretório para escrita falha com OSError
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.ciclo(), "concluida")
        self.assertIn("falha_gravacao log_da_prova operacao=abrir", self.saida.getvalue())

    def test_disco_enche_no_meio_do_log(self):
        arquivo = ArquivoQueEnche(limite=5)
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        with patch.object(rv, "open", create=True, side_effect=lambda *a, **k: arquivo):
            self.assertEqual(r.ciclo(), "concluida")
        self.assertTrue(arquivo.fechado)
        self.assertEqual(api.conclusao()["estado"], "concluida")
        self.assertEqual(self.saida.getvalue().count("falha_gravacao log_da_prova operacao=escrever"), 1)


class ConclusaoSemDiscoTest(Base):
    def test_conclusao_fica_na_memoria_e_e_reenviada_sem_reexecutar(self):
        api = ApiFalsa(sondar=_RENOVAR, concluir="tentar")
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        FalhaNaFase(r, {"concluindo"})
        r.ciclo()
        self.assertIsNotNone(r._conclusao_em_memoria)
        self.assertEqual(r.ciclo(), "pendente")  # API ainda fora: nada de sondar
        self.assertNotIn("sondar", api.nomes()[1:])
        api._concluir = "ok"
        api._sondar = {"acao": "nenhuma"}
        self.assertEqual(r.ciclo(), "nenhuma")
        conclusoes = [c[2] for c in api.chamadas if c[0] == "concluir"]
        self.assertEqual(len(conclusoes), 3)
        self.assertTrue(all(c == conclusoes[0] for c in conclusoes))
        self.assertEqual(len(self.iniciados), 1)
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertNotIn("interrompida", api.nomes())

    def test_remocao_do_atual_falhando_nao_reexecuta(self):
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        with patch.object(Path, "unlink", side_effect=PermissionError(errno.EACCES, "negado")):
            r.ciclo()
        self.assertTrue((self.dir / "atual.json").exists())
        self.assertIn("falha_gravacao atual.json operacao=remover", self.saida.getvalue())
        api._interrompida = "recusada"  # a API já encerrou: 409
        api._sondar = {"acao": "nenhuma"}
        r.ciclo()
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertEqual(len(self.iniciados), 1)


class SupervisaoTest(Base):
    def test_excecao_na_supervisao_encerra_o_filho_e_relata(self):
        class ApiQuebrada(ApiFalsa):
            def progresso(self, execucao_id, etapa):
                if etapa != "preparacao":
                    raise RuntimeError("bug inesperado")
                return super().progresso(execucao_id, etapa)

        api = ApiQuebrada(sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK[:10], travar=True)  # prova viva, já com credencial enviada
        r = self.renovador(api, proc, heartbeat_s=0.0, espera_sigint_s=0.1, espera_sigterm_s=0.1,
                           espera_sigkill_s=0.1)
        estado = r.ciclo()
        self.assertTrue(proc.sinais)  # o filho não ficou órfão
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(r._filho)
        corpo = api.conclusao()
        self.assertEqual((estado, corpo["estado"], corpo["erro"]), ("incerta", "incerta", "saida_inesperada"))
        self.assertTrue(corpo["credenciais_enviadas"])
        self.assertIn("falha_supervisao falha=RuntimeError", self.saida.getvalue())

    def test_excecao_antes_das_credenciais_vira_falhou(self):
        class ApiQuebrada(ApiFalsa):
            def progresso(self, execucao_id, etapa):
                if etapa != "preparacao":
                    raise RuntimeError("bug inesperado")
                return super().progresso(execucao_id, etapa)

        api = ApiQuebrada(sondar=_RENOVAR)
        proc = ProcessoFalso(_P10_OK[:4], travar=True)
        r = self.renovador(api, proc, heartbeat_s=0.0, espera_sigint_s=0.1, espera_sigterm_s=0.1,
                           espera_sigkill_s=0.1)
        self.assertEqual(r.ciclo(), "falhou")
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("falhou", "saida_inesperada"))
        self.assertFalse(corpo["credenciais_enviadas"])

    def test_laco_encerra_prova_sem_supervisao(self):
        api = ApiFalsa()
        r = self.renovador(api, None)
        orfa = ProcessoFalso([], travar=True)

        def ciclo_quebrado():
            r._filho = orfa
            r.parar.set()
            raise RuntimeError("ciclo")

        r.ciclo = ciclo_quebrado
        self.assertEqual(r.rodar(intervalo=0.0), 0)
        self.assertTrue(orfa.sinais)
        self.assertIsNone(r._filho)
        self.assertIn("prova sem supervisao encerrada", self.saida.getvalue())

    def test_trava_e_prazos_nao_mudaram(self):
        self.assertEqual((rv.PRAZO_PROVA_S, rv.MARGEM_PRAZO_S), (480, 30))
        self.assertEqual((rv.ESPERA_SIGINT_S, rv.ESPERA_SIGTERM_S, rv.ESPERA_SIGKILL_S), (8.0, 4.0, 2.0))
        self.assertEqual(rv.HEARTBEAT_S, 20.0)

    def test_nenhuma_thread_de_leitura_sobra(self):
        api = ApiFalsa(sondar=_RENOVAR)
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        FalhaNaFase(r, {"em_execucao"})
        r.ciclo()
        for t in threading.enumerate():
            if t.name == "renovador-saida":
                t.join(timeout=2.0)
        self.assertFalse([t for t in threading.enumerate() if t.name == "renovador-saida" and t.is_alive()])


if __name__ == "__main__":
    unittest.main()
