"""Ping JSF com sinal de login: confirmação pelo GET da página no mesmo ciclo (incidente de 19/11).

Sem rede: HTTP simulado de ``tests.test_keepalive_jsf``. Valores fictícios.
"""
from __future__ import annotations

import logging
import unittest

from src import session_keepalive as ka
from src import session_store
from tests.test_conexao_status import _Worker
from tests.test_keepalive_jsf import _ACAO_ACAD, _COOKIE, _ID, _Base, _Resp, _pagina

_REDIRECT_JSF = _Resp(200, '<partial-response><redirect url="https://siaa.cruzeirodosul.edu.br/siaa/login.jsf"/>'
                           '</partial-response>')
_LOGIN_GET = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.policy"})
_NOVO = "JSESSIONID=jsid-publicado-depois; TS01aaaa=ts-novo"
_NOVO_ID = "d" * 32


class _Conf(_Base):
    def _preparar(self) -> None:
        super()._preparar()
        self.cookies_no_get: list[dict] = []
        self.durante_get = None

    def _get(self, sessao, url, **kw):
        self.cookies_no_get.append({c.name: c.value for c in sessao.cookies})
        if self.durante_get is not None:
            gancho, self.durante_get = self.durante_get, None
            gancho()
        return super()._get(sessao, url, **kw)

    def com_visao(self) -> None:
        self.publicar()
        self.ciclo()  # GET inicial: visão vs-um
        self.assertEqual(self.visao()["view_state"], "vs-um-ficticio")
        self.gets.clear()
        self.posts.clear()
        self.cookies_no_get.clear()


class ConfirmacaoTest(_Conf):
    def test_get_valido_refaz_a_visao_sem_expirar(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.pagina["academico"] = _pagina("formPrincipal", _ACAO_ACAD, view_state="vs-tres-ficticio")
        r = self.ciclo()
        self.assertEqual((r["classe"], r["etapa"], r["motivo"]),
                         ("disponivel", "get_inicial", "visao_refeita_apos_login"))
        self.assertEqual(r["ping_login"], "redirect_jsf_login")
        self.assertEqual((len(self.posts), len(self.gets)), (1, 1))
        self.assertEqual(self.visao()["view_state"], "vs-tres-ficticio")
        self.assertNotEqual(self.estado(), "expirada")
        self.assertEqual(self.cookie(), _COOKIE)
        # vínculo da publicação preservado
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual(vinculo["publicacao_id"], _ID)

    def test_get_com_login_confirma_expiracao_e_descarta_a_visao(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.resposta_get = _LOGIN_GET
        r = self.ciclo()
        self.assertEqual((r["classe"], r["etapa"], r["motivo"]),
                         ("sessao_expirada", "get_inicial", "login_confirmado_get"))
        self.assertEqual(self.estado(), "expirada")
        self.assertEqual(self.visao(), {})
        self.assertEqual(self.cookie(), _COOKIE)

    def test_get_sem_prova_nao_autoriza_renovacao(self) -> None:
        casos = {
            "rede": ConnectionError,
            "http_403": _Resp(403, "negado", {"Content-Type": "text/html"}),
            "http_503": _Resp(503, "fora", {"Content-Type": "text/html"}),
            "inconclusivo": _Resp(200, "<html><body>sem jsf</body></html>", {"Content-Type": "text/html"}),
        }
        for nome, resp in casos.items():
            with self.subTest(nome):
                self.__dict__.pop("_get", None)  # desfaz a falha de rede de um subteste anterior
                self._preparar()
                self.com_visao()
                self.resposta_post = _REDIRECT_JSF
                if resp is ConnectionError:
                    import requests

                    original = self._get

                    def falha(sessao, url, _o=original, **kw):
                        self.cookies_no_get.append({})
                        raise requests.ConnectionError("rede ficticia")

                    self._get = falha
                else:
                    self.resposta_get = resp
                r = self.ciclo()
                self.assertNotEqual(r["classe"], "sessao_expirada")
                self.assertNotEqual(self.estado(), "expirada")
                self.assertEqual(self.visao(), {})  # a visão suspeita não volta
                self.assertEqual(self.cookie(), _COOKIE)

    def test_jar_novo_sem_cookies_da_resposta_suspeita(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.set_cookie_post = [("JSESSIONID", "jsid-suspeito"), ("TS01aaaa", "ts-suspeito")]
        self.ciclo()
        self.assertEqual(len(self.cookies_no_get), 1)
        enviados = self.cookies_no_get[0]
        self.assertEqual(enviados.get("JSESSIONID"), "jsid-ficticio")
        self.assertEqual(enviados.get("TS01aaaa"), "ts-antigo")
        self.assertNotIn("suspeito", repr(enviados))
        self.assertNotIn("suspeito", self.cookie())

    def test_visao_que_provocou_o_redirect_nao_e_reutilizada(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.resposta_get = _LOGIN_GET
        self.ciclo()
        self.posts.clear()
        self.gets.clear()
        self.ciclo()  # ciclo seguinte: sem visão, faz GET (não repete o ping com a visão velha)
        self.assertEqual((len(self.posts), len(self.gets)), (0, 1))


class EvidenciaDeLoginNoGetTest(_Conf):
    """Na confirmação, o GET reconhece as mesmas marcas de login do ping (revisão de 19/11)."""

    def test_redirects_e_paginas_de_login_confirmam(self) -> None:
        casos = {
            "entra": _Resp(302, "", {"Location": "https://login.microsoftonline.com/abc/oauth2/authorize"}),
            "login_jsf": _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/siaa/login.jsf"}),
            "my_logon": _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/my.logon.php3"}),
            "j_security_check": _Resp(200, '<html><form action="j_security_check"><input name="x"></form></html>',
                                      {"Content-Type": "text/html"}),
        }
        for nome, resp in casos.items():
            with self.subTest(nome):
                self._preparar()
                self.com_visao()
                self.resposta_post = _REDIRECT_JSF
                self.resposta_get = resp
                r = self.ciclo()
                self.assertEqual((r["classe"], r["motivo"]), ("sessao_expirada", "login_confirmado_get"))

    def test_redirect_para_outra_pagina_continua_inconclusivo(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/siaa/inicio.jsf"})
        r = self.ciclo()
        self.assertEqual(r["classe"], "inconclusivo")
        self.assertNotEqual(self.estado(), "expirada")

    def test_modo_get_comum_nao_muda(self) -> None:
        # Fora da confirmação (GET inicial normal), o critério antigo continua valendo.
        self.publicar()
        self.resposta_get = _Resp(302, "", {"Location": "https://siaa.cruzeirodosul.edu.br/siaa/login.jsf"})
        r = self.ciclo()
        self.assertEqual((r["classe"], r["etapa"]), ("inconclusivo", "get_inicial"))

    def test_pagina_valida_sem_formulario_mantem_o_motivo_do_get(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.pagina["academico"] = _pagina("outroForm", _ACAO_ACAD, view_state="vs-tres-ficticio")
        r = self.ciclo()
        self.assertEqual(r["classe"], "disponivel")
        self.assertNotEqual(r["motivo"], "visao_refeita_apos_login")
        self.assertEqual(self.visao(), {})


class ConcorrenciaConfirmacaoTest(_Conf):
    def test_publicacao_durante_o_ping_vence_e_nao_ha_get(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.durante_post = lambda: self.publicar(cookie=_NOVO, publicacao_id=_NOVO_ID)
        r = self.ciclo()
        self.assertEqual((r["classe"], r["motivo"]), ("inconclusivo", "substituida"))
        self.assertEqual(self.gets, [])
        self.assertEqual(self.cookie(), _NOVO)
        self.assertNotEqual(self.estado(), "expirada")
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual(vinculo["publicacao_id"], _NOVO_ID)

    def test_publicacao_durante_o_get_de_login_nao_e_expirada(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.resposta_get = _LOGIN_GET
        self.durante_get = lambda: self.publicar(cookie=_NOVO, publicacao_id=_NOVO_ID)
        r = self.ciclo()
        self.assertEqual((r["classe"], r["motivo"]), ("inconclusivo", "substituida"))
        self.assertEqual(self.cookie(), _NOVO)
        self.assertNotEqual(self.estado(), "expirada")

    def test_publicacao_durante_o_get_valido_nao_e_sobrescrita(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.set_cookie_get = [("TS01aaaa", "ts-do-get")]
        self.durante_get = lambda: self.publicar(cookie=_NOVO, publicacao_id=_NOVO_ID)
        r = self.ciclo()
        self.assertEqual(r["motivo"], "substituida")
        self.assertEqual(self.cookie(), _NOVO)
        self.assertEqual(self.visao(), {})
        _c, vinculo = session_store.read_module_state("academico")
        self.assertEqual(vinculo["publicacao_id"], _NOVO_ID)


class PausaConfirmacaoTest(_Conf):
    def test_reserva_da_pausa_e_concluida_pelo_get(self) -> None:
        self.com_visao()
        session_store.iniciar_pausa(0, 0)
        self.resposta_post = _REDIRECT_JSF
        r = self.ciclo(agora_ms=10**12)  # depois da próxima sonda: pega a reserva
        self.assertEqual(r["classe"], "disponivel")
        self.assertEqual(self.estado(), "disponivel")


class AgendadorConfirmacaoTest(_Worker):
    def test_redirect_contradito_pelo_get_nao_pede_renovacao(self) -> None:
        self.publicar_os_dois()
        w = self.worker(modo="jsf")
        self.tick(w)  # GET inicial
        self.resposta_post = _REDIRECT_JSF
        self.relogio.avancar(seconds=200)
        self.tick(w)
        st = self.status_em(self.relogio())
        for m in ("academico", "financeiro"):
            self.assertEqual(st["modulos"][m]["estado"], "valida")
            self.assertFalse(st["modulos"][m]["precisa_renovacao"])
            self.assertEqual(st["modulos"][m]["ultimo_resultado"]["motivo"], "visao_refeita_apos_login")

    def test_login_confirmado_pede_renovacao(self) -> None:
        self.publicar_os_dois()
        w = self.worker(modo="jsf")
        self.tick(w)
        self.resposta_post = _REDIRECT_JSF
        self.resposta_get = _LOGIN_GET
        self.relogio.avancar(seconds=200)
        self.tick(w)
        st = self.status_em(self.relogio())
        self.assertTrue(st["modulos"]["academico"]["precisa_renovacao"])
        self.assertEqual(st["modulos"]["academico"]["ultimo_resultado"]["motivo"], "login_confirmado_get")


class SemSegredoNosLogsTest(_Conf):
    def test_logs_sem_cookie_nem_viewstate(self) -> None:
        self.com_visao()
        self.resposta_post = _REDIRECT_JSF
        self.set_cookie_post = [("JSESSIONID", "jsid-suspeito")]
        with self.assertLogs(ka.log, level=logging.DEBUG) as cap:
            self.ciclo()
            self.resposta_post = _REDIRECT_JSF
            self.resposta_get = _LOGIN_GET
            self.ciclo()
        tudo = "\n".join(cap.output)
        for proibido in ("jsid-ficticio", "ts-antigo", "cspm-antigo", "jsid-suspeito", "vs-um-ficticio",
                         "vs-dois-ficticio", "vs-tres-ficticio"):
            self.assertNotIn(proibido, tudo)
        self.assertIn("confirmando por GET", tudo)


if __name__ == "__main__":
    unittest.main()
