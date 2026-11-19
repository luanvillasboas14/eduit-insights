"""Modo JSF do keepalive (POST AJAX execute=@none), com respostas fictícias.

Travas, CAS e vínculo reais; só o HTTP ao SIAA é simulado (Session.get/post).
Cookies, ViewStates e ids são fictícios. Sem rede.
"""

from __future__ import annotations

import io
import json
import logging
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

from src import session_jsf as jsf
from src import session_keepalive as ka
from src import session_store

_ID = "c" * 32
_COOKIE = "JSESSIONID=jsid-ficticio; TS01aaaa=ts-antigo; f5_cspm=cspm-antigo"
_ACAO_ACAD = "/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf"
_ACAO_FIN = "/siaa_financeiro/secure/fin/wteseve02/consultaTesouraria.jsf"
_VALORES = (
    "jsid-ficticio", "ts-antigo", "cspm-antigo", "ts-novo", "outro-jsid",
    "vs-um-ficticio", "vs-dois-ficticio", "vs-tres-ficticio",
)


def _pagina(form_id: str, acao: str, view_state: str = "vs-um-ficticio", extra: str = "") -> str:
    return (
        "<html><head><title>SIAA</title></head><body>"
        f'<form id="{form_id}" name="{form_id}" method="post" action="{acao}" '
        'enctype="application/x-www-form-urlencoded">'
        f'<input type="hidden" name="{form_id}" value="{form_id}" />'
        '<input type="hidden" name="javax.faces.ViewState" id="j_id1:javax.faces.ViewState:0" '
        f'value="{view_state}" autocomplete="off" />'
        f"</form>{extra}</body></html>"
    )


def _partial(view_state: str = "vs-dois-ficticio") -> str:
    return (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        '<partial-response id="j_id1"><changes>'
        f'<update id="j_id1:javax.faces.ViewState:0"><![CDATA[{view_state}]]></update>'
        "</changes></partial-response>"
    )


_VIEW_EXPIRED = (
    "<?xml version='1.0' encoding='UTF-8'?>\n<partial-response><error>"
    "<error-name>class javax.faces.application.ViewExpiredException</error-name>"
    "<error-message><![CDATA[viewId:/x.jsf - View /x.jsf could not be restored.]]></error-message>"
    "</error></partial-response>"
)


class _Resp:
    def __init__(self, status: int = 200, text: str = "", headers: dict | None = None) -> None:
        self.status_code = status
        self.text = text
        self.headers = headers or {"Content-Type": "text/xml;charset=UTF-8"}


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._old_files = dict(session_store.COOKIE_FILES)
        self._old_dir = session_store.COOKIES_DIR
        self._old_status = ka._STATUS_FILE
        self._old_hist = ka._HISTORY_FILE
        self._tmp = None
        self._preparar()

    def _preparar(self) -> None:
        """Diretório e HTTP simulados novos (usado também entre subtestes)."""
        if self._tmp is not None:
            self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        ka._STATUS_FILE = root / "keepalive_status.txt"
        ka._HISTORY_FILE = root / "keepalive_history.tsv"
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {
            "academico": root / "academico.txt",
            "financeiro": root / "financeiro.txt",
        }
        self.gets: list[str] = []
        self.posts: list[dict] = []
        self.pagina = {
            "academico": _pagina("formPrincipal", _ACAO_ACAD),
            "financeiro": _pagina("form", _ACAO_FIN),
        }
        self.resposta_get = None
        self.resposta_post: _Resp | Exception = _Resp(200, _partial())
        self.set_cookie_get: list[tuple[str, str]] = []
        self.set_cookie_post: list[tuple[str, str]] = []
        self.durante_post = None

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        ka._STATUS_FILE = self._old_status
        ka._HISTORY_FILE = self._old_hist
        self._tmp.cleanup()

    # --- HTTP simulado -------------------------------------------------------

    def _get(self, sessao, url, **kw):
        self.gets.append(url)
        host = urlsplit(url).hostname
        for nome, valor in self.set_cookie_get:
            sessao.cookies.set(nome, valor, domain=host, path="/")
        if self.resposta_get is not None:
            return self.resposta_get
        modulo = "financeiro" if "siaa_financeiro" in url else "academico"
        return _Resp(200, self.pagina[modulo], {"Content-Type": "text/html;charset=UTF-8"})

    def _post(self, sessao, url, **kw):
        self.posts.append({"url": url, **kw})
        if self.durante_post is not None:
            self.durante_post()
        if isinstance(self.resposta_post, Exception):
            raise self.resposta_post
        host = urlsplit(url).hostname
        for nome, valor in self.set_cookie_post:
            sessao.cookies.set(nome, valor, domain=host, path="/")
        return self.resposta_post

    def ciclo(self, module: str = "academico", modo: str = "jsf", agora_ms: int | None = None) -> dict:
        teste = self

        def get(sessao, url, **kw):
            return teste._get(sessao, url, **kw)

        def post(sessao, url, **kw):
            return teste._post(sessao, url, **kw)

        with patch.object(requests.Session, "get", get), patch.object(requests.Session, "post", post):
            return ka.keepalive_once(module, modo=modo, jitter_minutos=0, agora_ms=agora_ms)

    # --- estado ---------------------------------------------------------------

    def publicar(self, module: str = "academico", cookie: str = _COOKIE, publicacao_id: str = _ID) -> None:
        session_store.save_module_cookies(module, cookie, publicacao_id=publicacao_id)

    def cookie(self, module: str = "academico") -> str:
        return session_store.read_module_cookies(module)

    def visao(self, module: str = "academico") -> dict:
        caminho = session_store._jsf_view_path(module)
        return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}

    def estado(self) -> str:
        return session_store.ler_disponibilidade().get("estado")


class CicloJsfTest(_Base):
    def test_get_inicial_abre_a_visao_e_o_ciclo_seguinte_so_pinga(self) -> None:
        self.publicar()
        r1 = self.ciclo()
        self.assertEqual((r1["classe"], r1["etapa"], r1["motivo"]), ("disponivel", "get_inicial", "visao_aberta"))
        self.assertEqual((len(self.gets), len(self.posts)), (1, 0))
        visao = self.visao()
        self.assertEqual((visao["form_id"], visao["view_state"]), ("formPrincipal", "vs-um-ficticio"))
        self.assertTrue(visao["action"].endswith(_ACAO_ACAD))

        r2 = self.ciclo()
        self.assertEqual((len(self.gets), len(self.posts)), (1, 1))
        self.assertEqual((r2["classe"], r2["etapa"], r2["motivo"]), ("disponivel", "ping", "ping_ok"))
        enviado = self.posts[0]
        self.assertEqual(
            enviado["data"],
            {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": "formPrincipal",
                "javax.faces.partial.execute": "@none",
                "javax.faces.partial.render": "@none",
                "formPrincipal": "formPrincipal",
                "javax.faces.ViewState": "vs-um-ficticio",
            },
        )
        self.assertEqual(enviado["headers"]["Faces-Request"], "partial/ajax")
        self.assertEqual(enviado["timeout"], jsf.TIMEOUT_PING)
        self.assertFalse(enviado["allow_redirects"])
        self.assertEqual(self.visao()["view_state"], "vs-dois-ficticio")
        self.assertEqual(self.cookie(), _COOKIE)

    def test_financeiro_usa_o_proprio_formulario(self) -> None:
        self.publicar("financeiro")
        self.ciclo("financeiro")
        self.ciclo("financeiro")
        corpo = self.posts[0]["data"]
        self.assertEqual((corpo["javax.faces.source"], corpo["form"]), ("form", "form"))
        self.assertNotIn("formPrincipal", corpo)
        self.assertIn(_ACAO_FIN, self.posts[0]["url"])

    def test_formulario_esperado_ausente_nao_e_adivinhado(self) -> None:
        self.publicar("financeiro")
        self.pagina["financeiro"] = _pagina("formPrincipal", _ACAO_FIN)
        for _ in range(2):
            r = self.ciclo("financeiro")
            self.assertEqual((r["classe"], r["etapa"], r["motivo"]), ("disponivel", "get_inicial", "formulario_ausente"))
        self.assertEqual((len(self.gets), len(self.posts)), (2, 0))
        self.assertEqual(self.visao("financeiro"), {})

    def test_rotacao_de_cookie_e_viewstate_mantem_o_vinculo(self) -> None:
        self.publicar()
        self.ciclo()
        self.set_cookie_post = [("TS01aaaa", "ts-novo")]
        self.resposta_post = _Resp(200, _partial("vs-tres-ficticio"))
        r = self.ciclo()
        self.assertEqual((r["classe"], r["rotated"], r["persisted"]), ("disponivel", ["TS01aaaa"], True))
        self.assertIn("TS01aaaa=ts-novo", self.cookie())
        conteudo, vinculo = session_store.read_module_state("academico")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"], vinculo["consistente"]), (_ID, "sonda", True))
        self.assertEqual(self.visao()["view_state"], "vs-tres-ficticio")
        self.assertEqual(self.visao()["jsessionid_sha"], session_store.hash_jsessionid(conteudo))

    def test_cookie_sem_mudanca_nao_regrava_nem_troca_o_vinculo(self) -> None:
        self.publicar()
        self.ciclo()
        self.ciclo()
        _conteudo, vinculo = session_store.read_module_state("academico")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), (_ID, "publicacao"))


class ClassificacaoTest(_Base):
    def _apos_visao(self) -> None:
        self.publicar()
        self.ciclo()

    def test_sessao_expirada(self) -> None:
        for resposta in (
            _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"}),
            _Resp(200, "<partial-response><redirect url=\"https://siaa.cruzeirodosul.edu.br/my.policy\"/></partial-response>"),
            _Resp(200, "<partial-response><changes><update id=\"formPrincipal\"><![CDATA["
                       "<form action=\"j_security_check\"><input name=\"j_username\"/></form>]]></update></changes></partial-response>"),
            _Resp(200, "<html><form action=\"/my.policy\"><input name=\"j_password\"/></form></html>"),
        ):
            with self.subTest(status=resposta.status_code, corpo=resposta.text[:30]):
                self._preparar()
                self._apos_visao()
                self.resposta_post = resposta
                # o GET de confirmacao tambem mostra login
                self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
                r = self.ciclo()
                self.assertEqual((r["classe"], r["etapa"], r["motivo"]),
                                 ("sessao_expirada", "get_inicial", "login_confirmado_get"))
                self.assertEqual(self.cookie(), _COOKIE)
                self.assertEqual(self.estado(), "expirada")

    def test_view_expired_nao_e_falta_de_login(self) -> None:
        self._apos_visao()
        self.resposta_post = _Resp(200, _VIEW_EXPIRED)
        self.set_cookie_post = [("JSESSIONID", "outro-jsid")]
        self.pagina["academico"] = _pagina("formPrincipal", _ACAO_ACAD, view_state="vs-tres-ficticio")
        r = self.ciclo()
        # o mesmo ciclo refaz o GET inicial, que decide a sessão
        self.assertTrue(r["visao_expirada"])
        self.assertTrue(r["jsessionid_novo"])
        self.assertEqual((r["classe"], r["etapa"], r["motivo"]), ("disponivel", "get_inicial", "visao_aberta"))
        self.assertEqual((len(self.gets), len(self.posts)), (2, 1))
        self.assertNotEqual(self.estado(), "expirada")
        # o JSESSIONID da resposta expirada não foi aceito
        self.assertEqual(self.cookie(), _COOKIE)
        self.assertEqual(self.visao()["view_state"], "vs-tres-ficticio")

    def test_view_expired_seguida_de_get_com_login_e_sessao_expirada(self) -> None:
        self._apos_visao()
        self.resposta_post = _Resp(200, _VIEW_EXPIRED)
        self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
        r = self.ciclo()
        self.assertEqual((r["classe"], r["etapa"]), ("sessao_expirada", "get_inicial"))
        self.assertEqual(self.estado(), "expirada")

    def test_view_expired_com_texto_de_sessao_nao_vira_login(self) -> None:
        for corpo in (
            "<partial-response><error><error-name>javax.faces.application.ViewExpiredException</error-name>"
            "<error-message><![CDATA[A sessão expirou. Faça o login novamente.]]></error-message></error></partial-response>",
            "<html><body>ViewExpiredException: sessão expirada</body></html>",
        ):
            with self.subTest(corpo=corpo[:30]):
                self.assertEqual(jsf.classificar_ping(200, {}, corpo).classe, "visao_expirada")

    def test_view_expired_em_pausa_recupera_no_mesmo_ciclo(self) -> None:
        self._apos_visao()
        session_store.iniciar_pausa(0, 0)
        self.assertEqual(self.estado(), "pausa")
        self.resposta_post = _Resp(200, _VIEW_EXPIRED)
        r = self.ciclo(agora_ms=10**12)
        self.assertEqual((r["classe"], r["etapa"]), ("disponivel", "get_inicial"))
        self.assertNotEqual(self.estado(), "pausa")

    def test_ping_valido_encerra_a_pausa(self) -> None:
        self._apos_visao()
        session_store.iniciar_pausa(0, 0)
        r = self.ciclo(agora_ms=10**12)
        self.assertEqual((r["classe"], r["etapa"], r["persisted"]), ("disponivel", "ping", True))
        self.assertNotEqual(self.estado(), "pausa")

    def test_marcas_e_redirects(self) -> None:
        casos = (
            (200, "<partial-response><redirect url=\"/siaa_academico/login.jsf\"/></partial-response>", "sessao_expirada"),
            (401, "", "inconclusivo"),
            (403, "<html>Forbidden</html>", "inconclusivo"),
            (200, "<partial-response><changes><update id=\"x\"><![CDATA[Faça o login]]></update>"
                  "<update id=\"j_id1:javax.faces.ViewState:0\"><![CDATA[vs-dois-ficticio]]></update>"
                  "</changes></partial-response>", "disponivel"),
        )
        for status, corpo, classe in casos:
            with self.subTest(status=status, corpo=corpo[:30]):
                self.assertEqual(jsf.classificar_ping(status, {}, corpo).classe, classe)

    def test_respostas_inconclusivas(self) -> None:
        casos = (
            (_Resp(200, ""), "resposta_incompativel"),
            (_Resp(200, "<html><body>ok</body></html>"), "resposta_incompativel"),
            (_Resp(200, "<partial-response><changes></changes></partial-response>"), "viewstate_ausente"),
            (_Resp(200, "<partial-response><redirect url=\"/siaa_academico/index.jsf\"/></partial-response>"), "redirect_jsf"),
            (_Resp(200, "<partial-response><error><error-name>java.lang.NullPointerException</error-name></error></partial-response>"), "erro_jsf"),
            (_Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/siaa_academico/index.jsf"}), "redirect_outro"),
        )
        for resposta, motivo in casos:
            with self.subTest(motivo=motivo, corpo=resposta.text[:20]):
                self._preparar()
                self._apos_visao()
                self.resposta_post = resposta
                self.set_cookie_post = [("TS01aaaa", "ts-novo")]
                r = self.ciclo()
                self.assertEqual((r["classe"], r["motivo"]), ("inconclusivo", motivo))
                self.assertEqual(self.cookie(), _COOKIE)
                self.assertEqual(self.visao(), {})
                self.assertNotEqual(self.estado(), "expirada")

    def test_timeout_e_rede(self) -> None:
        for falha, motivo in ((requests.Timeout("t"), "timeout"), (requests.ConnectionError("c"), "rede")):
            with self.subTest(motivo=motivo):
                self._preparar()
                self._apos_visao()
                self.resposta_post = falha
                r = self.ciclo()
                self.assertEqual((r["classe"], r["motivo"]), ("indisponivel_siaa", motivo))
                self.assertEqual(self.cookie(), _COOKIE)
                self.assertEqual(self.visao()["view_state"], "vs-um-ficticio")
                self.assertEqual(self.estado(), "pausa")

    def test_http_200_sozinho_nao_confirma(self) -> None:
        for corpo in ("", "<partial-response/>", "<html>javax.faces</html>"):
            with self.subTest(corpo=corpo):
                self.assertNotEqual(jsf.classificar_ping(200, {}, corpo).classe, "disponivel")


class ConcorrenciaTest(_Base):
    def test_publicacao_durante_o_ping_vence(self) -> None:
        self.publicar()
        self.ciclo()
        novo = "JSESSIONID=outro-jsid; TS01aaaa=ts-novo"
        self.durante_post = lambda: self.publicar(cookie=novo, publicacao_id="d" * 32)
        self.set_cookie_post = [("TS01aaaa", "ts-antigo-da-resposta")]
        r = self.ciclo()
        self.assertEqual((r["classe"], r["motivo"], r["persisted"]), ("disponivel", "substituida", False))
        conteudo, vinculo = session_store.read_module_state("academico")
        self.assertEqual(conteudo, novo)
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), ("d" * 32, "publicacao"))
        # a resposta antiga não gravou a visão nova sobre o estado novo
        self.assertEqual(self.visao()["view_state"], "vs-um-ficticio")
        # e a visão antiga, de outra sessão, não é usada no ciclo seguinte
        self.durante_post = None
        r2 = self.ciclo()
        self.assertEqual(r2["etapa"], "get_inicial")

    def test_sonda_da_api_durante_o_ping_vence(self) -> None:
        self.publicar()
        self.ciclo()
        rotacionado = "JSESSIONID=jsid-ficticio; TS01aaaa=ts-novo; f5_cspm=cspm-antigo"
        self.durante_post = lambda: self.assertTrue(
            session_store.commit_probe_result("academico", rotacionado, _COOKIE)
        )
        self.resposta_post = _Resp(200, _partial("vs-tres-ficticio"))
        r = self.ciclo()
        self.assertEqual(r["motivo"], "substituida")
        self.assertEqual(self.cookie(), rotacionado)
        self.assertEqual(self.visao()["view_state"], "vs-um-ficticio")
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), (_ID, "sonda"))

    def test_commit_com_base_antiga_e_recusado(self) -> None:
        self.publicar()
        self.assertFalse(
            session_store.commit_jsf_result(
                "academico", "JSESSIONID=x; a=1", "JSESSIONID=x",
                {"form_id": "formPrincipal", "action": "https://siaa.cruzeirodosul.edu.br" + _ACAO_ACAD,
                 "view_state": "vs-tres-ficticio"},
            )
        )
        self.assertEqual(self.cookie(), _COOKIE)
        self.assertEqual(self.visao(), {})

    def test_falha_ao_gravar_a_visao_nao_deixa_visao_velha(self) -> None:
        self.publicar()
        self.ciclo()
        original = session_store._replace_unlocked

        def falhar_na_visao(alvo, conteudo):
            if alvo.name.endswith(".jsf_view.json"):
                raise OSError("disco ficticio")
            return original(alvo, conteudo)

        self.set_cookie_post = [("TS01aaaa", "ts-novo")]
        with patch.object(session_store, "_replace_unlocked", falhar_na_visao):
            self.ciclo()
        self.assertIn("TS01aaaa=ts-novo", self.cookie())
        self.assertEqual(self.visao(), {})
        self.assertEqual(self.ciclo()["etapa"], "get_inicial")

    def test_visao_invalida_nao_grava_cookie(self) -> None:
        self.publicar()
        with self.assertRaises(KeyError):
            session_store.commit_jsf_result("academico", "JSESSIONID=jsid-ficticio; TS01aaaa=ts-novo", _COOKIE, {"form_id": "x"})
        self.assertEqual(self.cookie(), _COOKIE)

    def test_publicacao_com_mesmo_jsessionid_reaproveita_a_visao(self) -> None:
        self.publicar()
        self.ciclo()
        self.publicar(cookie="JSESSIONID=jsid-ficticio; TS01aaaa=ts-novo", publicacao_id="e" * 32)
        r = self.ciclo()
        self.assertEqual((r["etapa"], r["classe"]), ("ping", "disponivel"))
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), ("e" * 32, "publicacao"))

    def test_visao_corrompida_volta_ao_get(self) -> None:
        self.publicar()
        self.ciclo()
        session_store._jsf_view_path("academico").write_text("{nao e json", encoding="utf-8")
        self.assertEqual(self.ciclo()["etapa"], "get_inicial")

    def test_visao_de_outra_sessao_e_ignorada(self) -> None:
        self.publicar()
        self.ciclo()
        self.publicar(cookie="JSESSIONID=outro-jsid; TS01aaaa=ts-novo", publicacao_id="e" * 32)
        r = self.ciclo()
        self.assertEqual(r["etapa"], "get_inicial")
        self.assertEqual(len(self.posts), 0)


class ModoGetTest(_Base):
    def test_get_continua_igual_e_nunca_faz_post(self) -> None:
        self.publicar()
        self.set_cookie_get = [("TS01aaaa", "ts-novo")]
        r = self.ciclo(modo="get")
        self.assertEqual((r["classe"], r["rotated"]), ("disponivel", ["TS01aaaa"]))
        self.assertNotIn("modo", r)
        self.assertEqual((len(self.gets), len(self.posts)), (1, 0))
        self.assertIn("TS01aaaa=ts-novo", self.cookie())
        self.assertEqual(self.visao(), {})
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), (_ID, "sonda"))

    def test_padrao_e_get(self) -> None:
        self.publicar()
        teste = self
        with patch.object(requests.Session, "get", lambda s, u, **k: teste._get(s, u, **k)), \
                patch.object(requests.Session, "post", lambda s, u, **k: teste._post(s, u, **k)):
            ka.keepalive_once("academico", jitter_minutos=0)
            ka.executar_ciclo(jitter=lambda: 0)
        self.assertEqual(len(self.posts), 0)

    def test_modo_configurado(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SIAA_KEEPALIVE_MODO", None)
            self.assertEqual(ka.modo_configurado(), "get")
        for valor, esperado in (("jsf", "jsf"), (" JSF ", "jsf"), ("get", "get"), ("post", "get"), ("", "get")):
            with self.subTest(valor=valor), patch.dict(os.environ, {"SIAA_KEEPALIVE_MODO": valor}):
                self.assertEqual(ka.modo_configurado(), esperado)


class ExtracaoTest(unittest.TestCase):
    url = "https://siaa.cruzeirodosul.edu.br/siaa_academico/x/consultaAcademico.jsf"

    def test_recusas(self) -> None:
        dois = _pagina("formPrincipal", _ACAO_ACAD) + _pagina("formPrincipal", _ACAO_ACAD)
        casos = (
            (dois, "formulario_duplicado"),
            (_pagina("formPrincipal", "https://outro.example/siaa_academico/x.jsf"), "action_fora_do_modulo"),
            (_pagina("formPrincipal", "/siaa_financeiro/x.jsf"), "action_fora_do_modulo"),
            (_pagina("formPrincipal", _ACAO_ACAD, view_state=""), "viewstate_ausente"),
            (_pagina("formPrincipal", _ACAO_ACAD, extra="").replace(
                "</form>", '<input type="hidden" name="javax.faces.ViewState" value="vs-dois-ficticio"/></form>'),
             "viewstate_ambiguo"),
        )
        for html, motivo in casos:
            with self.subTest(motivo=motivo):
                self.assertEqual(jsf.extrair_visao("academico", html, self.url), (None, motivo))

    def test_formulario_comentado_e_ignorado(self) -> None:
        comentado = "<!-- " + _pagina("formPrincipal", _ACAO_ACAD, view_state="vs-tres-ficticio") + " -->"
        visao, motivo = jsf.extrair_visao("academico", comentado + _pagina("formPrincipal", _ACAO_ACAD), self.url)
        self.assertEqual((visao.view_state, motivo), ("vs-um-ficticio", ""))
        self.assertEqual(jsf.extrair_visao("academico", comentado, self.url), (None, "formulario_ausente"))

    def test_aspas_simples_ordem_invertida_e_jsessionid_na_action(self) -> None:
        html = (
            "<form method='post' action='" + _ACAO_ACAD + ";jsessionid=jsid-ficticio?x=1' id='formPrincipal'>"
            "<input value='vs-um-ficticio' autocomplete='off' name='javax.faces.ViewState' type='hidden'/></form>"
        )
        visao, motivo = jsf.extrair_visao("academico", html, self.url)
        self.assertEqual((visao.view_state, motivo), ("vs-um-ficticio", ""))
        self.assertNotIn("jsid-ficticio", visao.action)
        self.assertTrue(visao.action.endswith(_ACAO_ACAD + "?x=1"))

    def test_viewstate_fora_do_formulario_nao_vale(self) -> None:
        html = (
            f'<form id="formPrincipal" method="post" action="{_ACAO_ACAD}"></form>'
            '<input type="hidden" name="javax.faces.ViewState" value="vs-um-ficticio"/>'
        )
        self.assertEqual(jsf.extrair_visao("academico", html, self.url), (None, "viewstate_ausente"))


class SemSegredosTest(_Base):
    def test_logs_saida_e_resultados_sem_valores(self) -> None:
        saida = io.StringIO()
        resultados = []
        with self.assertLogs("session_keepalive", level=logging.DEBUG) as logs, redirect_stdout(saida):
            ka.log.debug("inicio")
            self.publicar()
            resultados.append(self.ciclo())
            self.set_cookie_post = [("TS01aaaa", "ts-novo")]
            resultados.append(self.ciclo())
            for resposta in (
                _Resp(200, _VIEW_EXPIRED),
                _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"}),
                requests.Timeout("vs-um-ficticio jsid-ficticio"),
            ):
                self.publicar()
                resultados.append(self.ciclo())
                self.resposta_post = resposta
                resultados.append(self.ciclo())
            ka._write_status(resultados, inicio="x", ciclos=1, primeira_morte=None)
            ka._append_history(resultados, ciclos=1)
        texto = "\n".join(logs.output) + saida.getvalue() + json.dumps(resultados)
        texto += ka._STATUS_FILE.read_text(encoding="utf-8") if ka._STATUS_FILE.exists() else ""
        for valor in _VALORES:
            self.assertNotIn(valor, texto)


if __name__ == "__main__":
    unittest.main()
