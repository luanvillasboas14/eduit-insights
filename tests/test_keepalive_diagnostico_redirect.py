"""Diagnóstico passivo das respostas do keepalive (16/12/2026, revisão do #85).

- destino do redirect em classes fixas;
- JSESSIONID / INGRESSCOOKIE comparados em memória com o valor enviado: não recebido, reemitido
  sem alteração, alterado ou indeterminado (nunca "sessão nova" ou "troca de servidor");
- ping JSF e GET (inicial ou de confirmação) guardados separadamente;
- falha da instrumentação isolada: nunca muda o resultado do keepalive;
- nenhum valor, URL ou identificador no evento.
"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from src import conexao
from src import session_keepalive as ka
from tests.test_keepalive_jsf import _Base, _Resp

_SEGREDO = "valorSecretoNaoPodeVazar123"
_ENVIADOS = {"JSESSIONID": "jsid-enviado", "INGRESSCOOKIE": "ing-enviado", "TS01e4b73b": "ts"}


class _Hdr(dict):
    """Cabeçalhos com vários Set-Cookie (como o urllib3 expõe)."""

    def __init__(self, base: dict, set_cookies: list[str]) -> None:
        super().__init__(base)
        self._sc = set_cookies

    def getlist(self, nome: str):
        return list(self._sc) if nome.lower() == "set-cookie" else []


def d(status, location="", body="", set_cookies=(), enviados=_ENVIADOS):
    return ka.diagnostico_resposta(status, _Hdr({"Location": location} if location else {}, list(set_cookies)),
                                   body, enviados)


class DestinoTest(unittest.TestCase):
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
                self.assertEqual(d(302, loc)["destino"], esperado)

    def test_redirect_jsf_no_partial_response(self) -> None:
        corpo = '<?xml version="1.0"?><partial-response><redirect url="/siaa_academico/login.jsf"/></partial-response>'
        self.assertEqual(d(200, body=corpo)["destino"], "siaa_login")

    def test_200_sem_redirect_nao_tem_destino(self) -> None:
        self.assertIsNone(d(200, body="<html>ok</html>")["destino"])


class EstadoCookieTest(unittest.TestCase):
    def test_nao_recebido(self) -> None:
        r = d(200, set_cookies=["TS01e4b73b=novo; Path=/"])
        self.assertEqual((r["jsessionid"], r["afinidade"]), ("nao_recebido", "nao_recebido"))

    def test_reemitido_sem_alteracao(self) -> None:
        r = d(200, set_cookies=["JSESSIONID=jsid-enviado; Path=/siaa_academico", "INGRESSCOOKIE=ing-enviado; Path=/"])
        self.assertEqual((r["jsessionid"], r["afinidade"]), ("reemitido_igual", "reemitido_igual"))

    def test_alterado(self) -> None:
        r = d(302, "https://siaa.cruzeirodosul.edu.br/my.policy",
              set_cookies=[f"JSESSIONID={_SEGREDO}; Path=/x; HttpOnly", f"INGRESSCOOKIE={_SEGREDO}; Path=/"])
        # Os sinais do X1 (classificacao_quedas) vêm junto; os três campos do #85 continuam os mesmos.
        self.assertEqual({k: r[k] for k in ("destino", "jsessionid", "afinidade")},
                         {"destino": "apm", "jsessionid": "alterado", "afinidade": "alterado"})
        self.assertNotIn(_SEGREDO, json.dumps(r))

    def test_indeterminado_sem_valor_enviado_ou_com_dois_valores(self) -> None:
        r = d(200, set_cookies=["JSESSIONID=a; Path=/"], enviados={})
        self.assertEqual(r["jsessionid"], "indeterminado")
        r = d(200, set_cookies=["JSESSIONID=a; Path=/x", "JSESSIONID=b; Path=/y"])
        self.assertEqual(r["jsessionid"], "indeterminado")

    def test_cabecalho_unico_juntado_por_virgula(self) -> None:
        r = ka.diagnostico_resposta(200, {"Set-Cookie": "TS01=x; Path=/, INGRESSCOOKIE=ing-enviado; Path=/; "
                                                        "Expires=Wed, 21 Oct 2026 07:28:00 GMT"}, "", _ENVIADOS)
        self.assertEqual((r["jsessionid"], r["afinidade"]), ("nao_recebido", "reemitido_igual"))


class EventoTest(unittest.TestCase):
    def test_campos_saneados(self) -> None:
        ev = conexao.evento(em="2026-12-16T00:00:00Z", modulo="academico", classe="sessao_expirada",
                            motivo="login_confirmado_get", ping_destino="https://vaza", ping_jsessionid=_SEGREDO,
                            get_destino="apm", get_afinidade="alterado", diag_falha="sim")
        self.assertEqual((ev["ping_destino"], ev["ping_jsessionid"], ev["get_destino"], ev["get_afinidade"],
                          ev["diag_falha"]), (None, None, "apm", "alterado", None))
        self.assertEqual(set(ev), set(conexao._CAMPOS_EVENTO))
        self.assertNotIn(_SEGREDO, json.dumps(ev))

    def test_sem_diagnostico_fica_none(self) -> None:
        ev = conexao.evento(em="2026-12-16T00:00:00Z", modulo="financeiro", classe="disponivel", motivo="ping_ok")
        self.assertTrue(all(ev[k] is None for k in conexao._CAMPOS_EVENTO if k.startswith(("ping_", "get_", "diag"))))

    def test_para_evento(self) -> None:
        campos = ka.diagnostico_para_evento({"ping": {"destino": "siaa_login", "jsessionid": "nao_recebido",
                                                      "afinidade": "nao_recebido"},
                                             "get": {"falha": True}})
        self.assertEqual(campos, {"ping_destino": "siaa_login", "ping_jsessionid": "nao_recebido",
                                  "ping_afinidade": "nao_recebido", "diag_falha": True})
        self.assertEqual(ka.diagnostico_para_evento(None), {})
        self.assertEqual(ka.diagnostico_para_evento("lixo"), {"diag_falha": True})


class CicloTest(_Base):
    def _apos_visao(self) -> None:
        self.publicar()
        self.ciclo()
        ka._DIAG.clear()

    def test_sequencia_ping_e_get_ficam_separadas(self) -> None:
        self._apos_visao()
        self.resposta_post = _Resp(200, '<partial-response><redirect url="https://login.microsoftonline.com/x"/>'
                                        '</partial-response>')
        self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
        r = self.ciclo()
        self.assertEqual((r["classe"], r["motivo"]), ("sessao_expirada", "login_confirmado_get"))
        self.assertEqual(ka._DIAG["academico"]["ping"]["destino"], "entra")
        self.assertEqual(ka._DIAG["academico"]["get"]["destino"], "apm")

    def test_ping_ok_so_tem_ping(self) -> None:
        self._apos_visao()
        r = self.ciclo()
        self.assertEqual(r["classe"], "disponivel")
        self.assertEqual(set(ka._DIAG["academico"]), {"ping"})
        self.assertIsNone(ka._DIAG["academico"]["ping"]["destino"])

    def test_falha_da_instrumentacao_nao_muda_o_resultado(self) -> None:
        for etapa_falha in ("ok", "expirada"):
            with self.subTest(etapa=etapa_falha):
                self._preparar()
                self._apos_visao()
                if etapa_falha == "expirada":
                    self.resposta_post = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
                    self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
                referencia = self.ciclo_isolado()
                self._preparar()
                self._apos_visao()
                if etapa_falha == "expirada":
                    self.resposta_post = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
                    self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
                with patch.object(ka, "diagnostico_resposta", side_effect=RuntimeError("quebrou")):
                    r = self.ciclo()
                self.assertEqual((r["classe"], r["motivo"], r["alive"]),
                                 (referencia["classe"], referencia["motivo"], referencia["alive"]))
                self.assertTrue(all(v == {"falha": True} for v in ka._DIAG["academico"].values()))
                self.assertEqual(ka.diagnostico_para_evento(ka._DIAG["academico"]), {"diag_falha": True})

    def ciclo_isolado(self) -> dict:
        r = self.ciclo()
        return {k: r[k] for k in ("classe", "motivo", "alive")}


from tests.test_conexao_status import _Worker  # noqa: E402


class EventoGravadoTest(_Worker):
    """Ponta a ponta pelo Agendador: o evento gravado leva o diagnóstico, e um diagnóstico inválido
    não impede nem altera o evento."""

    def _ciclo(self, diagnostico):
        def ciclo():
            return [{"module": "academico", "alive": False, "status": 302, "classe": "sessao_expirada",
                     "motivo": "login_confirmado_get", "etapa": "get_inicial", "modo": "jsf", "rotated": [],
                     "diagnostico": diagnostico},
                    {"module": "financeiro", "alive": True, "status": 200, "classe": "disponivel",
                     "motivo": "ping_ok", "etapa": "ping", "modo": "jsf", "rotated": []}]
        return ciclo

    def test_evento_com_ping_e_get(self) -> None:
        self.publicar_os_dois()
        diag = {"ping": {"destino": "entra", "jsessionid": "nao_recebido", "afinidade": "nao_recebido"},
                "get": {"destino": "apm", "jsessionid": "alterado", "afinidade": "reemitido_igual"}}
        w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo(diag))
        self.tick(w)
        ev = {e["modulo"]: e for e in self.eventos()}
        self.assertEqual({k: ev["academico"][k] for k in ("classe", "ping_destino", "get_destino", "get_jsessionid",
                                                            "get_afinidade", "diag_falha")},
                         {"classe": "sessao_expirada", "ping_destino": "entra", "get_destino": "apm",
                          "get_jsessionid": "alterado", "get_afinidade": "reemitido_igual", "diag_falha": None})
        self.assertIsNone(ev["financeiro"]["ping_destino"])

    def test_diagnostico_invalido_nao_altera_o_evento(self) -> None:
        self.publicar_os_dois()
        w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo(object()))
        self.tick(w)
        ev = {e["modulo"]: e for e in self.eventos()}
        self.assertEqual((ev["academico"]["classe"], ev["academico"]["motivo"], ev["academico"]["diag_falha"]),
                         ("sessao_expirada", "login_confirmado_get", True))


if __name__ == "__main__":
    unittest.main()
