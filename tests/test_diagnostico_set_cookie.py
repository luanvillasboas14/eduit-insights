"""Fase 0 (17/12/2026): classes passivas dos Set-Cookie e do redirect nas respostas 3xx.

Nenhum valor de cookie, domínio, URL ou data pode sair dos sinais nem do evento gravado."""
from __future__ import annotations

import json
import logging
import unittest
import unittest.mock

from urllib3._collections import HTTPHeaderDict

from src import classificacao_quedas as cq
from src import conexao
from src import session_keepalive as ka

_SEGREDO = "VALORSECRETO0123456789"


def _headers(*set_cookies, location="/siaa_academico/acesso_negado.jsf", cache=None):
    h = HTTPHeaderDict()
    if location is not None:
        h.add("Location", location)
    if cache:
        h.add("Cache-Control", cache)
    for sc in set_cookies:
        h.add("Set-Cookie", sc)
    return h


class SinaisSetCookieTest(unittest.TestCase):
    def test_jsessionid_do_modulo_de_sessao_secure_httponly(self) -> None:
        h = _headers(f"JSESSIONID={_SEGREDO}; Path=/siaa_academico; Secure; HttpOnly",
                     f"TS01ab12cd={_SEGREDO}; Path=/", cache="no-cache, no-store")
        s = cq.sinais_set_cookie(302, h, "academico")
        self.assertEqual(s, {"location_forma": "relativa", "no_store": True, "sc_familias": ["f5_ts", "jsessionid"],
                             "sc_js_path": "mesmo_modulo", "sc_js_validade": "sessao",
                             "sc_js_flags": "secure_httponly"})

    def test_fora_de_3xx_nao_ha_sinal(self) -> None:
        self.assertEqual(cq.sinais_set_cookie(200, _headers(f"JSESSIONID={_SEGREDO}"), "academico"), {})
        self.assertEqual(cq.sinais_set_cookie(None, None, "academico"), {})

    def test_classes_de_path_validade_e_flags(self) -> None:
        casos = [
            ("JSESSIONID=x; Path=/", "raiz", "sessao", "nenhuma"),
            ("JSESSIONID=x; Path=/siaa_financeiro/", "outro_modulo", "sessao", "nenhuma"),
            ("JSESSIONID=x; Path=/portal", "siaa_outro", "sessao", "nenhuma"),
            ("JSESSIONID=x", "sem_path", "sessao", "nenhuma"),
            ("JSESSIONID=x; Path=/siaa_academico; Max-Age=1800; Secure", "mesmo_modulo", "persistente", "secure"),
            ("JSESSIONID=; Path=/siaa_academico; Max-Age=0; HttpOnly", "mesmo_modulo", "removido", "httponly"),
            ("JSESSIONID=x; Path=/siaa_academico; Expires=Thu, 01 Jan 1970 00:00:00 GMT", "mesmo_modulo",
             "removido", "nenhuma"),
            ("JSESSIONID=x; Path=/siaa_academico; Max-Age=abc", "mesmo_modulo", "indeterminado", "nenhuma"),
        ]
        for sc, path, validade, flags in casos:
            with self.subTest(sc=sc):
                s = cq.sinais_set_cookie(302, _headers(sc), "academico")
                self.assertEqual((s["sc_js_path"], s["sc_js_validade"], s["sc_js_flags"]), (path, validade, flags))

    def test_sem_jsessionid_dois_jsessionid_e_location_absoluta(self) -> None:
        s = cq.sinais_set_cookie(302, _headers("INGRESSCOOKIE=a; Path=/", "f5_cspm=b", "msal_state=c", "x=y",
                                               location="https://siaa.cruzeirodosul.edu.br/a"), "academico")
        self.assertEqual(s["sc_familias"], ["afinidade", "f5_outro", "oidc", "outro"])
        self.assertEqual((s["sc_js_path"], s["location_forma"], s["no_store"]), ("ausente", "absoluta", False))
        s = cq.sinais_set_cookie(302, _headers("JSESSIONID=a; Path=/", "JSESSIONID=b; Path=/siaa_academico"),
                                 "academico")
        self.assertEqual(s["sc_js_path"], "indeterminado")

    def test_header_unico_juntado_por_virgula_respeita_expires(self) -> None:
        h = {"Location": "/x", "Set-Cookie": "TS01aa11bb22=v; Path=/, JSESSIONID=w; Path=/siaa_academico; "
                                            "Expires=Thu, 01 Jan 1970 00:00:00 GMT; HttpOnly"}
        s = cq.sinais_set_cookie(302, h, "academico")
        self.assertEqual((s["sc_familias"], s["sc_js_validade"], s["sc_js_flags"]),
                         (["f5_ts", "jsessionid"], "removido", "httponly"))

    def test_cabecalho_ilegivel_vira_indeterminado(self) -> None:
        class Estranho(dict):
            def getlist(self, _nome):
                return [b"bytes"]
        s = cq.sinais_set_cookie(302, Estranho(Location="/x"), "academico")
        self.assertEqual((s["sc_familias"], s["sc_js_path"]), (None, "indeterminado"))


class EventoTest(unittest.TestCase):
    def _evento(self, diag):
        campos = ka.diagnostico_para_evento({"get": diag})
        return conexao.evento(em="2026-12-17T15:51:09.594Z", modulo="academico", classe="sessao_expirada", **campos)

    def test_campos_chegam_ao_evento_sem_valor_algum(self) -> None:
        h = _headers(f"JSESSIONID={_SEGREDO}; Path=/siaa_academico; Secure; HttpOnly",
                     f"INGRESSCOOKIE={_SEGREDO}; Path=/", cache="no-store")
        diag = ka.diagnostico_resposta(302, h, "", {"JSESSIONID": "antigo"}, module="academico", etapa="get")
        ev = self._evento(diag)
        self.assertEqual((ev["get_sc_familias"], ev["get_sc_js_path"], ev["get_sc_js_validade"],
                          ev["get_sc_js_flags"], ev["get_location_forma"], ev["get_no_store"], ev["get_jsessionid"]),
                         (["afinidade", "jsessionid"], "mesmo_modulo", "sessao", "secure_httponly", "relativa", True,
                          "alterado"))
        self.assertIsNone(ev["ping_sc_js_path"])
        texto = json.dumps(ev)
        self.assertNotIn(_SEGREDO, texto)
        self.assertNotIn("acesso_negado.jsf", texto)

    def test_valores_fora_da_lista_viram_nulos(self) -> None:
        ev = self._evento({"sc_familias": ["jsessionid", _SEGREDO], "sc_js_path": "/siaa_academico",
                           "sc_js_validade": "1800", "sc_js_flags": "x", "location_forma": "https://a",
                           "no_store": "sim"})
        for chave in ("sc_familias", "sc_js_path", "sc_js_validade", "sc_js_flags", "location_forma", "no_store"):
            self.assertIsNone(ev[f"get_{chave}"], chave)
        self.assertNotIn(_SEGREDO, json.dumps(ev))

    def test_falha_dos_sinais_novos_nao_derruba_os_antigos(self) -> None:
        ka._AVISOS_DIAGNOSTICO.discard("set_cookie")
        with unittest.mock.patch.object(cq, "sinais_set_cookie", side_effect=RuntimeError(_SEGREDO)), \
                self.assertLogs("session_keepalive", logging.WARNING) as logs:
            diag = ka.diagnostico_resposta(302, _headers("JSESSIONID=a; Path=/"), "", {"JSESSIONID": "b"},
                                           module="academico")
        self.assertEqual((diag["destino"], diag["jsessionid"], diag["sinais_falha"]), ("siaa_outro", "alterado", True))
        self.assertNotIn(_SEGREDO, "\n".join(logs.output))
        self.assertIn("etapa=set_cookie erro=RuntimeError", logs.output[0])


if __name__ == "__main__":
    unittest.main()
