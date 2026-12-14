"""Inicialização do aplicativo remoto: carregamento reconhecido, tela em branco e desconexão.

10/12/2026 (rn-f85bf395): depois do deploy do #72, a tela do Windows App "Carregar seu
aplicativo está demorando um pouco mais do que o esperado" foi lida como ``desconhecida`` e a
prova parou no limite de 20 s, depois de Conectar e Entrar. Capturas reais (sanitizadas):

- ``carregando_aplicativo_rn-f85bf395.png``: a captura da parada (mensagem de carregamento);
- ``edge_em_branco_rn-f1dc7cff.png``: Edge remoto aberto e em branco (manhã de 10/12);
- ``desconectado_rn-280df26f.png``: "Desconectado / Sua sessão foi desconectada" (02/12).

Só a frase explícita ganha espera própria (90 s, contada uma vez); tela em branco e outras
desconhecidas continuam com 20 s; desconexão e erros explícitos param na hora. A espera não
clica, não digita e não reenvia senha, TOTP, Conectar nem Entrar.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

import cv2

from canvas_remote import login_actions as la
from canvas_remote.canvas_actions import View
from canvas_remote.login_actions import Observation

_F = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "inicializacao_remota"
_CARREGANDO = _F / "carregando_aplicativo_rn-f85bf395.png"
_BRANCO = _F / "edge_em_branco_rn-f1dc7cff.png"
_DESCONECTADO = _F / "desconectado_rn-280df26f.png"
_AVD = "https://windows.cloud.microsoft/webclient/avd/arm/recurso"
_FRASE = "carregar seu aplicativo esta demorando um pouco mais do que o esperado, mas chegaremos la"


def _pagina(path: Path):
    from canvas_remote.login_gate import _ocr_page

    b = cv2.imread(str(path))
    assert b is not None, path
    h, w = b.shape[:2]
    return _ocr_page(View(None, float(w), float(h), w, h, b, 0, 0, capture_id=1))


def _obs(state: str, blob: str = "", canvas: bool = True) -> Observation:
    return Observation(_AVD, _AVD, "aluno@example.com", canvas, state, state == "desconhecida", blob, False, None)


class _Relogio:
    """Relógio fictício: ``sleep`` avança ``monotonic``."""

    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class _Leitor:
    """Devolve telas conforme o tempo decorrido: lista de (ate_segundos, Observation)."""

    def __init__(self, relogio: _Relogio, roteiro) -> None:
        self.r, self.roteiro, self.inicio, self.leituras = relogio, roteiro, relogio.t, 0

    def __call__(self) -> Observation:
        self.leituras += 1
        dt = self.r.t - self.inicio
        for ate, obs in self.roteiro:
            if dt < ate:
                return obs
        return self.roteiro[-1][1]


def _esperar(roteiro, *, prazo: float = 480.0, ajustar=None):
    rel = _Relogio()
    marcas: list[str] = []
    ler = _Leitor(rel, roteiro)
    with patch.object(la.time, "monotonic", rel.monotonic), patch.object(la.time, "sleep", rel.sleep):
        try:
            obs = la._wait_known_remote(ler, rel.t + prazo, marcas.append, ajustar=ajustar)
            erro = None
        except RuntimeError as exc:
            obs, erro = None, str(exc)
    return obs, erro, marcas, rel.t - ler.inicio


class CapturasReaisTest(unittest.TestCase):
    """Os três estados ficam distintos na leitura real."""

    @classmethod
    def setUpClass(cls) -> None:
        from siaa_login_states import classify_login_state

        cls.estados = {}
        for nome, path in (("carregando", _CARREGANDO), ("branco", _BRANCO), ("desconectado", _DESCONECTADO)):
            pagina = _pagina(path)
            cls.estados[nome] = (classify_login_state(pagina).state_id, la.carregamento_reconhecido(pagina.blob))

    def test_carregamento_e_lido_como_desconhecida_mas_reconhecido(self) -> None:
        self.assertEqual(self.estados["carregando"], ("desconhecida", True))

    def test_edge_em_branco_nao_e_carregamento(self) -> None:
        self.assertEqual(self.estados["branco"], ("desconhecida", False))

    def test_desconectado_e_estado_proprio(self) -> None:
        self.assertEqual(self.estados["desconectado"], ("desconectado", False))


class FraseExplicitaTest(unittest.TestCase):
    def test_so_a_frase_completa(self) -> None:
        self.assertTrue(la.carregamento_reconhecido(_FRASE))
        self.assertTrue(la.carregamento_reconhecido("loading your app is taking longer than expected"))
        for blob in ("", "carregar", "carregando", "aguarde", "conectando", "demorando"):
            self.assertFalse(la.carregamento_reconhecido(blob), blob)


class EsperaDeCarregamentoTest(unittest.TestCase):
    def test_carregamento_de_40s_segue_ate_a_tela_reconhecida(self) -> None:
        # O código anterior parava aos 20 s (a parada de rn-f85bf395).
        office = _obs("entrar_office365")
        obs, erro, marcas, _ = _esperar([(5, _obs("desconhecida")), (45, _obs("desconhecida", _FRASE)), (1e9, office)])
        self.assertIsNone(erro)
        self.assertIs(obs, office)
        self.assertEqual(sum("carregamento_reconhecido limite=90s" in m for m in marcas), 1)

    def test_carregamento_alem_de_90s_para_com_diagnostico_proprio(self) -> None:
        obs, erro, marcas, dt = _esperar([(1e9, _obs("desconhecida", _FRASE))])
        self.assertIsNone(obs)
        self.assertIn("diagnostico carregamento_lento", erro)
        self.assertTrue(90 <= dt < 93, dt)
        self.assertTrue(any(m.startswith("parado diagnostico carregamento_lento") for m in marcas))

    def test_diagnostico_vira_tela_desconhecida_no_renovador(self) -> None:
        from canvas_remote import renovador

        linhas = ["parado diagnostico carregamento_lento decorrido=90s", "parado login nao concluido"]
        self.assertEqual(renovador._erro_de_login(linhas, renovador._paradas(linhas)), "tela_desconhecida")

    def test_sem_reserva_do_login_remoto_volta_a_regra_de_20s(self) -> None:
        obs, erro, marcas, dt = _esperar([(1e9, _obs("desconhecida", _FRASE))], prazo=40)
        self.assertIsNone(obs)
        self.assertTrue(erro.startswith("diagnostico tempo_limite="), erro)
        self.assertTrue(20 <= dt < 23, dt)
        self.assertIn("observado remoto carregamento sem espera propria reserva_login=105s", marcas)


_LOGIN = 180.0   # prova_sessao._LOGIN_BUDGET: o prazo de quem chama _wait_known_remote
_INICIO = 49.0   # maior início de desconhecida medido depois de Entrar (rn-7a5c34c6)
# A reserva vem de uma amostra (38–101 s do Office ao "login concluido", 03–12/12), não de um
# máximo garantido: os testes medem o prazo restante efetivo que sobra para o login remoto.


class OrcamentoDeLoginTest(unittest.TestCase):
    """A espera de 90 s corre dentro dos 180 s de login, que ainda precisam do login remoto."""

    def test_conflito_sem_a_reserva(self) -> None:
        # #73 original (sem reserva): 89 s de carregamento depois do início mais tardio medido.
        reserva = la._RESERVA_LOGIN_REMOTO
        office = _obs("entrar_office365")
        roteiro = [(_INICIO, _obs("desconhecida")), (_INICIO + 89, _obs("desconhecida", _FRASE)), (1e9, office)]
        with patch.object(la, "_RESERVA_LOGIN_REMOTO", 0.0), patch.object(la, "_UNKNOWN_LIMIT", 1e9):
            obs, erro, _m, dt = _esperar(roteiro, prazo=_LOGIN)
        self.assertIs(obs, office)
        restante = _LOGIN - dt
        self.assertTrue(40 <= restante <= 44, restante)  # restante efetivo: ~42 s
        self.assertLess(restante, reserva)

    def test_espera_para_na_reserva_sem_os_20s_extras(self) -> None:
        obs, erro, marcas, dt = _esperar([(15, _obs("desconhecida")), (1e9, _obs("desconhecida", _FRASE))], prazo=_LOGIN)
        self.assertIsNone(obs)
        self.assertIn("carregamento_lento reserva_login", erro)
        restante = _LOGIN - dt
        self.assertTrue(la._RESERVA_LOGIN_REMOTO - 1 <= restante <= la._RESERVA_LOGIN_REMOTO, restante)

    def test_desconhecida_depois_do_carregamento_nao_invade_a_reserva(self) -> None:
        # Carregamento de 15 s a 70 s e depois tela sem frase: a regra de 20 s levaria a t≈90 s
        # (restante 90 s, dentro da reserva); com a correção para em t≈75 s.
        roteiro = [(15, _obs("desconhecida")), (70, _obs("desconhecida", _FRASE)), (1e9, _obs("desconhecida"))]
        obs, erro, _m, dt = _esperar(roteiro, prazo=_LOGIN)
        self.assertIsNone(obs)
        self.assertIn("carregamento_lento reserva_login", erro)
        self.assertGreaterEqual(_LOGIN - dt, la._RESERVA_LOGIN_REMOTO - 1)

    def test_carregamento_visto_ja_dentro_da_reserva_segue_a_regra_anterior(self) -> None:
        # Sem espera própria: 20 s como tela desconhecida (o comportamento anterior ao #73).
        obs, erro, marcas, dt = _esperar([(1e9, _obs("desconhecida", _FRASE))], prazo=100)
        self.assertIsNone(obs)
        self.assertTrue(erro.startswith("diagnostico tempo_limite="), erro)
        self.assertTrue(78 <= 100 - dt <= 80, 100 - dt)  # restante efetivo: ~80 s, sem piora
        self.assertIn("observado remoto carregamento sem espera propria reserva_login=105s", marcas)

    def test_carregamento_curto_ainda_segue(self) -> None:
        office = _obs("entrar_office365")
        roteiro = [(10, _obs("desconhecida")), (45, _obs("desconhecida", _FRASE)), (1e9, office)]
        obs, erro, _m, dt = _esperar(roteiro, prazo=_LOGIN)
        self.assertIs(obs, office)  # 35 s de carregamento: o código anterior ao #73 parava aos 20 s
        self.assertGreaterEqual(_LOGIN - dt, la._RESERVA_LOGIN_REMOTO)

    def test_carregamento_nao_aciona_ajuste_nem_acao(self) -> None:
        chamadas = []

        def ajustar(o):
            chamadas.append(o.state_id)
            return False

        office = _obs("entrar_office365")
        obs, erro, _m, _ = _esperar([(30, _obs("desconhecida", _FRASE)), (1e9, office)], ajustar=ajustar)
        self.assertIs(obs, office)
        self.assertEqual(chamadas, ["entrar_office365"])  # só a tela reconhecida chega ao ajuste

    def test_alternancia_com_desconhecida_tem_teto(self) -> None:
        # Carregamento e desconhecida alternando não estendem a espera sem fim: o limite do
        # carregamento é contado desde a primeira vez, e a desconhecida segue com 20 s.
        carregando, vazia = _obs("desconhecida", _FRASE), _obs("desconhecida")

        class Alterna:
            n = 0

            def __call__(self):
                self.n += 1
                return carregando if (self.n // 5) % 2 == 0 else vazia

        rel = _Relogio()
        inicio = rel.t
        with patch.object(la.time, "monotonic", rel.monotonic), patch.object(la.time, "sleep", rel.sleep):
            with self.assertRaises(RuntimeError):
                la._wait_known_remote(Alterna(), rel.t + 480, lambda _m: None)
        self.assertLessEqual(rel.t - inicio, la._LOADING_LIMIT + la._UNKNOWN_LIMIT + 2)


class SemMudancaParaOutrasTelasTest(unittest.TestCase):
    def test_tela_em_branco_continua_parando_em_20s(self) -> None:
        obs, erro, _m, dt = _esperar([(1e9, _obs("desconhecida", "en ingles (estados unidos)"))])
        self.assertIsNone(obs)
        self.assertTrue(erro.startswith("diagnostico tempo_limite="), erro)
        self.assertTrue(20 <= dt < 23, dt)

    def test_desconectado_volta_na_primeira_leitura_e_para(self) -> None:
        desc = _obs("desconectado", "desconectado sua sessao foi desconectada reconectar")
        obs, erro, _m, dt = _esperar([(1e9, desc)])
        self.assertIs(obs, desc)
        self.assertLess(dt, 1)
        self.assertEqual(la.decide(obs).kind, "parar")

    def test_desconectado_depois_do_carregamento_para_na_hora(self) -> None:
        desc = _obs("desconectado", "desconectado sua sessao foi desconectada " + _FRASE)
        obs, erro, _m, dt = _esperar([(30, _obs("desconhecida", _FRASE)), (1e9, desc)])
        self.assertIs(obs, desc)  # classificado antes: a frase não segura a desconexão
        self.assertLess(dt, 32)
        self.assertEqual(la.decide(obs).kind, "parar")

    def test_erro_explicito_nao_ganha_espera(self) -> None:
        erro_tela = _obs("erro", _FRASE)
        obs, erro, _m, dt = _esperar([(1e9, erro_tela)])
        self.assertIs(obs, erro_tela)
        self.assertLess(dt, 1)
        self.assertEqual(la.decide(obs).kind, "parar")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
