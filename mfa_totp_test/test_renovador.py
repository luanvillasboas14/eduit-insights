"""Renovador do executor. Puro: sem cv2, navegador ou rede (subprocesso e HTTP simulados).

Rodar da raiz do worktree: python -m unittest mfa_totp_test.test_renovador
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

_AQUI = Path(__file__).resolve().parent
for _p in (str(_AQUI), str(_AQUI.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from canvas_remote import renovador as rv  # noqa: E402
from canvas_remote.prova_sessao import _URL_PRODUCAO_PUBLICACAO  # noqa: E402

_TOKEN = "token-ficticio-renovador-0123456789"
_EXEC = "rn-0a1b2c3d4e5f"
_EXECUTOR = "f" * 32

# Saída real (formato) de uma prova p10 bem-sucedida, sem valores.
_P10_OK = [
    "t=0.0s abrindo chrome dedicado",
    "t=2.1s chrome iniciado",
    "t=2.1s login remoto",
    "inicio_execucao 2026-11-16T14:15:03",
    "2026-11-16T14:15:04 t=0.5s link direto aberto",
    "2026-11-16T14:15:10 t=6.0s acao preencher senha do cofre",
    "2026-11-16T14:15:12 t=8.0s acao clicar entrar no recurso",
    "2026-11-16T14:15:20 t=16.0s inicio captura canvas",
    "2026-11-16T14:15:30 t=26.0s acao clicar entrar com office365",
    "2026-11-16T14:15:40 t=36.0s acao senha senha do cofre",
    "2026-11-16T14:16:00 t=56.0s acao totp codigo do cofre",
    "2026-11-16T14:16:30 t=86.0s concluido siaa autenticado acoes 7",
    "termino_execucao 2026-11-16T14:16:31",
    "t=94.0s login concluido",
    "t=94.0s coleta e consultas",
    "confirmacao modulo=academico formulario=sim aba=academico destaque=academico corpo=academico",
    "academico coleta 58.3s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
    "academico consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4",
    "confirmacao modulo=financeiro formulario=sim aba=financeiro destaque=financeiro corpo=financeiro",
    "financeiro coleta 51.8s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
    "financeiro consulta buscar_financeiro_aluno http=200 login=nao vencidos=0 a_vencer=0 pagos=30",
    "intervencao_externa nenhuma",
    "validacao",
    "  academico | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
    "  financeiro | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
    "  academico consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4",
    "  financeiro consulta buscar_financeiro_aluno http=200 login=nao vencidos=0 a_vencer=0 pagos=30",
    "publicacao academico ok http=200",
    "publicacao financeiro ok http=200 vinculo=sonda_da_publicacao",
    "t=275.7s coleta concluida",
]


def _com_publicacao(linhas, financeiro: str):
    return [
        financeiro if l.startswith("publicacao financeiro") else l
        for l in linhas
    ]


def _login_parado(motivo: str, *, credenciais: bool = True) -> list[str]:
    linhas = [
        "t=0.0s chrome ja_ativo",
        "t=0.1s login remoto",
        "2026-11-16T14:15:20 t=16.0s inicio captura canvas",
    ]
    if credenciais:
        linhas.append("2026-11-16T14:15:40 t=36.0s acao senha senha do cofre")
    linhas += [
        f"2026-11-16T14:16:30 t=86.0s parado {motivo} acoes 3",
        "t=90.0s parado login nao concluido",
    ]
    return linhas


class ApiFalsa:
    def __init__(self, *, sondar=None, disponivel=True, concluir="ok", interrompida="ok"):
        self.chamadas: list[tuple] = []
        self._sondar = sondar or {"acao": "nenhuma"}
        self.disponivel = disponivel
        self._concluir = concluir
        self._interrompida = interrompida

    def sondar(self, executor_id, trava_livre):
        self.chamadas.append(("sondar", executor_id, trava_livre))
        if not self.disponivel:
            return None
        if not trava_livre:
            return {"acao": "nenhuma"}
        return self._sondar

    def progresso(self, execucao_id, etapa):
        self.chamadas.append(("progresso", execucao_id, etapa))
        return self.disponivel

    def concluir(self, execucao_id, corpo):
        self.chamadas.append(("concluir", execucao_id, corpo))
        return self._concluir if self.disponivel else "tentar"

    def interrompida(self, execucao_id, motivo):
        self.chamadas.append(("interrompida", execucao_id, motivo))
        return self._interrompida if self.disponivel else "tentar"

    def nomes(self):
        return [c[0] for c in self.chamadas]

    def conclusao(self):
        corpos = [c[2] for c in self.chamadas if c[0] == "concluir"]
        return corpos[-1] if corpos else None

    def etapas(self):
        return [c[2] for c in self.chamadas if c[0] == "progresso"]


class ProcessoFalso:
    """Imita Popen: entrega as linhas e sai com rc; com `travar`, só sai quando sinalizado."""

    pid = 4242

    def __init__(self, linhas, rc=0, travar=False):
        self._linhas = list(linhas)
        self._rc = rc
        self._travar = travar
        self._fim = threading.Event()
        self.sinais: list[str] = []
        self.returncode = None
        if not travar:
            self._fim.set()

    @property
    def stdout(self):
        for linha in self._linhas:
            yield linha + "\n"
        self._fim.wait()

    def poll(self):
        if self._fim.is_set():
            if self.returncode is None:
                self.returncode = self._rc
            return self.returncode
        return None

    def wait(self, timeout=None):
        if not self._fim.wait(timeout):
            raise subprocess.TimeoutExpired("prova", timeout)
        return self.poll()

    def _morrer(self, nome, rc):
        self.sinais.append(nome)
        self._rc = rc
        self._fim.set()

    def send_signal(self, _sinal):
        self._morrer("SIGINT", -2)

    def terminate(self):
        self._morrer("SIGTERM", -15)

    def kill(self):
        self._morrer("SIGKILL", -9)


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.dir = Path(pasta.name) / "renovacao"
        self.dir.mkdir()
        self.iniciados: list[tuple] = []
        self.saida = io.StringIO()
        ctx = redirect_stdout(self.saida)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def renovador(self, api, processo=None, *, livre=True, **extra):
        def iniciar(argv, env):
            self.iniciados.append((argv, env))
            return processo

        dep = rv.Dependencias(
            api=api,
            diretorio=self.dir,
            executor_id=_EXECUTOR,
            trava_livre=lambda: livre,
            iniciar=iniciar,
            env_base={"PATH": "/usr/bin", "SIAA_SESSION_PUBLISH": "0", "SIAA_RENOVACAO": "1"},
            **extra,
        )
        return rv.Renovador(dep)


class SondagemTest(Base):
    def test_sem_renovar_nao_roda(self):
        api = ApiFalsa()
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        self.assertEqual(r.ciclo(), "nenhuma")
        self.assertEqual(self.iniciados, [])
        self.assertEqual(api.nomes(), ["sondar"])
        self.assertFalse((self.dir / "atual.json").exists())

    def test_trava_ocupada_sonda_com_trava_livre_false_e_nao_roda(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC, "prazo_s": 480})
        r = self.renovador(api, ProcessoFalso(_P10_OK), livre=False)
        r.ciclo()
        self.assertEqual(api.chamadas[0], ("sondar", _EXECUTOR, False))
        self.assertNotIn(("sondar", _EXECUTOR, True), api.chamadas)
        self.assertEqual(self.iniciados, [])

    def test_atribuicao_indevida_com_trava_ocupada_e_ignorada(self):
        class ApiTeimosa(ApiFalsa):
            def sondar(self, executor_id, trava_livre):
                self.chamadas.append(("sondar", executor_id, trava_livre))
                return {"acao": "renovar", "execucao_id": _EXEC}

        api = ApiTeimosa()
        r = self.renovador(api, ProcessoFalso(_P10_OK), livre=False)
        self.assertEqual(r.ciclo(), "ignorado")
        self.assertEqual(self.iniciados, [])

    def test_api_fora_nao_pega_trabalho(self):
        api = ApiFalsa(disponivel=False, sondar={"acao": "renovar", "execucao_id": _EXEC})
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        self.assertEqual(r.ciclo(), "api_indisponivel")
        self.assertEqual(self.iniciados, [])


class ExecucaoTest(Base):
    def _rodar(self, linhas, rc, **extra):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC, "prazo_s": 480})
        proc = ProcessoFalso(linhas, rc, travar=extra.pop("travar", False))
        r = self.renovador(api, proc, **extra)
        r.ciclo()
        return api, proc

    def test_execucao_ok_conclui_com_publicacao_e_sessao_distintas(self):
        api, _ = self._rodar(_P10_OK, 0)
        corpo = api.conclusao()
        self.assertEqual(corpo["estado"], "concluida")
        self.assertIsNone(corpo["erro"])
        self.assertEqual(corpo["login"], "ok")
        self.assertTrue(corpo["credenciais_enviadas"])
        aca, fin = corpo["modulos"]["academico"], corpo["modulos"]["financeiro"]
        self.assertEqual((aca["coleta"], aca["http"], aca["publicacao"], aca["sessao_validada"]), ("ok", 200, "ok", True))
        self.assertEqual(aca["vinculo"], "publicacao")
        self.assertEqual((fin["publicacao"], fin["vinculo"], fin["sessao_validada"]), ("ok", "sonda_da_publicacao", True))
        self.assertEqual(set(corpo), {"estado", "login", "modulos", "erro", "credenciais_enviadas", "duracao_ms",
                                      "evidencia"})
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertTrue((self.dir / f"{_EXEC}.log").exists())

    def test_etapas_monotonicas_do_enum(self):
        api, _ = self._rodar(_P10_OK, 0)
        etapas = api.etapas()
        self.assertTrue(set(etapas) <= set(rv.ETAPAS))
        for anterior, seguinte in zip(etapas, etapas[1:]):
            self.assertTrue(rv.etapa_avanca(anterior, seguinte), (anterior, seguinte))
        for e in ("preparacao", "navegador", "login_local", "login_remoto", "credenciais_enviadas",
                  "autenticado", "coleta_academico", "coleta_financeiro", "publicacao", "finalizando"):
            self.assertIn(e, etapas)

    def test_publicacao_incerta_vira_incerta(self):
        linhas = _com_publicacao(_P10_OK, "publicacao financeiro incerto http=200 motivo=leitura_http_inesperado leitura_http=500 sonda_api=disponivel")
        api, _ = self._rodar(linhas, 1)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("incerta", "publicacao_incerta"))
        self.assertEqual(corpo["modulos"]["financeiro"]["publicacao"], "incerto")
        self.assertEqual(corpo["modulos"]["academico"]["publicacao"], "ok")
        self.assertTrue(corpo["modulos"]["financeiro"]["sessao_validada"])

    def test_publicacao_falha_tambem_vira_incerta(self):
        for status, esperado in (("falha", "nao_publicada"), ("divergente", "divergente"), ("incompativel", "incompativel")):
            r = rv.resultado_da_prova(_com_publicacao(_P10_OK, f"publicacao financeiro {status} http=-"), 1)
            self.assertEqual((r.estado, r.erro), ("incerta", "publicacao_incerta"), status)
            self.assertEqual(r.modulos["financeiro"]["publicacao"], esperado)

    def test_vinculo_da_linha_de_publicacao(self):
        casos = {
            "publicacao financeiro divergente http=200 motivo=substituida_por_outra_escrita": ("divergente", "substituida"),
            "publicacao financeiro incerto http=200 motivo=vinculo_indeterminado leitura_http=200 sonda_api=disponivel": ("incerto", "indeterminado"),
            "publicacao financeiro incerto http=200 motivo=leitura_falha_transporte leitura_http=- sonda_api=-": ("incerto", None),
        }
        for linha, (pub, vinculo) in casos.items():
            r = rv.resultado_da_prova(_com_publicacao(_P10_OK, linha), 1)
            self.assertEqual((r.modulos["financeiro"]["publicacao"], r.modulos["financeiro"]["vinculo"]), (pub, vinculo))
            self.assertEqual(r.estado, "incerta")

    def test_linha_de_publicacao_ausente_apos_validacao_e_incerta(self):
        linhas = [l for l in _P10_OK if not l.startswith("publicacao financeiro")]
        r = rv.resultado_da_prova(linhas, -9)
        self.assertEqual((r.estado, r.erro), ("incerta", "publicacao_incerta"))
        self.assertEqual(r.modulos["financeiro"]["publicacao"], "incerto")

    def test_paradas_de_intervencao_falham_com_erro_certo(self):
        casos = {
            "conta divergente": "conta_divergente",
            "outro endereco confirmado": "conta_divergente",
            "tela antiga de inserir codigo": "mfa_herdado_ou_ambiguo",
            "tela antiga de mfa aprovar_solicitacao": "mfa_herdado_ou_ambiguo",
            "estado ambiguo": "mfa_herdado_ou_ambiguo",
            # Classes finas do contrato #43 (antes: autenticacao_recusada / politica_inesperada /
            # login_falhou).
            "solicitacao negada": "solicitacao_negada",
            "credencial rejeitada": "credencial_rejeitada",
            "erro de codigo": "codigo_rejeitado",
            "conta bloqueada": "conta_bloqueada",
            "desafio expirado": "desafio_expirado",
            "transacao expirada apos credencial": "desafio_expirado",
            "transacao de autenticacao invalida": "transacao_invalida",
            "recusa sem contexto": "autenticacao_recusada",
            "aprovacao obrigatoria": "politica_inesperada",
            "estado nao suportado": "tela_desconhecida",
            "tempo esgotado": "prazo_excedido",
        }
        for motivo, erro in casos.items():
            r = rv.resultado_da_prova(_login_parado(motivo), 1)
            self.assertEqual((r.estado, r.erro, r.login), ("falhou", erro, "falhou"), motivo)
            self.assertTrue(r.credenciais_enviadas)
            self.assertEqual(r.modulos["academico"]["coleta"], "nao_executada")
            self.assertIsNone(r.modulos["academico"]["sessao_validada"])

    def test_mfa_herdado_pelo_sinal_da_senha_nao_repetida(self):
        linhas = _login_parado("alvo nao localizado", credenciais=False)
        linhas.insert(2, "2026-11-16T14:15:21 t=17.0s senha desta sessao nao sera repetida")
        r = rv.resultado_da_prova(linhas, 1)
        self.assertEqual((r.estado, r.erro), ("falhou", "mfa_herdado_ou_ambiguo"))

    def test_conta_divergente_pela_execucao(self):
        api, _ = self._rodar(_login_parado("conta divergente"), 1)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("falhou", "conta_divergente"))

    def test_prova_ja_ativa_cancelada(self):
        api, _ = self._rodar(["t=0.0s parado prova ja ativa"], 1)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("cancelada", "prova_ja_ativa"))
        self.assertFalse(corpo["credenciais_enviadas"])
        self.assertEqual(corpo["login"], "nao_executado")

    def test_preparacao_disponibilidade_navegador(self):
        r = rv.resultado_da_prova(["t=0.0s parado cofre totp ausente"], 1)
        self.assertEqual((r.estado, r.erro), ("falhou", "preparacao_recusada"))
        r = rv.resultado_da_prova(["t=0.0s parado pausa controlada"], 1)
        self.assertEqual((r.estado, r.erro), ("cancelada", "disponibilidade_bloqueia"))
        r = rv.resultado_da_prova(["t=0.0s abrindo chrome dedicado", "t=9.0s parado cdp indisponivel"], 1)
        self.assertEqual((r.estado, r.erro), ("falhou", "navegador_falhou"))

    def test_coleta_falhou_depois_do_login(self):
        linhas = _P10_OK[:18] + [
            "etapa_interrompida financeiro_rede RuntimeError rede ausente",
            "validacao",
            "  academico | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
            "  financeiro | cookie=nao | http=- | rede_ausente | autenticado=nao",
            "publicacao academico ok http=200",
            "t=200.0s parado coleta nao concluida",
        ]
        r = rv.resultado_da_prova(linhas, 1)
        self.assertEqual((r.estado, r.erro), ("falhou", "coleta_falhou"))
        self.assertEqual(r.modulos["financeiro"]["coleta"], "falhou")
        self.assertIs(r.modulos["financeiro"]["sessao_validada"], False)
        self.assertEqual(r.modulos["financeiro"]["publicacao"], "nao_executada")
        self.assertEqual(r.modulos["academico"]["publicacao"], "ok")

    def test_timeout_depois_das_credenciais_incerta(self):
        linhas = _P10_OK[:12]
        api, proc = self._rodar(linhas, 0, travar=True, prazo_total_s=0.3,
                                espera_sigint_s=0.2, espera_sigterm_s=0.2, espera_sigkill_s=0.2)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("incerta", "prazo_excedido"))
        self.assertTrue(corpo["credenciais_enviadas"])
        self.assertTrue(proc.sinais)
        self.assertEqual(sum(1 for c in api.chamadas if c[0] == "concluir"), 1)
        self.assertEqual(len(self.iniciados), 1)

    def test_timeout_antes_das_credenciais_falhou_sem_credenciais(self):
        linhas = _P10_OK[:3]
        api, proc = self._rodar(linhas, 0, travar=True, prazo_total_s=0.3,
                                espera_sigint_s=0.2, espera_sigterm_s=0.2, espera_sigkill_s=0.2)
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("falhou", "prazo_excedido"))
        self.assertFalse(corpo["credenciais_enviadas"])
        self.assertTrue(proc.sinais)

    def test_cancelada_nunca_com_credenciais(self):
        linhas = ["t=0.1s login remoto", "2026-11-16T14:15:40 t=1.0s acao senha senha do cofre", "t=2.0s parado pausa controlada"]
        r = rv.resultado_da_prova(linhas, 1)
        self.assertNotEqual(r.estado, "cancelada")


class HeartbeatEncerramentoTest(Base):
    def test_heartbeat_repete_a_etapa_enquanto_a_prova_roda(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        proc = ProcessoFalso(_P10_OK[:3], travar=True)
        r = self.renovador(api, proc, heartbeat_s=0.1, prazo_total_s=1.2,
                           espera_sigint_s=0.1, espera_sigterm_s=0.1, espera_sigkill_s=0.1)
        r.ciclo()
        self.assertGreaterEqual(api.etapas().count("login_local"), 3)
        self.assertLessEqual(rv.HEARTBEAT_S, 30)

    def test_encerramento_do_executor_deixa_execucao_aberta(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        proc = ProcessoFalso(_P10_OK[:3], travar=True)
        r = self.renovador(api, proc)
        threading.Timer(0.3, r.parar.set).start()
        self.assertEqual(r.ciclo(), "encerrado")
        self.assertTrue(proc.sinais)
        self.assertNotIn("concluir", api.nomes())
        atual = json.loads((self.dir / "atual.json").read_text(encoding="utf-8"))
        self.assertEqual((atual["execucao_id"], atual["fase"], atual["pid"]), (_EXEC, "em_execucao", 4242))

    def test_modulo_nao_importa_cv2(self):
        # Processo limpo: outras suítes no mesmo processo podem já ter carregado o cv2.
        codigo = (
            "import sys; sys.path[:0] = [%r, %r]; "
            "import canvas_remote.renovador; print('cv2' in sys.modules)"
        ) % (str(_AQUI), str(_AQUI.parent))
        saida = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, timeout=60)
        self.assertEqual(saida.returncode, 0, saida.stderr[-300:])
        self.assertEqual(saida.stdout.strip(), "False")


class AmbienteTest(Base):
    def test_env_do_filho_tem_publicacao_e_o_do_pai_nao_muda(self):
        antes = dict(os.environ)
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        r.ciclo()
        argv, env = self.iniciados[0]
        self.assertEqual(argv[1:], ["-m", "canvas_remote.prova_sessao", "480"])
        self.assertEqual(env["SIAA_SESSION_PUBLISH"], "1")
        self.assertEqual(env["SIAA_SESSION_URL"], _URL_PRODUCAO_PUBLICACAO)
        self.assertNotIn("SIAA_SESSION_TOKEN", env)
        self.assertNotIn("SIAA_RENOVACAO", env)
        self.assertEqual(dict(os.environ), antes)

    def test_ambiente_padrao_nao_altera_os_environ(self):
        with patch.dict(os.environ, {"SIAA_SESSION_PUBLISH": "0", "SIAA_SESSION_TOKEN": "x"}, clear=False):
            env = rv.ambiente_filho()
            self.assertEqual(os.environ["SIAA_SESSION_PUBLISH"], "0")
            self.assertEqual(os.environ["SIAA_SESSION_TOKEN"], "x")
        self.assertNotIn("SIAA_SESSION_TOKEN", env)

    def test_url_da_api_e_so_a_de_producao(self):
        self.assertEqual(rv.url_api(), _URL_PRODUCAO_PUBLICACAO)
        with patch("canvas_remote.prova_sessao.urls_de_publicacao_permitidas", return_value=()):
            with self.assertRaises(RuntimeError):
                rv.url_api()

    def test_desligado_sem_variavel(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SIAA_RENOVACAO", None)
            with patch.object(rv, "token_api") as token:
                self.assertEqual(rv.main([]), 0)
                token.assert_not_called()

    def test_executor_id_estavel(self):
        a = rv.id_executor(self.dir)
        b = rv.id_executor(self.dir)
        self.assertEqual(a, b)
        self.assertRegex(a, r"^[0-9a-f]{32}$")


class ReinicioTest(Base):
    def _aberta(self, **extra):
        dados = {"execucao_id": _EXEC, "pid": 999, "inicio": "2026-11-16T20:00:00Z", "fase": "em_execucao"}
        dados.update(extra)
        (self.dir / "atual.json").write_text(json.dumps(dados), encoding="utf-8")

    def test_reinicio_com_execucao_aberta_informa_interrompida_sem_reexecutar(self):
        self._aberta()
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": "rn-ffffffffff"})
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        r.ciclo()
        self.assertEqual(api.chamadas[0], ("interrompida", _EXEC, "reinicio_executor"))
        self.assertFalse((self.dir / "atual.json").exists())
        # Mesmo ciclo pode seguir para sondar; a execução antiga nunca é refeita.
        self.assertNotIn(_EXEC, [c[1] for c in api.chamadas if c[0] == "concluir"])

    def test_reinicio_sem_api_mantem_arquivo_e_nao_pega_trabalho(self):
        self._aberta()
        api = ApiFalsa(disponivel=False, sondar={"acao": "renovar", "execucao_id": "rn-ffffffffff"})
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        self.assertEqual(r.ciclo(), "pendente")
        self.assertEqual(r.ciclo(), "pendente")
        self.assertTrue((self.dir / "atual.json").exists())
        self.assertNotIn("sondar", api.nomes())
        self.assertEqual(self.iniciados, [])
        api.disponivel = True
        r.ciclo()
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertIn("sondar", api.nomes())

    def test_reinicio_espera_prova_anterior_viva(self):
        self._aberta()
        api = ApiFalsa()
        r = self.renovador(api, ProcessoFalso(_P10_OK), livre=False)
        self.assertEqual(r.ciclo(), "pendente")
        self.assertEqual(api.chamadas, [])
        self.assertTrue((self.dir / "atual.json").exists())

    def test_conclusao_nao_entregue_e_reenviada_sem_reexecutar(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        api._concluir = "tentar"
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        r.ciclo()
        self.assertTrue((self.dir / "atual.json").exists())
        api._concluir = "ok"
        api._sondar = {"acao": "nenhuma"}
        r.ciclo()
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertEqual(len(self.iniciados), 1)
        conclusoes = [c for c in api.chamadas if c[0] == "concluir"]
        self.assertEqual(len(conclusoes), 2)
        self.assertEqual(conclusoes[0][2], conclusoes[1][2])
        self.assertNotIn("interrompida", api.nomes())


class AjustesBackendTest(Base):
    def test_primeiro_progresso_logo_apos_renovar(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        self.renovador(api, ProcessoFalso(_P10_OK)).ciclo()
        self.assertEqual(api.chamadas[1], ("progresso", _EXEC, "preparacao"))

    def test_prazo_duro_e_encerramento_antes_dos_600_s_da_api(self):
        pior = rv.PRAZO_PROVA_S + rv.MARGEM_PRAZO_S + rv.ESPERA_SIGINT_S + rv.ESPERA_SIGTERM_S + rv.ESPERA_SIGKILL_S
        self.assertLessEqual(rv.PRAZO_PROVA_S + rv.MARGEM_PRAZO_S, 510)
        self.assertLess(pior + 2 * sum(rv.TIMEOUT_HTTP), 600)
        self.assertLessEqual(rv.HEARTBEAT_S, 30)

    def test_reentrega_da_mesma_atribuicao_nao_roda_duas_vezes(self):
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        r.ciclo()
        self.assertEqual(r.ciclo(), "reentrega")
        self.assertEqual(len(self.iniciados), 1)
        # Também depois de reiniciar o processo (estado persistido).
        r2 = self.renovador(api, ProcessoFalso(_P10_OK))
        self.assertEqual(r2.ciclo(), "reentrega")
        self.assertEqual(len(self.iniciados), 1)

    def _api_http(self, codigos):
        class Resposta:
            def __init__(self, codigo):
                self.status_code = codigo

            def json(self):
                return {}

        fila = list(codigos)
        return rv.ApiRenovacao(_URL_PRODUCAO_PUBLICACAO, _TOKEN, post=lambda *a, **k: Resposta(fila.pop(0)))

    def test_respostas_definitivas_e_transitorias(self):
        for codigo, esperado in ((409, "recusado"), (404, "recusado"), (400, "recusado"), (503, "tentar"),
                                 (500, "tentar"), (401, "tentar"), (200, "ok")):
            self.assertEqual(self._api_http([codigo]).concluir(_EXEC, {}), esperado, codigo)
            self.assertEqual(self._api_http([codigo]).interrompida(_EXEC, "reinicio_executor"), esperado, codigo)

    def test_503_mantem_pendente_e_409_limpa(self):
        (self.dir / "atual.json").write_text(json.dumps({"execucao_id": _EXEC, "fase": "em_execucao"}), encoding="utf-8")
        api = ApiFalsa(interrompida="tentar")
        r = self.renovador(api, None)
        self.assertEqual(r.ciclo(), "pendente")
        self.assertTrue((self.dir / "atual.json").exists())
        api._interrompida = "recusado"
        r.ciclo()
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertEqual(self.iniciados, [])

    def test_progresso_recusado_nao_interrompe_nem_repete_a_prova(self):
        class ApiEncerrada(ApiFalsa):
            def progresso(self, execucao_id, etapa):
                self.chamadas.append(("progresso", execucao_id, etapa))
                return False

        api = ApiEncerrada(sondar={"acao": "renovar", "execucao_id": _EXEC}, concluir="recusado")
        r = self.renovador(api, ProcessoFalso(_P10_OK))
        r.ciclo()
        self.assertEqual(len(self.iniciados), 1)
        self.assertEqual(api.conclusao()["estado"], "concluida")
        self.assertFalse((self.dir / "atual.json").exists())

    def test_concluida_so_com_login_ok_e_duas_publicacoes_ok(self):
        sem_fin = [l for l in _P10_OK if not l.startswith("publicacao financeiro")]
        sem_fin = [l for l in sem_fin if l != "validacao"]
        r = rv.resultado_da_prova(sem_fin, 0)
        self.assertNotEqual(r.estado, "concluida")


class ExecucaoFantasmaTest(Base):
    """A API responde 409 execucao_encerrada / 404 a um progresso no meio da execução."""

    class ApiQueEncerra(ApiFalsa):
        def __init__(self, depois_de: int, **kw):
            super().__init__(**kw)
            self.depois_de = depois_de

        def progresso(self, execucao_id, etapa):
            self.chamadas.append(("progresso", execucao_id, etapa))
            return "encerrada" if len(self.etapas()) > self.depois_de else "ok"

    def test_encerrada_antes_das_credenciais_interrompe_e_nao_reexecuta(self):
        # depois_de=1: o primeiro progresso passa; a API encerra no segundo (a prova já existe).
        # Com depois_de=0 a prova nem é criada (FantasmaAntesDeIniciarTest).
        api = self.ApiQueEncerra(1, sondar={"acao": "renovar", "execucao_id": _EXEC}, concluir="recusado")
        proc = ProcessoFalso(_P10_OK[:3], travar=True)
        r = self.renovador(api, proc, espera_sigint_s=0.2, espera_sigterm_s=0.2, espera_sigkill_s=0.2)
        self.assertEqual(r.ciclo(), "cancelada")
        self.assertTrue(proc.sinais)
        self.assertEqual(proc.sinais[0], "SIGTERM" if os.name != "posix" else "SIGINT")
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"], corpo["credenciais_enviadas"]), ("cancelada", None, False))
        self.assertNotIn("finalizando", api.etapas())
        # 409 no concluir (relato tardio recusado) é definitivo: limpa como hoje.
        self.assertFalse((self.dir / "atual.json").exists())
        # A mesma atribuição de novo não roda outra vez.
        self.assertEqual(r.ciclo(), "reentrega")
        self.assertEqual(len(self.iniciados), 1)
        self.assertNotIn("interrompida", api.nomes())

    def test_encerrada_com_concluir_nao_entregue_guarda_e_reenvia_sem_reexecutar(self):
        api = self.ApiQueEncerra(1, sondar={"acao": "renovar", "execucao_id": _EXEC}, concluir="tentar")
        proc = ProcessoFalso(_P10_OK[:3], travar=True)
        r = self.renovador(api, proc, espera_sigint_s=0.2, espera_sigterm_s=0.2, espera_sigkill_s=0.2)
        r.ciclo()
        self.assertTrue((self.dir / "atual.json").exists())
        api._concluir = "recusado"
        self.assertEqual(r.ciclo(), "reentrega")
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertEqual(len(self.iniciados), 1)

    def test_encerrada_depois_das_credenciais_deixa_a_prova_concluir(self):
        # Etapas: preparacao, navegador, login_local, credenciais_enviadas -> encerrada a partir daí.
        api = self.ApiQueEncerra(3, sondar={"acao": "renovar", "execucao_id": _EXEC}, concluir="recusado")
        proc = ProcessoFalso(_P10_OK, 0)
        r = self.renovador(api, proc)
        self.assertEqual(r.ciclo(), "concluida")
        self.assertEqual(proc.sinais, [])
        corpo = api.conclusao()
        self.assertEqual(corpo["estado"], "concluida")
        self.assertTrue(corpo["credenciais_enviadas"])
        self.assertEqual(len(self.iniciados), 1)
        self.assertIn("depois das credenciais", self.saida.getvalue())

    def test_progresso_404_ou_409_encerrada_e_outros_codigos(self):
        class Resposta:
            def __init__(self, codigo, erro):
                self.status_code = codigo
                self._erro = erro

            def json(self):
                return {"error": self._erro} if self._erro else {"ok": True}

        casos = (
            (200, None, "ok"),
            (409, "execucao_encerrada", "encerrada"),
            (404, "execucao_desconhecida", "encerrada"),
            (409, "execucao_nao_atribuida", "falha"),
            (503, "estado_ilegivel", "falha"),
            (500, None, "falha"),
        )
        for codigo, erro, esperado in casos:
            api = rv.ApiRenovacao(_URL_PRODUCAO_PUBLICACAO, _TOKEN, post=lambda *a, c=codigo, e=erro, **k: Resposta(c, e))
            self.assertEqual(api.progresso(_EXEC, "navegador"), esperado, (codigo, erro))



class _Resposta:
    def __init__(self, codigo, erro=None):
        self.status_code = codigo
        self._erro = erro

    def json(self):
        return {"error": self._erro} if self._erro else {"ok": True}


class FantasmaAntesDeIniciarTest(Base):
    """Primeiro ``progresso`` (antes do subprocesso) com a API já tendo encerrado a execução.

    Usa o ``ApiRenovacao`` REAL com um ``post`` falso: cada caso é a resposta HTTP do primeiro
    progresso; os demais POSTs (concluir/interrompida) respondem pelo parâmetro ``final``."""

    def _api(self, primeiro, final=(409, "execucao_encerrada")):
        chamadas = []

        def post(url, json=None, **_k):
            rota = url.rsplit("/", 1)[-1]
            chamadas.append((rota, json))
            if rota == "progresso" and sum(1 for r, _ in chamadas if r == "progresso") == 1:
                if isinstance(primeiro, BaseException):
                    raise primeiro
                return _Resposta(*primeiro)
            if rota == "progresso":
                return _Resposta(200)
            return _Resposta(*final)

        return rv.ApiRenovacao(_URL_PRODUCAO_PUBLICACAO, _TOKEN, post=post), chamadas

    def test_404_ou_409_encerrada_no_primeiro_progresso_nao_cria_subprocesso(self):
        for primeiro in ((404, "execucao_desconhecida"), (409, "execucao_encerrada")):
            with self.subTest(primeiro=primeiro):
                self.iniciados.clear()
                for f in self.dir.iterdir():
                    f.unlink()
                api, chamadas = self._api(primeiro)
                r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
                self.assertEqual(r.executar(_EXEC), "cancelada")
                self.assertEqual(self.iniciados, [], "subprocesso criado para execucao encerrada")
                corpo = [c for rota, c in chamadas if rota == "concluir"][-1]
                self.assertEqual((corpo["estado"], corpo["erro"], corpo["credenciais_enviadas"]),
                                 ("cancelada", None, False))
                self.assertEqual([c["etapa"] for rota, c in chamadas if rota == "progresso"], ["preparacao"])
                # concluir recusado (409) é definitivo: não sobra estado local; a id fica registrada.
                self.assertFalse((self.dir / "atual.json").exists())
                self.assertTrue(r.ja_executada(_EXEC))
                self.assertIn("prova nao iniciada", self.saida.getvalue())

    def test_timeout_503_500_e_nao_atribuida_seguem_como_hoje(self):
        import requests
        for primeiro in (requests.Timeout("lento"), ConnectionError("rede"), (503, "estado_ilegivel"),
                         (500, None), (409, "execucao_nao_atribuida")):
            with self.subTest(primeiro=repr(primeiro)):
                self.iniciados.clear()
                for f in self.dir.iterdir():
                    f.unlink()
                api, _c = self._api(primeiro, final=(200,))
                r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
                self.assertEqual(r.executar(_EXEC), "concluida")
                self.assertEqual(len(self.iniciados), 1)

    def test_concluir_nao_entregue_fica_guardado_e_reenvia_sem_criar_subprocesso(self):
        api, chamadas = self._api((404, "execucao_desconhecida"), final=(503, "estado_ilegivel"))
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.executar(_EXEC), "cancelada")
        atual = json.loads((self.dir / "atual.json").read_text(encoding="utf-8"))
        self.assertEqual((atual["fase"], atual["resultado"]["estado"]), ("concluindo", "cancelada"))
        # Reinício do renovador: reenvia a MESMA conclusão; nunca inicia a prova.
        api2, chamadas2 = self._api((200,), final=(409, "execucao_encerrada"))
        r2 = self.renovador(api2, ProcessoFalso(_P10_OK, 0))
        self.assertTrue(r2.resolver_pendente())
        self.assertEqual([rota for rota, _ in chamadas2], ["concluir"])
        self.assertFalse((self.dir / "atual.json").exists())
        self.assertEqual(self.iniciados, [])

    def test_reentrega_da_mesma_atribuicao_nao_roda(self):
        api, _c = self._api((409, "execucao_encerrada"))
        api.sondar = lambda *_a: {"acao": "renovar", "execucao_id": _EXEC}
        r = self.renovador(api, ProcessoFalso(_P10_OK, 0))
        self.assertEqual(r.ciclo(), "cancelada")
        self.assertEqual(r.ciclo(), "reentrega")
        self.assertEqual(self.iniciados, [])

    def test_encerrada_no_segundo_progresso_ainda_interrompe_antes_da_credencial(self):
        # Caminho já existente: a prova chegou a iniciar; a API encerra depois.
        api = ExecucaoFantasmaTest.ApiQueEncerra(1, sondar={"acao": "renovar", "execucao_id": _EXEC},
                                                 concluir="recusado")
        proc = ProcessoFalso(_P10_OK[:3], travar=True)
        r = self.renovador(api, proc, espera_sigint_s=0.2, espera_sigterm_s=0.2, espera_sigkill_s=0.2)
        self.assertEqual(r.ciclo(), "cancelada")
        self.assertEqual(len(self.iniciados), 1)
        self.assertTrue(proc.sinais)

class SegredoTest(Base):
    def test_cliente_http_nao_vaza_token_nem_excecao(self):
        enviados = []

        class Resposta:
            status_code = 200

            def json(self):
                return {"acao": "nenhuma"}

        def post(url, **kw):
            enviados.append((url, kw))
            if "concluir" in url:
                raise ConnectionError("detalhe secreto http://x?token=abc")
            return Resposta()

        api = rv.ApiRenovacao(_URL_PRODUCAO_PUBLICACAO, _TOKEN, post=post)
        self.assertEqual(api.sondar(_EXECUTOR, True), {"acao": "nenhuma"})
        self.assertEqual(api.concluir(_EXEC, {"estado": "falhou"}), "tentar")
        for url, kw in enviados:
            self.assertTrue(url.startswith(_URL_PRODUCAO_PUBLICACAO + "/renovacao/executor/"))
            self.assertNotIn("?", url)
            self.assertNotIn(_TOKEN, json.dumps(kw["json"]))
            self.assertEqual(kw["headers"], {"Authorization": f"Bearer {_TOKEN}"})
            self.assertFalse(kw["allow_redirects"])
        log = self.saida.getvalue()
        self.assertIn("falha=ConnectionError", log)
        self.assertNotIn("detalhe secreto", log)
        self.assertNotIn(_TOKEN, log)

    def test_execucao_id_invalido_e_recusado(self):
        class Resposta:
            status_code = 200

            def json(self):
                return {"acao": "renovar", "execucao_id": "../../etc"}

        api = rv.ApiRenovacao(_URL_PRODUCAO_PUBLICACAO, _TOKEN, post=lambda *a, **k: Resposta())
        self.assertIsNone(api.sondar(_EXECUTOR, True))

    def test_logs_e_corpos_sem_segredo(self):
        linhas = _P10_OK + ["Cookie: JSESSIONID=segredo-que-nao-deve-sair"]
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": _EXEC})
        r = self.renovador(api, ProcessoFalso(linhas, 0))
        r.ciclo()
        enviado = json.dumps(api.chamadas)
        for proibido in ("JSESSIONID", "segredo", "cookie=sim", "Bearer", _TOKEN, "http://", "https://"):
            self.assertNotIn(proibido, enviado)
            self.assertNotIn(proibido, self.saida.getvalue())


if __name__ == "__main__":
    unittest.main()
