"""Classificação dos erros de login e evidência de credencial por etapa (contrato da API #43).

Fontes:
- REAIS: logs sanitizados de renovações de produção em ``fixtures/renovador_logs`` (.txt) (URLs e
  endereços trocados por marcadores; sem cookie, token, senha ou código):
  ``rn-e5d0405a`` e ``rn-a27eeaaf`` (tela desconhecida na abertura do login remoto),
  ``rn-5da0629e`` (transição não ocorreu depois da senha local), ``rn-15126860`` (autenticação do
  Windows App local), ``rn-8467176b`` (coleta com falha depois do login) e ``rn-6ad69bf0``
  (renovação concluída).
- SINTÉTICOS (sem captura nem log real disponível): senha recusada, código recusado, conta
  bloqueada, solicitação negada, desafio expirado, transação inválida, recusa sem contexto e
  tempo esgotado; telas de OCR de bloqueio e de recusa.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from canvas_remote import renovador as rv
from canvas_remote.login_actions import Observation, decide
from remoteapp_ocr import OcrLine, OcrPage
from siaa_login_states import classify_login_state

_LOGS = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "renovador_logs"
_PROIBIDO_NA_EVIDENCIA = ("senha", "totp", "codigo", "cookie", "token", "jsession", "ts01", "bearer")


def _real(nome: str) -> list[str]:
    return (_LOGS / f"{nome}.txt").read_text(encoding="utf-8").splitlines()


def _rc(linhas: list[str]) -> int | None:
    for linha in reversed(linhas):
        if linha.startswith("renovador rc="):
            return int(linha.split("rc=")[1].split()[0])
    return None


def _sintetico(motivo: str, *, local: bool = False, credencial_remota: bool = False,
               completo: bool = True, instrumentada: bool = True, intencao_sem_envio: bool = False) -> list[str]:
    """Prova parada por ``motivo``. ``local``: parada antes da leitura do Edge remoto.

    ``intencao_sem_envio``: a intenção remota foi registrada e a prova parou antes da linha de
    envio (falha entre o envio e o registro)."""
    linhas = [
        "t=0.0s chrome ja_ativo",
        "t=0.1s login remoto",
        "inicio_execucao 2026-11-28T10:30:00",
    ]
    if instrumentada:
        linhas.append("instrumentacao credencial ativa")
    linhas += [
        "2026-11-28T10:30:05 t=5.0s intencao credencial senha local",
        "2026-11-28T10:30:05 t=5.1s acao senha senha do cofre",       # senha local
        "2026-11-28T10:30:08 t=8.0s intencao credencial totp local",
        "2026-11-28T10:30:08 t=8.1s acao totp codigo do cofre",        # código local
    ]
    if not local:
        linhas += [
            "2026-11-28T10:30:20 t=20.0s intencao credencial senha recurso",
            "2026-11-28T10:30:20 t=20.1s acao preencher senha do cofre",
            "2026-11-28T10:30:21 t=21.0s intencao credencial entrar recurso",
            "2026-11-28T10:30:21 t=21.1s acao clicar entrar no recurso",
            "2026-11-28T10:30:25 t=25.0s observado remoto estado=entrar_office365 ambiguo=nao canvas=sim",
            "2026-11-28T10:30:26 t=26.0s acao clicar entrar com office365",
        ]
        if credencial_remota or intencao_sem_envio:
            linhas.append("2026-11-28T10:30:40 t=40.0s intencao credencial senha remoto")
        if credencial_remota:
            linhas.append("2026-11-28T10:30:40 t=40.1s acao senha senha_siaa")
    linhas.append(f"2026-11-28T10:31:00 t=60.0s parado {motivo}")
    if completo:
        linhas.append("termino_execucao 2026-11-28T10:31:00")
    linhas.append("t=60.2s parado login nao concluido")
    return linhas


class LogsReaisTest(unittest.TestCase):
    def test_tela_desconhecida_na_abertura_sem_instrumentacao_fica_desconhecido(self) -> None:
        """Logs reais da versão anterior: não há registro de intenção, então a ausência da linha
        de envio não prova nada."""
        for nome in ("rn-e5d0405a", "rn-a27eeaaf"):
            with self.subTest(nome=nome):
                linhas = _real(nome)
                r = rv.resultado_da_prova(linhas, _rc(linhas))
                self.assertEqual((r.estado, r.erro, r.etapa_afetada), ("falhou", "tela_desconhecida", "login_remoto"))
                self.assertEqual(r.evidencia, {"credencial_na_etapa": "desconhecido", "etapa": "login_remoto"})

    def test_transicao_depois_da_senha_local_tem_credencial(self) -> None:
        linhas = _real("rn-5da0629e")
        r = rv.resultado_da_prova(linhas, _rc(linhas))
        self.assertEqual((r.erro, r.etapa_afetada), ("tela_desconhecida", "login_local"))
        self.assertEqual(r.evidencia, {"credencial_na_etapa": "sim", "etapa": "login_local"})

    def test_autenticacao_local_continua_generica(self) -> None:
        linhas = _real("rn-15126860")
        r = rv.resultado_da_prova(linhas, _rc(linhas))
        self.assertEqual(r.erro, "login_falhou")
        self.assertEqual(r.evidencia, {"credencial_na_etapa": "desconhecido", "etapa": "login_local"})

    def test_coleta_e_sucesso_nao_mudam(self) -> None:
        coleta = _real("rn-8467176b")
        self.assertEqual(rv.resultado_da_prova(coleta, _rc(coleta)).erro, "coleta_falhou")
        ok = _real("rn-6ad69bf0")
        r = rv.resultado_da_prova(ok, _rc(ok))
        self.assertEqual((r.estado, r.erro), ("concluida", None))

    def test_log_truncado_nao_vira_nao_enviada(self) -> None:
        linhas = _real("rn-e5d0405a")
        corte = next(i for i, t in enumerate(linhas) if "parado diagnostico" in t)
        r = rv.resultado_da_prova(linhas[: corte + 1], None)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "desconhecido")
        r = rv.resultado_da_prova(linhas[: corte + 1], 1)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "desconhecido")

    def test_logs_reais_sem_segredo(self) -> None:
        for arquivo in _LOGS.glob("*.txt"):
            texto = arquivo.read_text(encoding="utf-8").lower()
            for proibido in ("jsessionid", "ts01", "bearer", "viewstate", "curl ", "@"):
                self.assertNotIn(proibido, texto, arquivo.name)


class ClassesSinteticasTest(unittest.TestCase):
    CASOS = {
        "credencial rejeitada": "credencial_rejeitada",
        "erro de codigo": "codigo_rejeitado",
        "conta bloqueada": "conta_bloqueada",
        "solicitacao negada": "solicitacao_negada",
        "desafio expirado": "desafio_expirado",
        "transacao expirada apos credencial": "desafio_expirado",
        "transacao de autenticacao invalida": "transacao_invalida",
        "recusa sem contexto": "autenticacao_recusada",
        "estado nao suportado": "tela_desconhecida",
        "tempo esgotado": "prazo_excedido",
        "conta divergente": "conta_divergente",
        "tela antiga de inserir codigo": "mfa_herdado_ou_ambiguo",
    }

    def test_cada_parada_tem_sua_classe(self) -> None:
        for motivo, erro in self.CASOS.items():
            with self.subTest(motivo=motivo):
                r = rv.resultado_da_prova(_sintetico(motivo), 1)
                self.assertEqual((r.estado, r.erro), ("falhou", erro))
                self.assertIn(r.erro, rv.ERROS)

    def test_evidencia_por_etapa(self) -> None:
        remoto_sem = rv.resultado_da_prova(_sintetico("estado nao suportado"), 1)
        self.assertEqual((remoto_sem.etapa_afetada, remoto_sem.evidencia["credencial_na_etapa"]),
                         ("login_remoto", "nao"))
        remoto_com = rv.resultado_da_prova(_sintetico("estado nao suportado", credencial_remota=True), 1)
        self.assertEqual(remoto_com.evidencia["credencial_na_etapa"], "sim")
        local = rv.resultado_da_prova(_sintetico("desafio expirado", local=True), 1)
        self.assertEqual((local.etapa_afetada, local.evidencia["credencial_na_etapa"]), ("login_local", "sim"))
        incompleto = rv.resultado_da_prova(_sintetico("estado nao suportado", completo=False), 1)
        self.assertEqual(incompleto.evidencia["credencial_na_etapa"], "desconhecido")
        prazo = rv.resultado_da_prova(_sintetico("estado nao suportado"), 1, prazo_excedido=True)
        self.assertEqual(prazo.evidencia["credencial_na_etapa"], "desconhecido")
        sem_instrumentacao = rv.resultado_da_prova(_sintetico("estado nao suportado", instrumentada=False), 1)
        self.assertEqual(sem_instrumentacao.evidencia["credencial_na_etapa"], "desconhecido")

    def test_falha_entre_envio_e_registro_fica_desconhecido(self) -> None:
        r = rv.resultado_da_prova(_sintetico("estado nao suportado", intencao_sem_envio=True), 1)
        self.assertEqual(r.evidencia, {"credencial_na_etapa": "desconhecido", "etapa": "login_remoto"})
        self.assertTrue(r.credenciais_enviadas)  # intenção conta como possível envio

    def test_etapa_vai_no_relato(self) -> None:
        for kw, etapa in (({}, "login_remoto"), ({"local": True}, "login_local")):
            corpo = rv.resultado_da_prova(_sintetico("desafio expirado", **kw), 1).corpo()
            self.assertEqual(corpo["evidencia"]["etapa"], etapa)
            self.assertIn(corpo["evidencia"]["etapa"], rv.ETAPAS_EVIDENCIA)
        sucesso = rv.resultado_da_prova(_real("rn-6ad69bf0"), 0).corpo()
        self.assertEqual(sucesso["evidencia"]["etapa"], "desconhecida")

    def test_evidencia_so_no_contrato_e_sem_segredo(self) -> None:
        for motivo in self.CASOS:
            corpo = rv.resultado_da_prova(_sintetico(motivo, credencial_remota=True), 1).corpo()
            self.assertEqual(set(corpo["evidencia"]), {"credencial_na_etapa", "etapa"})
            self.assertIn(corpo["evidencia"]["credencial_na_etapa"], rv.CREDENCIAL_NA_ETAPA)
            texto = json.dumps(corpo["evidencia"]).lower()
            for proibido in _PROIBIDO_NA_EVIDENCIA:
                self.assertNotIn(proibido, texto)

    def test_totp_nunca_declara_relogio_nem_codigo_novo(self) -> None:
        corpo = rv.resultado_da_prova(_sintetico("erro de codigo", credencial_remota=True), 1).corpo()
        self.assertNotIn("relogio_verificado", corpo["evidencia"])
        self.assertNotIn("codigo_novo", corpo["evidencia"])


def _pagina(*textos: str) -> OcrPage:
    linhas = tuple(OcrLine(t, 400, 100 + 30 * i, 300, 20, 250, 90 + 30 * i, 550, 110 + 30 * i)
                   for i, t in enumerate(textos))
    return OcrPage(linhas, 1919, 838)


class TelasOcrSinteticasTest(unittest.TestCase):
    def test_conta_bloqueada(self) -> None:
        for texto in ("Sua conta está temporariamente bloqueada", "Your account has been locked",
                      "Erro AADSTS50053"):
            with self.subTest(texto=texto):
                self.assertEqual(classify_login_state(_pagina("Microsoft", texto)).state_id, "conta_bloqueada")

    def test_senha_recusada_so_com_frase_especifica(self) -> None:
        self.assertEqual(classify_login_state(_pagina("Microsoft", "Sua conta ou senha está incorreta")).state_id,
                         "senha_rejeitada")
        generica = classify_login_state(_pagina("Microsoft", "Algo incorreto aconteceu")).state_id
        self.assertNotIn(generica, ("senha_rejeitada", "conta_bloqueada"))
        self.assertEqual(classify_login_state(_pagina("Microsoft", "Código incorreto")).state_id, "codigo_rejeitado")

    def test_decide_para_sem_clique(self) -> None:
        url = "https://windows.cloud.microsoft/webclient/avd/a/b"
        for estado, motivo in (("conta_bloqueada", "conta bloqueada"), ("senha_rejeitada", "credencial rejeitada")):
            with self.subTest(estado=estado):
                obs = Observation(url, url, "conta@exemplo", True, estado, False, "")
                passo = decide(obs)
                self.assertEqual((passo.kind, passo.reason), ("parar", motivo))


class _Resp:
    def __init__(self, codigo: int, corpo: dict | None = None) -> None:
        self.status_code = codigo
        self._corpo = corpo or {}

    def json(self):
        return self._corpo


class CompatibilidadeApiAnteriorTest(unittest.TestCase):
    """Executor novo com API anterior ao #43: o corpo novo é recusado com 400 e reenviado uma vez
    no contrato anterior (sem evidência; classe nova trocada pela equivalente antiga)."""

    def _api(self, respostas):
        enviados = []

        def post(url, json=None, **_kw):
            enviados.append(json)
            return respostas.pop(0)

        return rv.ApiRenovacao("https://api.teste", "x", post=post), enviados

    def corpo(self, motivo="estado nao suportado"):
        return rv.resultado_da_prova(_sintetico(motivo), 1).corpo()

    def test_api_nova_aceita_de_primeira(self) -> None:
        api, enviados = self._api([_Resp(200)])
        self.assertEqual(api.concluir("rn-" + "a" * 32, self.corpo()), "ok")
        self.assertEqual(len(enviados), 1)
        self.assertEqual(enviados[0]["erro"], "tela_desconhecida")

    def test_api_anterior_recusa_e_recebe_o_contrato_antigo(self) -> None:
        api, enviados = self._api([_Resp(400, {"error": "evidencia: campo nao permitido"}), _Resp(200)])
        self.assertEqual(api.concluir("rn-" + "a" * 32, self.corpo("conta bloqueada")), "ok")
        self.assertEqual(len(enviados), 2)
        self.assertNotIn("evidencia", enviados[1])
        self.assertEqual(enviados[1]["erro"], "autenticacao_recusada")

    def test_400_sem_campo_novo_nao_reenvia(self) -> None:
        corpo = rv.corpo_compativel(self.corpo("conta divergente"))
        api, enviados = self._api([_Resp(400)])
        self.assertEqual(api.concluir("rn-" + "a" * 32, corpo), "recusado")
        self.assertEqual(len(enviados), 1)

    def test_erro_de_validacao_comum_nao_e_mascarado(self) -> None:
        for erro in ("modulos.academico.http: null ou inteiro 100..599", "erro: valor fora da lista",
                     "evidencia.etapa: login_local, login_remoto ou desconhecida", None):
            with self.subTest(erro=erro):
                api, enviados = self._api([_Resp(400, {"error": erro} if erro else {})])
                self.assertEqual(api.concluir("rn-" + "a" * 32, self.corpo()), "recusado")
                self.assertEqual(len(enviados), 1)

    def test_rede_timeout_e_5xx_nao_reenviam_no_formato_antigo(self) -> None:
        for resposta, esperado in ((_Resp(500), "tentar"), (_Resp(503, {"error": "estado_ilegivel"}), "tentar"),
                                   (_Resp(408), "tentar"), (None, "tentar")):
            with self.subTest(resposta=getattr(resposta, "status_code", "rede")):
                enviados = []

                def post(url, json=None, **_kw):
                    enviados.append(json)
                    if resposta is None:
                        raise TimeoutError("rede ficticia")
                    return resposta

                api = rv.ApiRenovacao("https://api.teste", "x", post=post)
                self.assertEqual(api.concluir("rn-" + "a" * 32, self.corpo()), esperado)
                self.assertEqual(len(enviados), 1)
                self.assertIn("evidencia", enviados[0])

    def test_compativel_so_usa_valores_antigos(self) -> None:
        antigos = rv.ERROS - set(rv.ERRO_ANTERIOR)
        for motivo in ClassesSinteticasTest.CASOS:
            antigo = rv.corpo_compativel(self.corpo(motivo))
            self.assertIn(antigo["erro"], antigos)
            self.assertNotIn("evidencia", antigo)


@unittest.skipUnless(os.environ.get("SIAA_API_REPO"), "defina SIAA_API_REPO com o checkout da API (#43)")
class IntegracaoApiNovaTest(unittest.TestCase):
    """Os corpos produzidos aqui passam pelo ``concluir`` real da API do #43 (outro checkout)."""

    def test_corpos_aceitos_pela_api(self) -> None:
        casos = {m: rv.resultado_da_prova(_sintetico(m, credencial_remota=(m != "estado nao suportado")), 1).corpo()
                 for m in ClassesSinteticasTest.CASOS}
        for nome in ("rn-e5d0405a", "rn-5da0629e", "rn-15126860"):
            linhas = _real(nome)
            casos[nome] = rv.resultado_da_prova(linhas, _rc(linhas)).corpo()
        # Efeito com a política ligada: evidência explícita de "não enviada" na etapa remota libera a
        # repetição; o log real da versão anterior (sem instrumentação) bloqueia.
        repete = {"tela_nao_enviada": rv.resultado_da_prova(_sintetico("estado nao suportado"), 1).corpo()}
        linhas_reais = _real("rn-e5d0405a")
        bloqueia = {"real_sem_instrumentacao": rv.resultado_da_prova(linhas_reais, _rc(linhas_reais)).corpo(),
                    "intencao_sem_envio": rv.resultado_da_prova(
                        _sintetico("estado nao suportado", intencao_sem_envio=True), 1).corpo()}
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "corpos.json"
            arquivo.write_text(json.dumps(casos), encoding="utf-8")
            politica = Path(pasta) / "politica.json"
            politica.write_text(json.dumps({"repete": repete, "bloqueia": bloqueia}), encoding="utf-8")
            script = (
                "import json, sys, unittest\n"
                "from datetime import timedelta\n"
                "from src import renovacao\n"
                "from tests.test_renovacao_repeticao import _Repeticao, T0, MIN\n"
                f"CASOS = json.load(open({str(arquivo)!r}, encoding='utf-8'))\n"
                "class C(_Repeticao):\n"
                "    def test(self):\n"
                "        for nome, corpo in CASOS.items():\n"
                "            self._novo_dir(); self.ativar()\n"
                "            ex = self.iniciar(T0)\n"
                "            out = renovacao.concluir(ex, corpo, T0 + MIN)['execucao']\n"
                "            assert out['erro'] == corpo['erro'], (nome, out['erro'])\n"
                "            assert out['evidencia'] == corpo['evidencia'], (nome, out['evidencia'])\n"
                f"P = json.load(open({str(politica)!r}, encoding='utf-8'))\n"
                "class Politica(_Repeticao):\n"
                "    POLITICA = True\n"
                "    def test(self):\n"
                "        for grupo, esperado in (('repete', False), ('bloqueia', True)):\n"
                "            for nome, corpo in P[grupo].items():\n"
                "                self._novo_dir(); self.ativar()\n"
                "                ex = self.iniciar(T0)\n"
                "                renovacao.concluir(ex, corpo, T0 + MIN)\n"
                "                d = self.ep(T0 + MIN)['modulos_estado']['financeiro']\n"
                "                assert d['bloqueado'] is esperado, (nome, d)\n"
                "                assert d['repetir'] is (not esperado), (nome, d)\n"
                "r = unittest.TextTestRunner(verbosity=0).run(unittest.TestSuite([\n"
                "    unittest.defaultTestLoader.loadTestsFromTestCase(C),\n"
                "    unittest.defaultTestLoader.loadTestsFromTestCase(Politica)]))\n"
                "sys.exit(0 if r.wasSuccessful() else 1)\n"
            )
            proc = subprocess.run([sys.executable, "-c", script], cwd=os.environ["SIAA_API_REPO"],
                                  capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])


@unittest.skipUnless(os.environ.get("SIAA_API_REPO_ANTERIOR"),
                     "defina SIAA_API_REPO_ANTERIOR com o checkout da API anterior (main f75da78)")
class IntegracaoApiAnteriorTest(unittest.TestCase):
    """API anterior: recusa o corpo novo com 400 e aceita o reenvio no contrato antigo."""

    def test_recusa_o_novo_e_aceita_o_compativel(self) -> None:
        casos = {m: rv.resultado_da_prova(_sintetico(m), 1).corpo() for m in ClassesSinteticasTest.CASOS}
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "corpos.json"
            arquivo.write_text(json.dumps({"novos": casos, "antigos": {k: rv.corpo_compativel(v)
                                                                       for k, v in casos.items()}}),
                               encoding="utf-8")
            script = chr(10).join([
                "import json, sys, unittest",
                "from datetime import timedelta",
                "from src import renovacao",
                "from tests.test_renovacao import _Base, T0",
                f"D = json.load(open({str(arquivo)!r}, encoding='utf-8'))",
                "class C(_Base):",
                "    def test(self):",
                "        for nome, novo in D['novos'].items():",
                "            self._novo_dir(); self.ativar()",
                "            self.expira('financeiro', em=T0)",
                "            ex = self.sondar(T0 + timedelta(seconds=2))['execucao_id']",
                "            recusado = False",
                "            try:",
                "                renovacao.concluir(ex, novo, T0 + timedelta(seconds=30))",
                "            except renovacao.Recusa as e:",
                "                recusado = e.http == 400 and e.corpo.get('error') == 'evidencia: campo nao permitido'",
                "            assert recusado == ('evidencia' in novo), (nome, recusado)",
                "            if recusado:",
                "                out = renovacao.concluir(ex, D['antigos'][nome], T0 + timedelta(seconds=31))",
                "                assert out['execucao']['estado'] == 'falhou', nome",
                "r = unittest.TextTestRunner(verbosity=0).run(unittest.defaultTestLoader.loadTestsFromTestCase(C))",
                "sys.exit(0 if r.wasSuccessful() else 1)",
            ])
            proc = subprocess.run([sys.executable, "-c", script], cwd=os.environ["SIAA_API_REPO_ANTERIOR"],
                                  capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()


def _coleta(*, login: list[str], completo_rc: bool = True) -> list[str]:
    """Prova com login concluído e parada na coleta (forma dos logs de 15/12 20:16–20:53Z)."""
    linhas = ["t=0.1s chrome ja_ativo", "t=0.1s login remoto", "inicio_execucao 2026-12-15T20:16:50",
              "instrumentacao credencial ativa", "link=sim conta=sim cofre senha=sim totp=sim"]
    linhas += login
    linhas += ["termino_execucao 2026-12-15T20:16:56", "t=6.6s login concluido", "t=6.6s coleta e consultas",
               "modulos solicitados academico", "etapa academico_busca 31.1s RuntimeError",
               "validacao", "  academico | cookie=nao | http=- | falha_coleta | autenticado=nao",
               "t=209.4s parado coleta nao concluida"]
    return linhas


_SEM_LOGIN = ["2026-12-15T20:16:56 t=6.4s observado remoto estado=siaa_autenticado ambiguo=nao canvas=sim",
              "2026-12-15T20:16:56 t=6.4s login nao reiniciado",
              "2026-12-15T20:16:56 t=6.4s concluido siaa autenticado acoes 0"]


class EvidenciaParadaNaColetaTest(unittest.TestCase):
    """15/12/2026: login reaproveitado (0 ações) e parada na coleta davam "desconhecido"."""

    def test_login_reaproveitado_sem_acao_e_nao(self) -> None:
        r = rv.resultado_da_prova(_coleta(login=_SEM_LOGIN), 1)
        self.assertEqual((r.estado, r.erro, r.login), ("falhou", "coleta_falhou", "ok"))
        self.assertFalse(r.credenciais_enviadas)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "nao")

    def test_credencial_enviada_no_login_continua_sim(self) -> None:
        login = ["2026-12-15T20:16:52 t=2.0s intencao credencial senha remoto",
                 "2026-12-15T20:16:52 t=2.1s acao senha senha_siaa"] + _SEM_LOGIN[:1]
        r = rv.resultado_da_prova(_coleta(login=login), 1)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "sim")
        self.assertTrue(r.credenciais_enviadas)

    def test_intencao_sem_envio_continua_desconhecido(self) -> None:
        login = ["2026-12-15T20:16:52 t=2.0s intencao credencial totp remoto"] + _SEM_LOGIN[:1]
        r = rv.resultado_da_prova(_coleta(login=login), 1)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "desconhecido")

    def test_sem_instrumentacao_ou_prazo_continua_desconhecido(self) -> None:
        linhas = [x for x in _coleta(login=_SEM_LOGIN) if x != "instrumentacao credencial ativa"]
        self.assertEqual(rv.resultado_da_prova(linhas, 1).evidencia["credencial_na_etapa"], "desconhecido")
        r = rv.resultado_da_prova(_coleta(login=_SEM_LOGIN), 1, prazo_excedido=True)
        self.assertEqual(r.evidencia["credencial_na_etapa"], "desconhecido")
        self.assertEqual(rv.resultado_da_prova(_coleta(login=_SEM_LOGIN), None).evidencia["credencial_na_etapa"],
                         "desconhecido")
