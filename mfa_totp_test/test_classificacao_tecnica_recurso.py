"""Classificação técnica das paradas do recurso depois do login local concluído (26/12/2026).

Defeito reproduzido: com o #125, uma reconexão que falha depois do login Microsoft local (senha e
TOTP locais enviados e aceitos) vira ``login_falhou`` com ``credencial_na_etapa=sim``. A API trata
isso como "autenticação em aberto" e nega também a reavaliação da abertura seguinte: o bloqueio passa
do dia. A desconexão do Windows App não é autenticação recusada nem incerta.

Linhas de base: o log real de 25/12 (``fixtures/renovador_logs/rn-97450b26.txt``) até a etapa do
recurso, seguido das paradas que o código do #125 imprime.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from canvas_remote import renovador as rv

_LOG = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "renovador_logs" / "rn-97450b26.txt"


def _base() -> list[str]:
    """Linhas reais de 25/12 até ``observado recurso=indefinida`` (antes do Traceback)."""
    linhas = []
    for linha in _LOG.read_text(encoding="utf-8").splitlines():
        if linha.startswith("termino_execucao") or linha.startswith("Traceback"):
            break
        linhas.append(linha)
    assert any("observado retorno ao windows app" in l for l in linhas)
    return linhas


def _fim(*paradas: str) -> list[str]:
    return [*paradas, "termino_execucao 2026-12-25T10:31:21"]


DESCONECTADO_PERSISTENTE = _fim("t=48.0s observado desconectado canvas=existente", "t=49.0s acao reconectar unica",
                                "t=60.0s parado desconectado persistente apos reconectar")
DESCONECTADO_SEM_BOTAO = _fim("t=40.0s parado desconectado reconectar nao localizado")
CANVAS = _fim("t=70.0s parado canvas nao ficou pronto existente decorrido=30s local=desconectada")
VM = _fim("t=170.0s parado tempo esgotado inicializando_vm decorrido=140s")
CONECTANDO = _fim("t=170.0s parado tempo esgotado conectando decorrido=140s")
WINDOWS_APP = _fim("t=70.0s parado windows_app estado=dialogo:outro canvas=existente")


def _resultado(linhas, *, ligado: bool, oferta: bool = False, rc: int = 1):
    env = {rv.CLASSIFICACAO_TECNICA_ENV: "1"} if ligado else {}
    with mock.patch.dict(os.environ, env, clear=False):
        if not ligado:
            os.environ.pop(rv.CLASSIFICACAO_TECNICA_ENV, None)
        return rv.resultado_da_prova(linhas, rc, oferta_tecnica=oferta)


class DefeitoReproduzidoTest(unittest.TestCase):
    """Comportamento do #125 com a opção desligada (igual ao código implantado)."""

    def test_desconexao_apos_login_local_vira_falha_de_login(self):
        r = _resultado(_base() + DESCONECTADO_PERSISTENTE, ligado=False)
        self.assertEqual((r.estado, r.erro), ("falhou", "login_falhou"))
        self.assertEqual(r.evidencia, {"credencial_na_etapa": "sim", "etapa": "login_local"})
        # login_falhou está em ERROS_LOGIN da API: com credencial na etapa, autenticação em aberto.

    def test_sem_botao_reconectar_tambem(self):
        r = _resultado(_base() + DESCONECTADO_SEM_BOTAO, ligado=False)
        self.assertEqual(r.erro, "login_falhou")


class ClassificacaoLigadaTest(unittest.TestCase):
    def test_desconexao_antes_da_senha_do_recurso_vira_canvas_indisponivel(self):
        for linhas in (DESCONECTADO_PERSISTENTE, DESCONECTADO_SEM_BOTAO):
            r = _resultado(_base() + linhas, ligado=True)
            self.assertEqual((r.estado, r.erro), ("falhou", "canvas_indisponivel"))
            # A evidência do contrato atual não muda: a credencial local está na etapa.
            self.assertEqual(r.evidencia, {"credencial_na_etapa": "sim", "etapa": "login_local"})
            self.assertTrue(r.credenciais_enviadas)

    def test_canvas_vm_e_conectando_mantem_o_erro(self):
        self.assertEqual(_resultado(_base() + CANVAS, ligado=True).erro, "canvas_indisponivel")
        self.assertEqual(_resultado(_base() + VM, ligado=True).erro, "prazo_excedido")
        self.assertEqual(_resultado(_base() + CONECTANDO, ligado=True).erro, "prazo_excedido")

    def test_windows_app_desconhecido_continua_tela_desconhecida(self):
        # Diálogo não reconhecido pode ser de autenticação: fica como está (bloqueia).
        r = _resultado(_base() + WINDOWS_APP, ligado=True, oferta=True)
        self.assertEqual(r.erro, "tela_desconhecida")
        self.assertNotIn("falha_tecnica", r.evidencia)

    def test_evidencia_nova_so_com_oferta_da_api(self):
        sem = _resultado(_base() + DESCONECTADO_PERSISTENTE, ligado=True, oferta=False)
        self.assertEqual(set(sem.evidencia), {"credencial_na_etapa", "etapa"})
        casos = {"desconectado": DESCONECTADO_PERSISTENTE, "canvas_indisponivel": CANVAS,
                 "vm_inicializando": VM, "conectando": CONECTANDO}
        for tipo, linhas in casos.items():
            r = _resultado(_base() + linhas, ligado=True, oferta=True)
            self.assertEqual(r.evidencia["autenticacao_local"], "concluida", tipo)
            self.assertEqual(r.evidencia["falha_tecnica"], tipo)
            self.assertEqual(r.evidencia["credencial_na_etapa"], "sim")

    def test_oferta_sem_a_opcao_do_executor_nao_muda_nada(self):
        r = _resultado(_base() + DESCONECTADO_PERSISTENTE, ligado=False, oferta=True)
        self.assertEqual(r.erro, "login_falhou")
        self.assertEqual(set(r.evidencia), {"credencial_na_etapa", "etapa"})


class ProtecoesPreservadasTest(unittest.TestCase):
    """Autenticação recusada ou incerta continua exatamente como antes."""

    def _igual_desligado(self, linhas):
        a = _resultado(linhas, ligado=False, oferta=True)
        b = _resultado(linhas, ligado=True, oferta=True)
        self.assertEqual((a.estado, a.erro, a.evidencia), (b.estado, b.erro, b.evidencia))
        return b

    def test_intencao_de_senha_do_recurso_antes_da_parada(self):
        linhas = _base() + ["t=40.0s intencao credencial senha recurso"] + DESCONECTADO_PERSISTENTE
        self.assertEqual(self._igual_desligado(linhas).erro, "login_falhou")

    def test_senha_do_recurso_enviada(self):
        linhas = _base() + ["t=40.0s intencao credencial senha recurso", "t=40.1s acao senha senha do recurso"]
        linhas += DESCONECTADO_PERSISTENTE
        self.assertEqual(self._igual_desligado(linhas).erro, "login_falhou")

    def test_totp_local_sem_linha_de_envio_e_incerto(self):
        base = [l for l in _base() if "acao totp" not in l]
        self.assertEqual(self._igual_desligado(base + DESCONECTADO_PERSISTENTE).erro, "login_falhou")

    def test_sem_retorno_ao_windows_app(self):
        base = [l for l in _base() if "retorno ao windows app" not in l]
        self.assertEqual(self._igual_desligado(base + DESCONECTADO_PERSISTENTE).erro, "login_falhou")

    def test_credencial_depois_do_retorno(self):
        base = _base()
        i = next(i for i, l in enumerate(base) if "retorno ao windows app" in l)
        linhas = base[: i + 1] + ["t=29.0s intencao credencial totp local", "t=29.1s acao totp codigo"]
        linhas += base[i + 1 :] + DESCONECTADO_PERSISTENTE
        self.assertEqual(self._igual_desligado(linhas).erro, "login_falhou")

    def test_parada_no_login_remoto(self):
        linhas = _base() + ["t=50.0s observado remoto estado=entrar_office", "t=60.0s parado desconectado"]
        linhas += ["termino_execucao x"]
        self.assertEqual(self._igual_desligado(linhas).erro, "login_falhou")

    def test_progresso_remoto_sem_leitura_do_edge(self):
        """A API já recebeu ``login_remoto``: o relato não pode dizer que parou antes do recurso."""
        for linha in ("t=47.0s inicio captura canvas", "t=47.0s canvas remoto ja visivel; conexao do recurso nao repetida"):
            with self.subTest(linha):
                self.assertEqual(rv.etapa_da_linha(linha), "login_remoto")
                self._igual_desligado(_base() + [linha] + _fim("desconectado persistente apos reconectar"))

    def test_recusas_continuam_recusas(self):
        for frase, erro in (("credencial rejeitada", "credencial_rejeitada"), ("conta bloqueada", "conta_bloqueada"),
                            ("tela antiga de mfa", "mfa_herdado_ou_ambiguo")):
            r = self._igual_desligado(_base() + _fim(f"t=40.0s parado {frase}"))
            self.assertEqual(r.erro, erro)

    def test_prova_incompleta(self):
        linhas = _base() + ["t=60.0s parado desconectado persistente apos reconectar"]  # sem termino
        r = self._igual_desligado(linhas)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "sim")

    def test_prazo_duro_continua_incerto(self):
        env = {rv.CLASSIFICACAO_TECNICA_ENV: "1"}
        with mock.patch.dict(os.environ, env):
            r = rv.resultado_da_prova(_base() + VM, None, prazo_excedido=True, oferta_tecnica=True)
        self.assertEqual((r.estado, r.erro), ("incerta", "prazo_excedido"))
        self.assertNotIn("falha_tecnica", r.evidencia)

    def test_sem_parada(self):
        r = self._igual_desligado(_base() + ["termino_execucao x"])
        self.assertNotIn("falha_tecnica", r.evidencia)

    def test_corpo_compativel_remove_os_campos_novos(self):
        r = _resultado(_base() + VM, ligado=True, oferta=True)
        self.assertNotIn("evidencia", rv.corpo_compativel(r.corpo()))


if __name__ == "__main__":
    unittest.main()


_COMPOSE = __import__("pathlib").Path(__file__).resolve().parents[1] / "linux" / "executor" / "compose.yml"


@unittest.skipUnless(_COMPOSE.exists(), "compose.yml fora desta copia (imagem)")
class ComposeTest(unittest.TestCase):
    def test_opcao_encaminhada_vazia_por_padrao(self):
        texto = _COMPOSE.read_text(encoding="utf-8")
        self.assertIn("      SIAA_RENOVACAO_CLASSIFICACAO_TECNICA: ${SIAA_RENOVACAO_CLASSIFICACAO_TECNICA:-}\n",
                      texto.replace("\r\n", "\n"))
