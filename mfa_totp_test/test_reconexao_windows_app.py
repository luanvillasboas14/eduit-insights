"""Reconexão do Windows App na etapa do recurso (``SIAA_RECONEXAO_WINDOWS_APP``), sem navegador.

Fontes:
- REAIS: ``rn-466e5649`` (22/12), ``rn-db5c5aef`` (23/12) e ``rn-97450b26`` (25/12), logs sanitizados das aberturas que caíram
  com ``playwright TimeoutError`` em ``refresh``; leituras do DOM da aba em 23/12 (diálogo
  "Desconectado" com quatro canvas ``display:none``/``unused``) e da reconexão manual autorizada
  ("Status da conexão: Abrindo porta remota" e login do recurso).
- SINTÉTICOS: segunda desconexão, canvas que nunca aparece, inicialização lenta da máquina virtual,
  tela desconhecida, prazo no fim e desconexão depois da senha do recurso (sem captura real).

Os testes com ``IMPLANTADO`` no nome rodam com a opção desligada e mostram o comportamento de hoje.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from playwright._impl._errors import Error as PlaywrightError
from playwright._impl._errors import TimeoutError as PlaywrightTimeout

from canvas_remote import reconexao as rx
from canvas_remote import renovador as rv
from canvas_remote import resource_connect
from canvas_remote.resource_connect import ResourceSnapshot, open_resource

_LOGS = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "renovador_logs"
_CONTA = "aluno@example.com"
_RECURSO = "https://windows.cloud.microsoft/webclient/avd/aaaa/bbbb"

# Leitura real (23/12, aba parada depois da falha): quatro canvas do cliente, todos ocultos.
_CANVAS_OCULTOS = [
    {"w": 0, "h": 0, "visivel": False, "unused": True, "marca": False},
    {"w": 0, "h": 0, "visivel": False, "unused": True, "marca": False},
    {"w": 0, "h": 0, "visivel": False, "unused": True, "marca": True},
    {"w": 0, "h": 0, "visivel": False, "unused": True, "marca": True},
]
_CANVAS_PRONTO = [{"w": 1919, "h": 959, "visivel": True, "unused": False, "marca": False}] + _CANVAS_OCULTOS[2:]
# 22/12 e 23/12: caixa 1919x959 no DOM, mas fora de exibição quando a captura esperou.
_CANVAS_CAIXA_OCULTA = [{"w": 1919, "h": 959, "visivel": False, "unused": False, "marca": False}] + _CANVAS_OCULTOS[2:]


def _leitura(canvases, *, desconectado=False, reconectar=0, fase=""):
    return {"canvases": canvases, "desconectado": desconectado, "reconectar": reconectar, "fase": fase}


_DESCONECTADO = _leitura(_CANVAS_OCULTOS, desconectado=True, reconectar=1)
_PORTA = "abrindo_porta"


def _snap(**kw) -> ResourceSnapshot:
    base = dict(connect_visible=False, sign_in_visible=False, password_present=False,
                password_filled=False, account="nao_visivel")
    base.update(kw)
    return ResourceSnapshot(**base)


_LOGIN_VAZIO = _snap(sign_in_visible=True, password_present=True, account="confirmada", frame_id="painel")
_LOGIN_CHEIO = _snap(sign_in_visible=True, password_present=True, password_filled=True,
                     account="confirmada", frame_id="painel")


class _Tela:
    url = _RECURSO
    frames: list = []


class _Cena:
    """Tela do Windows App em função do tempo e das ações. ``passos(t, cena)`` devolve
    ``(leitura, snap, html, local)``. ``captura``: ``pronto_se_utilizavel`` (canvas com caixa e
    oculto espera 15 s e estoura, como o Playwright) ou uma função própria."""

    def __init__(self, passos, *, captura="pronto_se_utilizavel", clique_falha=False, continuar=False):
        if not continuar:
            rx.reiniciar_execucao()  # no executor, cada execução é um processo novo
        self.passos = passos
        self.captura = captura
        self.clique_falha = clique_falha
        self.t = 0.0
        self.reconexoes = 0
        self.preenchida = False
        self.entrou = False
        self.preenchimentos = 0
        self.cliques: list[str] = []
        self.capturas = 0

    def agora(self):
        return self.passos(self.t, self)

    def rodar(self, prazo: float, *, opcao: bool):
        marcas: list[str] = []
        cena = self

        def dormir(s):
            cena.t += s

        def ler_snap(_p, _e):
            snap = cena.agora()[1]
            if snap.password_present and cena.preenchida:
                return _LOGIN_CHEIO
            return snap

        def clicar(_p, passo):
            cena.cliques.append(passo.reason)
            if passo.state_id == "login_recurso":
                cena.entrou = True

        def preencher(_p):
            cena.preenchimentos += 1
            cena.preenchida = True

        def reconectar(_p):
            cena.reconexoes += 1
            if cena.clique_falha:
                raise RuntimeError("reconectar nao localizado")

        def atualizar(_p):
            cena.capturas += 1
            leitura = cena.agora()[0]
            if callable(cena.captura):
                return cena.captura(cena)
            estado = rx.estado_canvas(leitura)
            if estado == "existente" and any(c["w"] >= 400 for c in leitura["canvases"]):
                cena.t += 15.0  # loc.screenshot(timeout=15000) esperando a visibilidade
                raise PlaywrightTimeout("Locator.screenshot: Timeout 15000ms exceeded")
            if estado == "utilizavel":
                return SimpleNamespace(loc=_CanvasDom(), bgr=_UTIL)
            raise RuntimeError("canvas remoto sem dimensao valida")

        env = {rx.OPCAO: "1"} if opcao else {}
        with (
            patch.dict(os.environ, env, clear=False),
            patch.object(resource_connect.time, "monotonic", lambda: cena.t),
            patch.object(resource_connect.time, "sleep", dormir),
            patch.object(resource_connect, "read_resource_snapshot", ler_snap),
            patch.object(resource_connect, "_desconectado", lambda _p: cena.agora()[0].get("desconectado") is True),
            patch.object(resource_connect, "_expired_challenge", return_value=False),
            patch.object(resource_connect, "click_resource", clicar),
            patch.object(resource_connect, "_registrar_decisao_recurso", lambda *a: None),
            patch.object(resource_connect, "_preencher_senha_recurso", preencher),
            patch.object(resource_connect, "fluxo_linux", return_value=True),
            patch.object(resource_connect, "_html_em_espera", lambda _p: cena.agora()[2]),
            patch.object(rx, "ler", lambda _p: cena.agora()[0]),
            patch.object(rx, "clicar_reconectar", reconectar),
            patch("canvas_remote.windows_app_estado.ler", lambda _p: {}),
            patch("canvas_remote.windows_app_estado.classificar", lambda _l: cena.agora()[3]),
            patch("canvas_remote.canvas_actions.refresh", atualizar),
        ):
            if not opcao:
                os.environ.pop(rx.OPCAO, None)
            status, feitos, _conf = open_resource(_Tela(), _CONTA, prazo, mark=marcas.append)
        self.marcas = marcas
        return status, feitos, marcas


def _conexao_normal(t, c):
    if t < 2:
        return _leitura(_CANVAS_OCULTOS), _snap(), _PORTA, "carregando"
    if not c.entrou:
        return _leitura(_CANVAS_OCULTOS), _LOGIN_VAZIO, "", "dialogo:login_recurso"
    if t < 40:
        return _leitura(_CANVAS_OCULTOS), _snap(), "", "carregando"
    return _leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"


def _incidente_com_reconexao(t, c, *, segunda_queda=False):
    """22/12 e 23/12: canvas com caixa, mas oculto; ~3 s depois, "Desconectado". Depois do clique, o
    caminho real de 23/12 às 09:08: abrindo porta (2 s) e login do recurso."""
    if c.reconexoes == 0:
        if t < 3:
            return _leitura(_CANVAS_CAIXA_OCULTA), _snap(), "", "desconhecido"
        return _DESCONECTADO, _snap(), "", "desconectada"
    if not hasattr(c, "marco"):
        c.marco = t
    d = t - c.marco
    if d < 2:
        return _leitura(_CANVAS_OCULTOS), _snap(), _PORTA, "carregando"
    if not c.entrou:
        return _leitura(_CANVAS_OCULTOS), _LOGIN_VAZIO, "", "dialogo:login_recurso"
    if segunda_queda:
        return _DESCONECTADO, _snap(), "", "desconectada"
    if d < 35:
        return _leitura(_CANVAS_OCULTOS), _snap(), "", "carregando"
    return _leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"


def _parada(marcas):
    return next(m for m in marcas if m.startswith("parado "))


class FuncoesTest(unittest.TestCase):
    def test_leitura_real_do_dialogo_desconectado(self) -> None:
        self.assertTrue(rx.dialogo_desconectado(_DESCONECTADO))
        self.assertEqual(rx.estado_canvas(_DESCONECTADO), "existente")  # no DOM, display:none

    def test_dialogo_exige_aviso_e_um_unico_botao(self) -> None:
        self.assertFalse(rx.dialogo_desconectado(_leitura(_CANVAS_OCULTOS, desconectado=True, reconectar=0)))
        self.assertFalse(rx.dialogo_desconectado(_leitura(_CANVAS_OCULTOS, desconectado=True, reconectar=2)))
        self.assertFalse(rx.dialogo_desconectado(_leitura(_CANVAS_OCULTOS, desconectado=False, reconectar=1)))
        self.assertFalse(rx.dialogo_desconectado(None))

    def test_existente_visivel_e_utilizavel_sao_distintos(self) -> None:
        self.assertEqual(rx.estado_canvas(_leitura([])), "ausente")
        self.assertEqual(rx.estado_canvas(_leitura(_CANVAS_OCULTOS[2:])), "ausente")  # só marca-d'água
        self.assertEqual(rx.estado_canvas(_leitura(_CANVAS_CAIXA_OCULTA)), "existente")
        self.assertEqual(rx.estado_canvas(_leitura(_CANVAS_PRONTO)), "utilizavel")
        dois = [_CANVAS_PRONTO[0], dict(_CANVAS_PRONTO[0])]
        self.assertEqual(rx.estado_canvas(_leitura(dois)), "visivel")
        sem_uso = [dict(_CANVAS_PRONTO[0], unused=True)]
        self.assertEqual(rx.estado_canvas(_leitura(sem_uso)), "visivel")

    def test_so_o_timeout_do_playwright(self) -> None:
        self.assertTrue(rx.e_timeout_playwright(PlaywrightTimeout("x")))
        self.assertFalse(rx.e_timeout_playwright(TimeoutError("x")))
        self.assertFalse(rx.e_timeout_playwright(PlaywrightError("x")))
        self.assertFalse(rx.e_timeout_playwright(RuntimeError("x")))

    def test_decisao(self) -> None:
        base = dict(reconectado=False, credencial_recurso=False, dialogo=True, restante=150.0)
        self.assertEqual(rx.decidir_desconexao(**base), "reconectar")
        self.assertEqual(rx.decidir_desconexao(**{**base, "reconectado": True}), "persistente apos reconectar")
        self.assertEqual(rx.decidir_desconexao(**{**base, "credencial_recurso": True}), "apos credencial do recurso")
        self.assertEqual(rx.decidir_desconexao(**{**base, "dialogo": False}), "sem dialogo reconhecido")
        self.assertTrue(rx.decidir_desconexao(**{**base, "restante": 60.0}).startswith("sem prazo"))

    def test_desligada_por_padrao(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(rx.OPCAO, None)
            self.assertFalse(rx.ligada())
        with patch.dict(os.environ, {rx.OPCAO: "1"}):
            self.assertTrue(rx.ligada())


class ImplantadoTest(unittest.TestCase):
    """Opção desligada = código implantado (#103). Mostra as falhas de hoje."""

    def test_IMPLANTADO_incidente_derruba_a_prova_com_timeout(self) -> None:
        cena = _Cena(_incidente_com_reconexao)
        with self.assertRaises(PlaywrightTimeout):
            cena.rodar(150.0, opcao=False)
        self.assertEqual(cena.reconexoes, 0)
        self.assertEqual(cena.t, 15.0)

    def test_IMPLANTADO_logs_reais_viram_saida_inesperada(self) -> None:
        for nome in ("rn-466e5649", "rn-db5c5aef", "rn-97450b26"):
            linhas = (_LOGS / f"{nome}.txt").read_text(encoding="utf-8").splitlines()
            self.assertTrue(any("Locator.screenshot: Timeout" in l for l in linhas), nome)
            res = rv.resultado_da_prova(linhas, 1)
            self.assertEqual((res.estado, res.erro, res.login), ("falhou", "saida_inesperada", "falhou"), nome)

    def test_IMPLANTADO_desconectado_visto_antes_da_captura_para_sem_reconectar(self) -> None:
        cena = _Cena(lambda t, c: (_DESCONECTADO, _snap(), "", "desconectada"))
        status, _f, marcas = cena.rodar(150.0, opcao=False)
        self.assertEqual(status, "parado")
        self.assertIn("parado desconectado", marcas)
        self.assertEqual(cena.reconexoes, 0)

    def test_IMPLANTADO_canvas_que_nunca_aparece_vira_politica_inesperada(self) -> None:
        cena = _Cena(lambda t, c: (_leitura([]), _snap(), "", "desconhecido"))
        _s, _f, marcas = cena.rodar(150.0, opcao=False)
        self.assertIn("parado tela de recurso nao suportada", marcas)
        self.assertEqual(rv._erro_de_login([], rv._paradas(marcas)), "politica_inesperada")

    def test_IMPLANTADO_inicializacao_da_vm_nao_reconhecida_captura_canvas_oculto(self) -> None:
        cena = _Cena(lambda t, c: (_leitura(_CANVAS_CAIXA_OCULTA, fase="inicializando_vm"), _snap(), "", "carregando"))
        with self.assertRaises(PlaywrightTimeout):
            cena.rodar(150.0, opcao=False)


class ReconexaoTest(unittest.TestCase):
    def test_conexao_normal_igual_com_e_sem_a_opcao(self) -> None:
        for opcao in (False, True):
            cena = _Cena(_conexao_normal)
            status, _f, marcas = cena.rodar(150.0, opcao=opcao)
            self.assertEqual(status, "canvas", opcao)
            self.assertEqual(cena.preenchimentos, 1)
            self.assertEqual(cena.reconexoes, 0)
            self.assertNotIn("acao reconectar unica", marcas)

    def test_incidente_reconecta_uma_vez_e_segue_o_fluxo_normal(self) -> None:
        cena = _Cena(_incidente_com_reconexao)
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "canvas")
        self.assertEqual(cena.reconexoes, 1)
        self.assertEqual(cena.preenchimentos, 1)  # senha do recurso uma vez, depois da reconexão
        self.assertEqual(cena.cliques, ["entrar no recurso"])
        self.assertIn("observado canvas=existente captura=nao", marcas)
        self.assertLess(marcas.index("acao reconectar unica"), marcas.index("acao preencher senha do cofre"))
        self.assertEqual(cena.capturas, 1)  # nenhuma captura de canvas oculto (nenhum timeout de 15 s)
        self.assertLess(cena.t, 60)

    def test_segunda_desconexao_para_sem_repetir_nada(self) -> None:
        cena = _Cena(lambda t, c: _incidente_com_reconexao(t, c, segunda_queda=True))
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "parado")
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (1, 1))
        self.assertEqual(_parada(marcas), "parado desconectado persistente apos reconectar")

    def test_desconexao_persistente_apos_reconectar(self) -> None:
        def passos(t, c):
            if c.reconexoes:
                if not hasattr(c, "m"):
                    c.m = t
                if t - c.m < 5:
                    return _leitura(_CANVAS_OCULTOS), _snap(), _PORTA, "carregando"
            return _DESCONECTADO, _snap(), "", "desconectada"

        cena = _Cena(passos)
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "parado")
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (1, 0))
        self.assertEqual(_parada(marcas), "parado desconectado persistente apos reconectar")

    def test_canvas_oculto_durante_carregamento_nao_e_capturado(self) -> None:
        def passos(t, c):
            if t < 12:
                return _leitura(_CANVAS_CAIXA_OCULTA), _snap(), "", "carregando"
            return _leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"

        cena = _Cena(passos)
        status, _f, _m = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "canvas")
        self.assertEqual(cena.capturas, 1)
        self.assertLess(cena.t, 14)

    def test_canvas_que_nunca_aparece_para_como_canvas_indisponivel(self) -> None:
        cena = _Cena(lambda t, c: (_leitura([]), _snap(), "", "carregando"))
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "parado")
        parada = _parada(marcas)
        self.assertTrue(parada.startswith("parado canvas nao ficou pronto ausente"), parada)
        self.assertEqual(cena.capturas, 0)
        self.assertAlmostEqual(cena.t, rx.LIMITE_CANVAS_OCULTO_S, delta=1.0)
        res = rv.resultado_da_prova(["t=0.1s login remoto", parada, "t=31.0s parado login nao concluido"], 1)
        self.assertEqual(res.erro, "canvas_indisponivel")

    def test_inicializacao_lenta_da_vm_espera_ate_o_prazo_e_diz_por_que(self) -> None:
        cena = _Cena(lambda t, c: (_leitura(_CANVAS_CAIXA_OCULTA, fase="inicializando_vm"), _snap(), "", "carregando"))
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "parado")
        self.assertIn("observado html=inicializando_vm canvas=nao", marcas)
        parada = _parada(marcas)
        self.assertTrue(parada.startswith("parado tempo esgotado inicializando_vm decorrido="), parada)
        self.assertEqual((cena.capturas, cena.reconexoes, cena.preenchimentos), (0, 0, 0))
        self.assertEqual(rv._erro_de_login([], rv._paradas(marcas)), "prazo_excedido")

    def test_inicializacao_da_vm_que_termina_no_prazo_segue(self) -> None:
        def passos(t, c):
            if t < 100:
                return _leitura(_CANVAS_OCULTOS, fase="inicializando_vm"), _snap(), "", "carregando"
            return _conexao_normal(t - 100 + 2, c)

        cena = _Cena(passos)
        status, _f, _m = cena.rodar(170.0, opcao=True)
        self.assertEqual(status, "canvas")
        self.assertEqual(cena.preenchimentos, 1)

    def test_timeout_do_playwright_na_captura_vira_observacao(self) -> None:
        def passos(t, c):
            if c.capturas == 0:
                return _leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"
            return _incidente_com_reconexao(t + 3 if c.reconexoes == 0 else t, c)

        def captura(c):
            if c.capturas == 1:
                c.t += 15.0
                raise PlaywrightTimeout("Locator.screenshot: Timeout 15000ms exceeded")
            return SimpleNamespace(loc=_CanvasDom(), bgr=_UTIL)

        cena = _Cena(passos, captura=captura)
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertIn("observado canvas sumiu durante a captura", marcas)
        self.assertEqual(status, "canvas")
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (1, 1))

    def test_outras_excecoes_continuam_subindo(self) -> None:
        for erro in (ValueError("outra"), PlaywrightError("alvo fechado"), TimeoutError("embutido")):
            def captura(_c, erro=erro):
                raise erro

            cena = _Cena(lambda t, c: (_leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"), captura=captura)
            with self.assertRaises(type(erro)):
                cena.rodar(150.0, opcao=True)

    def test_tela_desconhecida_para_com_diagnostico(self) -> None:
        cena = _Cena(lambda t, c: (_leitura(_CANVAS_CAIXA_OCULTA), _snap(), "", "dialogo:outro"))
        _s, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(_parada(marcas), "parado windows_app estado=dialogo:outro canvas=existente")
        self.assertEqual(rv._erro_de_login([], rv._paradas(marcas)), "tela_desconhecida")
        self.assertEqual((cena.reconexoes, cena.preenchimentos, cena.capturas), (0, 0, 0))

    def test_desconectado_sem_botao_reconhecido_nao_clica(self) -> None:
        sem_botao = _leitura(_CANVAS_OCULTOS, desconectado=True, reconectar=0)
        cena = _Cena(lambda t, c: (sem_botao, _snap(), "", "desconectada"))
        _s, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(_parada(marcas), "parado desconectado sem dialogo reconhecido")
        self.assertEqual(cena.reconexoes, 0)

    def test_prazo_global_no_fim_nao_reconecta(self) -> None:
        cena = _Cena(_incidente_com_reconexao)
        _s, _f, marcas = cena.rodar(60.0, opcao=True)
        self.assertTrue(_parada(marcas).startswith("parado desconectado sem prazo para reconectar"))
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (0, 0))

    def test_desconexao_depois_da_senha_do_recurso_nao_reconecta(self) -> None:
        def passos(t, c):
            if not c.entrou:
                return _leitura(_CANVAS_OCULTOS), _LOGIN_VAZIO, "", "dialogo:login_recurso"
            return _DESCONECTADO, _snap(), "", "desconectada"

        cena = _Cena(passos)
        _s, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(_parada(marcas), "parado desconectado apos credencial do recurso")
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (0, 1))

    def test_uma_reconexao_por_execucao_e_nova_execucao_comeca_do_zero(self) -> None:
        # Reinício: o estado da reconexão é local à execução (nada persiste); cada execução tem no
        # máximo um clique. Uma prova interrompida não é reexecutada pelo renovador.
        for _ in range(2):
            cena = _Cena(_incidente_com_reconexao)
            status, _f, _m = cena.rodar(150.0, opcao=True)
            self.assertEqual((status, cena.reconexoes, cena.preenchimentos), ("canvas", 1, 1))

    def test_falha_no_clique_nao_repete(self) -> None:
        cena = _Cena(_incidente_com_reconexao, clique_falha=True)
        status, _f, marcas = cena.rodar(150.0, opcao=True)
        self.assertEqual(status, "parado")
        self.assertEqual(_parada(marcas), "parado desconectado reconectar nao localizado")
        self.assertEqual((cena.reconexoes, cena.preenchimentos), (1, 0))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------------------------
# Revisão do #118 (Codex, 23/12): reprodução antes da correção.

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from canvas_remote import canvas_actions as ca  # noqa: E402

_FIX = Path(__file__).resolve().parent / "canvas_remote" / "fixtures"


def _png(bgr) -> bytes:
    return cv2.imencode(".png", bgr)[1].tobytes()


def _real(nome: str):
    return cv2.imread(str(_FIX / nome))


_UTIL = _real("login_linux/entrar_office365.png")
_IMAGENS = {
    "preto": np.zeros((879, 1919, 3), np.uint8),
    "branco": np.full((879, 1919, 3), 255, np.uint8),
    "uniforme": np.full((879, 1919, 3), (60, 50, 40), np.uint8),
    "carregando": _real("inicializacao_remota/carregando_aplicativo_rn-f85bf395.png"),
    "parcial": _real("login_linux/logon_windows_fslogix.png"),
    "edge_em_branco": _real("inicializacao_remota/edge_em_branco_rn-f1dc7cff.png"),
    "utilizavel": _UTIL,
}


class _CanvasDom:
    """Elemento canvas falso para o ``refresh`` real: caixa, visibilidade e captura."""

    def __init__(self, *, id="canvas a0", unused=False, topo=True, bgr=None, w=1919, h=959):
        self.id, self.unused, self.topo = id, unused, topo
        self.bgr = _UTIL if bgr is None else bgr
        self.caixa = {"x": 0.0, "y": 0.0, "width": float(w), "height": float(h)}
        self.capturado = 0

    def bounding_box(self, timeout=None):
        return self.caixa

    def evaluate(self, _js, timeout=None):
        return {"dentro": True, "topo": self.topo, "modal": False, "unused": self.unused,
                "marca": self.id.lower().startswith("watermark"), "id": self.id}

    def screenshot(self, type="png", timeout=None):
        self.capturado += 1
        return _png(self.bgr)


class _Lista:
    def __init__(self, itens):
        self.itens = itens

    def count(self):
        return len(self.itens)

    def nth(self, i):
        return self.itens[i]


class _PaginaCanvas:
    url = _RECURSO
    frames: list = []

    def __init__(self, canvases):
        self.canvases = canvases

    def locator(self, _sel):
        return _Lista(self.canvases)


def _leitura_dom(canvases):
    return _leitura([{"w": int(c.caixa["width"]), "h": int(c.caixa["height"]), "visivel": True,
                      "unused": c.unused, "marca": c.id.lower().startswith("watermark")} for c in canvases])


def _rodar_refresh_real(canvases, prazo=150.0, *, sequencia=None):
    """``open_resource`` com o ``refresh`` real sobre canvases falsos. ``sequencia(t)`` troca as imagens."""
    rx.reiniciar_execucao() if hasattr(rx, "reiniciar_execucao") else None
    pagina = _PaginaCanvas(canvases)
    relogio = {"t": 0.0}
    marcas: list[str] = []

    def dormir(s):
        relogio["t"] += s
        if sequencia:
            sequencia(relogio["t"], canvases)

    with (
        patch.dict(os.environ, {rx.OPCAO: "1"}),
        patch.object(resource_connect.time, "monotonic", lambda: relogio["t"]),
        patch.object(resource_connect.time, "sleep", dormir),
        patch.object(resource_connect, "read_resource_snapshot", lambda _p, _e: _snap()),
        patch.object(resource_connect, "_desconectado", lambda _p: False),
        patch.object(resource_connect, "_expired_challenge", return_value=False),
        patch.object(resource_connect, "click_resource", lambda *a: (_ for _ in ()).throw(AssertionError("clique"))),
        patch.object(resource_connect, "_preencher_senha_recurso", lambda *a: (_ for _ in ()).throw(AssertionError("senha"))),
        patch.object(resource_connect, "fluxo_linux", return_value=True),
        patch.object(resource_connect, "_html_em_espera", lambda _p: ""),
        patch.object(rx, "ler", lambda _p: _leitura_dom(canvases)),
        patch("canvas_remote.windows_app_estado.ler", lambda _p: {}),
        patch("canvas_remote.windows_app_estado.classificar", lambda _l: "sessao_ativa"),
    ):
        status, _f, _c = open_resource(pagina, _CONTA, prazo, mark=marcas.append)
    return status, marcas, relogio["t"]


class CanvasPretoTest(unittest.TestCase):
    """Ponto 1: ``refresh`` aceita qualquer imagem decodificada; a tela uniforme não é conexão pronta."""

    def test_refresh_sozinho_aceita_tela_preta(self) -> None:
        view = ca.refresh(_PaginaCanvas([_CanvasDom(bgr=_IMAGENS["preto"])]), dormir=lambda s: None)
        self.assertEqual(int(view.bgr.max()), 0)  # o refresh não protege: a proteção tem de vir depois

    def test_uniformes_nao_sao_entregues_como_canvas(self) -> None:
        for nome in ("preto", "branco", "uniforme"):
            status, marcas, t = _rodar_refresh_real([_CanvasDom(bgr=_IMAGENS[nome])])
            self.assertEqual(status, "parado", nome)
            self.assertTrue(any(m.startswith("parado canvas nao ficou pronto uniforme") for m in marcas), (nome, marcas))
            self.assertNotIn("observado canvas=sim", marcas, nome)

    def test_telas_com_conteudo_seguem_para_o_ocr_remoto(self) -> None:
        for nome in ("carregando", "parcial", "edge_em_branco", "utilizavel"):
            status, marcas, _t = _rodar_refresh_real([_CanvasDom(bgr=_IMAGENS[nome])])
            self.assertEqual(status, "canvas", nome)

    def test_preto_que_vira_utilizavel_segue(self) -> None:
        def troca(t, canvases):
            if t >= 10:
                canvases[0].bgr = _UTIL

        status, marcas, t = _rodar_refresh_real([_CanvasDom(bgr=_IMAGENS["preto"])], sequencia=troca)
        self.assertEqual(status, "canvas")
        self.assertIn("observado canvas=uniforme_preto captura=sim", marcas)
        self.assertGreaterEqual(t, 10)


class CanvasAmbiguoTest(unittest.TestCase):
    """Ponto 2: ``visivel`` (unused, vários, marca-d'água) não pode avançar."""

    def test_canvas_unico_unused_visivel_nao_avanca(self) -> None:
        status, marcas, _t = _rodar_refresh_real([_CanvasDom(unused=True)])
        self.assertEqual(status, "parado")
        self.assertTrue(any(m.startswith("parado canvas nao ficou pronto visivel") for m in marcas), marcas)

    def test_dois_canvases_de_sessao_nao_avancam(self) -> None:
        status, _m, _t = _rodar_refresh_real([_CanvasDom(), _CanvasDom(id="canvas b0", topo=False)])
        self.assertEqual(status, "parado")

    def test_marca_dagua_no_topo_nao_e_escolhida(self) -> None:
        sessao = _CanvasDom(topo=False)
        marca = _CanvasDom(id="watermarkingCanvas a", topo=True)
        status, marcas, _t = _rodar_refresh_real([sessao, marca])
        self.assertEqual(status, "parado", marcas)
        self.assertEqual(sessao.capturado + marca.capturado, marca.capturado)  # o refresh escolheu a marca
        self.assertTrue(any("escolhido invalido" in m for m in marcas), marcas)


class _Botao:
    def __init__(self, texto, *, dialogo=True, visivel=True, habilitado=True):
        self.texto, self.dialogo, self.visivel, self.habilitado = texto, dialogo, visivel, habilitado
        self.cliques = 0

    def is_visible(self, timeout=None):
        return self.visivel

    def is_enabled(self, timeout=None):
        return self.habilitado

    def evaluate(self, _js, timeout=None):
        return {"nome": self.texto.lower(), "no_dialogo": self.dialogo, "conectado": True,
                "habilitado": self.habilitado, "visivel": self.visivel}

    def element_handle(self, timeout=None):
        return self

    def click(self, timeout=None):
        self.cliques += 1


class _ListaBotoes(_Lista):
    @property
    def first(self):
        return self.itens[0]


class _PaginaBotoes:
    def __init__(self, botoes):
        self.botoes = botoes

    def locator(self, _sel):
        return _ListaBotoes(self.botoes)

    def get_by_role(self, _role, name=None, exact=False):
        return _ListaBotoes([b for b in self.botoes if b.texto == name])


class BotaoReconectarTest(unittest.TestCase):
    """Ponto 3: o detector aceita Reconnect; o clique também precisa aceitar, com as mesmas exigências."""

    def test_reconnect_em_ingles(self) -> None:
        b = _Botao("Reconnect")
        rx.clicar_reconectar(_PaginaBotoes([b]))
        self.assertEqual(b.cliques, 1)

    def test_reconectar_em_portugues(self) -> None:
        b = _Botao("Reconectar")
        rx.clicar_reconectar(_PaginaBotoes([b, _Botao("Capturar logs")]))
        self.assertEqual(b.cliques, 1)

    def test_recusas(self) -> None:
        casos = {
            "dois botoes": [_Botao("Reconectar"), _Botao("Reconnect")],
            "fora do dialogo": [_Botao("Reconectar", dialogo=False)],
            "invisivel": [_Botao("Reconectar", visivel=False)],
            "desabilitado": [_Botao("Reconectar", habilitado=False)],
            "texto parecido": [_Botao("Reconectar agora")],
            "nenhum": [_Botao("Capturar logs")],
        }
        for nome, botoes in casos.items():
            with self.assertRaises(RuntimeError, msg=nome):
                rx.clicar_reconectar(_PaginaBotoes(botoes))
            self.assertEqual(sum(b.cliques for b in botoes), 0, nome)


def _dialogo_que_some_em(segundos):
    """Depois do clique, o diálogo continua visível por ``segundos``; depois, o caminho real de 23/12."""
    def passos(t, c):
        if c.reconexoes == 0:
            return _DESCONECTADO, _snap(), "", "desconectada"
        if not hasattr(c, "marco"):
            c.marco = t
        d = t - c.marco
        if d < segundos:
            return _DESCONECTADO, _snap(), "", "desconectada"
        return _incidente_com_reconexao(t, c)
    return passos


class EstabilidadeReconexaoTest(unittest.TestCase):
    """Ponto 4: o diálogo ainda visível logo depois do clique não é uma segunda desconexão."""

    def test_dialogo_some_em_1_3_5_10_s(self) -> None:
        for segundos in (1, 3, 5, 10):
            rx.reiniciar_execucao() if hasattr(rx, "reiniciar_execucao") else None
            cena = _Cena(_dialogo_que_some_em(segundos))
            status, _f, marcas = cena.rodar(170.0, opcao=True)
            self.assertEqual((status, cena.reconexoes), ("canvas", 1), (segundos, marcas))

    def test_dialogo_que_nao_some_e_persistente_sem_segundo_clique(self) -> None:
        rx.reiniciar_execucao() if hasattr(rx, "reiniciar_execucao") else None
        cena = _Cena(_dialogo_que_some_em(10_000))
        status, _f, marcas = cena.rodar(170.0, opcao=True)
        self.assertEqual((status, cena.reconexoes), ("parado", 1))
        self.assertTrue(_parada(marcas).startswith("parado desconectado persistente apos reconectar"), marcas)


class ExecucaoInteiraTest(unittest.TestCase):
    """Ponto 6: a reconexão única vale para a prova inteira, não para cada chamada de ``open_resource``."""

    def test_segunda_chamada_na_mesma_prova_nao_reconecta(self) -> None:
        rx.reiniciar_execucao() if hasattr(rx, "reiniciar_execucao") else None
        primeira = _Cena(_incidente_com_reconexao)
        primeira.rodar(150.0, opcao=True)
        segunda = _Cena(_incidente_com_reconexao, continuar=True)
        status, _f, marcas = segunda.rodar(150.0, opcao=True)
        self.assertEqual((primeira.reconexoes, segunda.reconexoes), (1, 0))
        self.assertEqual(status, "parado")

    def test_credencial_do_recurso_de_chamada_anterior_impede_reconexao(self) -> None:
        rx.reiniciar_execucao() if hasattr(rx, "reiniciar_execucao") else None

        def com_login(t, c):
            if not c.entrou:
                return _leitura(_CANVAS_OCULTOS), _LOGIN_VAZIO, "", "dialogo:login_recurso"
            return _leitura(_CANVAS_PRONTO), _snap(), "", "sessao_ativa"

        _Cena(com_login).rodar(150.0, opcao=True)  # 1ª chamada: senha do recurso enviada
        segunda = _Cena(_incidente_com_reconexao, continuar=True)
        _s, _f, marcas = segunda.rodar(150.0, opcao=True)
        self.assertEqual(segunda.reconexoes, 0)
        self.assertEqual(_parada(marcas), "parado desconectado apos credencial do recurso")


# ---------------------------------------------------------------------------------------------
# Revisão de 26/12 (Codex): "Status da conexão" ou "Inicialização da máquina virtual" que continua no
# DOM com a sessão remota já pronta. Antes, ``fase_efetiva`` devolvia ``conectando`` e o laço esperava
# até o prazo. Agora só avança com a tela remota RECONHECIDA pelo OCR em duas conferências seguidas.

_DESCONECTADO_REMOTO = _real("inicializacao_remota/desconectado_rn-280df26f.png")


def _leitura_persistente(canvases, *, fase="conectando", vm="persistente", bloqueio=False, desfecho=False,
                         desconectado=False):
    base = _leitura_dom(canvases)
    base.update(fase=fase, vm=vm, bloqueio=bloqueio, desfecho=desfecho, desconectado=desconectado)
    return base


def _rodar_persistente(canvases, prazo=60.0, *, html="", sequencia=None, **sinais):
    rx.reiniciar_execucao()
    pagina = _PaginaCanvas(canvases)
    relogio = {"t": 0.0}
    marcas: list[str] = []

    def dormir(s):
        relogio["t"] += s
        if sequencia:
            sequencia(relogio["t"], canvases)

    with (
        patch.dict(os.environ, {rx.OPCAO: "1"}),
        patch.object(resource_connect.time, "monotonic", lambda: relogio["t"]),
        patch.object(resource_connect.time, "sleep", dormir),
        patch.object(resource_connect, "read_resource_snapshot", lambda _p, _e: _snap()),
        patch.object(resource_connect, "_desconectado", lambda _p: False),
        patch.object(resource_connect, "_expired_challenge", return_value=False),
        patch.object(resource_connect, "click_resource", lambda *a: (_ for _ in ()).throw(AssertionError("clique"))),
        patch.object(resource_connect, "_preencher_senha_recurso", lambda *a: (_ for _ in ()).throw(AssertionError("senha"))),
        patch.object(resource_connect, "fluxo_linux", return_value=True),
        patch.object(resource_connect, "_html_em_espera", lambda _p: html),
        patch.object(rx, "ler", lambda _p: _leitura_persistente(canvases, **sinais)),
        patch("canvas_remote.windows_app_estado.ler", lambda _p: {}),
        patch("canvas_remote.windows_app_estado.classificar", lambda _l: "sessao_ativa"),
    ):
        status, _f, _c = open_resource(pagina, _CONTA, prazo, mark=marcas.append)
    return status, marcas, relogio["t"]


class FasePersistenteComSessaoProntaTest(unittest.TestCase):
    def test_mensagem_persistente_com_tela_remota_reconhecida_segue(self) -> None:
        # REPRODUÇÃO: antes da correção, "parado tempo esgotado conectando" no fim do prazo.
        for vm in ("persistente", ""):  # texto da VM antigo, ou só "Status da conexão"
            status, marcas, t = _rodar_persistente([_CanvasDom(bgr=_UTIL)], prazo=150.0, vm=vm)
            self.assertEqual(status, "canvas", (vm, marcas))
            self.assertIn("observado canvas=sim", marcas)
            self.assertLess(t, 20, vm)
            self.assertTrue(any(m.startswith("observado sessao pronta com fase conectando persistente estado=")
                                for m in marcas), marcas)

    def test_telas_nao_reconhecidas_nao_avancam(self) -> None:
        for nome, bgr in (("carregando", _IMAGENS["carregando"]), ("edge_em_branco", _IMAGENS["edge_em_branco"]),
                          ("preto", _IMAGENS["preto"]), ("branco", _IMAGENS["branco"]),
                          ("desconectado_remoto", _DESCONECTADO_REMOTO)):
            status, marcas, _t = _rodar_persistente([_CanvasDom(bgr=bgr)], prazo=40.0)
            self.assertEqual(status, "parado", nome)
            self.assertNotIn("observado canvas=sim", marcas, nome)
            self.assertTrue(_parada(marcas).startswith("parado tempo esgotado conectando"), (nome, marcas))

    def test_canvas_ambiguo_nao_e_conferido(self) -> None:
        for nome, canvases in (("unused", [_CanvasDom(unused=True)]),
                               ("dois", [_CanvasDom(), _CanvasDom(id="canvas b0", topo=False)])):
            status, marcas, _t = _rodar_persistente(canvases, prazo=40.0)
            self.assertEqual(status, "parado", nome)
            self.assertNotIn("observado canvas=sim", marcas, nome)
            self.assertEqual(sum(c.capturado for c in canvases), 0, nome)

    def test_sinal_contrario_no_dom_impede_o_avanco(self) -> None:
        for sinais in ({"bloqueio": True}, {"desfecho": True}, {"vm": "bloqueada"}, {"vm": "erro"},
                       {"vm": "encerrada"}):
            canvas = _CanvasDom(bgr=_UTIL)
            status, marcas, _t = _rodar_persistente([canvas], prazo=40.0, **sinais)
            self.assertEqual(status, "parado", sinais)
            self.assertNotIn("observado canvas=sim", marcas, sinais)
            self.assertEqual(canvas.capturado, 0, sinais)

    def test_sinal_ausente_na_leitura_nao_avanca(self) -> None:
        # Leitura sem os campos (formato antigo): sem evidência de ausência de bloqueio, espera.
        canvas = _CanvasDom(bgr=_UTIL)
        status, marcas, _t = _rodar_persistente([canvas], prazo=40.0, bloqueio=None, desfecho=None)
        self.assertEqual(status, "parado", marcas)
        self.assertEqual(canvas.capturado, 0)

    def test_mensagem_de_carregamento_do_html_continua_esperando(self) -> None:
        for html in ("abrindo_porta", "carregando"):
            canvas = _CanvasDom(bgr=_UTIL)
            status, marcas, _t = _rodar_persistente([canvas], prazo=40.0, html=html)
            self.assertEqual(status, "parado", html)
            self.assertEqual(canvas.capturado, 0, html)

    def test_inicializacao_forjada_com_sessao_pronta_so_segue_reconhecida(self) -> None:
        status, _m, _t = _rodar_persistente([_CanvasDom(bgr=_UTIL)], prazo=60.0, fase="inicializando_vm", vm="")
        self.assertEqual(status, "canvas")
        status, marcas, _t = _rodar_persistente([_CanvasDom(bgr=_IMAGENS["edge_em_branco"])], prazo=40.0,
                                                fase="inicializando_vm", vm="")
        self.assertEqual(status, "parado")
        self.assertTrue(_parada(marcas).startswith("parado tempo esgotado conectando"), marcas)

    def test_um_quadro_reconhecido_sozinho_nao_basta(self) -> None:
        # Reconhecida, depois preta, depois reconhecida, alternando: nunca duas conferências seguidas.
        def alterna(t, canvases):
            canvases[0].bgr = _UTIL if int(t // rx.INTERVALO_CONFERENCIA_S) % 2 == 0 else _IMAGENS["preto"]

        status, marcas, _t = _rodar_persistente([_CanvasDom(bgr=_UTIL)], prazo=40.0, sequencia=alterna)
        self.assertEqual(status, "parado", marcas)
        self.assertNotIn("observado canvas=sim", marcas)

    def test_primeira_conferencia_sempre_registrada(self) -> None:
        _s, marcas, _t = _rodar_persistente([_CanvasDom(bgr=_IMAGENS["edge_em_branco"])], prazo=20.0)
        self.assertEqual([m for m in marcas if m.startswith("observado fase conectando persistente")],
                         ["observado fase conectando persistente tela remota=nao_reconhecida"])

    def test_conferencias_espacadas(self) -> None:
        canvas = _CanvasDom(bgr=_IMAGENS["edge_em_branco"])
        _rodar_persistente([canvas], prazo=40.0)
        self.assertLessEqual(canvas.capturado, 40.0 / rx.INTERVALO_CONFERENCIA_S + 1)

    def test_desligada_nao_le_nem_confere(self) -> None:
        canvas = _CanvasDom(bgr=_UTIL)
        with patch.object(rx, "ligada", return_value=False):
            status, _m, _t = _rodar_persistente([canvas], prazo=40.0)
        self.assertEqual(status, "canvas")  # como o implantado: sem a opção, o DOM não é lido
