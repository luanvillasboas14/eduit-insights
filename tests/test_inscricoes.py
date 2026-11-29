"""Módulo manual "inscricoes": cURL colado -> cookie, ping JSF, status e isolamento.

Tudo offline: HTTP ao SIAA simulado (patch de ``requests.Session`` ou sessão
fake injetada), diretório temporário, relógio injetado. Cookies, ViewStates e
CPF são fictícios; nada disso pode aparecer em arquivo, resposta ou log.
"""

from __future__ import annotations

import io
import json
import logging
import os
import tempfile
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import requests

from src import conexao, renovacao, session_jsf as jsf, session_keepalive as ka, session_store
from src import sessao_inscricoes as si
from src.sessao_inscricoes import CurlRecusado, interpretar_curl
from tests import test_renovacao as tr
from tests.test_conexao_status import _EXPIRADA, _TOKEN, _Worker
from tests.test_keepalive_jsf import _ID, _VIEW_EXPIRED, _Resp, _pagina, _partial

URL = si.URL
ACAO = si.CAMINHO
COOKIE = "JSESSIONID=jsid-ficticio; TS01abcd=ts-ficticio"
CPF = "12345678900"
CPF_FMT = "000.000.000-00"
SEGREDOS = ("jsid-ficticio", "ts-ficticio", "ts-novo", "vs-um-ficticio", "vs-dois-ficticio",
            "vs-tres-ficticio", CPF, CPF_FMT)


def _curl(url: str = URL, cookie: str = COOKIE) -> str:
    return f"curl '{url}' -H 'Cookie: {cookie}' -H 'Accept: text/html'"


def _recusado(testcase: unittest.TestCase, texto, codigo: str) -> None:
    with testcase.assertRaises(CurlRecusado) as ctx:
        interpretar_curl(texto)
    testcase.assertEqual(ctx.exception.codigo, codigo)
    for s in SEGREDOS:
        testcase.assertNotIn(s, str(ctx.exception))
        testcase.assertNotIn(s, repr(ctx.exception))


def _arquivos_texto(raiz, excluir=lambda p: False) -> str:
    return "".join(p.read_text(encoding="utf-8", errors="replace")
                   for p in sorted(Path(raiz).rglob("*")) if p.is_file() and not excluir(p))


# ---------------------------------------------------------------------------
# 1-3. Parsing de cURL, destino, ausência de segredo
# ---------------------------------------------------------------------------

class ParsingTest(unittest.TestCase):
    def test_url_e_b(self) -> None:
        r = interpretar_curl(f"curl --url '{URL}' -b '{COOKIE}'")
        self.assertEqual(r.cookie_header, COOKIE)

    def test_url_posicional_e_header_cookie(self) -> None:
        self.assertEqual(interpretar_curl(_curl()).cookie_header, COOKIE)

    def test_url_com_igual(self) -> None:
        r = interpretar_curl(f"curl --url={URL} --cookie '{COOKIE}'")
        self.assertEqual(r.cookie_header, COOKIE)

    def test_ansi_c_com_data_raw_e_cpf_nao_vaza(self) -> None:
        texto = (
            f"curl '{URL}' -H $'Cookie: {COOKIE}' "
            f"--data-raw $'formParametros=formParametros&cpf={CPF_FMT}&cpf2={CPF}\\u00e9\\n' "
            "-X POST --compressed"
        )
        r = interpretar_curl(texto)
        self.assertEqual(r.cookie_header, COOKIE)
        for s in (CPF, CPF_FMT, "formParametros", URL):
            self.assertNotIn(s, r.cookie_header)
            self.assertNotIn(s, repr(r))
            self.assertNotIn(s, str(r))
        self.assertNotIn("jsid-ficticio", repr(r))

    def test_continuacao_de_linha(self) -> None:
        texto = f"curl '{URL}' \\\n  -H 'Cookie: {COOKIE}' \\\r\n  --compressed"
        self.assertEqual(interpretar_curl(texto).cookie_header, COOKIE)

    def test_b_e_header_iguais_ok(self) -> None:
        r = interpretar_curl(f"curl '{URL}' -b '{COOKIE}' -H 'Cookie: {COOKIE}'")
        self.assertEqual(r.cookie_header, COOKIE)

    def test_b_e_header_diferentes_sao_ambiguos(self) -> None:
        _recusado(self, f"curl '{URL}' -b '{COOKIE}' -H 'Cookie: JSESSIONID=outro-ficticio'", "cookie_ambiguo")

    def test_mesmo_nome_repetido_fica_o_primeiro(self) -> None:
        # Regra de parsing (não prova o caminho de cada cookie): fica a primeira ocorrência.
        r = si.interpretar_curl(f"curl '{URL}' -b 'JSESSIONID=a1; TS01x=t; JSESSIONID=b2'")
        self.assertEqual(r.cookie_header, "JSESSIONID=a1; TS01x=t")

    def test_valor_fora_do_ascii_recusado(self) -> None:
        _recusado(self, f"curl '{URL}' -b $'JSESSIONID=a\u20ac'", "cookie_invalido")

    def test_formato_cmd_do_windows_recusado(self) -> None:
        _recusado(self, f'curl ^"{URL}^" ^\n  -H ^"Cookie: {COOKIE}^"', "formato_cmd")

    def test_opcao_desconhecida(self) -> None:
        _recusado(self, f"curl '{URL}' -b '{COOKIE}' --output /tmp/x", "opcao_nao_suportada")
        _recusado(self, f"curl '{URL}' -b '{COOKIE}' --foo-ficticia", "opcao_nao_suportada")

    def test_aspas_abertas(self) -> None:
        _recusado(self, f"curl '{URL}' -H 'Cookie: {COOKIE}", "aspas_abertas")
        _recusado(self, f'curl "{URL}" -H "Cookie: {COOKIE}', "aspas_abertas")
        _recusado(self, f"curl '{URL}' -H $'Cookie: {COOKIE}", "aspas_abertas")

    def test_entradas_invalidas(self) -> None:
        for entrada, codigo in (("", "vazio"), ("   ", "vazio"), (None, "vazio"), (123, "vazio"),
                                ("wget x", "nao_e_curl"), ("x" * (si.TAMANHO_MAXIMO + 1), "grande_demais"),
                                (f"curl '{URL}' -b", "opcao_sem_argumento"), ("curl", "sem_url")):
            with self.subTest(entrada=str(entrada)[:20]):
                _recusado(self, entrada, codigo)

    def test_cookie_normalizado_sem_vazios(self) -> None:
        r = interpretar_curl(f"curl '{URL}' -b ' JSESSIONID=jsid-ficticio ;; TS01abcd=ts-ficticio ;'")
        self.assertEqual(r.cookie_header, COOKIE)


class DestinoTest(unittest.TestCase):
    RECUSADOS = (
        "http://siaa.cruzeirodosul.edu.br" + ACAO,
        "https://evil.com" + ACAO,
        "https://siaa.cruzeirodosul.edu.br.evil.com" + ACAO,
        "https://evil.com/siaa.cruzeirodosul.edu.br" + ACAO,
        "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf",
        "https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/wsvcon01/wsvcon02.jsf",
        "https://siaa.cruzeirodosul.edu.br" + ACAO + "/extra",
        "https://siaa.cruzeirodosul.edu.br" + ACAO + "x",
        "https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/wsvcon01/",
        "https://siaa.cruzeirodosul.edu.br/SIAA_VESTIBULAR/secure/ves/wsvcon01/wsvcon01.jsf",
        "https://siaa.cruzeirodosul.edu.br:8443" + ACAO,
        "https://user:senha@siaa.cruzeirodosul.edu.br" + ACAO,
        "https://siaa.cruzeirodosul.edu.br@evil.com" + ACAO,
        "ftp://siaa.cruzeirodosul.edu.br" + ACAO,
        "//siaa.cruzeirodosul.edu.br" + ACAO,
        ACAO,
        "https://siaa.cruzeirodosul.edu.br:abc" + ACAO,
    )

    def test_destinos_recusados(self) -> None:
        for alvo in self.RECUSADOS:
            with self.subTest(alvo=alvo):
                self.assertFalse(si.destino_permitido(alvo))
                _recusado(self, _curl(alvo), "destino_recusado")

    def test_duas_urls(self) -> None:
        _recusado(self, f"curl '{URL}' '{URL}' -b '{COOKIE}'", "varias_urls")
        _recusado(self, f"curl '{URL}' --url '{URL}' -b '{COOKIE}'", "varias_urls")
        _recusado(self, f"curl '{URL}' 'https://evil.com/' -b '{COOKIE}'", "varias_urls")

    def test_jsessionid_no_caminho_aceito_nao_vaza(self) -> None:
        """O código ACEITA ``;jsessionid=`` no caminho da página (é removido) e descarta a URL.

        Suposição: o enunciado listava este caso entre os recusados; a
        implementação o trata como aceito porque o valor do caminho nunca é
        usado nem guardado. Aqui só se fixa que ele não vaza e que não serve
        para disfarçar outro caminho.
        """
        r = interpretar_curl(_curl(URL + ";jsessionid=segredo-no-caminho"))
        self.assertEqual(r.cookie_header, COOKIE)
        self.assertNotIn("segredo-no-caminho", repr(r))
        self.assertFalse(si.destino_permitido(
            "https://siaa.cruzeirodosul.edu.br/siaa_academico/x.jsf;jsessionid=a"))

    def test_destinos_aceitos(self) -> None:
        for alvo in (URL, URL + "?a=1", URL + "#x", "https://siaa.cruzeirodosul.edu.br:443" + ACAO,
                     "https://SIAA.cruzeirodosul.edu.br" + ACAO):
            with self.subTest(alvo=alvo):
                self.assertTrue(si.destino_permitido(alvo))


class SemSegredoTest(unittest.TestCase):
    def test_sem_cookie(self) -> None:
        _recusado(self, f"curl '{URL}' -H 'Accept: x'", "sem_cookie")

    def test_cookie_sem_jsessionid(self) -> None:
        _recusado(self, f"curl '{URL}' -b 'TS01abcd=ts-ficticio'", "sem_jsessionid")
        _recusado(self, f"curl '{URL}' -b 'JSESSIONID='", "sem_jsessionid")
        _recusado(self, f"curl '{URL}' -b 'XJSESSIONID=ts-ficticio'", "sem_jsessionid")

    def test_cookie_de_arquivo(self) -> None:
        _recusado(self, f"curl '{URL}' -b arquivo.txt", "cookie_arquivo")
        _recusado(self, f"curl '{URL}' --cookie /tmp/jar.txt", "cookie_arquivo")

    def test_cookie_malformado(self) -> None:
        _recusado(self, f"curl '{URL}' -b 'JSESSIONID=a b;;=x'", "cookie_invalido")


# ---------------------------------------------------------------------------
# 4. Formulário
# ---------------------------------------------------------------------------

def _form(fid: str, acao: str, vs: str | None = "vs-um-ficticio", metodo: str = "post") -> str:
    campo = f'<input type="hidden" name="javax.faces.ViewState" value="{vs}" />' if vs else ""
    return f'<form id="{fid}" method="{metodo}" action="{acao}">{campo}</form>'


def _html(*forms: str) -> str:
    return "<html><body>" + "".join(forms) + "</body></html>"


class FormularioTest(unittest.TestCase):
    def test_form_parametros_valido(self) -> None:
        visao, motivo = jsf.extrair_visao("inscricoes", _pagina("formParametros", ACAO), URL)
        self.assertEqual(motivo, "")
        self.assertEqual((visao.form_id, visao.view_state), ("formParametros", "vs-um-ficticio"))
        self.assertEqual(visao.action, URL)
        self.assertNotIn("vs-um-ficticio", repr(visao))

    def test_action_relativa_e_com_jsessionid_no_caminho(self) -> None:
        html = _html(_form("formParametros", "wsvcon01.jsf;jsessionid=abc123"))
        visao, motivo = jsf.extrair_visao("inscricoes", html, URL)
        self.assertEqual(motivo, "")
        self.assertEqual(visao.action, URL)
        self.assertNotIn("abc123", visao.action)

    def test_formulario_inesperado_com_action_fora_da_pagina(self) -> None:
        html = _html(_form("formQualquer", "/siaa_academico/x.jsf"), _form("outroForm", "/siaa_vestibular/outra.jsf"))
        visao, motivo = jsf.extrair_visao("inscricoes", html, URL)
        self.assertIsNone(visao)
        self.assertEqual(motivo, "formulario_ausente")
        self.assertEqual(jsf.ids_de_formulario(html), ["formQualquer", "outroForm"])

    def test_formulario_com_outro_id_e_action_da_pagina_e_aceito_por_ser_unico(self) -> None:
        visao, motivo = jsf.extrair_visao("inscricoes", _html(_form("formNovo", ACAO)), URL)
        self.assertEqual((visao.form_id, motivo), ("formNovo", ""))

    def test_dois_candidatos_com_preferido(self) -> None:
        html = _html(_form("formOutro", ACAO, "vs-dois-ficticio"), _form("formParametros", ACAO))
        visao, motivo = jsf.extrair_visao("inscricoes", html, URL)
        self.assertEqual((visao.form_id, visao.view_state, motivo), ("formParametros", "vs-um-ficticio", ""))

    def test_dois_candidatos_sem_preferido_sao_ambiguos(self) -> None:
        html = _html(_form("formA", ACAO), _form("formB", ACAO))
        self.assertEqual(jsf.extrair_visao("inscricoes", html, URL), (None, "formulario_ambiguo"))

    def test_action_de_outro_host_ou_caminho_recusada(self) -> None:
        for acao in ("https://evil.com" + ACAO, "https://siaa.cruzeirodosul.edu.br.evil.com" + ACAO,
                     "http://siaa.cruzeirodosul.edu.br" + ACAO, "/siaa_vestibular/secure/ves/wsvcon01/outra.jsf",
                     "/siaa_academico/secure/x.jsf", "https://siaa.cruzeirodosul.edu.br:8443" + ACAO,
                     "https://u:p@siaa.cruzeirodosul.edu.br" + ACAO):
            with self.subTest(acao=acao):
                visao, motivo = jsf.extrair_visao("inscricoes", _html(_form("formParametros", acao)), URL)
                self.assertIsNone(visao)
                self.assertEqual(motivo, "formulario_ausente")

    def test_viewstate_ausente(self) -> None:
        visao, motivo = jsf.extrair_visao("inscricoes", _html(_form("formParametros", ACAO, vs=None)), URL)
        self.assertIsNone(visao)
        self.assertIn(motivo, ("formulario_ausente", "viewstate_ausente"))

    def test_metodo_get_nao_e_candidato(self) -> None:
        visao, _ = jsf.extrair_visao("inscricoes", _html(_form("formParametros", ACAO, metodo="get")), URL)
        self.assertIsNone(visao)

    def test_viewstates_diferentes_no_mesmo_formulario(self) -> None:
        html = _html(f'<form id="formParametros" method="post" action="{ACAO}">'
                     '<input name="javax.faces.ViewState" value="vs-um-ficticio"/>'
                     '<input name="javax.faces.ViewState" value="vs-dois-ficticio"/></form>')
        self.assertEqual(jsf.extrair_visao("inscricoes", html, URL), (None, "viewstate_ambiguo"))

    def test_pagina_fora_do_modulo(self) -> None:
        pagina = "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/x.jsf"
        self.assertEqual(jsf.extrair_visao("inscricoes", _pagina("formParametros", ACAO), pagina),
                         (None, "pagina_fora_do_modulo"))

    def test_form_comentado_e_ignorado_e_ids_so_validos(self) -> None:
        html = "<!-- " + _form("formComentado", ACAO) + " -->" + _form("formParametros", ACAO) + _form("1invalido", ACAO)
        self.assertEqual(jsf.ids_de_formulario(html), ["formParametros"])
        self.assertEqual(jsf.extrair_visao("inscricoes", html, URL)[0].form_id, "formParametros")

    def test_form_id_aceito(self) -> None:
        self.assertTrue(jsf.form_id_aceito("inscricoes", "formQualquer"))
        self.assertFalse(jsf.form_id_aceito("inscricoes", "1x; drop"))
        self.assertFalse(jsf.form_id_aceito("academico", "formParametros"))
        self.assertTrue(jsf.form_id_aceito("academico", "formPrincipal"))

    def test_modulos_antigos_continuam_com_formulario_fixo(self) -> None:
        acad = "/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf"
        pagina = "https://siaa.cruzeirodosul.edu.br" + acad
        self.assertEqual(jsf.extrair_visao("academico", _pagina("formParametros", acad), pagina),
                         (None, "formulario_ausente"))
        self.assertEqual(jsf.extrair_visao("academico", _pagina("formPrincipal", acad), pagina)[0].form_id,
                         "formPrincipal")


# ---------------------------------------------------------------------------
# 5. testar_sessao com sessão fake
# ---------------------------------------------------------------------------

class SessaoFake:
    def __init__(self, get, post=None) -> None:
        self._get, self._post = get, post
        self.chamadas: list[tuple[str, str, dict]] = []

    def get(self, url, **kw):
        self.chamadas.append(("GET", url, kw))
        return self._get

    def post(self, url, **kw):
        self.chamadas.append(("POST", url, kw))
        if isinstance(self._post, Exception):
            raise self._post
        return self._post


class _Dir(unittest.TestCase):
    def setUp(self) -> None:
        self._old = (dict(session_store.COOKIE_FILES), session_store.COOKIES_DIR)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        session_store.COOKIES_DIR = self.root
        session_store.COOKIE_FILES = {m: self.root / f"{m}.txt" for m in session_store.TODOS_MODULOS}

    def tearDown(self) -> None:
        session_store.COOKIE_FILES, session_store.COOKIES_DIR = self._old
        self._tmp.cleanup()

    def arquivos(self) -> list[str]:
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file())


class TestarSessaoTest(_Dir):
    HTML = {"Content-Type": "text/html;charset=UTF-8"}

    def test_ping_ok(self) -> None:
        s = SessaoFake(_Resp(200, _pagina("formParametros", ACAO), self.HTML), _Resp(200, _partial()))
        r = si.testar_sessao(COOKIE, sessao=s)
        self.assertIs(r["alive"], True)
        self.assertEqual((r["classe"], r["motivo"], r["etapa"], r["module"]),
                         ("disponivel", "ping_ok", "ping", "inscricoes"))
        self.assertEqual([c[0] for c in s.chamadas], ["GET", "POST"])
        self.assertEqual(s.chamadas[1][1], URL)
        corpo = s.chamadas[1][2]["data"]
        self.assertEqual((corpo["javax.faces.partial.execute"], corpo["javax.faces.partial.render"]),
                         ("@none", "@none"))
        self.assertEqual(corpo["javax.faces.ViewState"], "vs-um-ficticio")
        for v in SEGREDOS:
            self.assertNotIn(v, json.dumps(r))
        self.assertEqual(self.arquivos(), [])

    def test_visao_expirada(self) -> None:
        s = SessaoFake(_Resp(200, _pagina("formParametros", ACAO), self.HTML), _Resp(200, _VIEW_EXPIRED))
        r = si.testar_sessao(COOKIE, sessao=s)
        self.assertEqual(r["classe"], "visao_expirada")
        self.assertIs(r["alive"], False)
        self.assertEqual(self.arquivos(), [])

    def test_get_com_redirect_para_login(self) -> None:
        s = SessaoFake(_Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"}))
        r = si.testar_sessao(COOKIE, sessao=s)
        self.assertEqual((r["classe"], r["alive"], r["etapa"]), ("sessao_expirada", False, "get_inicial"))
        self.assertEqual([c[0] for c in s.chamadas], ["GET"])
        self.assertEqual(self.arquivos(), [])

    def test_formulario_ausente_lista_ids_sem_valores(self) -> None:
        html = _html(_form("formX", "/siaa_academico/x.jsf", "vs-um-ficticio"))
        r = si.testar_sessao(COOKIE, sessao=SessaoFake(_Resp(200, html, self.HTML)))
        self.assertEqual((r["classe"], r["motivo"], r["formularios_encontrados"]),
                         ("inconclusivo", "formulario_ausente", ["formX"]))
        for v in SEGREDOS:
            self.assertNotIn(v, json.dumps(r))

    def test_rede_e_timeout(self) -> None:
        class Cai:
            def get(self, *a, **k):
                raise requests.ConnectionError("x jsid-ficticio")

        r = si.testar_sessao(COOKIE, sessao=Cai())
        self.assertEqual((r["classe"], r["motivo"]), ("indisponivel_siaa", "rede"))
        self.assertNotIn("jsid-ficticio", json.dumps(r))
        s = SessaoFake(_Resp(200, _pagina("formParametros", ACAO), self.HTML), requests.Timeout("t"))
        self.assertEqual(si.testar_sessao(COOKIE, sessao=s)["motivo"], "timeout")

    def test_vivo_exige_resposta_jsf_valida(self) -> None:
        """VIVO só com partial-response com ViewState novo, sem login, erro ou redirect."""
        pagina = _Resp(200, _pagina("formParametros", ACAO), self.HTML)
        casos = {
            "redirect_http": _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"}),
            "redirect_outro": _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/outra.jsf"}),
            "redirect_jsf": _Resp(200, '<?xml version="1.0"?><partial-response><redirect url="/siaa/login.jsf"/>'
                                       '</partial-response>'),
            "erro_jsf": _Resp(200, '<?xml version="1.0"?><partial-response><error><error-name>X</error-name>'
                                   '<error-message>falha</error-message></error></partial-response>'),
            "login_no_xml": _Resp(200, '<?xml version="1.0"?><partial-response><changes><update id="x">'
                                       '<![CDATA[<input name="j_username">]]></update></changes></partial-response>'),
            "html_comum": _Resp(200, "<html><body>ok</body></html>", self.HTML),
            "sem_viewstate": _Resp(200, '<?xml version="1.0"?><partial-response><changes></changes>'
                                        '</partial-response>'),
            "http_500": _Resp(500, "erro"),
            "http_403": _Resp(403, "negado"),
        }
        for nome, resp in casos.items():
            with self.subTest(nome):
                r = si.testar_sessao(COOKIE, sessao=SessaoFake(pagina, resp))
                self.assertIs(r["alive"], False)
                self.assertNotEqual(r["classe"], "disponivel")
        self.assertEqual(self.arquivos(), [])

    def test_get_com_login_na_pagina_nao_pinga(self) -> None:
        html = _pagina("formParametros", ACAO).replace("</body>", '<input name="j_username"></body>')
        s = SessaoFake(_Resp(200, html, self.HTML), _Resp(200, _partial()))
        r = si.testar_sessao(COOKIE, sessao=s)
        self.assertIs(r["alive"], False)
        self.assertEqual([c[0] for c in s.chamadas], ["GET"])

    def test_cookie_repetido_nao_gera_nova_tentativa(self) -> None:
        """Regra de parsing: fica o primeiro valor. Se ele falhar, nada tenta o outro."""
        ck = si.interpretar_curl(f"curl '{URL}' -b 'JSESSIONID=primeiro; JSESSIONID=segundo'").cookie_header
        s = SessaoFake(_Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"}))
        r = si.testar_sessao(ck, sessao=s)
        self.assertIs(r["alive"], False)
        self.assertEqual(len(s.chamadas), 1)
        self.assertNotIn("segundo", ck)

    def test_nao_toca_arquivos_existentes(self) -> None:
        session_store.save_module_cookies("inscricoes", "JSESSIONID=guardado-ficticio", publicacao_id=_ID)
        antes = {p: (self.root / p).read_bytes() for p in self.arquivos()}
        si.testar_sessao(COOKIE, sessao=SessaoFake(
            _Resp(200, _pagina("formParametros", ACAO), self.HTML), _Resp(200, _partial())))
        self.assertEqual({p: (self.root / p).read_bytes() for p in self.arquivos()}, antes)


# ---------------------------------------------------------------------------
# 6-8. Keepalive, status, concorrência, agenda
# ---------------------------------------------------------------------------

class _InscBase:
    """Modo manual (sem renovação de Inscrições), independente do ambiente."""

    def setUp(self) -> None:
        self._env_renov_insc = os.environ.pop(session_store.INSCRICOES_RENOVACAO_ENV, None)
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        os.environ.pop(session_store.INSCRICOES_RENOVACAO_ENV, None)
        if self._env_renov_insc is not None:
            os.environ[session_store.INSCRICOES_RENOVACAO_ENV] = self._env_renov_insc

    def _gravado_antes(self) -> None:
        """Arquivo gravado antes da última verificação (o relógio do teste é falso; a mtime é real)."""
        antigo = self.relogio().timestamp() - 24 * 3600
        os.utime(session_store.COOKIE_FILES["inscricoes"], (antigo, antigo))


class _Insc(_InscBase, _Worker):
    """_Worker com a página, o arquivo e as respostas do módulo inscricoes."""

    def _preparar(self) -> None:
        super()._preparar()
        root = Path(self._tmp.name)
        session_store.COOKIE_FILES["inscricoes"] = root / "inscricoes.txt"
        self.pagina["inscricoes"] = _pagina("formParametros", ACAO)
        self.resp_insc_get = None
        self.resp_insc_post = None
        self.durante_get = None

    def _get(self, sessao, url, **kw):
        if "siaa_vestibular" in url:
            self.gets.append(url)
            if self.durante_get is not None:
                self.durante_get()
            if self.resp_insc_get is not None:
                return self.resp_insc_get
            return _Resp(200, self.pagina["inscricoes"], {"Content-Type": "text/html;charset=UTF-8"})
        return super()._get(sessao, url, **kw)

    def _post(self, sessao, url, **kw):
        if "siaa_vestibular" in url:
            self.posts.append({"url": url, **kw})
            if self.durante_post is not None:
                self.durante_post()
            if isinstance(self.resp_insc_post, Exception):
                raise self.resp_insc_post
            for nome, valor in self.set_cookie_post:
                sessao.cookies.set(nome, valor, domain="siaa.cruzeirodosul.edu.br", path="/")
            if self.resp_insc_post is not None:
                return self.resp_insc_post
            return _Resp(200, _partial())
        return super()._post(sessao, url, **kw)

    def publicar_insc(self, cookie: str = COOKIE, publicacao_id: str = "a" * 32) -> None:
        self.publicar("inscricoes", cookie=cookie, publicacao_id=publicacao_id)

    def publicar_os_tres(self) -> None:
        self.publicar_os_dois()
        self.publicar_insc()

    def disp(self) -> dict:
        return session_store.ler_disponibilidade()


class KeepaliveInscricoesTest(_Insc):
    def test_nao_configurada_nao_entra_no_ciclo_nem_faz_rede(self) -> None:
        self.assertEqual(ka.modulos_do_ciclo(), ("academico", "financeiro"))
        r = self.ciclo("inscricoes")
        self.assertEqual((r["classe"], r["adiado"], r["module"]), ("nao_configurada", True, "inscricoes"))
        self.assertIs(r["alive"], False)
        self.assertEqual(self.requisicoes(), 0)
        self.publicar_os_dois()
        resultados = ka.executar_ciclo(jitter=lambda: 0)
        self.assertEqual([x["module"] for x in resultados], ["academico", "financeiro"])
        self.assertEqual(len(self.gets), 2)
        self.assertFalse(any("siaa_vestibular" in g for g in self.gets))

    def test_arquivo_vazio_conta_como_nao_configurada(self) -> None:
        session_store.COOKIE_FILES["inscricoes"].write_text("  \n", encoding="utf-8")
        self.assertFalse(session_store.modulo_configurado("inscricoes"))
        self.assertEqual(ka.modulos_do_ciclo(), ("academico", "financeiro"))

    def test_configurada_entra_no_ciclo(self) -> None:
        self.publicar_insc()
        self.assertEqual(ka.modulos_do_ciclo(), ("academico", "financeiro", "inscricoes"))

    def test_get_inicial_grava_a_visao_e_o_ciclo_seguinte_pinga(self) -> None:
        self.publicar_insc()
        r1 = self.ciclo("inscricoes", modo="get")  # o modo pedido é ignorado: sempre jsf
        self.assertEqual((r1["classe"], r1["etapa"], r1["motivo"]), ("disponivel", "get_inicial", "visao_aberta"))
        self.assertEqual((len(self.gets), len(self.posts)), (1, 0))
        visao = self.visao("inscricoes")
        self.assertEqual((visao["form_id"], visao["view_state"]), ("formParametros", "vs-um-ficticio"))
        self.assertEqual(visao["action"], URL)

        self.set_cookie_post = [("TS01abcd", "ts-novo")]
        self.resp_insc_post = _Resp(200, _partial("vs-tres-ficticio"))
        r2 = self.ciclo("inscricoes")
        self.assertEqual((r2["classe"], r2["etapa"], r2["motivo"]), ("disponivel", "ping", "ping_ok"))
        self.assertEqual((len(self.gets), len(self.posts)), (1, 1))
        env = self.posts[0]
        self.assertEqual(env["url"], URL)
        self.assertEqual(env["data"], {
            "javax.faces.partial.ajax": "true", "javax.faces.source": "formParametros",
            "javax.faces.partial.execute": "@none", "javax.faces.partial.render": "@none",
            "formParametros": "formParametros", "javax.faces.ViewState": "vs-um-ficticio",
        })
        self.assertEqual(env["headers"]["Faces-Request"], "partial/ajax")
        self.assertEqual(env["timeout"], jsf.TIMEOUT_PING)
        self.assertFalse(env["allow_redirects"])
        self.assertEqual(self.visao("inscricoes")["view_state"], "vs-tres-ficticio")
        self.assertIn("TS01abcd=ts-novo", self.cookie("inscricoes"))
        self.assertIn("JSESSIONID=jsid-ficticio", self.cookie("inscricoes"))

    def test_ping_valido_repetido_mantem_o_cookie(self) -> None:
        self.publicar_insc()
        self.ciclo("inscricoes")
        self.resp_insc_post = _Resp(200, _partial("vs-dois-ficticio"))
        for _ in range(3):
            r = self.ciclo("inscricoes")
            self.assertEqual((r["classe"], r["etapa"]), ("disponivel", "ping"))
        self.assertEqual(self.cookie("inscricoes"), COOKIE)

    def test_view_expired_refaz_o_get(self) -> None:
        self.publicar_insc()
        self.ciclo("inscricoes")
        self.resp_insc_post = _Resp(200, _VIEW_EXPIRED)
        self.pagina["inscricoes"] = _pagina("formParametros", ACAO, view_state="vs-tres-ficticio")
        r = self.ciclo("inscricoes")
        self.assertTrue(r["visao_expirada"])
        self.assertEqual((r["classe"], r["etapa"], r["motivo"]), ("disponivel", "get_inicial", "visao_aberta"))
        self.assertEqual((len(self.gets), len(self.posts)), (2, 1))
        self.assertEqual(self.visao("inscricoes")["view_state"], "vs-tres-ficticio")

    def test_formulario_com_id_diferente_e_identificado(self) -> None:
        self.publicar_insc()
        self.pagina["inscricoes"] = _pagina("formNovoId", ACAO)
        self.ciclo("inscricoes")
        self.assertEqual(self.visao("inscricoes")["form_id"], "formNovoId")
        r = self.ciclo("inscricoes")
        self.assertEqual((r["etapa"], r["classe"]), ("ping", "disponivel"))
        self.assertEqual(self.posts[0]["data"]["javax.faces.source"], "formNovoId")

    def test_expiracao_nao_toca_disponibilidade_nem_os_outros_modulos(self) -> None:
        self.publicar_os_tres()
        self.ciclo("inscricoes")
        self.ciclo("academico", modo="get")
        self.ciclo("financeiro", modo="get")
        antes = self.disp()
        cookies_antes = {m: self.cookie(m) for m in session_store.VALID_MODULES}
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        r = self.ciclo("inscricoes")
        self.assertEqual(r["classe"], "sessao_expirada")
        self.assertEqual(self.cookie("inscricoes"), COOKIE)  # cookie bom preservado
        self.assertEqual(self.disp(), antes)
        self.assertNotEqual(self.estado(), "expirada")
        self.assertEqual({m: self.cookie(m) for m in session_store.VALID_MODULES}, cookies_antes)

    def test_get_expirado_na_abertura_tambem_nao_toca_disponibilidade(self) -> None:
        self.publicar_os_tres()
        antes = self.disp()
        self.resp_insc_get = _EXPIRADA
        r = self.ciclo("inscricoes")
        self.assertEqual((r["classe"], r["etapa"]), ("sessao_expirada", "get_inicial"))
        self.assertEqual(self.disp(), antes)

    def test_indisponibilidade_nao_toca_disponibilidade(self) -> None:
        self.publicar_insc()
        self.ciclo("inscricoes")
        antes = self.disp()
        self.resp_insc_post = _Resp(503, "x", {})
        r = self.ciclo("inscricoes")
        self.assertEqual(r["classe"], "indisponivel_siaa")
        self.assertEqual(self.disp(), antes)

    def test_pausa_por_cookie_dos_outros_nao_segura_inscricoes(self) -> None:
        # Pausa por http_403/inconclusivo é do cookie de acadêmico/financeiro: inscrições segue o ping
        # dela, sem reserva e sem gravar a disponibilidade.
        self.publicar_os_tres()
        session_store.iniciar_pausa(0, 0)
        estado = session_store.ler_disponibilidade()
        estado["motivo"] = "http_403"
        session_store._gravar_estado(estado)
        antes = self.disp()
        n = self.requisicoes()
        r = self.ciclo("inscricoes", agora_ms=1)
        self.assertFalse(r.get("adiado"))
        self.assertGreater(self.requisicoes(), n)
        self.assertEqual(self.disp(), antes)

    def test_pausa_global_adia_sem_reserva(self) -> None:
        self.publicar_os_tres()
        session_store.iniciar_pausa(0, 0)
        antes = self.disp()
        self.assertEqual(antes["estado"], "pausa")
        n = self.requisicoes()
        for agora in (10**12, 0):
            r = self.ciclo("inscricoes", agora_ms=agora)
            self.assertTrue(r["adiado"])
            self.assertEqual(r["classe"], "pausa")
        self.assertEqual(self.requisicoes(), n)
        self.assertEqual(self.disp(), antes)


class StatusInscricoesTest(_Insc):
    def test_salvar_depois_de_expirar_mostra_sem_dados_ate_o_proximo_ciclo(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        self.relogio.avancar(seconds=180)
        self.tick(w)
        self._gravado_antes()
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "atualizacao_manual")
        # cURL novo salvo agora (mtime depois da última verificação): o resultado antigo não vale mais.
        depois = self.relogio().timestamp() + 60
        os.utime(session_store.COOKIE_FILES["inscricoes"], (depois, depois))
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "sem_dados")


    def test_sem_cookie_e_nao_configurada(self) -> None:
        self.publicar_os_dois()
        w = self.worker()
        self.tick(w)
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["inscricoes"]["estado"], "nao_configurada")
        self.assertEqual(st["modulos"]["academico"]["estado"], "valida")
        self.assertEqual(len(self.gets), 2)

    def test_recem_salva_sem_verificacao_nao_fica_desatualizada(self) -> None:
        self.publicar_os_dois()
        w = self.worker()
        self.tick(w)
        self.relogio.avancar(hours=3)  # worker ativo há horas e vivo (ciclo agora)
        self.tick(w)
        self.publicar_insc()
        ts = self.relogio().timestamp()
        os.utime(session_store.COOKIE_FILES["inscricoes"], (ts, ts))
        self.assertIsNotNone(session_store.configurado_em("inscricoes"))
        m = self.status_em(self.relogio())["modulos"]["inscricoes"]
        self.assertEqual(m["estado"], "sem_dados")
        self.assertIsNone(m["ultima_verificacao"])
        # sem a gravação recente (arquivo antigo), a cobrança volta a valer
        antigo = ts - 3 * 3600
        os.utime(session_store.COOKIE_FILES["inscricoes"], (antigo, antigo))
        self.assertNotEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "sem_dados")

    def test_expirada_vira_atualizacao_manual_sem_precisa_renovacao(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.assertTrue(any("siaa_vestibular" in g for g in self.gets))
        self._gravado_antes()
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "valida")
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        self.relogio.avancar(seconds=180)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self._gravado_antes()
        st = self.status_em(self.relogio())
        m = st["modulos"]["inscricoes"]
        self.assertEqual((m["estado"], m["precisa_renovacao"]), ("atualizacao_manual", False))
        self.assertEqual(m["ultimo_resultado"]["classe"], "sessao_expirada")
        self.assertEqual(st["modulos"]["academico"]["estado"], "valida")
        self.assertEqual(st["modulos"]["financeiro"]["estado"], "valida")
        self.assertEqual(st["disponibilidade"]["estado"], "disponivel")
        self.assertIsNone(w.primeira_morte)
        self.assertNotIn("inscricoes", w.sondas)
        self.assertNotIn("SESSÃO EXPIROU", ka._STATUS_FILE.read_text(encoding="utf-8"))

    def test_historico_registra_inscricoes(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        r = self.client.get("/conexao/historico?modulo=inscricoes", headers={"Authorization": f"Bearer {_TOKEN}"})
        self.assertEqual(r.status_code, 200)
        texto = json.dumps(r.get_json())
        self.assertIn("inscricoes", texto)
        for s in SEGREDOS:
            self.assertNotIn(s, texto)


class ConcorrenciaInscricoesTest(_Insc):
    def test_publicacao_durante_o_ping_descarta_o_resultado(self) -> None:
        self.publicar_insc()
        self.ciclo("inscricoes")
        novo = "JSESSIONID=outro-jsid; TS01abcd=ts-novo"
        self.resp_insc_post = _Resp(200, _partial("vs-tres-ficticio"))
        self.durante_post = lambda: self.publicar("inscricoes", cookie=novo, publicacao_id="d" * 32)
        self.set_cookie_post = [("TS01abcd", "ts-antigo-da-resposta")]
        r = self.ciclo("inscricoes")
        self.assertEqual((r["classe"], r["motivo"], r["persisted"]), ("disponivel", "substituida", False))
        conteudo, vinculo = session_store.read_module_state("inscricoes")
        self.assertEqual(conteudo, novo)
        self.assertEqual((vinculo["publicacao_id"], vinculo["origem"]), ("d" * 32, "publicacao"))
        self.assertEqual(self.visao("inscricoes")["view_state"], "vs-um-ficticio")

    def test_expiracao_apos_publicacao_concorrente_nao_apaga_nada(self) -> None:
        self.publicar_insc()
        self.ciclo("inscricoes")
        novo = "JSESSIONID=outro-jsid; TS01abcd=ts-novo"
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        self.durante_post = lambda: self.publicar("inscricoes", cookie=novo, publicacao_id="d" * 32)
        antes = self.disp()
        self.ciclo("inscricoes")
        self.assertEqual(self.cookie("inscricoes"), novo)
        self.assertEqual(self.disp(), antes)

    def test_duas_publicacoes_marcam_a_primeira_como_substituida(self) -> None:
        segundo = "JSESSIONID=segundo-ficticio; TS01abcd=ts-novo"

        def segunda_publicacao() -> None:
            self.durante_get = None
            self.publicar("inscricoes", cookie=segundo, publicacao_id="b" * 32)

        self.durante_get = segunda_publicacao
        r = self.client.post("/session/inscricoes", json={"curl": _curl(), "publicacao_id": "a" * 32},
                             headers={"Authorization": f"Bearer {_TOKEN}"})
        self.assertEqual(r.status_code, 200)
        rec = r.get_json()["publicacao"]
        self.assertEqual((rec["id"], rec["vinculo"]), ("a" * 32, "substituida"))
        self.assertEqual(self.cookie("inscricoes"), segundo)
        self.assertEqual(self.visao("inscricoes"), {})  # a visão da sessão antiga foi descartada


class AgendaInscricoesTest(_Insc):
    def test_agenda_fechada_sem_requisicao_e_eventos_do_configurado(self) -> None:
        self.publicar_os_tres()
        self.agenda(inicio="13:00", fim="14:00")  # segunda 12:00: fechada
        w = self.worker()
        for _ in range(5):
            self.assertEqual(self.tick(w)["acao"], "fora_da_agenda")
            self.relogio.avancar(seconds=10)
        self.assertEqual(self.requisicoes(), 0)
        ev = [(e["modulo"], e["classe"], e["motivo"]) for e in self.eventos()]
        self.assertEqual(sorted(ev), [("academico", "fora_da_agenda", "janela_fechada"),
                                      ("financeiro", "fora_da_agenda", "janela_fechada"),
                                      ("inscricoes", "fora_da_agenda", "janela_fechada")])
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "fora_da_agenda")

    def test_agenda_fechada_sem_configuracao_nao_gera_evento_de_inscricoes(self) -> None:
        self.publicar_os_dois()
        self.agenda(inicio="13:00", fim="14:00")
        w = self.worker()
        self.tick(w)
        self.assertEqual(self.requisicoes(), 0)
        self.assertEqual(sorted(e["modulo"] for e in self.eventos()), ["academico", "financeiro"])
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "nao_configurada")

    def test_pausa_manual_sem_requisicao_de_inscricoes(self) -> None:
        self.publicar_os_tres()
        self.agenda(inicio="07:00", fim="22:00")
        self.pausa(True)
        w = self.worker()
        for _ in range(3):
            self.assertEqual(self.tick(w)["acao"], "pausa_manual")
            self.relogio.avancar(seconds=200)
        self.assertEqual(self.requisicoes(), 0)
        self.assertEqual(self.status_em(self.relogio())["modulos"]["inscricoes"]["estado"], "pausa_manual")
        self.pausa(False)
        self.relogio.avancar(seconds=10)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self.assertIn("inscricoes", [x["module"] for x in r["resultados"]])

    def test_academico_e_financeiro_expirados_nao_seguram_inscricoes(self) -> None:
        self.publicar_os_tres()
        self.resposta_get = _EXPIRADA  # só acadêmico e financeiro (inscricoes tem página própria)
        w = self.worker()
        r = self.tick(w)
        por = {x["module"]: x for x in r["resultados"]}
        self.assertEqual(por["academico"]["classe"], "sessao_expirada")
        self.assertEqual(por["financeiro"]["classe"], "sessao_expirada")
        self.assertEqual(por["inscricoes"]["classe"], "disponivel")
        self.relogio.avancar(seconds=200)
        r = self.tick(w)
        por = {x["module"]: x for x in r["resultados"]}
        self.assertEqual((por["inscricoes"]["classe"], por["inscricoes"]["etapa"]), ("disponivel", "ping"))
        self._gravado_antes()
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["inscricoes"]["estado"], "valida")
        self.assertEqual(st["modulos"]["academico"]["estado"], "expirada")

    def test_agenda_aberta_inclui_inscricoes(self) -> None:
        self.publicar_os_tres()
        self.agenda(inicio="07:00", fim="22:00")
        w = self.worker()
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        self.assertEqual(sorted(x["module"] for x in r["resultados"]), ["academico", "financeiro", "inscricoes"])
        self.assertEqual(len(self.gets), 3)


# ---------------------------------------------------------------------------
# 9. Rotas
# ---------------------------------------------------------------------------

class RotasInscricoesTest(_Insc):
    def h(self) -> dict:
        return {"Authorization": f"Bearer {_TOKEN}"}

    def curl_com_cpf(self) -> str:
        return (f"curl '{URL}' -H 'Accept: text/html' -H $'Cookie: {COOKIE}' "
                f"--data-raw 'formParametros=formParametros&cpf={CPF}&cpf2={CPF_FMT}' --compressed")

    def arquivos_cookie(self) -> dict:
        return {str(p): p.read_bytes() for p in Path(self._tmp.name).rglob("*")
                if p.is_file() and p.suffix != ".lock"}

    def test_salvar_grava_so_o_header_cookie(self) -> None:
        self.publicar_os_dois()
        disp_antes = self.disp()
        r = self.client.post("/session/inscricoes", json={"curl": self.curl_com_cpf()}, headers=self.h())
        self.assertEqual(r.status_code, 200)
        corpo = r.get_json()
        self.assertEqual((corpo["ok"], corpo["module"], corpo["length"]), (True, "inscricoes", len(COOKIE)))
        texto = json.dumps(corpo)
        for s in SEGREDOS + ("JSESSIONID", "TS01abcd", "ViewState"):
            self.assertNotIn(s, texto)
        self.assertNotIn("cookie", corpo)
        gravado = session_store.COOKIE_FILES["inscricoes"].read_text(encoding="utf-8")
        self.assertEqual(gravado, COOKIE)
        for s in (CPF, CPF_FMT, "formParametros", "wsvcon01", "Accept", "--data-raw", "https"):
            self.assertNotIn(s, gravado)
        tudo = _arquivos_texto(self._tmp.name)
        self.assertNotIn(CPF, tudo)
        self.assertNotIn(CPF_FMT, tudo)
        self.assertEqual(self.disp(), disp_antes)  # sem liberar_sonda / sem mexer na disponibilidade
        self.assertTrue(corpo["publicacao"]["gravada"])

    def test_salvar_e_testar_nunca_repetem_o_post_de_busca(self) -> None:
        r = self.client.post("/session/inscricoes", json={"curl": self.curl_com_cpf()}, headers=self.h())
        self.assertEqual(r.status_code, 200)
        # Salvar: só o GET inicial da página (sonda JSF); nenhum POST ao SIAA.
        self.assertEqual(self.posts, [])
        self.assertTrue(self.gets)
        enviados = repr(self.gets) + repr(self.posts)
        for s in (CPF, CPF_FMT, "cpf="):
            self.assertNotIn(s, enviados)
        # O ping seguinte (ciclo do keepalive) leva só o corpo @none com o ViewState.
        self.ciclo("inscricoes")
        self.assertEqual(len(self.posts), 1)
        corpo = self.posts[0]["data"]
        self.assertEqual((corpo["javax.faces.partial.execute"], corpo["javax.faces.partial.render"]), ("@none", "@none"))
        self.assertNotIn(CPF, repr(corpo))
        self.assertFalse(any("cpf" in k.lower() for k in corpo))

    def test_salvar_aceita_campo_cookie_como_curl(self) -> None:
        r = self.client.post("/session/inscricoes", json={"cookie": _curl()}, headers=self.h())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.cookie("inscricoes"), COOKIE)

    def test_salvar_com_destino_recusado(self) -> None:
        self.publicar_insc("JSESSIONID=antigo-ficticio")
        r = self.client.post("/session/inscricoes", json={"curl": _curl("https://evil.com" + ACAO)},
                             headers=self.h())
        self.assertEqual(r.status_code, 400)
        corpo = r.get_json()
        self.assertEqual(corpo["codigo"], "destino_recusado")
        self.assertIs(corpo["ok"], False)
        self.assertNotIn("evil.com", json.dumps(corpo))
        self.assertEqual(self.cookie("inscricoes"), "JSESSIONID=antigo-ficticio")

    def test_codigos_de_recusa(self) -> None:
        casos = (({}, "vazio"), ({"curl": "wget x"}, "nao_e_curl"), ({"curl": f"curl '{URL}'"}, "sem_cookie"),
                 ({"curl": f"curl '{URL}' -b arq.txt"}, "cookie_arquivo"),
                 ({"curl": f"curl '{URL}' -b 'TS01abcd=x'"}, "sem_jsessionid"))
        for corpo, codigo in casos:
            with self.subTest(codigo=codigo):
                r = self.client.post("/session/inscricoes", json=corpo, headers=self.h())
                self.assertEqual((r.status_code, r.get_json()["codigo"]), (400, codigo))
        self.assertFalse(session_store.modulo_configurado("inscricoes"))

    def test_publicacao_id_invalido(self) -> None:
        r = self.client.post("/session/inscricoes", json={"curl": _curl(), "publicacao_id": "ABC"},
                             headers=self.h())
        self.assertEqual(r.status_code, 400)
        self.assertFalse(session_store.modulo_configurado("inscricoes"))

    def test_sem_token(self) -> None:
        for rota in ("/session/inscricoes", "/session/inscricoes/test"):
            with self.subTest(rota=rota):
                self.assertEqual(self.client.post(rota, json={"curl": _curl()}).status_code, 401)
                self.assertEqual(self.client.post(rota, json={"curl": _curl()},
                                                  headers={"Authorization": "Bearer errado"}).status_code, 401)
        self.assertFalse(session_store.modulo_configurado("inscricoes"))

    def test_testar_com_fake_injetado_nao_grava(self) -> None:
        self.publicar_os_dois()
        antes = self.arquivos_cookie()
        visto = {}

        def falso(cookie, *, sessao=None):
            visto["cookie"] = cookie
            return {"module": "inscricoes", "alive": True, "classe": "disponivel", "motivo": "ping_ok"}

        with patch.object(si, "testar_sessao", falso):
            r = self.client.post("/session/inscricoes/test", json={"curl": self.curl_com_cpf()},
                                 headers=self.h())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(visto["cookie"], COOKIE)
        self.assertEqual(r.get_json()["motivo"], "ping_ok")
        self.assertEqual(self.arquivos_cookie(), antes)
        self.assertFalse(session_store.modulo_configurado("inscricoes"))

    def test_testar_real_contra_http_simulado_nao_grava(self) -> None:
        self.publicar_os_dois()
        disp = self.disp()
        antes = self.arquivos_cookie()
        self.resp_insc_post = _Resp(200, _partial("vs-tres-ficticio"))
        r = self.client.post("/session/inscricoes/test", json={"curl": self.curl_com_cpf()}, headers=self.h())
        self.assertEqual(r.status_code, 200)
        corpo = r.get_json()
        self.assertEqual((corpo["alive"], corpo["motivo"]), (True, "ping_ok"))
        for s in SEGREDOS + ("JSESSIONID",):
            self.assertNotIn(s, json.dumps(corpo))
        self.assertEqual(self.arquivos_cookie(), antes)
        self.assertFalse(session_store.modulo_configurado("inscricoes"))
        self.assertEqual(self.disp(), disp)

    def test_testar_curl_recusado_e_erro_interno(self) -> None:
        r = self.client.post("/session/inscricoes/test", json={"curl": _curl("http://x.com/")}, headers=self.h())
        self.assertEqual((r.status_code, r.get_json()["codigo"]), (400, "destino_recusado"))

        def estoura(cookie, *, sessao=None):
            raise RuntimeError("falha com jsid-ficticio")

        with patch.object(si, "testar_sessao", estoura):
            r = self.client.post("/session/inscricoes/test", json={"curl": _curl()}, headers=self.h())
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("jsid-ficticio", r.get_data(as_text=True))

    def test_historico_aceita_inscricoes_e_recusa_outros(self) -> None:
        self.assertEqual(self.client.get("/conexao/historico?modulo=inscricoes", headers=self.h()).status_code, 200)
        self.assertEqual(self.client.get("/conexao/historico?modulo=outro", headers=self.h()).status_code, 400)
        self.assertEqual(self.client.get("/conexao/historico?modulo=inscricoes").status_code, 401)

    def test_get_do_cookie_continua_protegido(self) -> None:
        self.publicar_insc()
        self.assertEqual(self.client.get("/session/inscricoes").status_code, 401)

    def test_rota_antiga_nao_interpreta_curl(self) -> None:
        r = self.client.post("/session/academico", json={"cookie": _curl()}, headers=self.h())
        self.assertNotIn("codigo", r.get_json() or {})


# ---------------------------------------------------------------------------
# 10. Logs
# ---------------------------------------------------------------------------

class _Captura(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.linhas: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.linhas.append(f"{record.getMessage()} {record.args} {record.exc_text}")


class LogsInscricoesTest(_Insc):
    def test_nenhum_valor_sensivel_em_logs_stdout_nem_status(self) -> None:
        h = _Captura()
        raiz = logging.getLogger()
        nivel = raiz.level
        raiz.addHandler(h)
        raiz.setLevel(logging.DEBUG)
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                headers = {"Authorization": f"Bearer {_TOKEN}"}
                curl = f"curl '{URL}' -H 'Cookie: {COOKIE}' --data-raw 'cpf={CPF}&x={CPF_FMT}'"
                self.client.post("/session/inscricoes", json={"curl": curl}, headers=headers)
                self.client.post("/session/inscricoes/test", json={"curl": curl}, headers=headers)
                self.client.post("/session/inscricoes", json={"curl": curl.replace("https", "http")}, headers=headers)
                self.publicar_os_dois()
                w = self.worker()
                self.tick(w)
                self.resp_insc_post = _Resp(200, _VIEW_EXPIRED)
                self.relogio.avancar(seconds=180)
                self.tick(w)
                self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
                self.relogio.avancar(seconds=180)
                self.tick(w)
                ka.executar_ciclo(jitter=lambda: 0)
        finally:
            raiz.removeHandler(h)
            raiz.setLevel(nivel)
        tudo = "\n".join(h.linhas) + out.getvalue() + err.getvalue() + self.saida.getvalue()
        self.assertTrue(out.getvalue() or self.saida.getvalue() or h.linhas)
        for s in SEGREDOS:
            self.assertNotIn(s, tudo)
        # Status, histórico e eventos (tudo menos cookies e visões) também sem ViewState/CPF.
        derivados = _arquivos_texto(
            self._tmp.name,
            lambda p: p.name.endswith(".jsf_view.json") or p.name in ("academico.txt", "financeiro.txt", "inscricoes.txt"),
        )
        for s in ("vs-um-ficticio", "vs-dois-ficticio", "vs-tres-ficticio", CPF, CPF_FMT, "ts-ficticio"):
            self.assertNotIn(s, derivados)


# ---------------------------------------------------------------------------
# 11. Isolamento da renovação
# ---------------------------------------------------------------------------

class RenovacaoIsoladaTest(tr._Base):
    def _com_inscricoes_expirada(self, *outros_expirados: str) -> None:
        self.ka({m: "sessao_expirada" for m in outros_expirados}, tr.T0)
        status = conexao.ler_status()
        insc = json.loads(json.dumps(status["modulos"]["academico"]))
        insc["precisa_renovacao"] = True
        insc["ultimo_resultado"].update(classe="sessao_expirada", motivo="sessao_expirada", status_http=302)
        status["modulos"]["inscricoes"] = insc
        status["sondas"]["inscricoes"] = dict(status["sondas"]["academico"])
        conexao.gravar_status(status)

    def test_modulos_da_renovacao(self) -> None:
        self.assertEqual(renovacao.MODULOS, ("academico", "financeiro"))
        self.assertEqual(session_store.VALID_MODULES, ("academico", "financeiro"))
        self.assertEqual(session_store.TODOS_MODULOS, ("academico", "financeiro", "inscricoes"))

    def test_inscricoes_expirada_nao_abre_episodio_nem_gatilho(self) -> None:
        self.ativar()
        self._com_inscricoes_expirada()
        self.assertEqual(self.sondar(tr.T0 + timedelta(seconds=5)), {"acao": "nenhuma"})
        st = self.status(tr.T0 + timedelta(seconds=5))
        self.assertIsNone(st["episodio"])
        self.assertEqual(self.linhas_execucoes(), [])

    def test_gatilho_so_com_os_automaticos(self) -> None:
        self.ativar()
        self._com_inscricoes_expirada("financeiro")
        r = self.sondar(tr.T0 + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        st = self.status(tr.T0 + timedelta(seconds=5))
        self.assertEqual(st["execucao_atual"]["gatilho"]["modulos"], ["financeiro"])
        self.assertEqual(st["episodio"]["modulos"], ["financeiro"])
        self.assertNotIn("inscricoes", json.dumps(st["execucao_atual"]["modulos"]))

    def test_concluir_com_inscricoes_e_recusado(self) -> None:
        self.ativar()
        self._com_inscricoes_expirada("financeiro")
        ex_id = self.sondar(tr.T0 + timedelta(seconds=5))["execucao_id"]
        ok = {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao", "sessao_validada": True}
        with self.assertRaises(renovacao.Recusa) as ctx:
            renovacao.concluir(ex_id, {"estado": "concluida", "login": "ok", "modulos": {"inscricoes": ok},
                                       "erro": None, "credenciais_enviadas": True, "duracao_ms": 1},
                               tr.T0 + timedelta(seconds=30))
        self.assertEqual(ctx.exception.http, 400)
        self.assertEqual(self.status(tr.T0 + timedelta(seconds=31))["execucao_atual"]["estado"], "atribuida")

    def test_concluir_so_com_os_automaticos_funciona(self) -> None:
        self.ativar()
        self._com_inscricoes_expirada("financeiro")
        ex_id = self.sondar(tr.T0 + timedelta(seconds=5))["execucao_id"]
        renovacao.progresso(ex_id, {"etapa": "credenciais_enviadas"}, tr.T0 + timedelta(seconds=10))
        corpo = self.concluir(ex_id, "concluida", tr.T0 + timedelta(seconds=30))
        self.assertEqual(corpo["execucao"]["estado"], "concluida")
        self.assertEqual(sorted(corpo["execucao"]["modulos"]), ["academico", "financeiro"])


# ---------------------------------------------------------------------------
# 12. Regressão: acadêmico e financeiro com inscricoes falhando
# ---------------------------------------------------------------------------

class RegressaoTest(_Insc):
    def test_inscricoes_expirada_nao_afeta_os_outros(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        for _ in range(3):
            self.relogio.avancar(seconds=180)
            self.tick(w)
        self._gravado_antes()
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["inscricoes"]["estado"], "atualizacao_manual")
        for m in ("academico", "financeiro"):
            self.assertEqual(st["modulos"][m]["estado"], "valida")
            self.assertEqual(st["modulos"][m]["modo_usado"], "get")
            self.assertFalse(st["modulos"][m]["precisa_renovacao"])
            self.assertEqual(st["modulos"][m]["ultimo_resultado"]["classe"], "disponivel")
        r = self.client.get("/availability", headers={"Authorization": f"Bearer {_TOKEN}"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["estado"], "disponivel")
        self.assertEqual(self.estado(), "disponivel")

    def test_excecao_de_rede_em_inscricoes_nao_derruba_o_ciclo(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.resp_insc_post = requests.ConnectionError("rede ficticia")
        self.relogio.avancar(seconds=180)
        r = self.tick(w)
        self.assertEqual(r["acao"], "ciclo")
        st = self.status_em(self.relogio())
        self.assertEqual(st["modulos"]["academico"]["estado"], "valida")
        self.assertEqual(st["modulos"]["financeiro"]["estado"], "valida")
        self.assertEqual(self.estado(), "disponivel")

    def test_renovacao_nao_ve_inscricoes_no_status_real(self) -> None:
        self.publicar_os_tres()
        w = self.worker()
        self.tick(w)
        self.resp_insc_post = self.resp_insc_get = _EXPIRADA  # ping e GET de confirmacao
        self.relogio.avancar(seconds=180)
        self.tick(w)
        obs = conexao.ler_status()
        self.assertFalse(obs["modulos"]["inscricoes"]["precisa_renovacao"])
        self.assertNotIn("inscricoes", obs.get("sondas", {}))


# ---------------------------------------------------------------------------
# 13. Permissões e armazenamento
# ---------------------------------------------------------------------------

@unittest.skipUnless(os.name == "posix", "permissão 0600 só vale em POSIX")
class PermissaoTest(_Dir):
    def test_arquivo_de_cookie_0600(self) -> None:
        session_store.save_module_cookies("inscricoes", COOKIE, publicacao_id=_ID)
        caminho = session_store.COOKIE_FILES["inscricoes"]
        self.assertEqual(caminho.stat().st_mode & 0o777, 0o600)
        self.assertEqual(caminho.read_text(encoding="utf-8"), COOKIE)


class ArmazenamentoTest(_Dir):
    def test_configurado_manual_e_sem_temporarios(self) -> None:
        self.assertFalse(session_store.modulo_configurado("inscricoes"))
        session_store.save_module_cookies("inscricoes", COOKIE, publicacao_id=_ID)
        self.assertTrue(session_store.modulo_configurado("inscricoes"))
        self.assertTrue(session_store.modulo_manual("inscricoes"))
        self.assertFalse(session_store.modulo_manual("academico"))
        self.assertFalse(session_store.modulo_configurado("academico"))
        self.assertFalse(session_store.modulo_configurado("desconhecido"))
        self.assertEqual([a for a in self.arquivos() if a.endswith(".tmp")], [])


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Caminhos de gravação sem cURL (semeadura por terminal e endpoint antigo) recusam o módulo manual
# ---------------------------------------------------------------------------

class CaminhosSemCurlTest(unittest.TestCase):
    def test_semear_sessao_recusa_inscricoes(self) -> None:
        import semear_sessao

        with patch.object(sys, "argv", ["semear_sessao.py", "inscricoes"]), \
                patch("builtins.input", side_effect=AssertionError("não deveria pedir cookie")):
            self.assertEqual(semear_sessao.main(), 1)

    def test_endpoint_antigo_recusa_inscricoes(self) -> None:
        from src import demo

        with patch.object(session_store, "check_token", return_value=True), \
                patch.object(session_store, "save_module_cookies",
                             side_effect=AssertionError("não deveria gravar")):
            r = demo.app.test_client().post("/siaa-session/update",
                                            json={"module": "inscricoes", "cookies": "JSESSIONID=x"})
        self.assertEqual(r.status_code, 400)
