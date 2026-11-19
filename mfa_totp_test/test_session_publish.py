"""Cliente da publicação contra a session-api real e respostas injetadas.

Cookies e token são fictícios. Não há navegador nem envio externo.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from canvas_remote.collect_flow import (
    FlowStopped,
    SessionExpired,
    _consulta_funcional,
    run as collect_run,
)
from canvas_remote.session_publish import (
    PublishConfig,
    candidatos_publicaveis,
    MOTIVO_HTTP,
    MOTIVO_INCOMPATIVEL,
    MOTIVO_JSESSIONID_DIFERENTE,
    MOTIVO_MESMO_JSESSIONID,
    MOTIVO_SONDA_TROCOU_JSESSIONID,
    MOTIVO_SUBSTITUIDA,
    MOTIVO_TRANSPORTE,
    MOTIVO_VINCULO_INDETERMINADO,
    PublishResult,
    capture_publish_config,
    cookie_para_publicar,
    linha_publicacao,
    publish_validated,
)
from src import session_store
from src.session_service import app


_TOKEN = "segredo-teste"
_NOVO = "JSESSIONID=novo-modulo"
_ANTIGO = "JSESSIONID=sessao-anterior"
_FIN = "JSESSIONID=fin-novo"


class _Resposta:
    def __init__(self, status: int, text: str) -> None:
        self.status_code = status
        self.text = text


def _de_flask(resp) -> _Resposta:
    return _Resposta(resp.status_code, resp.get_data(as_text=True))


class SessionPublishTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._old_files = dict(session_store.COOKIE_FILES)
        self._old_dir = session_store.COOKIES_DIR
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {
            "academico": root / "academico.txt",
            "financeiro": root / "financeiro.txt",
        }
        for path in session_store.COOKIE_FILES.values():
            path.write_text(_ANTIGO, encoding="utf-8")
        self._token = os.environ.get("SIAA_SESSION_TOKEN")
        self._aberto = os.environ.get("SIAA_SESSION_ALLOW_UNAUTHENTICATED")
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()
        self._env = {
            "SIAA_SESSION_URL": "https://session.test",
            "SIAA_SESSION_TOKEN": _TOKEN,
            "SIAA_SESSION_PUBLISH": "1",
        }
        self.config = capture_publish_config(self._env)
        self.posts = 0

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        self._restore("SIAA_SESSION_TOKEN", self._token)
        self._restore("SIAA_SESSION_ALLOW_UNAUTHENTICATED", self._aberto)
        self._tmp.cleanup()

    def _restore(self, key: str, value: str | None) -> None:
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

    def _post_real(self, url, json, headers, timeout, verify, allow_redirects):
        self.posts += 1
        self.assertTrue(verify)
        self.assertFalse(allow_redirects)
        self.assertEqual(timeout, 6)
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        return _de_flask(self.client.post(path, json=json, headers=headers))

    def _get_real(self, url, headers, timeout, verify, allow_redirects):
        self.assertTrue(verify)
        self.assertFalse(allow_redirects)
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        return _de_flask(self.client.get(path, headers=headers))

    def _armazenado(self, module: str) -> str:
        return session_store.COOKIE_FILES[module].read_text(encoding="utf-8")

    def test_post_real_grava_o_modulo_validado(self) -> None:
        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=self._post_real,
            get=self._get_real,
        )
        self.assertEqual(
            [(item.module, item.status, item.http) for item in results],
            [("academico", "ok", 200)],
        )
        self.assertEqual(self._armazenado("academico"), _NOVO)
        self.assertEqual(self._armazenado("financeiro"), _ANTIGO)
        self.assertEqual(self.posts, 1)

    def test_post_aceito_confirma_igualdade_por_get(self) -> None:
        vistos: dict[str, object] = {}

        def get(url, headers, timeout, verify, allow_redirects):
            vistos["verify"] = verify
            vistos["redirects"] = allow_redirects
            vistos["url"] = url
            return _Resposta(200, '{"module": "academico", "cookie": "JSESSIONID=outro"}')

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=self._post_real,
            get=get,
        )
        self.assertFalse(vistos["redirects"])
        self.assertIs(vistos["verify"], True)
        self.assertTrue(str(vistos["url"]).endswith("/session/academico"))
        self.assertEqual(results[0].status, "divergente")
        self.assertEqual(self.posts, 1)

    def test_mesmo_jsessionid_sem_origem_fica_incerto(self) -> None:
        def get(url, headers, timeout, verify, allow_redirects):
            return _Resposta(
                200,
                '{"module": "academico", "cookie": "TS01=outro; JSESSIONID=novo-modulo"}',
            )

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=self._post_real,
            get=get,
        )
        self.assertEqual(results[0].status, "incerto")
        self.assertEqual(self.posts, 1)

    def test_rejeicao_de_autenticacao_preserva_a_sessao(self) -> None:
        config = capture_publish_config(dict(self._env, SIAA_SESSION_TOKEN="token-errado"))
        results = publish_validated(
            {"academico": _NOVO},
            config=config,
            post=self._post_real,
        )
        self.assertEqual(results[0].status, "nao_autorizado")
        self.assertEqual(results[0].http, 401)
        self.assertEqual(self._armazenado("academico"), _ANTIGO)

    def test_html_e_corpo_incompativel_nao_sao_sucesso(self) -> None:
        def html(*_args, **_kwargs):
            self.posts += 1
            return _Resposta(200, "<html>ok</html>")

        results = publish_validated({"academico": _NOVO}, config=self.config, post=html)
        self.assertEqual(results[0].status, "incompativel")
        self.assertEqual(self._armazenado("academico"), _ANTIGO)

        def torto(*_args, **_kwargs):
            return _Resposta(200, '{"ok": true, "module": "financeiro", "length": 99}')

        results = publish_validated({"academico": _NOVO}, config=self.config, post=torto)
        self.assertEqual(results[0].status, "incompativel")

    def test_timeout_com_gravacao_confirma_sem_reenviar(self) -> None:
        def post(url, json, headers, timeout, verify, allow_redirects):
            self._post_real(url, json, headers, timeout, verify, allow_redirects)
            raise requests.Timeout()

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=post,
            get=self._get_real,
        )
        self.assertEqual(results[0].status, "ok")
        self.assertEqual(self.posts, 1)
        self.assertEqual(self._armazenado("academico"), _NOVO)

    def test_divergencia_depois_do_timeout_nao_reenvia(self) -> None:
        def post(url, json, headers, timeout, verify, allow_redirects):
            self._post_real(url, json, headers, timeout, verify, allow_redirects)
            session_store.save_module_cookies("academico", "JSESSIONID=outro-valor")
            raise requests.Timeout()

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=post,
            get=self._get_real,
        )
        self.assertEqual(results[0].status, "incerto")
        self.assertEqual(self.posts, 1)
        self.assertEqual(self._armazenado("academico"), "JSESSIONID=outro-valor")

    def test_rotacao_do_mesmo_jsessionid_confirma_sem_reenviar(self) -> None:
        def post(url, json, headers, timeout, verify, allow_redirects):
            self._post_real(url, json, headers, timeout, verify, allow_redirects)
            session_store.save_module_cookies("academico", _NOVO + "; TS01=rotacionado")
            raise requests.Timeout()

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=post,
            get=self._get_real,
        )
        self.assertEqual(results[0].status, "incerto")
        self.assertEqual(self.posts, 1)

    def test_timeout_sem_gravacao_e_jsessionid_igual_fica_incerto(self) -> None:
        antigo = _NOVO + "; TS01=antigo"
        session_store.COOKIE_FILES["academico"].write_text(antigo, encoding="utf-8")

        def post(*_args, **_kwargs):
            self.posts += 1
            raise requests.Timeout()

        results = publish_validated(
            {"academico": _NOVO},
            config=self.config,
            post=post,
            get=self._get_real,
        )
        self.assertEqual(results[0].status, "incerto")
        self.assertEqual(self.posts, 1)
        self.assertEqual(self._armazenado("academico"), antigo)

    def test_falha_de_um_modulo_entrega_o_outro(self) -> None:
        def post(url, json, headers, timeout, verify, allow_redirects):
            if url.rstrip("/").endswith("/financeiro"):
                self.posts += 1
                return _Resposta(500, "")
            return self._post_real(url, json, headers, timeout, verify, allow_redirects)

        results = publish_validated(
            {"academico": _NOVO, "financeiro": _FIN},
            config=self.config,
            post=post,
            get=self._get_real,
        )
        self.assertEqual(
            {item.module: item.status for item in results},
            {"academico": "ok", "financeiro": "falha"},
        )
        self.assertEqual(self._armazenado("academico"), _NOVO)
        self.assertEqual(self._armazenado("financeiro"), _ANTIGO)

    def test_configuracao_do_processo_vence_o_arquivo_e_fica_congelada(self) -> None:
        config = capture_publish_config(
            {
                "SIAA_SESSION_PUBLISH": "0",
                "SIAA_SESSION_URL": "https://processo.test",
                "SIAA_SESSION_TOKEN": "token-processo",
            },
            file_values={
                "SIAA_SESSION_PUBLISH": "1",
                "SIAA_SESSION_URL": "http://arquivo.test",
                "SIAA_SESSION_TOKEN": "token-arquivo",
            },
        )
        self.assertFalse(config.enabled)
        self.assertEqual(config.url, "https://processo.test")
        self.assertFalse(config.erro)
        recusada = capture_publish_config(
            {
                "SIAA_SESSION_PUBLISH": "1",
                "SIAA_SESSION_URL": "http://arquivo.test",
                "SIAA_SESSION_TOKEN": "",
            },
            file_values={
                "SIAA_SESSION_URL": "https://arquivo.test",
                "SIAA_SESSION_TOKEN": "token-arquivo",
            },
        )
        self.assertEqual(recusada.erro, "configuracao de publicacao recusada")
        self.assertEqual(recusada.token, "")

    def test_http_e_cookie_inexato_nao_chamam_o_servidor(self) -> None:
        def post(*_args, **_kwargs):
            self.posts += 1
            raise AssertionError("nao deveria enviar")

        http = capture_publish_config(dict(self._env, SIAA_SESSION_URL="http://session.test"))
        results = publish_validated({"academico": _NOVO}, config=http, post=post)
        self.assertEqual(results[0].status, "recusado")
        self.assertEqual(cookie_para_publicar({"autenticado": "sim", "cookie": "sim"}, "NOTJSESSIONID=abc"), "")
        self.assertEqual(cookie_para_publicar({"autenticado": "sim", "cookie": "sim"}, "JSESSIONID="), "")
        self.assertEqual(cookie_para_publicar({"autenticado": "nao", "cookie": "sim"}, _NOVO), "")
        self.assertEqual(self.posts, 0)
        self.assertEqual(self._armazenado("academico"), _ANTIGO)

    def test_expiracao_descarta_candidato_e_falha_de_interface_nao(self) -> None:
        aceitos = {"academico": _NOVO}
        self.assertEqual(candidatos_publicaveis(aceitos, "sessao expirada"), {})
        self.assertEqual(candidatos_publicaveis(aceitos, "RuntimeError tela"), aceitos)
        self.assertEqual(aceitos, {"academico": _NOVO})

    def test_configuracao_recusada_nao_conecta(self) -> None:
        config = PublishConfig(
            enabled=True,
            url="http://session.test",
            token=_TOKEN,
            erro="configuracao de publicacao recusada",
        )
        self.assertEqual(collect_run("http://127.0.0.1:9", publish_config=config), 1)


class MotivoDoIncertoTest(unittest.TestCase):
    """Cada `incerto` diz por quê, com motivo fixo e código HTTP, sem valores."""

    _HEADER = "JSESSIONID=segredo-jsid-enviado; TS01=segredo-ts-enviado"
    _LIDO = "JSESSIONID=segredo-jsid-enviado; TS01=segredo-ts-lido"
    _SENSIVEIS = (
        "segredo-jsid-enviado",
        "segredo-ts-enviado",
        "segredo-ts-lido",
        "segredo-da-excecao",
        "corpo-secreto",
        _TOKEN,
        "Bearer",
        "JSESSIONID",
        "TS01",
    )

    def setUp(self) -> None:
        self.config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        self.posts = 0
        self.gets = 0

    def _post_ok(self, url, json, headers, timeout, verify, allow_redirects):
        import json as _json

        self.posts += 1
        corpo = {"ok": True, "module": "financeiro", "length": len(json["cookie"])}
        return _Resposta(200, _json.dumps(corpo))

    def _publicar(self, get, post=None) -> PublishResult:
        def contar(*args, **kwargs):
            self.gets += 1
            return get(*args, **kwargs)

        results = publish_validated(
            {"financeiro": self._HEADER}, config=self.config, post=post or self._post_ok, get=contar
        )
        self.assertEqual(len(results), 1)
        self.assertLessEqual(self.posts, 1)
        self.assertEqual(self.gets, 1)
        return results[0]

    def _sem_valores(self, result: PublishResult) -> str:
        linha = linha_publicacao(result)
        for texto in (linha, repr(result)):
            for valor in self._SENSIVEIS:
                self.assertNotIn(valor, texto)
        return linha

    def test_falha_de_transporte_na_leitura(self) -> None:
        def get(*_a, **_k):
            raise requests.ConnectionError("segredo-da-excecao " + self._HEADER)

        result = self._publicar(get)
        self.assertEqual((result.status, result.http, result.motivo, result.http_leitura),
                         ("incerto", 200, MOTIVO_TRANSPORTE, None))
        self.assertEqual(
            self._sem_valores(result),
            "publicacao financeiro incerto http=200 motivo=leitura_falha_transporte leitura_http=- sonda_api=ausente",
        )

    def test_http_inesperado_na_leitura_guarda_o_codigo(self) -> None:
        for code in (500, 302, 404):
            with self.subTest(code=code):
                self.posts = self.gets = 0
                result = self._publicar(lambda *_a, **_k: _Resposta(code, "corpo-secreto"))
                self.assertEqual((result.status, result.motivo, result.http_leitura),
                                 ("incerto", MOTIVO_HTTP, code))
                self.assertIn(f"leitura_http={code}", self._sem_valores(result))

    def test_resposta_incompativel_na_leitura(self) -> None:
        import json as _json

        corpos = (
            "<html>corpo-secreto</html>",
            "nao-json corpo-secreto",
            _json.dumps({"module": "academico", "cookie": self._HEADER}),
            _json.dumps({"module": "financeiro", "cookie": 123}),
        )
        for corpo in corpos:
            with self.subTest(corpo=corpo[:12]):
                self.posts = self.gets = 0
                result = self._publicar(lambda *_a, **_k: _Resposta(200, corpo))
                self.assertEqual((result.status, result.motivo, result.http_leitura),
                                 ("incerto", MOTIVO_INCOMPATIVEL, 200))
                self._sem_valores(result)

    def test_mesmo_jsessionid_com_cabecalho_diferente(self) -> None:
        import json as _json

        corpo = _json.dumps({"module": "financeiro", "cookie": self._LIDO})
        result = self._publicar(lambda *_a, **_k: _Resposta(200, corpo))
        self.assertEqual((result.status, result.motivo, result.http_leitura),
                         ("incerto", MOTIVO_MESMO_JSESSIONID, 200))
        self._sem_valores(result)

    def test_timeout_no_envio_e_jsessionid_diferente_continua_incerto(self) -> None:
        import json as _json

        def post(*_a, **_k):
            self.posts += 1
            raise requests.Timeout("segredo-da-excecao")

        corpo = _json.dumps({"module": "financeiro", "cookie": "JSESSIONID=outro-segredo-jsid"})
        result = self._publicar(lambda *_a, **_k: _Resposta(200, corpo), post=post)
        self.assertEqual((result.status, result.http, result.motivo), ("incerto", None, MOTIVO_JSESSIONID_DIFERENTE))
        self.assertNotIn("outro-segredo-jsid", self._sem_valores(result))

    def test_status_sem_incerto_mantem_a_linha_anterior(self) -> None:
        self.assertEqual(linha_publicacao(PublishResult("academico", "ok", 200)), "publicacao academico ok http=200")
        self.assertEqual(linha_publicacao(PublishResult("financeiro", "falha")), "publicacao financeiro falha http=-")

    def _api_com_sonda(self, sonda: dict, regravar):
        """Imita a session-api de produção: grava o POST, sonda e talvez regrave antes da resposta."""
        import json as _json

        estado = {}

        def post(url, json, headers, timeout, verify, allow_redirects):
            self.posts += 1
            estado["arquivo"] = json["cookie"]
            if regravar is not None:
                estado["arquivo"] = regravar(json["cookie"])
            corpo = {"ok": True, "module": "financeiro", "length": len(json["cookie"]), "sonda": sonda}
            return _Resposta(200, _json.dumps(corpo))

        def get(*_a, **_k):
            return _Resposta(200, _json.dumps({"module": "financeiro", "cookie": estado["arquivo"]}))

        return post, get

    def test_regravacao_pela_sonda_da_api_fica_incerta_e_registrada(self) -> None:
        rotacionar = lambda h: h.replace("segredo-ts-enviado", "segredo-ts-lido")
        post, get = self._api_com_sonda({"alive": True, "status": 200, "classe": "disponivel", "adiado": None}, rotacionar)
        result = self._publicar(get, post=post)
        self.assertEqual((result.status, result.motivo, result.sonda_api),
                         ("incerto", MOTIVO_MESMO_JSESSIONID, "disponivel"))
        self.assertEqual(self.posts, 1)
        self.assertTrue(self._sem_valores(result).endswith("sonda_api=disponivel"))

    def test_sonda_que_acrescenta_cookie_tambem_nao_confirma(self) -> None:
        post, get = self._api_com_sonda({"alive": True, "classe": "disponivel"}, lambda h: h + "; f5_cspm=segredo-ts-lido")
        result = self._publicar(get, post=post)
        self.assertEqual((result.status, result.motivo), ("incerto", MOTIVO_MESMO_JSESSIONID))

    def test_sonda_sem_regravacao_confirma_pela_igualdade(self) -> None:
        post, get = self._api_com_sonda({"alive": True, "classe": "disponivel"}, None)
        result = self._publicar(get, post=post)
        self.assertEqual(result.status, "ok")
        self.assertEqual(linha_publicacao(result), "publicacao financeiro ok http=200")

    def test_sonda_com_outro_jsessionid_continua_divergente(self) -> None:
        trocar = lambda _h: "JSESSIONID=outro-segredo-jsid; TS01=segredo-ts-lido"
        post, get = self._api_com_sonda({"alive": True, "classe": "disponivel"}, trocar)
        result = self._publicar(get, post=post)
        self.assertEqual(result.status, "divergente")

    def test_classe_da_sonda_fora_da_lista_nao_e_impressa(self) -> None:
        post, get = self._api_com_sonda({"classe": "JSESSIONID=segredo-jsid-enviado"}, lambda h: h + "; x=1")
        result = self._publicar(get, post=post)
        self.assertIn("sonda_api=outra", self._sem_valores(result))
        adiada, get2 = self._api_com_sonda({"alive": True, "classe": "pausa", "adiado": True}, lambda h: h + "; x=1")
        self.posts = self.gets = 0
        self.assertEqual(self._publicar(get2, post=adiada).sonda_api, "pausa")

    def test_motivo_fora_da_lista_nao_e_impresso(self) -> None:
        result = PublishResult("financeiro", "incerto", 200, "JSESSIONID=segredo-jsid-enviado")
        linha = linha_publicacao(result)
        self.assertIn("motivo=nao_registrado", linha)
        self.assertNotIn("segredo-jsid-enviado", linha)


class ContratoDeVinculoTest(unittest.TestCase):
    """API com recibo e vínculo (contrato proposto). Estado simulado; cookies fictícios."""

    _HEADER = "JSESSIONID=segredo-jsid; TS01=segredo-ts-enviado"

    def setUp(self) -> None:
        self.config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        self.posts = 0
        self.ids: list[str] = []

    def _api(self, *, depois_do_post=None, recibo=None, vinculo=None):
        import hashlib
        import json as _json

        h = lambda t: hashlib.sha256(t.strip().encode("utf-8")).hexdigest()
        estado = {}

        def post(url, json, headers, timeout, verify, allow_redirects):
            self.posts += 1
            self.ids.append(json.get("publicacao_id"))
            estado.update(cookie=json["cookie"], id=json["publicacao_id"], origem="publicacao")
            if depois_do_post:
                depois_do_post(estado)
            corpo = {"ok": True, "module": "financeiro", "length": len(json["cookie"]),
                     "sonda": {"alive": True, "classe": "disponivel"},
                     "publicacao": {"id": json["publicacao_id"], "gravada": True, "hash_recebido": h(json["cookie"])}}
            if recibo:
                corpo["publicacao"].update(recibo)
            return _Resposta(200, _json.dumps(corpo))

        def get(*_a, **_k):
            meta = {"publicacao_id": estado["id"], "origem": estado["origem"], "hash": h(estado["cookie"]),
                    "consistente": True}
            if vinculo:
                meta.update(vinculo)
            return _Resposta(200, _json.dumps({"module": "financeiro", "cookie": estado["cookie"], "publicacao": meta}))

        return post, get

    def _publicar(self, post, get):
        results = publish_validated({"financeiro": self._HEADER}, config=self.config, post=post, get=get)
        self.assertEqual(self.posts, 1)
        linha = linha_publicacao(results[0])
        for valor in ("segredo-jsid", "segredo-ts", _TOKEN):
            self.assertNotIn(valor, linha)
        return results[0], linha

    @staticmethod
    def _sonda_rotaciona(estado):
        estado.update(cookie=estado["cookie"].replace("segredo-ts-enviado", "segredo-ts-novo"), origem="sonda")

    def test_regravacao_pela_sonda_vinculada_confirma(self) -> None:
        post, get = self._api(depois_do_post=self._sonda_rotaciona)
        result, linha = self._publicar(post, get)
        self.assertEqual((result.status, result.vinculo), ("ok", "sonda_da_publicacao"))
        self.assertEqual(linha, "publicacao financeiro ok http=200 vinculo=sonda_da_publicacao")
        self.assertRegex(self.ids[0], r"^[0-9a-f]{32}$")

    def test_outra_escrita_com_mesmo_jsessionid_e_substituicao(self) -> None:
        def outra(estado):
            estado.update(cookie="JSESSIONID=segredo-jsid; TS01=outro", id="b" * 32, origem="publicacao")

        post, get = self._api(depois_do_post=outra)
        result, linha = self._publicar(post, get)
        self.assertEqual((result.status, result.motivo), ("divergente", MOTIVO_SUBSTITUIDA))
        self.assertTrue(linha.endswith("motivo=substituida_por_outra_escrita"))

    def test_vinculo_inconsistente_nao_confirma(self) -> None:
        post, get = self._api(depois_do_post=self._sonda_rotaciona, vinculo={"hash": "0" * 64})
        result, _ = self._publicar(post, get)
        self.assertEqual((result.status, result.motivo), ("incerto", MOTIVO_VINCULO_INDETERMINADO))
        post, get = self._api(depois_do_post=self._sonda_rotaciona, vinculo={"consistente": False})
        self.posts = 0
        self.assertEqual(self._publicar(post, get)[0].status, "incerto")

    def test_sonda_que_troca_jsessionid_nao_confirma(self) -> None:
        def troca(estado):
            estado.update(cookie="JSESSIONID=outro-segredo; TS01=x", origem="sonda")

        post, get = self._api(depois_do_post=troca)
        result, _ = self._publicar(post, get)
        self.assertEqual((result.status, result.motivo), ("incerto", MOTIVO_SONDA_TROCOU_JSESSIONID))

    def test_vinculo_da_propria_publicacao_sem_sonda_e_conteudo_diferente_nao_confirma(self) -> None:
        def muda(estado):
            estado.update(cookie=estado["cookie"] + "; extra=1")

        post, get = self._api(depois_do_post=muda)
        self.assertEqual(self._publicar(post, get)[0].status, "incerto")

    def test_recibo_que_nao_corresponde_ao_envio_e_incompativel(self) -> None:
        for recibo in ({"hash_recebido": "0" * 64}, {"id": "c" * 32}, {"gravada": False}):
            with self.subTest(recibo=list(recibo)[0]):
                self.posts = 0
                post, get = self._api(recibo=recibo)
                self.assertEqual(self._publicar(post, get)[0].status, "incompativel")

    def test_timeout_no_post_confirma_pelo_vinculo_sem_reenviar(self) -> None:
        post_real, get = self._api(depois_do_post=self._sonda_rotaciona)

        def post(*args, **kwargs):
            post_real(*args, **kwargs)
            raise requests.Timeout("segredo-ts-enviado")

        result, linha = self._publicar(post, get)
        self.assertEqual((result.status, result.vinculo), ("ok", "sonda_da_publicacao"))
        self.assertEqual(linha, "publicacao financeiro ok http=- vinculo=sonda_da_publicacao")


class ConfiguracaoDaPublicacaoTest(unittest.TestCase):
    """Token pelo diretório de segredos; publicação desligada não lê segredo nem envia."""

    _URL = "https://session.test"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.segredos = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _gravar_token(self, valor: str = "token-do-arquivo") -> None:
        (self.segredos / "session_token").write_text(valor + "\n", encoding="utf-8")

    def test_publicacao_desligada_nao_le_segredo_nem_envia(self) -> None:
        self._gravar_token()
        config = capture_publish_config(
            {"SIAA_SESSION_PUBLISH": "0", "SIAA_SESSION_URL": self._URL}, segredos=self.segredos
        )
        self.assertFalse(config.enabled)
        self.assertEqual(config.token, "")

        def post(*_args, **_kwargs):
            raise AssertionError("nao deveria enviar")

        resultado = publish_validated({"academico": _NOVO}, config=config, post=post)
        self.assertEqual(resultado[0].status, "recusado")

    def test_token_vem_do_arquivo_de_segredos(self) -> None:
        self._gravar_token()
        config = capture_publish_config(
            {"SIAA_SESSION_PUBLISH": "1", "SIAA_SESSION_URL": self._URL}, segredos=self.segredos
        )
        self.assertEqual((config.enabled, config.erro, config.token), (True, "", "token-do-arquivo"))

    def test_token_da_configuracao_vence_o_arquivo(self) -> None:
        self._gravar_token()
        config = capture_publish_config(
            {"SIAA_SESSION_PUBLISH": "1", "SIAA_SESSION_URL": self._URL, "SIAA_SESSION_TOKEN": "do-processo"},
            segredos=self.segredos,
        )
        self.assertEqual(config.token, "do-processo")

    def test_sem_token_em_lugar_nenhum_recusa_sem_enviar(self) -> None:
        for raiz in (self.segredos, None):  # arquivo ausente; sem diretório de segredos (Windows)
            config = capture_publish_config(
                {"SIAA_SESSION_PUBLISH": "1", "SIAA_SESSION_URL": self._URL}, segredos=raiz
            )
            self.assertEqual(config.erro, "configuracao de publicacao recusada")

            def post(*_args, **_kwargs):
                raise AssertionError("nao deveria enviar")

            self.assertEqual(publish_validated({"academico": _NOVO}, config=config, post=post)[0].status, "recusado")

    def test_token_vazio_no_arquivo_recusa(self) -> None:
        self._gravar_token("   ")
        config = capture_publish_config(
            {"SIAA_SESSION_PUBLISH": "1", "SIAA_SESSION_URL": self._URL}, segredos=self.segredos
        )
        self.assertEqual(config.erro, "configuracao de publicacao recusada")

    def test_destino_http_recusado_mesmo_com_token_do_arquivo(self) -> None:
        self._gravar_token()
        config = capture_publish_config(
            {"SIAA_SESSION_PUBLISH": "1", "SIAA_SESSION_URL": "http://session.test"}, segredos=self.segredos
        )
        self.assertEqual(config.erro, "configuracao de publicacao recusada")


class _Pw:
    def stop(self) -> None:
        return


def _item(modulo: str) -> dict[str, str]:
    return {
        "modulo": modulo,
        "cookie": "sim",
        "http": "200",
        "classe": "provavel_vivo_200_jsf",
        "autenticado": "sim",
    }


def _aluno_ok() -> dict:
    return {
        "status_code": 200,
        "found": True,
        "loaded": True,
        "search_html": "<div>ficha</div>",
        "load_html": "",
        "iframes": [],
    }


class ExpiracaoHttpTest(unittest.TestCase):
    def test_login_http_descarta_o_candidato_no_run(self) -> None:
        enviados: list[dict[str, str]] = []

        def coletar(_page, spec, _log, _deadline, ate=None):
            return _item(spec["modulo"]), _NOVO

        def financeiro(*_args, **_kwargs):
            return {
                "financeiro": {
                    "consulta_status": 200,
                    "consulta_html": "",
                    "vencidos_status": 200,
                    "vencidos_html": "<form>j_username</form>",
                    "avencer_status": 200,
                    "avencer_html": "",
                    "pagos_status": 200,
                    "pagos_html": "",
                }
            }

        def publicar(cookies, **_kwargs):
            enviados.append(dict(cookies))
            return []

        config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow.clear_clipboard"),
            patch("canvas_remote.collect_flow._coletar_modulo", coletar),
            patch("canvas_remote.collect_flow.publish_validated", publicar),
            patch("src.siaa_http_client.buscar_aluno", return_value=_aluno_ok()),
            patch("src.siaa_http_client.buscar_financeiro_aluno", financeiro),
        ):
            codigo = collect_run("http://127.0.0.1:9", publish_config=config)
        self.assertEqual(codigo, 1)
        # Sem --modulos (prova manual): comportamento de sempre, nada é publicado.
        self.assertEqual(enviados, [])
        enviados.clear()
        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow.clear_clipboard"),
            patch("canvas_remote.collect_flow._coletar_modulo", coletar),
            patch("canvas_remote.collect_flow.publish_validated", publicar),
            patch("src.siaa_http_client.buscar_aluno", return_value=_aluno_ok()),
            patch("src.siaa_http_client.buscar_financeiro_aluno", financeiro),
        ):
            codigo = collect_run("http://127.0.0.1:9", publish_config=config,
                                 modulos=("academico", "financeiro"))
        self.assertEqual(codigo, 1)
        # Renovação seletiva: o acadêmico, validado pela própria consulta, foi publicado na hora
        # e não é desfeito; o financeiro, com login, não sai.
        self.assertEqual(enviados, [{"academico": _NOVO}])

    def test_login_http_so_com_financeiro_pedido_nao_publica_nada(self) -> None:
        enviados: list[dict[str, str]] = []

        def coletar(_page, spec, _log, _deadline, ate=None):
            return _item(spec["modulo"]), _NOVO

        def financeiro(*_args, **_kwargs):
            return {"financeiro": {"consulta_status": 200, "consulta_html": "", "vencidos_status": 200,
                                   "vencidos_html": "<form>j_username</form>", "avencer_status": 200,
                                   "avencer_html": "", "pagos_status": 200, "pagos_html": ""}}

        def publicar(cookies, **_kwargs):
            enviados.append(dict(cookies))
            return []

        config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow.clear_clipboard"),
            patch("canvas_remote.collect_flow._coletar_modulo", coletar),
            patch("canvas_remote.collect_flow.publish_validated", publicar),
            patch("src.siaa_http_client.buscar_aluno", side_effect=AssertionError("academico nao pedido")),
            patch("src.siaa_http_client.buscar_financeiro_aluno", financeiro),
        ):
            codigo = collect_run("http://127.0.0.1:9", publish_config=config, modulos=("financeiro",))
        self.assertEqual(codigo, 1)
        self.assertEqual(enviados, [])

    def test_403_e_interface_publicam_o_modulo_anterior(self) -> None:
        enviados: list[dict[str, str]] = []

        def publicar(cookies, **_kwargs):
            enviados.append(dict(cookies))
            return []

        def coletar_403(_page, spec, _log, _deadline, ate=None):
            return _item(spec["modulo"]), _NOVO

        def financeiro_403(*_args, **_kwargs):
            return {
                "financeiro": {
                    "error": "vencidos.xhtml: acesso negado",
                    "consulta_status": 403,
                    "consulta_html": "HTTP 403",
                    "vencidos_status": 403,
                    "vencidos_html": "",
                    "avencer_status": 0,
                    "avencer_html": "",
                    "pagos_status": 0,
                    "pagos_html": "",
                }
            }

        config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow.clear_clipboard"),
            patch("canvas_remote.collect_flow._coletar_modulo", coletar_403),
            patch("canvas_remote.collect_flow.publish_validated", publicar),
            patch("src.siaa_http_client.buscar_aluno", return_value=_aluno_ok()),
            patch("src.siaa_http_client.buscar_financeiro_aluno", financeiro_403),
        ):
            self.assertEqual(collect_run("http://127.0.0.1:9", publish_config=config), 1)
        self.assertEqual(enviados, [{"academico": _NOVO}])

        def coletar_menu(_page, spec, _log, _deadline, ate=None):
            if spec["modulo"] == "financeiro":
                raise FlowStopped("menu ausente")
            return _item(spec["modulo"]), _NOVO

        enviados.clear()
        with (
            patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())),
            patch("canvas_remote.collect_flow.prepare_start"),
            patch("canvas_remote.collect_flow.clear_clipboard"),
            patch("canvas_remote.collect_flow._coletar_modulo", coletar_menu),
            patch("canvas_remote.collect_flow.publish_validated", publicar),
            patch("src.siaa_http_client.buscar_aluno", return_value=_aluno_ok()),
        ):
            self.assertEqual(collect_run("http://127.0.0.1:9", publish_config=config), 1)
        self.assertEqual(enviados, [{"academico": _NOVO}])

    def test_aluno_ausente_e_403_isolado_nao_sao_expiracao(self) -> None:
        ausente = dict(_aluno_ok(), found=False, status_code=200)
        with patch("src.siaa_http_client.buscar_aluno", return_value=ausente):
            with self.assertRaises(RuntimeError) as erro:
                _consulta_funcional("academico", _NOVO)
        self.assertNotIsInstance(erro.exception, SessionExpired)

        negado = dict(_aluno_ok(), status_code=403, found=False, search_html="HTTP 403")
        with patch("src.siaa_http_client.buscar_aluno", return_value=negado):
            with self.assertRaises(RuntimeError) as erro:
                _consulta_funcional("academico", _NOVO)
        self.assertNotIsInstance(erro.exception, SessionExpired)

        acesso = dict(_aluno_ok(), search_html="access_denied", found=False)
        with patch("src.siaa_http_client.buscar_aluno", return_value=acesso):
            with self.assertRaises(RuntimeError) as erro:
                _consulta_funcional("academico", _NOVO)
        self.assertNotIsInstance(erro.exception, SessionExpired)

        login = dict(_aluno_ok(), search_html="<form>j_username</form>")
        with patch("src.siaa_http_client.buscar_aluno", return_value=login):
            with self.assertRaises(SessionExpired):
                _consulta_funcional("academico", _NOVO)


if __name__ == "__main__":
    unittest.main()
