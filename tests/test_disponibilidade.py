"""Pausa do SIAA com relógio controlado e dados fictícios.

Não abre navegador, não faz login e não grava cookies reais.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import session_store
from src.session_keepalive import executar_ciclo, keepalive_once
from src.session_service import app
from src.session_situacao import situacao_operacional


_TOKEN = "segredo-teste"
_COOKIE = "JSESSIONID=abc"
_MIN = 60_000


def _painel_antigo(status: int, data: dict) -> str:
    """Decisão do painel 326a0d87 ao receber /session/<modulo>/test."""
    if status >= 400 or data.get("ok") is False:
        return "erro"
    if data.get("alive") is True or data.get("alive") == "true" or data.get("status") == 200:
        return "vivo"
    return "morto"


class _Resp:
    def __init__(self, status: int, text: str) -> None:
        self.status_code = status
        self.text = text
        self.headers: dict[str, str] = {}


def _disputar(diretorio: str, quando: int, fila) -> None:
    from pathlib import Path

    from src import session_store as loja

    raiz = Path(diretorio)
    loja.COOKIES_DIR = raiz
    loja.COOKIE_FILES = {
        "academico": raiz / "academico.txt",
        "financeiro": raiz / "financeiro.txt",
    }
    reserva = loja.adquirir_reserva(quando)
    fila.put("" if reserva is None else reserva["reserva_id"])


class DisponibilidadeTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._old_files = dict(session_store.COOKIE_FILES)
        self._old_dir = session_store.COOKIES_DIR
        session_store.COOKIES_DIR = self.root
        session_store.COOKIE_FILES = {
            "academico": self.root / "academico.txt",
            "financeiro": self.root / "financeiro.txt",
        }
        for path in session_store.COOKIE_FILES.values():
            path.write_text(_COOKIE, encoding="utf-8")
        self._token = os.environ.get("SIAA_SESSION_TOKEN")
        self._aberto = os.environ.get("SIAA_SESSION_ALLOW_UNAUTHENTICATED")
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()

    def tearDown(self) -> None:
        session_store.COOKIE_FILES = self._old_files
        session_store.COOKIES_DIR = self._old_dir
        if self._token is None:
            os.environ.pop("SIAA_SESSION_TOKEN", None)
        else:
            os.environ["SIAA_SESSION_TOKEN"] = self._token
        if self._aberto is None:
            os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        else:
            os.environ["SIAA_SESSION_ALLOW_UNAUTHENTICATED"] = self._aberto
        self._tmp.cleanup()

    def _estado(self) -> dict:
        return json.loads((self.root / "disponibilidade.json").read_text(encoding="utf-8"))

    def _falhar(self, quando: int) -> None:
        reserva = session_store.adquirir_reserva(quando)
        self.assertIsNotNone(reserva)
        self.assertTrue(
            session_store.concluir_reserva(
                reserva["reserva_id"],
                reserva["proxima_sonda"],
                "indisponivel_siaa",
                quando,
            )
        )

    def test_progressao_respeita_o_teto(self) -> None:
        self.assertEqual(session_store.minutos_de_espera(0, 0), 5)
        self.assertEqual(session_store.minutos_de_espera(3, 100), 45)
        primeiro = session_store.iniciar_pausa(0)
        self.assertEqual(primeiro["degrau"], 0)
        self.assertEqual(primeiro["proxima_sonda"], 5 * _MIN)
        self.assertIsNone(session_store.adquirir_reserva(5 * _MIN - 1))
        self._falhar(5 * _MIN)
        self.assertEqual(self._estado()["degrau"], 1)
        self.assertEqual(self._estado()["proxima_sonda"], 20 * _MIN)
        self._falhar(20 * _MIN)
        self.assertEqual(self._estado()["degrau"], 2)
        self.assertEqual(self._estado()["proxima_sonda"], 50 * _MIN)
        self._falhar(50 * _MIN)
        self.assertEqual(self._estado()["degrau"], 3)
        self.assertEqual(self._estado()["proxima_sonda"], 95 * _MIN)
        reserva = session_store.adquirir_reserva(95 * _MIN)
        session_store.concluir_reserva(
            reserva["reserva_id"],
            reserva["proxima_sonda"],
            "indisponivel_siaa",
            95 * _MIN,
            100,
        )
        self.assertEqual(self._estado()["degrau"], 3)
        self.assertEqual(self._estado()["proxima_sonda"], 140 * _MIN)
        bruto = self._estado()
        self.assertNotIn("cookie", json.dumps(bruto))
        self.assertNotIn(_TOKEN, json.dumps(bruto))

    def test_reinicio_durante_a_pausa_nao_sonda(self) -> None:
        session_store.iniciar_pausa(0)
        chamadas = []

        def transporte(_url):
            chamadas.append(_url)
            return _Resp(200, "javax.faces.ViewState")

        resultado = keepalive_once("academico", agora_ms=0, transport=transporte)
        self.assertEqual(resultado["classe"], "pausa")
        self.assertEqual(chamadas, [])
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), _COOKIE)
        self.assertEqual(self._estado()["proxima_sonda"], 5 * _MIN)

    def test_disputa_entre_processos_e_reserva_vencida(self) -> None:
        aberto = session_store.iniciar_pausa(0)
        quando = aberto["proxima_sonda"]
        ctx = multiprocessing.get_context("spawn")
        fila = ctx.Queue()
        processos = [
            ctx.Process(target=_disputar, args=(str(self.root), quando, fila))
            for _ in range(2)
        ]
        for processo in processos:
            processo.start()
        for processo in processos:
            processo.join(20)
            self.assertEqual(processo.exitcode, 0)
        ganhadores = [fila.get(timeout=5), fila.get(timeout=5)]
        self.assertEqual(sum(1 for item in ganhadores if item), 1)

        vencida = self._estado()
        vencida["reserva_ate"] = quando
        (self.root / "disponibilidade.json").write_text(json.dumps(vencida), encoding="utf-8")
        nova = session_store.adquirir_reserva(quando + 1)
        self.assertIsNotNone(nova)
        self.assertNotEqual(nova["reserva_id"], vencida["reserva_id"])

    def test_recuperacao_e_reserva_divergente_preservam_o_cookie(self) -> None:
        session_store.iniciar_pausa(0)
        quando = 5 * _MIN

        def vivo(_url):
            return _Resp(200, "<input name='javax.faces.ViewState' value='x'>")

        resultado = keepalive_once("academico", agora_ms=quando, transport=vivo)
        self.assertEqual(resultado["classe"], "disponivel")
        self.assertEqual(self._estado()["estado"], "disponivel")
        self.assertIn("JSESSIONID=abc", session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"))

        session_store.iniciar_pausa(1_000_000)
        antes = session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8")

        def divergir(_url):
            bruto = self._estado()
            bruto["proxima_sonda"] = int(bruto["proxima_sonda"]) + 1
            (self.root / "disponibilidade.json").write_text(json.dumps(bruto), encoding="utf-8")
            return _Resp(200, "<input name='javax.faces.ViewState' value='x'>")

        keepalive_once("academico", agora_ms=1_000_000 + 5 * _MIN, transport=divergir)
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), antes)
        self.assertEqual(self._estado()["estado"], "pausa")

    def test_availability_nao_sonda_e_falha_fica_desconhecida(self) -> None:
        sem_token = self.client.get("/availability")
        self.assertEqual(sem_token.status_code, 401)
        session_store.iniciar_pausa(0)
        antes = session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8")
        with patch("src.session_keepalive.probe_cookie") as sonda:
            resposta = self.client.get(
                "/availability",
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
            teste = self.client.post(
                "/session/academico/test",
                json={"cookie": _COOKIE},
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
        sonda.assert_not_called()
        corpo = resposta.get_json()
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(corpo["estado"], "pausa")
        self.assertEqual(corpo["motivo"], "indisponivel_siaa")
        self.assertNotIn("cookie", corpo)
        self.assertNotIn("reserva_id", corpo)
        teste_corpo = teste.get_json()
        self.assertEqual(teste_corpo["sonda"], False)
        self.assertIs(teste_corpo["ok"], False)
        self.assertIs(teste_corpo["alive"], False)
        self.assertNotEqual(teste_corpo.get("status"), 200)
        self.assertNotIn("morta", teste_corpo["error"])
        self.assertNotIn("302", teste_corpo["error"])
        self.assertEqual(_painel_antigo(teste.status_code, teste_corpo), "erro")
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), antes)

    def test_403_e_viewstate_ausente_nao_sao_expiracao(self) -> None:
        self.assertEqual(situacao_operacional(403, {}, "acesso negado"), "http_403")
        self.assertEqual(situacao_operacional(200, {}, "<div>ficha</div>"), "inconclusivo")
        self.assertEqual(
            situacao_operacional(200, {}, "<input name='javax.faces.ViewState' value='x'>"),
            "disponivel",
        )
        self.assertEqual(situacao_operacional(200, {}, "<form>j_username</form>"), "sessao_expirada")
        self.assertEqual(situacao_operacional(503, {}, ""), "indisponivel_siaa")
        self.assertEqual(situacao_operacional(0, {}, ""), "indisponivel_siaa")

    def test_recuperacao_so_encerra_com_sessao_confirmada(self) -> None:
        casos = (
            (_Resp(404, "<html><body>pagina comum</body></html>"), "inconclusivo"),
            (_Resp(200, "<html><body>Sistema em manutenção</body></html>"), "inconclusivo"),
            (
                _Resp(200, "<html>em manutencao<input name='javax.faces.ViewState' value='x'>"),
                "inconclusivo",
            ),
            (_Resp(403, "<html>forbidden</html>"), "http_403"),
        )
        for resposta, motivo in casos:
            with self.subTest(motivo=motivo):
                for path in session_store.COOKIE_FILES.values():
                    path.write_text(_COOKIE, encoding="utf-8")
                arquivo = self.root / "disponibilidade.json"
                if arquivo.exists():
                    arquivo.unlink()
                quando = 5 * _MIN
                session_store.iniciar_pausa(0, 0)
                chamadas: list[str] = []

                def transporte(url, resposta=resposta):
                    chamadas.append(url)
                    return resposta

                keepalive_once("academico", agora_ms=quando, jitter_minutos=0, transport=transporte)
                self.assertEqual(self._estado()["estado"], "pausa")
                self.assertEqual(self._estado()["motivo"], motivo)
                self.assertEqual(self._estado()["proxima_sonda"], quando + 15 * _MIN)
                self.assertEqual(
                    session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"),
                    _COOKIE,
                )
                chamadas.clear()
                keepalive_once(
                    "academico",
                    agora_ms=quando + _MIN,
                    jitter_minutos=0,
                    transport=transporte,
                )
                self.assertEqual(chamadas, [])
                corpo = self.client.get(
                    "/availability",
                    headers={"Authorization": f"Bearer {_TOKEN}"},
                ).get_json()
                self.assertEqual(corpo["estado"], "pausa")
                self.assertEqual(corpo["motivo"], motivo)
                self.assertNotIn("cookie", corpo)

        arquivo = self.root / "disponibilidade.json"
        if arquivo.exists():
            arquivo.unlink()
        session_store.iniciar_pausa(0, 0)
        keepalive_once(
            "academico",
            agora_ms=5 * _MIN,
            jitter_minutos=0,
            transport=lambda _url: _Resp(404, "<input name='javax.faces.ViewState' value='x'>"),
        )
        self.assertEqual(self._estado()["estado"], "disponivel")

    def test_publicacao_durante_sonda_antiga_nao_altera_disponibilidade(self) -> None:
        import requests

        publicado = "JSESSIONID=publicado-novo"

        def publicar_expiracao(_url):
            session_store.save_module_cookies("academico", publicado)
            return _Resp(200, "my.policy")

        keepalive_once("academico", agora_ms=0, jitter_minutos=0, transport=publicar_expiracao)
        self.assertEqual(session_store.read_module_cookies("academico"), publicado)
        self.assertFalse((self.root / "disponibilidade.json").exists())

        session_store.save_module_cookies("academico", _COOKIE)

        def publicar_queda(_url):
            session_store.save_module_cookies("academico", publicado)
            raise requests.RequestException("simulado")

        keepalive_once("academico", agora_ms=0, jitter_minutos=0, transport=publicar_queda)
        self.assertEqual(session_store.read_module_cookies("academico"), publicado)
        self.assertFalse((self.root / "disponibilidade.json").exists())

        session_store.save_module_cookies("academico", _COOKIE)
        session_store.iniciar_pausa(0, 0)

        def publicar_liberacao(_url):
            session_store.save_module_cookies("academico", publicado)
            return _Resp(200, "<input name='javax.faces.ViewState' value='x'>")

        keepalive_once(
            "academico",
            agora_ms=5 * _MIN,
            jitter_minutos=0,
            transport=publicar_liberacao,
        )
        estado = self._estado()
        self.assertEqual(estado["estado"], "pausa")
        self.assertEqual(estado["motivo"], "indisponivel_siaa")
        self.assertEqual(session_store.read_module_cookies("academico"), publicado)

    def test_sonda_antiga_nao_apaga_pausa_nova(self) -> None:
        def transporte(_url):
            session_store.iniciar_pausa(50_000, 0)
            return _Resp(200, "<input name='javax.faces.ViewState' value='x'>")

        keepalive_once("academico", agora_ms=0, jitter_minutos=0, transport=transporte)
        self.assertEqual(self._estado()["estado"], "pausa")
        self.assertEqual(self._estado()["motivo"], "indisponivel_siaa")
        self.assertEqual(self._estado()["proxima_sonda"], 50_000 + 5 * _MIN)
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), _COOKIE)

    def test_json_invalido_fica_desconhecido_e_ausencia_nao(self) -> None:
        arquivo = self.root / "disponibilidade.json"
        arquivo.write_text("{", encoding="utf-8")
        antes = arquivo.read_text(encoding="utf-8")
        chamadas: list[str] = []
        keepalive_once(
            "academico",
            agora_ms=0,
            jitter_minutos=0,
            transport=lambda url: chamadas.append(url),
        )
        self.assertEqual(chamadas, [])
        self.assertEqual(arquivo.read_text(encoding="utf-8"), antes)
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), _COOKIE)
        with patch("src.session_keepalive.probe_cookie") as sonda:
            resposta = self.client.get(
                "/availability",
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
            teste = self.client.post(
                "/session/academico/test",
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
        sonda.assert_not_called()
        self.assertEqual(resposta.get_json()["estado"], "desconhecido")
        self.assertEqual(resposta.get_json()["origem"], "invalido")
        self.assertEqual(teste.get_json()["sonda"], False)

        arquivo.write_text('{"estado": "disponivel"}', encoding="utf-8")
        self.assertEqual(session_store.ler_disponibilidade()["estado"], "desconhecido")
        self.assertEqual(arquivo.read_text(encoding="utf-8"), '{"estado": "disponivel"}')

        arquivo.unlink()
        limpo = self.client.get(
            "/availability",
            headers={"Authorization": f"Bearer {_TOKEN}"},
        ).get_json()
        self.assertEqual(limpo["estado"], "disponivel")
        self.assertEqual(limpo["origem"], "ausente")
        self.assertFalse(arquivo.exists())

    def test_jitter_no_ciclo_real_respeita_o_teto(self) -> None:
        def queda(_url):
            return _Resp(503, "falha")

        with patch("src.session_keepalive.jitter_padrao", return_value=7):
            executar_ciclo(agora_ms=0, transport=queda)
        self.assertEqual(self._estado()["proxima_sonda"], 12 * _MIN)

        (self.root / "disponibilidade.json").unlink()
        executar_ciclo(agora_ms=0, jitter=lambda: 100, transport=queda)
        self.assertEqual(self._estado()["proxima_sonda"], 45 * _MIN)
        self.assertEqual(session_store.COOKIE_FILES["academico"].read_text(encoding="utf-8"), _COOKIE)


class SessaoMortaNaoViraPausaTest(DisponibilidadeTest):
    """Cookie morto (302 → access_denied) é sessão expirada, não pausa do SIAA.

    Cenário de 2026-11-11: o Acadêmico morreu, o keep-alive classificou o 302
    como ``http_403`` e abriu uma pausa controlada global. Com a pausa, o
    ``/test`` recusava rodar e o ``/session`` novo não destravava nada; o
    painel ficou 'Consulta ao vivo adiada' até o backoff de 45 min.
    """

    _LOC = {"Location": "https://siaa.cruzeirodosul.edu.br/access_denied.jsf"}

    def _redirect_access_denied(self, _url):
        resp = _Resp(302, "")
        resp.headers = dict(self._LOC)
        return resp

    @staticmethod
    def _vivo(_url):
        return _Resp(200, "<html>javax.faces ViewState</html>")

    def test_302_para_access_denied_e_sessao_expirada(self) -> None:
        self.assertEqual(situacao_operacional(302, self._LOC, ""), "sessao_expirada")
        # 403 cru continua ambíguo (WAF ou acesso negado): não muda.
        self.assertEqual(situacao_operacional(403, {}, "access denied"), "http_403")
        self.assertEqual(situacao_operacional(403, {}, "Opss, página não encontrada!"), "http_403")

    def test_expirada_e_por_modulo_e_nao_flapa_com_o_outro_vivo(self) -> None:
        r = keepalive_once("academico", agora_ms=0, jitter_minutos=0, transport=self._redirect_access_denied)
        self.assertEqual(r["classe"], "sessao_expirada")
        estado = self._estado()
        self.assertEqual(estado["estado"], "expirada")
        self.assertEqual(estado["modulo"], "academico")
        # Financeiro vivo não limpa a expiração do Acadêmico.
        keepalive_once("financeiro", agora_ms=_MIN, jitter_minutos=0, transport=self._vivo)
        self.assertEqual(self._estado()["estado"], "expirada")
        # Acadêmico vivo de novo (cookie novo) limpa.
        keepalive_once("academico", agora_ms=2 * _MIN, jitter_minutos=0, transport=self._vivo)
        self.assertEqual(self._estado()["estado"], "disponivel")

    def _pausa_http_403(self, quando: int = 0) -> None:
        session_store.iniciar_pausa(quando)
        reserva = session_store.adquirir_reserva(quando + 5 * _MIN)
        self.assertTrue(
            session_store.concluir_reserva(
                reserva["reserva_id"], reserva["proxima_sonda"], "http_403", quando + 5 * _MIN
            )
        )
        self.assertEqual(self._estado()["motivo"], "http_403")

    def test_testar_roda_durante_pausa_por_403_mas_nao_na_pausa_do_siaa(self) -> None:
        self._pausa_http_403()
        with patch("src.session_keepalive.probe_cookie", return_value={"module": "academico", "alive": True, "status": 200, "classe": "disponivel"}):
            r = self.client.post(
                "/session/academico/test",
                json={"cookie": _COOKIE},
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["alive"])

        session_store.encerrar_pausa(10 * _MIN)
        session_store.iniciar_pausa(10 * _MIN)  # motivo indisponivel_siaa (SIAA fora): continua bloqueado
        with patch("src.session_keepalive.probe_cookie") as pc:
            r = self.client.post(
                "/session/academico/test",
                json={"cookie": _COOKIE},
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
        pc.assert_not_called()
        self.assertFalse(r.get_json()["ok"])

    def test_salvar_cookie_libera_a_sonda_e_sonda_na_hora(self) -> None:
        self._pausa_http_403()
        antes = self._estado()
        self.assertGreater(antes["proxima_sonda"], 0)
        with patch("src.session_keepalive.keepalive_once", return_value={"module": "academico", "alive": True, "status": 200, "classe": "disponivel", "rotated": []}) as ka:
            r = self.client.post(
                "/session/academico",
                json={"cookie": "JSESSIONID=novo"},
                headers={"Authorization": f"Bearer {_TOKEN}"},
            )
        self.assertEqual(r.status_code, 200)
        ka.assert_called_once()
        self.assertEqual(r.get_json()["sonda"]["classe"], "disponivel")
        depois = self._estado()
        # proxima_sonda foi puxada para 'agora' (<= atualizado_em) e a reserva limpa.
        self.assertLessEqual(depois["proxima_sonda"], depois["atualizado_em"])
        self.assertEqual(depois["reserva_id"], "")
