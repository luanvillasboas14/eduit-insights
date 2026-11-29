"""Inscrições no executor: cookie, cURL mínimo, validação JSF, guarda, coleta, publicação e relato.

Offline: sessões HTTP simuladas, nenhum cookie real, nenhum CPF.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

for _p in (str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from canvas_remote import inscricoes_flow as insc  # noqa: E402
from canvas_remote import renovador as rv  # noqa: E402
from canvas_remote.curl_guard import assess_curl  # noqa: E402
from canvas_remote.session_publish import PublishConfig, _hash, publish_validated  # noqa: E402

COOKIE = "JSESSIONID=jsid-ficticio; TS01abcd=ts-ficticio; INGRESSCOOKIE=\"ing-ficticio\""
PAGINA = (
    '<html><form id="formParametros" method="post" action="/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf">'
    '<input type="hidden" name="javax.faces.ViewState" value="vs-ficticio-1"/></form></html>'
)
PARCIAL_OK = ('<?xml version="1.0"?><partial-response><changes><update id="j_id1:javax.faces.ViewState:0">'
              '<![CDATA[vs-ficticio-2]]></update></changes></partial-response>')


class _Resp:
    def __init__(self, status, text="", headers=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}


class _Sessao:
    def __init__(self, get, post=None):
        self._get, self._post = get, post
        self.gets, self.posts = [], []

    def get(self, url, **kw):
        self.gets.append(url)
        return self._get

    def post(self, url, **kw):
        self.posts.append({"url": url, **kw})
        return self._post


class CookieTest(unittest.TestCase):
    def test_normaliza_como_a_api(self):
        self.assertEqual(insc.normalizar_cookie(" JSESSIONID=a ;TS01=b;; JSESSIONID=c "), "JSESSIONID=a; TS01=b")

    def test_sem_jsessionid_ou_invalido_fica_vazio(self):
        self.assertEqual(insc.normalizar_cookie("TS01=b"), "")
        self.assertEqual(insc.normalizar_cookie("JSESSIONID=a; sem_igual"), "")
        self.assertEqual(insc.normalizar_cookie("JSESSIONID=a b"), "")

    def test_curl_minimo_so_url_e_cookie(self):
        c = insc.curl_minimo("JSESSIONID=a; TS01=b")
        self.assertEqual(c, "curl 'https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf'"
                            " -H 'Cookie: JSESSIONID=a; TS01=b'")
        self.assertNotIn("data", c)

    def test_curl_minimo_recusa_o_que_nao_da_para_citar(self):
        for ruim in ("JSESSIONID=a'b", "JSESSIONID=a\\b", "", "JSESSIONID=a\nX: y"):
            self.assertEqual(insc.curl_minimo(ruim), "")


class ValidacaoJsfTest(unittest.TestCase):
    def test_get_formulario_e_ping_ok_autenticam(self):
        s = _Sessao(_Resp(200, PAGINA), _Resp(200, PARCIAL_OK))
        item = insc.validar("JSESSIONID=a", sessao=s)
        self.assertEqual((item["autenticado"], item["classe"], item["motivo"], item["formulario"]),
                         ("sim", "disponivel", "ping_ok", "formParametros"))
        corpo = s.posts[0]["data"]
        self.assertEqual((corpo["javax.faces.partial.execute"], corpo["javax.faces.partial.render"]), ("@none", "@none"))
        self.assertNotIn("formParametros:cpf", corpo)
        self.assertEqual(s.gets, [insc.URL])

    def test_http_200_sem_formulario_nao_autentica(self):
        item = insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(200, "<html>ok</html>")))
        self.assertEqual((item["autenticado"], item["classe"]), ("nao", "inconclusivo"))

    def test_redirect_para_login_e_sessao_expirada(self):
        r = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
        self.assertEqual(insc.validar("JSESSIONID=a", sessao=_Sessao(r))["classe"], "sessao_expirada")

    def test_ping_com_login_e_sessao_expirada_e_view_expired_nao_autentica(self):
        login = _Resp(200, '<partial-response><redirect url="/login.jsf"/></partial-response>')
        self.assertEqual(insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(200, PAGINA), login))["classe"],
                         "sessao_expirada")
        vexp = _Resp(200, "<partial-response><error><error-name>javax.faces.application.ViewExpiredException"
                          "</error-name></error></partial-response>")
        item = insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(200, PAGINA), vexp))
        self.assertEqual((item["classe"], item["autenticado"]), ("visao_expirada", "nao"))

    def test_erro_jsf_e_503(self):
        erro = _Resp(200, "<partial-response><error><error-name>Outro</error-name></error></partial-response>")
        self.assertEqual(insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(200, PAGINA), erro))["classe"], "inconclusivo")
        self.assertEqual(insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(503)))["classe"], "indisponivel_siaa")

    def test_linha_de_consulta_casa_com_o_relato(self):
        item = insc.validar("JSESSIONID=a", sessao=_Sessao(_Resp(200, PAGINA), _Resp(200, PARCIAL_OK)))
        linha = "inscricoes " + insc.linha_consulta(item)
        self.assertRegex(linha, rv._CONSULTA)
        self.assertNotIn("vs-ficticio", linha)


class GuardaEColetaTest(unittest.TestCase):
    def test_curl_guard_exige_o_caminho_exato(self):
        ok = f"curl '{insc.URL}' -H 'Cookie: JSESSIONID=a'"
        self.assertTrue(assess_curl(ok, "inscricoes").ok)
        outro = "curl 'https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/svrel28/svrel28.jsf' -H 'Cookie: JSESSIONID=a'"
        self.assertFalse(assess_curl(outro, "inscricoes").ok)

    def test_modulos_padrao_e_pedidos(self):
        from canvas_remote import collect_flow as cf

        self.assertEqual(cf.modulos_pedidos(None), ("academico", "financeiro"))
        self.assertEqual(cf.modulos_pedidos(["inscricoes"]), ("inscricoes",))
        self.assertEqual(cf.modulos_pedidos(["inscricoes", "academico"]), ("academico", "inscricoes"))
        with self.assertRaises(RuntimeError):
            cf.modulos_pedidos(["vestibular"])

    def test_filtro_da_rede_por_modulo(self):
        from canvas_remote import collect_flow as cf

        self.assertEqual(cf._filter_stem("consultaAcademico.jsf"), "consultaacademico")
        self.assertEqual(cf._filter_stem("consultaTesouraria.jsf"), "consultatesouraria")
        self.assertEqual(cf._filter_stem("wsvcon01"), "wsvcon01")

    def test_validacao_da_copia_usa_o_cookie_normalizado(self):
        from canvas_remote import collect_flow as cf

        raw = f"curl '{insc.URL}' -b 'JSESSIONID=a; TS01=b; JSESSIONID=c'"
        vistos = []
        original = insc.validar
        insc.validar = lambda header, **kw: vistos.append(header) or {
            "modulo": "inscricoes", "cookie": "sim", "http": "200", "classe": "disponivel", "autenticado": "sim"}
        try:
            item, header = cf._validar_copia_inscricoes(raw, lambda r: "JSESSIONID=a; TS01=b; JSESSIONID=c")
        finally:
            insc.validar = original
        self.assertEqual(header, "JSESSIONID=a; TS01=b")
        self.assertEqual(vistos, ["JSESSIONID=a; TS01=b"])
        self.assertEqual(item["autenticado"], "sim")
        recusado, vazio = cf._validar_copia_inscricoes("curl 'https://siaa.cruzeirodosul.edu.br/x' -b 'JSESSIONID=a'",
                                                       lambda r: "JSESSIONID=a")
        self.assertEqual((recusado["autenticado"], vazio), ("nao", ""))


class PublicacaoTest(unittest.TestCase):
    CFG = PublishConfig(enabled=True, url="https://session.test", token="tok-ficticio")

    def test_inscricoes_vai_como_curl_minimo_e_confere_o_recibo(self):
        header = "JSESSIONID=a; TS01=b"
        enviados = []

        def post(url, json=None, **kw):
            enviados.append((url, json))
            return _Json(200, {"ok": True, "module": "inscricoes", "length": len(header),
                               "publicacao": {"id": json["publicacao_id"], "gravada": True,
                                              "hash_recebido": _hash(header)},
                               "sonda": {"alive": True, "classe": "disponivel"}})

        def get(url, **kw):
            pid = enviados[0][1]["publicacao_id"]
            return _Json(200, {"module": "inscricoes", "cookie": header,
                               "publicacao": {"consistente": True, "hash": _hash(header), "publicacao_id": pid,
                                              "origem": "publicacao"}})

        [r] = publish_validated({"inscricoes": header}, config=self.CFG, post=post, get=get)
        self.assertEqual(r.status, "ok")
        url, corpo = enviados[0]
        self.assertEqual(url, "https://session.test/session/inscricoes")
        self.assertEqual(set(corpo), {"curl", "publicacao_id"})
        self.assertEqual(corpo["curl"], insc.curl_minimo(header))

    def test_academico_continua_com_cookie(self):
        enviados = []

        def post(url, json=None, **kw):
            enviados.append(json)
            return _Json(500, {})

        publish_validated({"academico": "JSESSIONID=a"}, config=self.CFG, post=post, get=lambda *a, **k: _Json(404, {}))
        self.assertIn("cookie", enviados[0])
        self.assertNotIn("curl", enviados[0])

    def test_cookie_que_nao_da_para_citar_e_recusado_sem_post(self):
        chamado = []
        [r] = publish_validated({"inscricoes": "JSESSIONID=a'b"}, config=self.CFG,
                                post=lambda *a, **k: chamado.append(1), get=None)
        self.assertEqual((r.status, chamado), ("recusado", []))


class _Json:
    def __init__(self, status, corpo):
        import json as _j

        self.status_code = status
        self.text = _j.dumps(corpo)


_LINHAS_INSC = [
    "t=2.1s login remoto",
    "2026-11-29T10:00:40 t=36.0s acao senha senha do cofre",
    "t=94.0s login concluido",
    "modulos solicitados inscricoes",
    "confirmacao modulo=inscricoes formulario=sim aba=inscricoes destaque=inscricoes corpo=inscricoes",
    "inscricoes coleta 40.1s | cookie=sim | http=200 | disponivel | autenticado=sim",
    "inscricoes consulta buscar_wsvcon01 jsf=ping_ok http=200 login=nao formulario=formParametros",
    "publicacao inscricoes ok http=200",
    "intervencao_externa nenhuma",
    "validacao",
    "  inscricoes | cookie=sim | http=200 | disponivel | autenticado=sim",
]


class RelatoTest(unittest.TestCase):
    def test_so_inscricoes_pedida_conclui_e_relata_os_tres(self):
        r = rv.resultado_da_prova(_LINHAS_INSC, 0, modulos=("inscricoes",))
        self.assertEqual(r.estado, "concluida")
        self.assertEqual(r.modulos["inscricoes"]["publicacao"], "ok")
        self.assertEqual(r.modulos["inscricoes"]["coleta"], "ok")
        self.assertEqual(r.modulos["academico"]["coleta"], "nao_executada")

    def test_sem_inscricoes_pedida_nao_relata_o_nome(self):
        r = rv.resultado_da_prova(["t=1s login remoto"], 1, modulos=("financeiro",))
        self.assertNotIn("inscricoes", r.modulos)
        r = rv.resultado_da_prova(["t=1s login remoto"], 1, modulos=None)
        self.assertEqual(sorted(r.modulos), ["academico", "financeiro"])

    def test_inscricoes_pedida_sem_publicacao_nao_conclui(self):
        linhas = [l for l in _LINHAS_INSC if not l.startswith("publicacao")]
        r = rv.resultado_da_prova(linhas, 0, modulos=("inscricoes",))
        self.assertNotEqual(r.estado, "concluida")

    def test_etapas_e_lista_da_api(self):
        self.assertEqual(rv.etapa_da_linha("modulos solicitados inscricoes"), "coleta_inscricoes")
        self.assertIsNone(rv.etapa_da_linha("t=3.8s coleta e consultas"))
        self.assertEqual(rv.etapa_da_linha("modulos solicitados academico,financeiro"), "coleta_academico")
        self.assertEqual(rv.etapa_da_linha("confirmacao modulo=inscricoes formulario=sim"), "coleta_inscricoes")
        self.assertEqual(rv.modulos_validos(["inscricoes", "financeiro"]), ("financeiro", "inscricoes"))
        self.assertIsNone(rv.modulos_validos(["vestibular"]))
        self.assertIn("coleta_inscricoes", rv.ETAPAS)
        self.assertTrue(rv.etapa_avanca("coleta_financeiro", "coleta_inscricoes"))
        self.assertTrue(rv.etapa_avanca("coleta_inscricoes", "publicacao"))


if __name__ == "__main__":
    unittest.main()
