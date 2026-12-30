"""Conta adicional: dormente por padrão, isolada da principal e renovando uma por vez. Só contas fictícias, sem rede."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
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


class VezTest(Base):
    def renovador(self, principal, api, executar=None):
        d = self.d / ("p" if principal else f"a{id(api)}")
        r = rv.Renovador(rv.Dependencias(api=api, diretorio=d, executor_id="b" * 32, trava_livre=lambda: True, vez=conta.Vez(self.d / "vez", principal)))
        r.executar = executar or (lambda *a, **k: "ok")
        return r

    def test_adicional_espera_a_principal_e_a_principal_nunca_espera(self):
        api_a, api_p = Api(trabalho=1), Api(trabalho=1)
        adicional = self.renovador(False, api_a, lambda *a, **k: principal.ciclo())
        visto = []
        principal = self.renovador(True, api_p, lambda *a, **k: visto.append(segundo.ciclo()) or "principal")
        segundo = self.renovador(False, api_s := Api(trabalho=1))
        self.assertEqual(adicional.ciclo(), "principal")  # a principal começou com o adicional no meio
        self.assertEqual((visto, api_s.livres), (["nenhuma"], [False]))
        self.assertEqual(segundo.ciclo(), "ok")

    def test_adicional_ocupado_continua_dando_sinal(self):
        api = Api(trabalho=1)
        with conta.Vez(self.d / "vez", True).renovando():
            self.assertEqual(self.renovador(False, api).ciclo(), "nenhuma")
        self.assertEqual((api.livres, api.trabalho), ([False], 1))

    def test_dois_adicionais_nunca_juntos(self):
        juntos, pico, trava = [0], [0], threading.Lock()

        def executar(*_a, **_k):
            with trava:
                juntos[0] += 1
                pico[0] = max(pico[0], juntos[0])
            time.sleep(0.005)
            with trava:
                juntos[0] -= 1
            return "ok"
        apis = [Api(trabalho=15) for _ in range(3)]
        rs = [self.renovador(False, a, executar) for a in apis]
        fim = time.monotonic() + 15

        def laco(r, a):
            r.ja_executada = lambda _i: False
            while a.trabalho and time.monotonic() < fim:
                r.ciclo()
                time.sleep(0.001)
        ts = [threading.Thread(target=laco, args=x) for x in zip(rs, apis)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual((pico[0], [a.trabalho for a in apis]), (1, [0, 0, 0]))

    def test_pasta_da_vez_quebrada(self):
        """A principal segue; o adicional fica parado e avisa uma vez."""
        (self.d / "vez").write_text("arquivo no lugar da pasta")
        avisos = []
        api_p, api_a = Api(trabalho=1), Api(trabalho=1)
        self.assertEqual(self.renovador(True, api_p).ciclo(), "ok")
        r = self.renovador(False, api_a)
        r.dep.vez.avisar = avisos.append
        self.assertEqual([r.ciclo(), r.ciclo()], ["nenhuma", "nenhuma"])
        self.assertEqual((api_a.livres, len(avisos)), ([False, False], 1))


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
