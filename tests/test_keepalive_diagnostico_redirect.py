"""Diagnóstico passivo da resposta do keepalive (16/12/2026).

Investigação das expirações curtas do Acadêmico desde 01/12: registrar, sem valores, para onde o
SIAA redireciona quando a sessão cai e se a resposta abriu outra sessão (JSESSIONID) ou trocou a
afinidade do ingress (INGRESSCOOKIE). Nenhuma requisição a mais; só classes fixas e booleanos.
"""
from __future__ import annotations

import json
import unittest

from src import conexao
from src import session_keepalive as ka
from tests.test_keepalive_jsf import _Base, _Resp

_SEGREDO = "valorSecretoNaoPodeVazar123"


class _Hdr(dict):
    """Cabeçalhos com vários Set-Cookie (como o urllib3 expõe em ``get_all``)."""

    def __init__(self, base: dict, set_cookies: list[str]) -> None:
        super().__init__(base)
        self._sc = set_cookies

    def get_all(self, nome: str):
        return list(self._sc) if nome.lower() == "set-cookie" else []


class DestinoTest(unittest.TestCase):
    def d(self, status, location="", body="", set_cookies=()):
        return ka.diagnostico_resposta(status, _Hdr({"Location": location} if location else {}, list(set_cookies)), body)

    def test_classes_do_destino(self) -> None:
        casos = {
            "https://login.microsoftonline.com/x/oauth2/v2.0/authorize?client_id=" + _SEGREDO: "entra",
            "https://siaa.cruzeirodosul.edu.br/my.policy": "apm",
            "https://siaa.cruzeirodosul.edu.br/vdesk/hangup.php3": "apm",
            "https://siaa.cruzeirodosul.edu.br/siaa_academico/login.jsf?x=" + _SEGREDO: "siaa_login",
            "/siaa_academico/oauth/callback": "siaa_login",
            "https://siaa.cruzeirodosul.edu.br/siaa_academico/index.jsf": "siaa_outro",
            "https://exemplo.invalid/qualquer": "outro",
        }
        for loc, esperado in casos.items():
            with self.subTest(loc=loc):
                self.assertEqual(self.d(302, loc)["destino"], esperado)

    def test_redirect_jsf_no_partial_response(self) -> None:
        corpo = '<?xml version="1.0"?><partial-response><redirect url="/siaa_academico/login.jsf"/></partial-response>'
        self.assertEqual(self.d(200, body=corpo)["destino"], "siaa_login")

    def test_200_sem_redirect_nao_tem_destino(self) -> None:
        self.assertIsNone(self.d(200, body="<html>ok</html>")["destino"])

    def test_set_cookie_so_nomes_e_nunca_valores(self) -> None:
        r = self.d(302, "https://siaa.cruzeirodosul.edu.br/my.policy",
                   set_cookies=[f"JSESSIONID={_SEGREDO}; Path=/siaa_academico; HttpOnly",
                                f"INGRESSCOOKIE={_SEGREDO}; Path=/", f"TS01e4b73b={_SEGREDO}; Path=/"])
        self.assertEqual(r, {"destino": "apm", "sessao_nova": True, "afinidade_nova": True})
        self.assertNotIn(_SEGREDO, json.dumps(r))

    def test_cabecalho_unico_com_varios_cookies(self) -> None:
        r = ka.diagnostico_resposta(200, {"Set-Cookie": f"TS01={_SEGREDO}; Path=/, INGRESSCOOKIE={_SEGREDO}; Path=/"}, "")
        self.assertEqual((r["sessao_nova"], r["afinidade_nova"]), (False, True))


class EventoTest(unittest.TestCase):
    def test_campos_novos_saneados(self) -> None:
        ev = conexao.evento(em="2026-12-16T00:00:00Z", modulo="academico", classe="sessao_expirada",
                            motivo="login_confirmado_get", destino="https://vaza", sessao_nova="sim",
                            afinidade_nova=True)
        self.assertEqual((ev["destino"], ev["sessao_nova"], ev["afinidade_nova"]), (None, None, True))
        self.assertEqual(set(ev), set(conexao._CAMPOS_EVENTO))

    def test_sem_diagnostico_fica_none(self) -> None:
        ev = conexao.evento(em="2026-12-16T00:00:00Z", modulo="financeiro", classe="disponivel", motivo="ping_ok")
        self.assertEqual((ev["destino"], ev["sessao_nova"], ev["afinidade_nova"]), (None, None, None))


class CicloRegistraDiagnosticoTest(_Base):
    def _apos_visao(self) -> None:
        self.publicar()
        self.ciclo()

    def test_ping_com_login_confirmado_por_get_registra_o_destino_do_get(self) -> None:
        self._apos_visao()
        self.resposta_post = _Resp(200, '<partial-response><redirect url="https://login.microsoftonline.com/x"/></partial-response>')
        self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
        r = self.ciclo()
        self.assertEqual((r["classe"], r["motivo"]), ("sessao_expirada", "login_confirmado_get"))
        self.assertEqual(ka._DIAG["academico"]["destino"], "apm")  # a última resposta (o GET) decide

    def test_ping_ok_registra_sem_destino(self) -> None:
        self.publicar()
        self.ciclo()
        r = self.ciclo()
        self.assertEqual(r["classe"], "disponivel")
        self.assertIsNone(ka._DIAG["academico"]["destino"])


if __name__ == "__main__":
    unittest.main()
