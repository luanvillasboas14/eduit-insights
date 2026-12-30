"""Conta adicional: dormente por padrão, isolada da principal e renovando uma por vez. Só contas fictícias, sem rede."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from canvas_remote import conta, prova_sessao as ps, renovador as rv

RAIZ = Path(__file__).resolve().parents[1]
PRINCIPAL, SEGUNDA = "um@ficticio.test", "dois@ficticio.test"
DESTINO = "https://conta2.ficticio.test"
CERTO = {"conta_esperada": conta.impressao(SEGUNDA), "contas_proibidas": conta.impressao(PRINCIPAL), "destino_publicacao": DESTINO, "session_token": "t"}


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch("secret_files.diretorio_segredos", lambda: self.d)
        p.start()
        self.addCleanup(p.stop)

    def ambiente(self, adicional=True, segredos=CERTO, login=SEGUNDA, **k):
        for f in self.d.iterdir():
            if f.is_file():
                f.unlink()
        for n, v in segredos.items():
            (self.d / n).write_text(v, encoding="utf-8")
        env = {"SIAA_AVD_URL": "", "SIAA_LOGIN_ACCOUNT": login}
        if adicional:
            env.update(SIAA_EXECUTOR_ADICIONAL="1", SIAA_CONTA_ID="conta2", SIAA_CONTA_ATIVA="1")
        env.update(k)
        limpo = {a: b for a, b in os.environ.items() if not a.startswith("SIAA_")}
        return mock.patch.dict(os.environ, {**limpo, **env}, clear=True)


class Principal(Base):
    def test_sem_variaveis_nada_muda(self):
        with self.ambiente(False, {}, PRINCIPAL):
            self.assertFalse(conta.adicional())
            self.assertEqual(conta.recusa(), "")
            self.assertIn(ps._URL_PRODUCAO_PUBLICACAO, ps.urls_de_publicacao_permitidas())
            self.assertEqual(rv.url_api(), ps._URL_PRODUCAO_PUBLICACAO)
            self.assertIsNone(conta.vez_do_ambiente())

    def test_arquivos_de_conta_na_pasta_da_principal_sao_ignorados(self):
        with self.ambiente(False, CERTO, PRINCIPAL):
            self.assertEqual(rv.url_api(), ps._URL_PRODUCAO_PUBLICACAO)
            self.assertNotIn(DESTINO, ps.urls_de_publicacao_permitidas())


class Dormente(Base):
    def test_certa_pode(self):
        with self.ambiente():
            self.assertEqual(conta.recusa(), "")
            self.assertEqual(ps.urls_de_publicacao_permitidas(), (DESTINO,))
            self.assertEqual(rv.url_api(), DESTINO)

    def test_recusas(self):
        sem = lambda n: {k: v for k, v in CERTO.items() if k != n}
        casos = {
            "desativada": dict(SIAA_CONTA_ATIVA="0"), "sem ativar": dict(SIAA_CONTA_ATIVA=""), "sem id": dict(SIAA_CONTA_ID=""),
            "id da principal": dict(SIAA_CONTA_ID="principal"), "id com e-mail": dict(SIAA_CONTA_ID=SEGUNDA), "sem endereco": dict(login=""),
            "conta principal no lugar": dict(login=PRINCIPAL), "conta principal em maiusculas": dict(login=" UM@Ficticio.test "),
            "principal esperada por engano": dict(login=PRINCIPAL, segredos={**CERTO, "conta_esperada": conta.impressao(PRINCIPAL)}),
            "sem esperada": dict(segredos=sem("conta_esperada")), "sem proibidas": dict(segredos=sem("contas_proibidas")),
            "proibidas ilegiveis": dict(segredos={**CERTO, "contas_proibidas": "x"}), "sem destino": dict(segredos=sem("destino_publicacao")),
            "destino da principal": dict(segredos={**CERTO, "destino_publicacao": ps._URL_PRODUCAO_PUBLICACAO}),
            "destino da principal em maiusculas": dict(segredos={**CERTO, "destino_publicacao": ps._URL_PRODUCAO_PUBLICACAO.replace("https://", "https://").upper().replace("HTTPS", "https")}),
            "destino sem https": dict(segredos={**CERTO, "destino_publicacao": DESTINO.replace("https", "http")}), "destino com caminho": dict(segredos={**CERTO, "destino_publicacao": DESTINO + "/x"}),
        }
        for nome, k in casos.items():
            with self.subTest(nome), self.ambiente(**k):
                motivo = conta.recusa()
                self.assertTrue(motivo)
                self.assertNotIn("@", motivo)
                self.assertEqual(ps._preparacao_recusada(), motivo)

    def test_renovador_dormente_nao_cria_cliente_da_api(self):
        with self.ambiente(SIAA_CONTA_ATIVA="0", SIAA_RENOVACAO="1"), mock.patch.object(rv, "ApiRenovacao") as api, redirect_stdout(io.StringIO()):
            self.assertEqual(rv.main(), 2)
            api.assert_not_called()

    def test_impressao_nao_repete_a_conta(self):
        o = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(f" {SEGUNDA.upper()}\n")), redirect_stdout(o):
            self.assertEqual(conta.main(["impressao"]), 0)
        self.assertEqual(o.getvalue().strip(), conta.impressao(SEGUNDA))


class Api:
    """Só anota como cada executor se apresenta; atribui quando pedem com a trava livre."""
    def __init__(self, trabalho=0):
        self.livres, self.trabalho = [], trabalho

    def sondar(self, _id, livre):
        self.livres.append(livre)
        if livre and self.trabalho:
            self.trabalho -= 1
            return {"acao": "renovar", "execucao_id": f"rn-{len(self.livres):032x}"}
        return {"acao": "nenhuma"}


class Tempo:
    """Relógio falso: cada espera anda o tempo e, se preciso, faz algo acontecer no meio."""
    def __init__(self):
        self.t, self.eventos = 0.0, []

    def __call__(self):
        return self.t

    def is_set(self):
        return False

    def wait(self, s=0):
        self.t += s
        for quando, f in list(self.eventos):
            if self.t >= quando:
                self.eventos.remove((quando, f))
                f()
        return False


class VezTest(Base):
    def setUp(self):
        super().setUp()
        self.tempo, self.avisos = Tempo(), []

    def renovador(self, principal, api, executar=None):
        d = self.d / ("p" if principal else f"a{id(api)}")
        vez = conta.Vez(self.d / "vez", principal, self.avisos.append, self.tempo)
        r = rv.Renovador(rv.Dependencias(api=api, diretorio=d, executor_id="b" * 32, trava_livre=lambda: True, vez=vez))
        r.parar = vez.parar = self.tempo
        r.executar = executar or (lambda *a, **k: "ok")
        self.addCleanup(vez.fechar)
        return r

    def participa(self):
        self.renovador(True, Api()).ciclo()

    def test_adicional_comecou_antes_e_a_principal_espera_o_fim(self):
        """Revisão do Codex: antes, a principal renovava junto."""
        self.participa()
        api_p, rodando, juntas = Api(trabalho=1), [], []
        principal = self.renovador(True, api_p, lambda *a, **k: juntas.append(list(rodando)) or "principal")

        def executar(*_a, **_k):
            rodando.append("adicional")
            for _ in range(4):
                self.assertEqual(principal.ciclo(), "nenhuma")
                self.tempo.t += 30
            rodando.clear()
            return "adicional"
        adicional = self.renovador(False, Api(trabalho=1), executar)
        self.assertEqual(adicional.ciclo(), "adicional")
        self.assertEqual((api_p.livres, api_p.trabalho), ([False] * 4, 1))   # deu sinal e não gastou tentativa
        self.assertEqual(principal.ciclo(), "principal")
        self.assertEqual(juntas, [[]])

    def test_principal_entra_no_mesmo_ciclo_em_que_a_outra_termina(self):
        self.participa()
        outra = conta.Vez(self.d / "vez", False, relogio=self.tempo)
        self.assertTrue(outra.pedir())
        self.tempo.eventos = [(self.tempo.t + 7, outra.terminar)]
        self.assertEqual(self.renovador(True, Api(trabalho=1)).ciclo(), "ok")
        self.assertLess(self.tempo.t, 9)

    def test_principal_esperando_passa_na_frente_de_outro_adicional(self):
        self.participa()
        primeira = conta.Vez(self.d / "vez", False, relogio=self.tempo)
        self.assertTrue(primeira.pedir())
        principal = self.renovador(True, Api(trabalho=1))
        self.assertEqual(principal.ciclo(), "nenhuma")
        primeira.terminar()
        api = Api(trabalho=1)
        self.assertEqual(self.renovador(False, api).ciclo(), "nenhuma")
        self.assertEqual((api.livres, principal.ciclo()), ([False], "ok"))
        self.assertEqual(self.renovador(False, api).ciclo(), "ok")

    def test_adicional_travado_nao_prende_a_principal(self):
        self.participa()
        travado = conta.Vez(self.d / "vez", False, relogio=self.tempo)
        self.assertTrue(travado.pedir())
        self.addCleanup(travado.terminar)
        principal, inicio = self.renovador(True, Api(trabalho=1)), self.tempo.t
        while principal.ciclo() != "ok":
            self.tempo.t += 30
            self.assertLess(self.tempo.t - inicio, conta.ESPERA_MAX_S + 60)
        self.assertGreaterEqual(self.tempo.t - inicio, conta.ESPERA_MAX_S)
        self.assertEqual(self.avisos, ["vez vencida: a principal segue sem esperar"])

    def test_espera_cobre_o_pior_caso_do_adicional(self):
        pior = rv.PRAZO_PROVA_C_S + rv.MARGEM_PRAZO_C_S + rv.ESPERA_SIGINT_S + rv.ESPERA_SIGTERM_S + rv.ESPERA_SIGKILL_S
        self.assertGreaterEqual(conta.ESPERA_MAX_S, pior + 2 * sum(rv.TIMEOUT_HTTP))

    def test_adicional_ocupado_continua_dando_sinal(self):
        self.participa()
        p = conta.Vez(self.d / "vez", True)
        self.assertTrue(p.pedir())
        api = Api(trabalho=1)
        self.assertEqual(self.renovador(False, api).ciclo(), "nenhuma")
        self.assertEqual((api.livres, api.trabalho), ([False], 1))
        p.terminar()
        self.assertEqual(self.renovador(False, api).ciclo(), "ok")

    def test_sem_a_principal_participando_o_adicional_nao_renova(self):
        api = Api(trabalho=1)
        r = self.renovador(False, api)
        self.assertEqual([r.ciclo(), r.ciclo()], ["nenhuma", "nenhuma"])
        self.assertEqual((api.livres, self.avisos), ([False, False], ["vez sem a principal: adicional nao renova"]))
        self.participa()
        self.assertEqual(r.ciclo(), "ok")

    def test_resposta_perdida_segura_a_vez_por_um_tempo(self):
        """A API pode ter atribuído sem a resposta chegar. Soltar a vez deixaria outra conta começar junto com a reentrega."""
        api = Api(trabalho=1)
        r = self.renovador(True, api)
        with mock.patch.object(api, "sondar", lambda *_a: None):
            self.assertEqual(r.ciclo(), "api_indisponivel")
            self.assertFalse(conta.Vez(self.d / "vez", False).pedir())
            self.tempo.t += conta.INCERTO_S
            r.ciclo()
            outra = conta.Vez(self.d / "vez", False)
            self.assertTrue(outra.pedir())   # API fora do ar não prende o servidor para sempre
            outra.terminar()
        self.assertEqual(r.ciclo(), "ok")

    def test_erro_no_meio_solta_a_vez(self):
        self.participa()

        def quebra(*_a, **_k):
            raise RuntimeError("x")
        r = self.renovador(False, Api(trabalho=1), quebra)
        self.assertRaises(RuntimeError, r.ciclo)
        self.assertEqual(self.renovador(True, Api(trabalho=1)).ciclo(), "ok")

    def test_desligar_durante_a_espera(self):
        self.participa()
        outra = conta.Vez(self.d / "vez", False)
        self.assertTrue(outra.pedir())
        self.addCleanup(outra.terminar)
        api = Api(trabalho=1)
        r = rv.Renovador(rv.Dependencias(api=api, diretorio=self.d / "p", executor_id="b" * 32, trava_livre=lambda: True, vez=conta.Vez(self.d / "vez", True)))
        self.addCleanup(r.dep.vez.fechar)
        threading.Timer(0.3, r.parar.set).start()
        ini = time.monotonic()
        self.assertEqual(r.ciclo(), "encerrando")
        self.assertLess(time.monotonic() - ini, 2)
        self.assertEqual(api.livres, [])

    def test_nunca_duas_ao_mesmo_tempo(self):
        """Uma principal e três adicionais disputando, em tempo real."""
        self.participa()
        juntos, pico, trava = [0], [0], threading.Lock()

        def executar(*_a, **_k):
            with trava:
                juntos[0] += 1
                pico[0] = max(pico[0], juntos[0])
            time.sleep(0.004)
            with trava:
                juntos[0] -= 1
            return "ok"
        apis = [Api(trabalho=10) for _ in range(4)]
        rs = []
        for i, a in enumerate(apis):
            rs.append(rv.Renovador(rv.Dependencias(api=a, diretorio=self.d / f"r{i}", executor_id="b" * 32, trava_livre=lambda: True, vez=conta.Vez(self.d / "vez", i == 0))))
            rs[-1].executar, rs[-1].ja_executada = executar, lambda _i: False
        fim = time.monotonic() + 30

        def laco(r, a):
            while a.trabalho and time.monotonic() < fim:
                r.ciclo()
                time.sleep(0.002)
        ts = [threading.Thread(target=laco, args=x) for x in zip(rs, apis)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        [r.dep.vez.fechar() for r in rs]
        self.assertEqual((pico[0], [a.trabalho for a in apis]), (1, [0] * 4))

    def test_pasta_da_vez_quebrada(self):
        """A principal segue; o adicional fica parado e avisa uma vez."""
        (self.d / "vez").write_text("arquivo no lugar da pasta")
        api_a = Api(trabalho=1)
        self.assertEqual(self.renovador(True, Api(trabalho=1)).ciclo(), "ok")
        r = self.renovador(False, api_a)
        self.assertEqual([r.ciclo(), r.ciclo()], ["nenhuma", "nenhuma"])
        self.assertEqual((api_a.livres, len(self.avisos)), ([False, False], 2))

    def test_prova_iniciada_por_uma_pessoa(self):
        self.participa()
        outra = conta.Vez(self.d / "vez", True)
        self.assertTrue(outra.pedir())
        for env in ({"SIAA_CONTA_ID": "conta2"}, {}):
            with self.subTest(env), mock.patch.dict(os.environ, {"SIAA_VEZ_DIR": str(self.d / "vez"), **env}):
                with self.assertRaisesRegex(RuntimeError, "outra conta renovando"), conta.vez_da_prova():
                    pass
                with mock.patch.dict(os.environ, {"SIAA_VEZ_HERDADA": "1"}), conta.vez_da_prova():
                    pass
        with conta.vez_da_prova():   # sem SIAA_VEZ_DIR: como sempre
            pass
        outra.terminar()
        with mock.patch.dict(os.environ, {"SIAA_VEZ_DIR": str(self.d / "vez")}), conta.vez_da_prova():
            self.assertFalse(conta.Vez(self.d / "vez", False).pedir())

    @unittest.skipIf(os.name == "nt", "a herança da trava só existe no Linux")
    def test_renovador_morto_com_a_prova_viva(self):
        """SIGKILL no renovador: enquanto a prova viver, ninguém mais renova."""
        self.participa()
        codigo = ("import sys,os;from pathlib import Path;from canvas_remote import conta,renovador as rv;v=conta.Vez(Path(sys.argv[1]),False);assert v.pedir();"
                  "p=rv._iniciar_padrao([sys.executable,'-c','import time;time.sleep(60)'],dict(os.environ),v.fd);print(p.pid,flush=True);os.kill(os.getpid(),9)")
        pai = subprocess.run([sys.executable, "-c", codigo, str(self.d / "vez")], capture_output=True, text=True, timeout=30)
        prova = int(pai.stdout)
        try:
            self.assertEqual(pai.returncode, -9, pai.stderr)
            self.assertFalse(conta.Vez(self.d / "vez", False).pedir())
        finally:
            os.kill(prova, 9)
        principal = conta.Vez(self.d / "vez", True)
        self.assertTrue(principal.pedir())
        principal.terminar()


class Implantacao(unittest.TestCase):
    def compose(self, arquivo, **env):
        limpo = {k: v for k, v in os.environ.items() if not k.startswith(("SIAA_", "COMPOSE_"))}
        r = subprocess.run(["docker", "compose", "-f", str(RAIZ / "linux/executor" / arquivo), "config", "--format", "json"], env={**limpo, **env}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("docker"), "sem docker compose")
    def test_adicional_nao_existe_por_padrao_e_nao_divide_nada_com_a_principal(self):
        self.assertFalse(self.compose("compose.conta.yml").get("services"))
        dois, tres = (self.compose("compose.conta.yml", COMPOSE_PROFILES="conta", SIAA_CONTA_ID=i, SIAA_CONTA_NOVNC=p) for i, p in (("conta2", "6081"), ("conta3", "6082")))
        um = self.compose("compose.yml", SIAA_AVD_URL="x", SIAA_LOGIN_ACCOUNT="x")
        partes = []
        for c in (um, dois, tres):
            s = next(iter(c["services"].values()))
            montagens = {(c["volumes"][v["source"]]["name"] if v["type"] == "volume" else v["source"]) for v in s["volumes"]} - {"/var/lib/siaa-vez"}
            self.assertEqual(len(montagens), 3)
            partes.append(montagens | {f"porta {p['host_ip']}:{p['published']}" for p in s["ports"]} | {c["name"]})
        self.assertFalse(partes[0] & partes[1] or partes[1] & partes[2] or partes[0] & partes[2])
        s = dois["services"]["executor-conta"]
        self.assertEqual((s["environment"]["SIAA_CONTA_ATIVA"], s["environment"]["SIAA_SESSION_PUBLISH"], s["environment"]["SIAA_RENOVACAO"]), ("0", "0", ""))
        self.assertEqual((s["environment"]["SIAA_VEZ_DIR"], s["environment"]["SIAA_RENOVACAO_EXTENSAO_VM"]), ("/vez", "0"))
        fora = self.compose("compose.conta.yml", COMPOSE_PROFILES="conta", SIAA_CONTA_ID="conta2", SIAA_VEZ_DIR="", SIAA_RENOVACAO_EXTENSAO_VM="1")["services"]["executor-conta"]["environment"]
        self.assertEqual((fora["SIAA_VEZ_DIR"], fora["SIAA_RENOVACAO_EXTENSAO_VM"]), ("", "0"))
        self.assertNotIn("SIAA_EXECUTOR_ADICIONAL", um["services"]["executor"]["environment"])

    @unittest.skipUnless(shutil.which("sh"), "sem sh")
    def test_entrada_do_conteiner(self):
        """Com python e sleep de mentira: a principal vai direto; a adicional confere antes e, recusada, só dorme."""
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "bin").mkdir()
            texto = (RAIZ / "linux/executor/entrypoint.sh").read_text(encoding="utf-8").replace("\r\n", "\n").replace("cd /app/mfa_totp_test\n", "")
            (d / "e.sh").write_text(texto, encoding="utf-8", newline="\n")
            (d / "bin/python").write_text('#!/bin/sh\necho "python $2"\n[ "$2" = canvas_remote.conta ] && exit ${RC:-0}\nexit 0\n', encoding="utf-8", newline="\n")
            (d / "bin/sleep").write_text('#!/bin/sh\necho "dorme $1"\n', encoding="utf-8", newline="\n")
            [os.chmod(p, 0o755) for p in (d / "bin").iterdir()]

            def roda(**env):
                limpo = {k: v for k, v in os.environ.items() if not k.startswith("SIAA_")}
                return subprocess.run(["sh", "-c", 'PATH="$PWD/bin:$PATH"; export PATH; exec sh ./e.sh'], cwd=t, env={**limpo, **env}, capture_output=True, text=True, timeout=30).stdout.split("\n")[:-1]
            normal = "python canvas_remote.trava_executor"
            self.assertEqual(roda(), [normal])
            self.assertEqual(roda(SIAA_CONTA_ID="principal"), [normal])
            self.assertEqual(roda(SIAA_EXECUTOR_ADICIONAL="1", RC="0"), ["python canvas_remote.conta", normal])
            for env in ({"SIAA_EXECUTOR_ADICIONAL": "1"}, {"SIAA_CONTA_ID": "conta2"}):
                self.assertEqual(roda(RC="10", **env), ["python canvas_remote.conta", "dorme infinity"])


if __name__ == "__main__":
    unittest.main()
