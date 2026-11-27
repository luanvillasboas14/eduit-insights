"""Janela do Edge remoto restaurada no início do login remoto.

Falhas reais de 27/11/2026 (10:31 UTC, renovação automática rn-e5d0405a, e 22:17 UTC,
renovação manual rn-87dafc3e): o Edge do RemoteApp abriu em janela pequena com o aviso
"Restaurar páginas"; a página de login do SIAA ficou cortada, a tela foi classificada como
desconhecida e a prova parou sem chegar ao "Entrar com Office365".

As duas capturas sanitizadas dessas paradas são as fixtures `janela_restaurada_aviso_*`.
Janela maximizada com o mesmo aviso: captura real `entrar_office365.png` (nela o login foi
reconhecido; o aviso sozinho não impede). Janela maximizada sem aviso: captura real
`rede_linux/rede_financeiro_com_rede_do_academico.png`. Os casos de controles não identificáveis
e de janela que não é do fluxo partem da captura real com a região apagada.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import cv2

from canvas_remote import janela_remota as jr
from canvas_remote import login_actions
from canvas_remote.canvas_actions import View
from canvas_remote.paradas import preservar

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "login_linux"
_REAIS = ("janela_restaurada_aviso_restaurar.png", "janela_restaurada_aviso_restaurar_2.png")
_COM_AVISO = "entrar_office365.png"
_SEM_AVISO = "../rede_linux/rede_financeiro_com_rede_do_academico.png"
_FSLOGIX = "logon_windows_fslogix.png"

# Geometria lida nas capturas reais (para conferir o resultado, não para clicar).
_DIREITA_JANELA = 1341
_BOTAO_MAXIMIZAR = (1250, 46, 1295, 86)


def _bgr(nome: str):
    imagem = cv2.imread(str(_FIXTURES / nome))
    if imagem is None:
        raise FileNotFoundError(_FIXTURES / nome)
    return imagem


def _vista(bgr) -> View:
    altura, largura = bgr.shape[:2]
    return View(None, float(largura), float(altura), largura, altura, bgr, 0, 0)


def _dentro(ponto, caixa) -> bool:
    x0, y0, x1, y1 = caixa
    return x0 <= ponto[0] <= x1 and y0 <= ponto[1] <= y1


def _sem_controles():
    """Captura real com os botões da barra de título apagados pela cor da própria barra."""
    bgr = _bgr(_REAIS[0]).copy()
    cor = bgr[60, 1150].tolist()
    bgr[47:86, 1180:_DIREITA_JANELA] = cor
    return bgr


def _sem_cabecalho_do_fluxo():
    """Captura real com aba e endereço apagados: a janela não é identificável como do fluxo."""
    bgr = _bgr(_REAIS[0]).copy()
    cor = bgr[60, 1150].tolist()
    bgr[47:86, 428:1180] = cor
    bgr[86:124, 428:_DIREITA_JANELA] = bgr[100, 1200].tolist()
    return bgr


class Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def agora(self) -> float:
        return self.t

    def esperar(self, segundos: float) -> None:
        self.t += segundos


def _preparo(capturas, cliques, marcas, relogio=None):
    relogio = relogio or Relogio()
    fila = list(capturas)

    def capturar():
        return _vista(fila.pop(0) if len(fila) > 1 else fila[0])

    return jr.PreparoJanela(
        capturar,
        lambda vista, ponto: cliques.append(ponto),
        marcas.append,
        esperar=relogio.esperar,
        agora=relogio.agora,
    )


class CapturaRealJanelaPequenaTest(unittest.TestCase):
    def test_janela_restaurada_com_controles(self):
        for nome in _REAIS:
            with self.subTest(nome=nome):
                situacao, janela = jr.janela_restaurada(_vista(_bgr(nome)))
                self.assertEqual(situacao, "restaurada")
                self.assertEqual(janela.rect[2], _DIREITA_JANELA)
                self.assertTrue(_dentro(janela.maximizar, _BOTAO_MAXIMIZAR), janela.maximizar)
                self.assertGreater(janela.fechar[0], janela.maximizar[0] + 10)
                self.assertLessEqual(janela.fechar[0], _DIREITA_JANELA)

    def test_nao_esta_em_tela_cheia(self):
        self.assertFalse(jr.tela_cheia(_vista(_bgr(_REAIS[0]))))

    def test_um_clique_em_maximizar_e_parada_sem_confirmacao(self):
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_REAIS[0])], cliques, marcas)
        with self.assertRaisesRegex(RuntimeError, "janela edge remota nao maximizada"):
            preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False)
        self.assertEqual(len(cliques), 1)
        self.assertTrue(_dentro(cliques[0], _BOTAO_MAXIMIZAR))
        self.assertIn("acao maximizar janela edge remota", marcas)

    def test_maximiza_confirma_e_reclassifica(self):
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_SEM_AVISO)], cliques, marcas)
        self.assertTrue(preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False))
        self.assertEqual(len(cliques), 1)
        self.assertTrue(_dentro(cliques[0], _BOTAO_MAXIMIZAR))
        self.assertIn("observado janela edge remota maximizada", marcas)
        # Nada se repete na mesma execução.
        self.assertFalse(preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False))
        self.assertEqual(len(cliques), 1)

    def test_maximiza_com_aviso_sem_clicar_no_aviso(self):
        """Depois de maximizar, o aviso continua na tela e nada é clicado nele."""
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_COM_AVISO)], cliques, marcas)
        self.assertTrue(preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False))
        self.assertEqual(len(cliques), 1)
        self.assertTrue(_dentro(cliques[0], _BOTAO_MAXIMIZAR))
        self.assertFalse(preparo.ajustar(_vista(_bgr(_COM_AVISO)), conhecido=False))
        self.assertEqual(len(cliques), 1)


class JanelaMaximizadaTest(unittest.TestCase):
    def test_maximizada_sem_aviso(self):
        vista = _vista(_bgr(_SEM_AVISO))
        self.assertEqual(jr.janela_restaurada(vista), ("maximizada", None))
        self.assertTrue(jr.tela_cheia(vista))

    def test_tela_reconhecida_nao_recebe_clique(self):
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_SEM_AVISO)], cliques, marcas)
        self.assertFalse(preparo.ajustar(_vista(_bgr(_SEM_AVISO)), conhecido=True))
        self.assertEqual(cliques, [])
        self.assertEqual(preparo.maximizacao, "nao_necessaria")

    def test_desconhecida_maximizada_nao_clica(self):
        for nome in (_SEM_AVISO, _COM_AVISO):
            with self.subTest(nome=nome):
                cliques, marcas = [], []
                preparo = _preparo([_bgr(nome)], cliques, marcas)
                self.assertFalse(preparo.ajustar(_vista(_bgr(nome)), conhecido=False))
                self.assertEqual(cliques, [])

    def test_capturas_maximizadas_reais_com_aviso(self):
        for nome in ("entrar_office365.png", "escolha_conta.png", "insira_senha.png"):
            with self.subTest(nome=nome):
                self.assertEqual(jr.janela_restaurada(_vista(_bgr(nome))), ("maximizada", None))


class ControlesNaoIdentificaveisTest(unittest.TestCase):
    def test_sem_botoes_aguarda_sem_clique(self):
        vista = _vista(_sem_controles())
        self.assertEqual(jr.janela_restaurada(vista), ("sem_controles", None))
        for conhecido in (False, True):
            with self.subTest(conhecido=conhecido):
                cliques, marcas = [], []
                preparo = _preparo([_sem_controles()], cliques, marcas)
                self.assertFalse(preparo.ajustar(vista, conhecido=conhecido))
                self.assertEqual(cliques, [])

    def test_janela_que_nao_e_do_fluxo_aguarda_sem_clique(self):
        vista = _vista(_sem_cabecalho_do_fluxo())
        self.assertEqual(jr.janela_restaurada(vista), ("nao_e_edge", None))
        cliques, marcas = [], []
        preparo = _preparo([_sem_cabecalho_do_fluxo()], cliques, marcas)
        self.assertFalse(preparo.ajustar(vista, conhecido=False))
        self.assertEqual(cliques, [])

    def test_controles_aparecem_depois_e_entao_maximiza(self):
        """Sem controles numa leitura, Edge identificado na seguinte: um clique só então."""
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_SEM_AVISO)], cliques, marcas)
        self.assertFalse(preparo.ajustar(_vista(_sem_controles()), conhecido=False))
        self.assertEqual(cliques, [])
        self.assertTrue(preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False))
        self.assertEqual(len(cliques), 1)
        self.assertTrue(_dentro(cliques[0], _BOTAO_MAXIMIZAR))


class TelaTransitoriaFslogixTest(unittest.TestCase):
    """Captura real de 27/11 22:59 UTC (rn-ea35641e): logon do Windows, "Aguarde o(a) FSLogix
    Apps Services", sem Edge. A versão do PR #40 parou aqui (`sem controles`) em vez de esperar.
    O nome exibido foi coberto na fixture."""

    def test_nao_e_edge_identificado(self):
        situacao, janela = jr.janela_restaurada(_vista(_bgr(_FSLOGIX)))
        self.assertNotEqual(situacao, "restaurada")
        self.assertIsNone(janela)

    def test_aguarda_sem_clique_e_sem_parar(self):
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_FSLOGIX)], cliques, marcas)
        for _ in range(3):
            self.assertFalse(preparo.ajustar(_vista(_bgr(_FSLOGIX)), conhecido=False))
        self.assertEqual(cliques, [])
        self.assertEqual(preparo.maximizacao, "pendente")

    def test_fslogix_e_depois_edge_pequeno_maximiza_uma_vez(self):
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_SEM_AVISO)], cliques, marcas)
        self.assertFalse(preparo.ajustar(_vista(_bgr(_FSLOGIX)), conhecido=False))
        self.assertTrue(preparo.ajustar(_vista(_bgr(_REAIS[0])), conhecido=False))
        self.assertEqual(len(cliques), 1)
        self.assertIn("observado janela edge remota maximizada", marcas)


def _obs(estado: str) -> login_actions.Observation:
    return login_actions.Observation("u", "u", "e", True, estado, estado == "desconhecida", "")


class EsperaComAjusteTest(unittest.TestCase):
    def test_reclassifica_depois_do_ajuste(self):
        leituras = [_obs("desconhecida"), _obs("entrar_office365")]
        ajustes = []

        def ajustar(obs):
            ajustes.append(obs.state_id)
            return len(ajustes) == 1

        obs = login_actions._wait_known_remote(
            lambda: leituras.pop(0), 10**12, lambda _m: None, ajustar=ajustar
        )
        self.assertEqual(obs.state_id, "entrar_office365")
        self.assertEqual(ajustes, ["desconhecida", "entrar_office365"])

    def test_maximizacao_nao_confirmada_interrompe_antes_de_credencial(self):
        def ajustar(_obs):
            raise RuntimeError("janela edge remota nao maximizada")

        with self.assertRaisesRegex(RuntimeError, "nao maximizada"):
            login_actions._wait_known_remote(
                lambda: _obs("desconhecida"), 10**12, lambda _m: None, ajustar=ajustar
            )

    def test_fslogix_ate_o_prazo_para_por_tempo_sem_clique(self):
        """Tela transitória que não sai: nenhum clique e parada só pelo prazo existente (20 s)."""
        relogio = [0.0]
        cliques, marcas = [], []
        preparo = _preparo([_bgr(_FSLOGIX)], cliques, marcas)
        vista = _vista(_bgr(_FSLOGIX))

        def monotonic():
            relogio[0] += 1.0
            return relogio[0]

        with patch.object(login_actions.time, "monotonic", monotonic), patch.object(
            login_actions.time, "sleep", lambda _s: None
        ):
            with self.assertRaisesRegex(RuntimeError, "diagnostico"):
                login_actions._wait_known_remote(
                    lambda: _obs("desconhecida"), 10**12, lambda _m: None,
                    ajustar=lambda obs: preparo.ajustar(vista, obs.state_id != "desconhecida"),
                )
        self.assertEqual(cliques, [])
        self.assertGreaterEqual(relogio[0], login_actions._UNKNOWN_LIMIT)

    def test_continua_desconhecida_depois_do_ajuste_para(self):
        relogio = [0.0]

        def monotonic():
            relogio[0] += 1.0
            return relogio[0]

        with patch.object(login_actions.time, "monotonic", monotonic), patch.object(
            login_actions.time, "sleep", lambda _s: None
        ):
            with self.assertRaisesRegex(RuntimeError, "diagnostico"):
                login_actions._wait_known_remote(
                    lambda: _obs("desconhecida"), 10**12, lambda _m: None,
                    ajustar=lambda _o: False,
                )


class ParadaPreservadaTest(unittest.TestCase):
    def test_cada_parada_ganha_par_proprio_sem_sobrescrever(self):
        quando = datetime(2026, 11, 27, 10, 31, 17, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as pasta:
            estado = Path(pasta)
            primeiro = preservar(b"png-1", "motivo um", origem="login", estado=estado, agora=quando, pid=7)
            segundo = preservar(b"png-2", "motivo dois", origem="login", estado=estado, agora=quando, pid=7)
            self.assertEqual(primeiro, "20261127T103117Z-7-login")
            self.assertEqual(segundo, "20261127T103117Z-7-login-2")
            destino = estado / "diagnostics" / "paradas"
            self.assertEqual((destino / f"{primeiro}.png").read_bytes(), b"png-1")
            self.assertEqual((destino / f"{primeiro}.txt").read_text(encoding="utf-8"), "motivo um\n")
            self.assertEqual((destino / f"{segundo}.png").read_bytes(), b"png-2")

    def test_sem_imagem_grava_so_o_texto(self):
        with tempfile.TemporaryDirectory() as pasta:
            nome = preservar(None, "sem captura", origem="recurso", estado=Path(pasta), pid=1)
            destino = Path(pasta) / "diagnostics" / "paradas"
            self.assertTrue((destino / f"{nome}.txt").exists())
            self.assertFalse((destino / f"{nome}.png").exists())

    def test_origem_vira_nome_seguro(self):
        with tempfile.TemporaryDirectory() as pasta:
            nome = preservar(b"x", "m", origem="../Login Decisão", estado=Path(pasta), pid=3)
            self.assertNotIn("/", nome)
            self.assertNotIn("..", nome)

    def test_retencao_apaga_so_antigas_acima_do_limite(self):
        import os
        from canvas_remote import paradas

        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta)
            agora = 2_000_000_000.0
            antigo = agora - 20 * 86400
            recente = agora - 1 * 86400
            for indice in range(5):
                for sufixo in ("txt", "png"):
                    arquivo = destino / f"2026010{indice}T000000Z-1-login.{sufixo}"
                    arquivo.write_text("x")
                    os.utime(arquivo, (antigo if indice < 2 else recente,) * 2)
            with patch.object(paradas, "MAX_PARADAS", 2):
                apagados = paradas.aplicar_retencao(destino, agora=agora)
            # Excesso de 3, mas só 2 eram antigas: as recentes ficam.
            self.assertEqual(apagados, 2)
            restantes = sorted(a.name for a in destino.glob("*.txt"))
            self.assertEqual(len(restantes), 3)
            self.assertNotIn("20260100T000000Z-1-login.txt", restantes)
            self.assertFalse((destino / "20260100T000000Z-1-login.png").exists())

    def test_retencao_dentro_do_limite_nao_apaga(self):
        from canvas_remote import paradas

        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta)
            (destino / "a.txt").write_text("x")
            self.assertEqual(paradas.aplicar_retencao(destino, agora=10**12), 0)
            self.assertTrue((destino / "a.txt").exists())

    def test_falha_de_gravacao_nao_levanta(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "ocupado"
            arquivo.write_text("x")
            self.assertIsNone(preservar(b"x", "m", origem="login", estado=arquivo))


if __name__ == "__main__":
    unittest.main()
