"""Uma ou mais contas do SIAA. Só contas fictícias; a rede usada é a deste computador."""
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
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from src import conexao, contas, renovacao, session_store
from src.contas import Fora, Gestor, Recusa
from src.session_service import app

RAIZ = Path(__file__).resolve().parents[1]
AF = ["academico", "financeiro"]
H = {"Authorization": "Bearer t"}


class Relogio:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class Conta:
    """Instância fictícia. ``modo``: ok, expirada, fora."""
    def __init__(self, nome, relogio, ativa=True, grupo=None):
        self.id, self.ativa, self.r, self.grupo = nome, ativa, relogio, grupo or nome
        self.modo, self.bloqueada, self.visitas = "ok", False, 0
        self.ger = {m: f"{i + 1:032x}" for i, m in enumerate(AF)}
        self.queda, self.visto, self.manutencao = dict.fromkeys(AF), relogio(), []
        self.versao = 1

    def iso(self, t):
        return conexao.iso(datetime.fromtimestamp(t, timezone.utc))

    def estado(self):
        self.visitas += 1
        if self.modo == "fora":
            raise Fora("sem_resposta")
        ok = self.modo == "ok"
        return {"versao": self.versao, "sessao": self.id, "grupo_conta": self.grupo, "valido_ate": self.iso(self.r() + 30), "conta": {"bloqueada": self.bloqueada},
                "modulos": {m: {"estado": "valida" if ok else "expirada", "pode_iniciar": ok and m not in self.manutencao, "geracao": self.ger[m],
                                "ultima_queda": self.queda[m], "ultima_confirmacao": self.iso(self.visto)} for m in AF}}

    def cookie(self, m):
        if self.modo == "fora":
            raise Fora("sem_resposta")
        return f"JSESSIONID=ficticio-{self.id}-{m}", self.ger[m]


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        for p in (mock.patch.object(session_store, "COOKIES_DIR", self.d), mock.patch.object(session_store, "COOKIE_FILES", {m: self.d / f"{m}.txt" for m in AF}),
                  mock.patch.dict(os.environ, {"SIAA_SESSION_TOKEN": "t"}), mock.patch.object(contas, "_GESTOR", None)):
            p.start()
            self.addCleanup(p.stop)
        for k in ("SIAA_GESTOR_CONTAS", "SIAA_CONTA_ID", "SIAA_GRUPO_CONTA", "SIAA_SESSION_ALLOW_UNAUTHENTICATED"):
            os.environ.pop(k, None)
        self.r = Relogio()
        self.um, self.dois = Conta("principal", self.r), Conta("conta2", self.r)

    def g(self, *c):
        return Gestor(list(c) or [self.um, self.dois], self.r)

    def recusa(self, motivo, f, *a):
        with self.assertRaises(Recusa) as e:
            f(*a)
        self.assertEqual(e.exception.motivo, motivo)


class UmaConta(Base):
    def test_sem_cadastro_so_a_principal_sem_rede_nem_aviso(self):
        with mock.patch("requests.Session", side_effect=AssertionError("rede")):
            g = Gestor()
            insts, aviso = g.instancias()
            r = g.resumo()
        self.assertEqual(([i.id for i in insts], aviso), (["principal"], None))
        self.assertEqual([c["conta"] for c in r["contas"]], ["principal"])
        self.assertNotIn("aviso", r)
        self.assertEqual(list(self.d.glob("contas*")), [])

    def test_ciclo_completo(self):
        g = self.g(self.um)
        r = g.reservar(AF)
        for m in AF:
            self.assertIn("principal", g.cookie(r["id"], m)["cookie"])
        self.recusa("ocupado", g.reservar, AF)
        g.pedido(r["id"], 20)
        g.resposta(r["id"], "ok")
        g.entregar(r["id"])
        self.assertTrue(g.liberar(r["id"])["liberada"])
        self.assertFalse(g.liberar(r["id"])["liberada"])
        self.assertEqual(g.reservar(["academico"])["conta"], "principal")

    def test_rotas_nao_existem_desligadas(self):
        c = app.test_client()
        for metodo, rota in (("get", "/contas"), ("post", "/contas/reservas"), ("delete", "/contas/reservas/x"), ("get", "/contas/reservas/x/cookie/academico")):
            self.assertEqual(getattr(c, metodo)(rota, headers=H).status_code, 404)
        self.assertIsNone(contas._GESTOR)


class SegundaConta(Base):
    def test_duas_contas_duas_consultas(self):
        g = self.g()
        self.assertEqual([g.reservar(AF)["conta"], g.reservar(AF)["conta"]], ["principal", "conta2"])
        self.recusa("ocupado", g.reservar, AF)

    def test_segunda_com_problema_nao_afeta_a_principal(self):
        for nome, mexer in {"desativada": lambda c: setattr(c, "ativa", False), "expirada": lambda c: setattr(c, "modo", "expirada"),
                            "fora": lambda c: setattr(c, "modo", "fora"), "outra versao": lambda c: setattr(c, "versao", 2)}.items():
            with self.subTest(nome):
                (self.d / "contas_reservas.json").unlink(missing_ok=True)
                self.dois = Conta("conta2", self.r)
                mexer(self.dois)
                g = self.g()
                a = g.reservar(AF)
                self.assertEqual(a["conta"], "principal")
                self.recusa("ocupado", g.reservar, AF)
                g.entregar(a["id"])
                g.liberar(a["id"])
                self.assertEqual(g.reservar(AF)["conta"], "principal")
                if nome == "desativada":
                    g.resumo()
                    self.assertEqual(self.dois.visitas, 0)

    def test_principal_com_problema_a_segunda_atende(self):
        for modo in ("expirada", "fora"):
            self.um.modo = modo
            g = self.g()
            r = g.reservar(AF)
            self.assertEqual(r["conta"], "conta2")
            g.liberar(r["id"])

    def test_fora_nao_e_chamada_a_cada_consulta(self):
        self.dois.modo = "fora"
        g = self.g()
        g.reservar(AF, 90)
        for _ in range(20):
            self.recusa("ocupado", g.reservar, AF)
        self.assertEqual(self.dois.visitas, 1)
        self.r.t += contas.ESPERA_FORA_S
        self.dois.modo = "ok"
        self.assertEqual(g.reservar(AF)["conta"], "conta2")

    def test_duas_instancias_da_mesma_conta_so_a_primeira_vale(self):
        self.dois.grupo = "principal"
        g = self.g()
        r = g.reservar(AF)
        self.recusa("ocupado", g.reservar, AF)
        self.assertEqual(g.resumo()["contas"][1]["situacao"], "conta_repetida")
        g.liberar(r["id"])
        self.recusa("indisponivel", g.reservar, AF, 90, "conta2")

    def test_instancia_que_responde_por_outra_conta(self):
        with mock.patch.object(self.dois, "estado", self.um.estado):
            self.recusa("indisponivel", self.g().reservar, AF, 90, "conta2")

    def test_bloqueada_com_sessao_viva_aparece_no_resumo(self):
        """Bloqueio impede renovar; a sessão que ainda vale continua servindo."""
        self.dois.bloqueada = True
        self.assertEqual(self.g().resumo()["contas"][1]["situacao"], "bloqueada")
        self.assertEqual(self.g().reservar(AF, 90, "conta2")["conta"], "conta2")


class Durante(Base):
    def test_mudancas_encerram_a_reserva_e_ela_nao_volta(self):
        casos = {
            "geracao_mudou": lambda c: c.ger.update(academico="f" * 32), "sessao_fora": lambda c: setattr(c, "modo", "fora"),
            "sessao_expirada": lambda c: c.queda.update(financeiro="2027-01-15T08:00:00Z"), "sessao_sem_permissao": lambda c: setattr(c, "manutencao", ["academico"]),
        }
        for motivo, mexer in casos.items():
            for f, args in (("cookie", ("academico",)), ("pedido", (10,)), ("entregar", ())):
                with self.subTest(motivo, f=f):
                    self.um = Conta("principal", self.r)
                    antes = (dict(self.um.ger), dict(self.um.queda))
                    g = self.g(self.um)
                    r = g.reservar(AF)["id"]
                    mexer(self.um)
                    self.recusa(motivo, getattr(g, f), r, *args)
                    self.um.modo, self.um.manutencao, (self.um.ger, self.um.queda) = "ok", [], antes
                    self.r.t += contas.ESPERA_FORA_S
                    self.recusa(motivo, g.entregar, r)   # a sessão voltou, a reserva não
                    g.liberar(r)

    def test_tela_de_login_vista_pelo_consumidor(self):
        g = self.g(self.um)
        r = g.reservar(AF)["id"]
        g.pedido(r, 10)
        g.resposta(r, "login")
        self.recusa("sessao_expirada", g.entregar, r)
        g.liberar(r)
        self.r.t += 10
        self.recusa("indisponivel", g.reservar, AF)   # a API ainda acha que vale
        self.um.visto = self.r()
        self.assertTrue(g.reservar(AF))

    def test_pedido_sem_resposta_deixa_a_conta_de_quarentena(self):
        for fim in ("liberar", "vencer"):
            with self.subTest(fim):
                (self.d / "contas_reservas.json").unlink(missing_ok=True)
                t0 = self.r()
                self.um, self.dois = Conta("principal", self.r), Conta("conta2", self.r)
                g = self.g()
                r = g.reservar(AF, 60)["id"]
                g.pedido(r, 40)
                self.recusa("pedido_em_aberto", g.pedido, r, 5)
                self.recusa("pedido_em_aberto", g.entregar, r)
                if fim == "liberar":
                    g.liberar(r)
                else:
                    self.r.t += 61
                self.assertEqual(g.reservar(AF)["conta"], "conta2")
                self.assertEqual(g.resumo()["contas"][0]["ocupacao"], "quarentena")
                self.r.t = t0 + 40 + contas.QUARENTENA_S - 1
                self.recusa("ocupado", g.reservar, AF, 90, "principal")
                self.r.t += 2
                self.assertEqual(g.reservar(AF, 90, "principal")["conta"], "principal")

    def test_prazo_e_valores(self):
        g = self.g(self.um)
        r = g.reservar(AF, 30)["id"]
        self.recusa("nao_cabe_no_prazo", g.pedido, r, 30)
        for v in (0, -1, 121, True, "5", None, float("nan")):
            self.recusa("limite_invalido", g.pedido, r, v)
        self.recusa("resultado_invalido", g.resposta, r, "timeout")
        self.r.t += 30
        self.recusa("reserva_vencida", g.entregar, r)
        for m in ([], ["inscricoes"], "academico", None, [1], [["a"]]):
            self.recusa("modulos_invalidos", g.reservar, m)
        for s in (0, 301, True, "9", None, float("nan")):
            self.recusa("segundos_invalidos", g.reservar, AF, s)

    def test_reserva_so_do_academico_ocupa_a_conta(self):
        g = self.g(self.um)
        r = g.reservar(["academico"])
        self.recusa("ocupado", g.reservar, ["financeiro"])
        self.recusa("modulo_fora_da_reserva", g.cookie, r["id"], "financeiro")


class Reinicio(Base):
    def test_reservas_e_quarentena_sobrevivem(self):
        g = self.g(self.um)
        r = g.reservar(AF, 60)["id"]
        g.pedido(r, 30)
        novo = self.g(self.um)
        self.recusa("ocupado", novo.reservar, AF)
        novo.resposta(r, "ok")
        novo.entregar(r)
        novo.pedido(r, 20)
        novo.liberar(r)
        self.recusa("ocupado", self.g(self.um).reservar, AF)

    def test_arquivo_ilegivel_espera_antes_de_usar(self):
        for texto in ("{", "[]", '{"reservas": {"x": {}}, "quarentena": {}, "quedas": {}}', "\0\0"):
            with self.subTest(texto):
                (self.d / "contas_reservas.json").write_text(texto)
                g = self.g(self.um)
                self.recusa("ocupado", g.reservar, AF)
                self.r.t += contas.RESERVA_MAX_S + contas.QUARENTENA_S
                self.assertTrue(g.reservar(AF))

    def test_arquivo_nao_tem_cookie(self):
        g = self.g()
        g.cookie(g.reservar(AF)["id"], "academico")
        self.assertNotIn("JSESSIONID", (self.d / "contas_reservas.json").read_text())


class Corrida(Base):
    def test_nunca_duas_consultas_na_mesma_conta(self):
        g, uso, pico, trava, total, erros = self.g(), {}, {}, threading.Lock(), [0], []
        original = Conta.estado

        def estado(c):
            time.sleep(0.0005)
            return original(c)

        def laco():
            for _ in range(5):
                while True:
                    try:
                        r = g.reservar(AF)
                        break
                    except Recusa:
                        time.sleep(0.002)
                c = r["conta"]
                with trava:
                    uso[c] = uso.get(c, 0) + 1
                    pico[c] = max(pico.get(c, 0), uso[c])
                    total[0] += 1
                try:
                    g.pedido(r["id"], 5)
                    g.resposta(r["id"], "ok")
                    g.entregar(r["id"])
                except Recusa as e:
                    erros.append(e.motivo)
                with trava:
                    uso[c] -= 1
                g.liberar(r["id"])
        with mock.patch.object(Conta, "estado", estado):
            ts = [threading.Thread(target=laco) for _ in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual((pico, erros), ({"principal": 1, "conta2": 1}, []))
        self.assertEqual(total[0], 40)


class Servidor:
    """API de outra conta de mentira, neste computador."""
    def __init__(self, status=200, corpo=b"{}", espera=0.0, destino=None):
        fora = self
        self.vistos = []

        class R(BaseHTTPRequestHandler):
            def do_GET(self):
                fora.vistos.append(self.path)
                time.sleep(espera)
                try:
                    self.send_response(status)
                    if destino:
                        self.send_header("Location", destino)
                    self.send_header("Content-Length", str(len(corpo)))
                    self.end_headers()
                    self.wfile.write(corpo)
                except OSError:
                    pass

            def log_message(self, *_):
                pass
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), R)
        self.url = f"http://127.0.0.1:{self.s.server_port}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.s.shutdown()
        self.s.server_close()


class Rede(Base):
    def remota(self, url):
        contas.token_path("conta2").parent.mkdir(exist_ok=True)
        contas.token_path("conta2").write_text("ficticio")
        return contas.Remota({"id": "conta2", "url": url, "ativa": True})

    def test_falhas_viram_fora_com_codigo_fixo(self):
        for motivo, k in {"token_recusado": dict(status=401), "resposta_invalida": dict(corpo=b"<html>"), "sem_resposta": dict(espera=0.6)}.items():
            with self.subTest(motivo), Servidor(**k) as s, mock.patch.object(contas, "TEMPO_HTTP", (0.3, 0.3)):
                with self.assertRaises(Fora) as e:
                    self.remota(s.url).estado()
                self.assertEqual(str(e.exception), motivo)

    def test_token_nao_segue_redirecionamento(self):
        with Servidor() as alvo, Servidor(status=302, destino=alvo.url) as s:
            with self.assertRaises(Fora):
                self.remota(s.url).estado()
            self.assertEqual((alvo.vistos, len(s.vistos)), ([], 1))

    def test_segunda_lenta_nao_segura_quem_ja_usa_a_principal(self):
        with Servidor(espera=1.0) as s:
            g = self.g(self.um, self.remota(s.url))
            r = g.reservar(AF)["id"]
            t = threading.Thread(target=lambda: self.recusa("ocupado", g.reservar, AF))
            t.start()
            time.sleep(0.15)
            ini = time.monotonic()
            g.pedido(r, 5)
            g.resposta(r, "ok")
            g.entregar(r)
            self.assertLess(time.monotonic() - ini, 0.5)
            self.assertTrue(t.is_alive())
            t.join()

    def test_sem_token_nao_chama(self):
        with Servidor() as s:
            i = self.remota(s.url)
            contas.token_path("conta2").unlink()
            with self.assertRaises(Fora):
                i.estado()
            self.assertEqual(s.vistos, [])


class Informado(Base):
    """GET /sessao/estado."""
    def estado(self, estado="valida", idade=60, ren=None, **env):
        agora = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)
        v = conexao.iso(agora - timedelta(seconds=idade))
        for m in AF:
            session_store.save_module_cookies(m, f"JSESSIONID=ficticio-{m}", publicacao_id="a" * 32)
        with mock.patch.object(conexao, "status_publico", lambda _a: {"modulos": {m: {"estado": estado, "ultima_confirmacao": v} for m in AF}}), \
                mock.patch.object(conexao, "ler_eventos", lambda: [{"em": "2027-01-15T10:00:00Z", "modulo": "academico", "classe": "sessao_expirada"}]), \
                mock.patch.object(renovacao, "status", lambda _a: {"estado": "monitorando", "execucao_atual": None, **(ren or {})}), mock.patch.dict(os.environ, env):
            return contas.estado_local(agora)

    def pode(self, **k):
        return [x["pode_iniciar"] for x in self.estado(**k)["modulos"].values()]

    def test_valida_e_segura(self):
        e = self.estado()
        self.assertEqual([x["pode_iniciar"] for x in e["modulos"].values()], [True, True])
        self.assertEqual((e["sessao"], e["grupo_conta"], e["modulos"]["academico"]["ultima_queda"], e["modulos"]["financeiro"]["ultima_queda"]),
                         ("principal", "principal", "2027-01-15T10:00:00Z", None))
        self.assertNotIn("JSESSIONID", json.dumps(e))
        self.assertTrue(contas._conferir_estado(e, "principal", datetime(2027, 1, 15, 12, tzinfo=timezone.utc)))

    def test_na_duvida_nao(self):
        self.assertEqual(self.pode(estado="expirada"), [False, False])
        self.assertEqual(self.pode(estado="desatualizada"), [False, False])
        self.assertEqual(self.pode(idade=contas.VALIDADE_S + 1), [False, False])
        self.assertEqual(self.pode(idade=-3600), [False, False])
        self.assertEqual(self.pode(ren={"execucao_atual": {"estado": "em_execucao", "modulos_solicitados": ["academico"]}}), [False, True])
        self.assertEqual(self.pode(ren={"execucao_atual": {"estado": "atribuida", "modulos_solicitados": None}}), [False, False])

    def test_sessao_colada_a_mao_sem_publicacao_nao_serve(self):
        with mock.patch.object(session_store, "publicacao_id_valido", lambda _v: False):
            self.assertEqual(self.pode(), [False, False])

    def test_nome_da_conta(self):
        e = self.estado(SIAA_CONTA_ID="conta2", SIAA_GRUPO_CONTA="grupo_b")
        self.assertEqual((e["sessao"], e["grupo_conta"]), ("conta2", "grupo_b"))
        e = self.estado(SIAA_CONTA_ID="alguem@ficticio.test", SIAA_GRUPO_CONTA="alguem@ficticio.test")
        self.assertEqual((e["sessao"], e["grupo_conta"]), ("principal", "principal"))

    def test_rota_real_sem_dados(self):
        c = app.test_client()
        self.assertEqual(c.get("/sessao/estado").status_code, 401)
        antes = {p.name for p in self.d.iterdir()}
        r = c.get("/sessao/estado", headers=H)
        self.assertEqual((r.status_code, [x["pode_iniciar"] for x in r.get_json()["modulos"].values()]), (200, [False, False]))
        self.assertEqual([p.name for p in self.d.iterdir() if p.name not in antes and not p.name.startswith(".")], [])


class Rotas(Base):
    def test_fluxo_http(self):
        with mock.patch.dict(os.environ, {"SIAA_GESTOR_CONTAS": "1"}), mock.patch.object(contas, "_GESTOR", self.g()):
            c = app.test_client()
            self.assertEqual(c.get("/contas").status_code, 401)
            r = c.post("/contas/reservas", json={"modulos": AF}, headers=H)
            self.assertEqual(r.status_code, 201)
            b = f"/contas/reservas/{r.get_json()['id']}"
            self.assertEqual(c.get(b + "/cookie/academico", headers=H).status_code, 200)
            self.assertEqual(c.get(b + "/cookie/outro", headers=H).status_code, 400)
            self.assertEqual(c.post(b + "/pedido", json={"limite_s": 20}, headers=H).status_code, 200)
            self.assertEqual(c.post(b + "/entregar", headers=H).get_json(), {"error": "pedido_em_aberto"})
            self.assertEqual(c.post(b + "/resposta", json={"resultado": "ok"}, headers=H).status_code, 200)
            self.assertEqual(c.post(b + "/entregar", headers=H).status_code, 200)
            self.assertEqual(c.delete(b, headers=H).get_json()["liberada"], True)
            self.assertEqual(c.post(b + "/entregar", headers=H).status_code, 409)
            for corpo in ({"modulos": AF, "x": 1}, [], None):
                self.assertEqual(c.post("/contas/reservas", json=corpo, headers=H).status_code, 400)


class Cadastro(Base):
    def cmd(self, *a, entrada="token-ficticio\n"):
        o = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(entrada)), redirect_stdout(o):
            rc = contas.main(list(a))
        self.assertNotIn("token-ficticio", o.getvalue())
        return rc

    def test_ciclo_de_vida_sem_reiniciar(self):
        g = Gestor()

        def ids():
            return [(i.id, i.ativa) for i in g.instancias()[0]]
        self.assertEqual(ids(), [("principal", True)])
        self.assertEqual(self.cmd("cadastrar", "conta2", "http://siaa-conta2-session-api:5056"), 0)
        self.assertEqual(ids(), [("principal", True), ("conta2", False)])
        self.assertEqual(self.cmd("cadastrar", "conta2", "https://outra.ficticio.test"), 2)
        with mock.patch.object(contas.Remota, "estado", side_effect=Fora("sem_resposta")):
            self.assertEqual(self.cmd("ativar", "conta2"), 1)   # ninguém responde: continua desativada
        self.assertEqual(ids()[1], ("conta2", False))
        self.dois.r = time.time
        self.dois.visto = time.time()
        with mock.patch.object(contas.Remota, "estado", lambda _s: self.dois.estado()):
            self.dois.grupo = "principal"
            self.assertEqual(self.cmd("ativar", "conta2"), 1)   # a mesma conta da principal
            self.dois.grupo = "conta2"
            self.assertEqual(self.cmd("ativar", "conta2"), 0)
        self.assertEqual(ids()[1], ("conta2", True))
        self.assertEqual(self.cmd("remover", "conta2"), 2)
        self.assertEqual(self.cmd("desativar", "conta2"), 0)
        self.assertEqual(self.cmd("remover", "conta2"), 0)
        self.assertEqual((ids(), contas.token_path("conta2").exists()), ([("principal", True)], False))

    def test_recusas(self):
        for i, u in (("principal", "https://a.test"), ("x@y.test", "https://a.test"), ("conta2", "http://a.test"), ("conta2", "http://127.0.0.1:5056"), ("conta2", "https://a.test/x"),
                     ("conta2", "https://u:p@a.test"), ("conta2", "https://a.test?t=1"), ("conta2", "ftp://a"), ("conta2", "http://localhost:1")):
            self.assertEqual(self.cmd("cadastrar", i, u), 2, (i, u))
        self.assertEqual(self.cmd("cadastrar", "conta2", "https://a.test", entrada=""), 2)
        self.assertFalse(contas.cadastro_path().exists())

    def test_conta_desativada_nao_pinga_nem_alerta(self):
        for ativa, esperado in (("", "sleep"), ("0", "sleep"), ("1", "src.alertas")):
            visto = []
            with mock.patch.dict(os.environ, {"SIAA_CONTA_ATIVA": ativa}), redirect_stdout(io.StringIO()):
                contas.rodar("src.alertas", "--x", trocar=lambda _p, args: visto.append(args))
            self.assertIn(esperado, visto[0])
            self.assertEqual("--x" in visto[0], ativa == "1")
        self.assertEqual(self.cmd("rodar", "src.outro"), 2)

    def test_cadastro_estragado_deixa_a_principal(self):
        for t in ("{", "[]", '{"versao": 2, "contas": []}', '{"versao": 1, "contas": [{"id": "conta2"}]}'):
            contas.cadastro_path().write_text(t)
            insts, aviso = Gestor().instancias()
            self.assertEqual([i.id for i in insts], ["principal"])
            self.assertTrue(aviso)


@unittest.skipUnless(shutil.which("docker") and (RAIZ / "docker-compose.conta.yml").exists(), "sem docker compose")
class Implantacao(unittest.TestCase):
    def compose(self, arquivo, **env):
        limpo = {k: v for k, v in os.environ.items() if not k.startswith(("SIAA_", "COMPOSE_"))}
        r = subprocess.run(["docker", "compose", "-f", str(RAIZ / arquivo), "config", "--format", "json"], env={**limpo, **env}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_desligada_por_padrao_e_separada(self):
        self.assertFalse(self.compose("docker-compose.conta.yml").get("services"))
        um = self.compose("docker-compose.yml")
        self.assertEqual(um["services"]["session-api"]["environment"]["SIAA_GESTOR_CONTAS"], "0")
        dois, tres = (self.compose("docker-compose.conta.yml", COMPOSE_PROFILES="conta", SIAA_CONTA_ID=i) for i in ("conta2", "conta3"))
        self.assertEqual(set(dois["services"]), {"keepalive", "session-api", "alertas"})
        partes = []
        for c in (um, dois, tres):
            s = c["services"]["session-api"]
            nomes = {a for r in s["networks"].values() for a in (r or {}).get("aliases") or []}
            self.assertTrue(nomes)
            partes.append(nomes | {c["volumes"]["cookies"]["name"], c["name"]})
        self.assertFalse(partes[0] & partes[1] or partes[1] & partes[2] or partes[0] & partes[2])
        self.assertFalse([p for s in dois["services"].values() for p in s.get("ports") or []])
        self.assertNotIn("SIAA_GESTOR_CONTAS", dois["services"]["session-api"]["environment"])
        for n, modulo in (("keepalive", "src.session_keepalive"), ("alertas", "src.alertas")):
            self.assertEqual(dois["services"][n]["command"], ["python", "-m", "src.contas", "rodar"] + um["services"][n]["command"][2:])
            self.assertEqual(dois["services"][n]["environment"]["SIAA_CONTA_ATIVA"], "0")
            self.assertEqual(um["services"][n]["command"][:3], ["python", "-m", modulo])
        # Mesma configuração da principal, salvo o nome da conta.
        for n, s in dois["services"].items():
            a, b = dict(um["services"][n]["environment"]), dict(s["environment"])
            a.pop("SIAA_GESTOR_CONTAS", None)
            for k in ("SIAA_CONTA_ID", "SIAA_GRUPO_CONTA", "SIAA_CONTA_ATIVA"):
                b.pop(k, None)
            self.assertEqual(a, b, n)


if __name__ == "__main__":
    unittest.main()
