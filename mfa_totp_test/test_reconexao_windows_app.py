"""Reconexão do Windows App na etapa do recurso (``SIAA_RECONEXAO_WINDOWS_APP``), sem navegador.

Fontes:
- REAIS: ``rn-466e5649`` (22/12) e ``rn-db5c5aef`` (23/12), logs sanitizados das aberturas que caíram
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

    def __init__(self, passos, *, captura="pronto_se_utilizavel", clique_falha=False):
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
                return object()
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
        for nome in ("rn-466e5649", "rn-db5c5aef"):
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
            return object()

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
