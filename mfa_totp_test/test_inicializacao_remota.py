"""Diagnóstico da inicialização do Edge remoto (05/12/2026, p60-20261205).

O canvas ficou preto depois de Entrar no recurso, sem janela de aplicativo na barra do Windows
App, e a prova parou no limite de 20 s de estado desconhecido; minutos depois a mesma sessão
mostrava o Edge recém-iniciado. Estes testes cobrem só o registro: a decisão de parar, o prazo e
as ações continuam iguais; a observação depois do limite não clica, não ajusta a janela, é
limitada e acontece com a ``prova.lock`` ocupada.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from canvas_remote import inicializacao_remota as ini
from canvas_remote import login_actions
from canvas_remote.trava_executor import adquirir, caminho_prova, liberar

_FIXTURES = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "login_linux"


def _bgr(nome: str):
    imagem = cv2.imread(str(_FIXTURES / nome))
    if imagem is None:
        raise FileNotFoundError(_FIXTURES / nome)
    return imagem


def _obs(estado: str) -> login_actions.Observation:
    return login_actions.Observation("u", "u", "e", True, estado, estado == "desconhecida", "")


class _Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def dormir(self, s: float) -> None:
        self.t += s


class SinaisTest(unittest.TestCase):
    def test_canvas_preto_e_claro(self):
        self.assertEqual(ini.canvas_do_bgr(np.zeros((838, 1918, 3), np.uint8)), "preto")
        quase = np.zeros((100, 100, 3), np.uint8)
        quase[0, :] = 255  # 1 % de pixels claros ainda é preto
        self.assertEqual(ini.canvas_do_bgr(quase), "preto")
        self.assertEqual(ini.canvas_do_bgr(_bgr("entrar_office365.png")), "claro")
        self.assertEqual(ini.canvas_do_bgr(_bgr("logon_windows_fslogix.png")), "claro")
        self.assertEqual(ini.canvas_do_bgr(None), "ausente")

    def test_barra_so_conta_janelas_sem_titulo(self):
        class _Pagina:
            def __init__(self, dado):
                self.dado = dado
                self.js = ""

            def evaluate(self, js):
                self.js = js
                if isinstance(self.dado, Exception):
                    raise self.dado
                return self.dado

        pagina = _Pagina({"n": 1, "edge": True})
        self.assertEqual(ini.aplicativos_da_barra(pagina), (1, True))
        self.assertIn('[data-testid="remote-app-tab"]', pagina.js)
        self.assertEqual(ini.aplicativos_da_barra(_Pagina({"n": 0, "edge": False})), (0, False))
        self.assertEqual(ini.aplicativos_da_barra(_Pagina(RuntimeError("x"))), (None, None))

    def test_logon_do_windows(self):
        self.assertTrue(ini.texto_de_logon("Aguarde o(a) FSLogix Apps Services"))
        self.assertFalse(ini.texto_de_logon("Entrar com Office365"))

    def test_linha_sanitizada(self):
        linha = ini.Sinais("preto", 0, False, False).linha()
        self.assertEqual(linha, "canvas=preto aplicativos=0 edge=nao logon=nao")
        self.assertEqual(ini.Sinais("ausente", None, None, False).linha(),
                         "canvas=ausente aplicativos=? edge=? logon=nao")


def _esperar(leituras, sinais_por_leitura, *, deadline=10**12, ajustar=None, ao_limite=None):
    """Roda ``_wait_known_remote`` com relógio simulado (1 s por leitura)."""
    relogio = _Relogio()
    marcas: list[str] = []
    fila = list(leituras)
    sinais_fila = list(sinais_por_leitura)
    lidas = []

    def read():
        relogio.t += 1.0
        obs = fila.pop(0) if len(fila) > 1 else fila[0]
        lidas.append(obs.state_id)
        return obs

    def sinais(_obs):
        return sinais_fila.pop(0) if len(sinais_fila) > 1 else sinais_fila[0]

    with patch.object(login_actions.time, "monotonic", relogio), patch.object(
        login_actions.time, "sleep", relogio.dormir
    ):
        try:
            resultado = login_actions._wait_known_remote(
                read, deadline, marcas.append, ajustar=ajustar, sinais=sinais, ao_limite=ao_limite
            )
            erro = None
        except RuntimeError as exc:
            resultado, erro = None, str(exc)
    return resultado, erro, marcas, relogio, lidas


PRETO = ini.Sinais("preto", 0, False, False)
EDGE = ini.Sinais("claro", 1, True, False)


class EsperaComSinaisTest(unittest.TestCase):
    def test_sucesso_registra_aplicativo_e_reconhecimento(self):
        leituras = [_obs("desconhecida")] * 4 + [_obs("entrar_office365")]
        obs, erro, marcas, _r, _l = _esperar(leituras, [PRETO, PRETO, EDGE, EDGE, EDGE])
        self.assertIsNone(erro)
        self.assertEqual(obs.state_id, "entrar_office365")
        self.assertTrue(any(m.startswith("inicializacao aplicativo surgiu +") for m in marcas), marcas)
        self.assertTrue(any(m.startswith("inicializacao reconhecida estado=entrar_office365") for m in marcas))
        self.assertFalse(any("observacao" in m for m in marcas))

    def test_limite_continua_parando_e_observa_ate_reconhecer(self):
        """05/12: preto até o limite; a prova para igual, mas registra quando o Edge surge."""
        ajustes, capturas = [], []
        leituras = [_obs("desconhecida")] * 30 + [_obs("entrar_office365")]
        sinais = [PRETO] * 27 + [EDGE] * 10

        def ajustar(o):
            ajustes.append(o.state_id)
            return False

        _o, erro, marcas, _r, lidas = _esperar(
            leituras, sinais, ajustar=ajustar, ao_limite=lambda: capturas.append("limite")
        )
        self.assertTrue(erro.startswith("diagnostico"), erro)  # decisão inalterada
        self.assertEqual(capturas, ["limite"])
        parada = next(i for i, m in enumerate(marcas) if m.startswith("parado diagnostico"))
        depois = marcas[parada:]
        self.assertTrue(any(m.startswith("inicializacao no limite aplicativo=nao") for m in depois))
        self.assertTrue(any(m.startswith("inicializacao aplicativo surgiu +") for m in depois))
        self.assertTrue(any(m.startswith("inicializacao reconhecida estado=entrar_office365") for m in depois))
        self.assertTrue(any("observacao encerrada resultado=reconhecida" in m for m in depois))
        # Nenhum ajuste (clique) depois do limite: só as leituras anteriores passaram por ``ajustar``.
        self.assertLess(len(ajustes), len(lidas))
        self.assertNotIn("entrar_office365", ajustes)

    def test_observacao_limitada_sem_reconhecer(self):
        _o, erro, marcas, relogio, _l = _esperar([_obs("desconhecida")], [PRETO])
        self.assertTrue(erro.startswith("diagnostico"))
        self.assertTrue(any("observacao encerrada resultado=nao_reconhecida" in m for m in marcas))
        self.assertTrue(any("aplicativo=nao canvas_claro=nao reconhecida=nao" in m for m in marcas))
        # 20 s de limite + no máximo a observação limitada (mais uma leitura de folga).
        self.assertLessEqual(relogio.t, login_actions._UNKNOWN_LIMIT + ini.OBSERVACAO_APOS_LIMITE + 6)

    def test_observacao_respeita_o_prazo_da_prova(self):
        _o, erro, marcas, relogio, _l = _esperar([_obs("desconhecida")], [PRETO], deadline=40.0)
        self.assertTrue(erro.startswith("diagnostico"))
        self.assertLessEqual(relogio.t, 43.0)
        self.assertTrue(any("observacao encerrada" in m for m in marcas))

    def test_leitura_com_prazo_esgotado_encerra_a_observacao(self):
        chamadas = [0]

        def read():
            chamadas[0] += 1
            raise RuntimeError("tempo esgotado")

        marcas: list[str] = []
        resultado = ini.observar_apos_limite(
            read, lambda _o: PRETO, ini.Cronologia(marcas.append, relogio=lambda: 0.0),
            marcas.append, deadline=10**12, ruido=frozenset({"desconhecida"}),
            relogio=lambda: 0.0, dormir=lambda _s: None,
        )
        self.assertEqual(resultado, "interrompida")
        self.assertEqual(chamadas[0], 1)

    def test_sem_sinais_nada_muda(self):
        relogio = _Relogio()
        marcas: list[str] = []

        def read():
            relogio.t += 1.0
            return _obs("desconhecida")

        with patch.object(login_actions.time, "monotonic", relogio), patch.object(
            login_actions.time, "sleep", relogio.dormir
        ):
            with self.assertRaisesRegex(RuntimeError, "diagnostico"):
                login_actions._wait_known_remote(read, 10**12, marcas.append)
        self.assertFalse(any(m.startswith("inicializacao") for m in marcas))
        self.assertLess(relogio.t, login_actions._UNKNOWN_LIMIT + 3)

    def test_falha_dos_sinais_nao_muda_a_decisao(self):
        def sinais(_o):
            raise RuntimeError("dom")

        relogio = _Relogio()

        def read():
            relogio.t += 1.0
            return _obs("desconhecida") if relogio.t < 5 else _obs("entrar_office365")

        with patch.object(login_actions.time, "monotonic", relogio), patch.object(
            login_actions.time, "sleep", relogio.dormir
        ):
            obs = login_actions._wait_known_remote(read, 10**12, lambda _m: None, sinais=sinais)
        self.assertEqual(obs.state_id, "entrar_office365")


class TravaDuranteObservacaoTest(unittest.TestCase):
    def test_observacao_acontece_com_a_prova_lock_ocupada(self):
        """A prova inteira (login incluído) roda dentro de ``prova_exclusiva``: durante a
        observação depois do limite, outra execução não consegue a ``prova.lock``."""
        from canvas_remote import prova_sessao

        tentativas: list[str] = []

        def conduzir(*_a, **_k):
            def read():
                try:
                    fd = adquirir(caminho_prova(), "prova ja ativa")
                except RuntimeError as exc:
                    tentativas.append(str(exc))
                else:
                    liberar(fd)
                    tentativas.append("livre")
                return _obs("desconhecida")

            ini.observar_apos_limite(
                read, lambda _o: PRETO, ini.Cronologia(lambda _m: None, relogio=lambda: 0.0),
                lambda _m: None, deadline=10**12, ruido=frozenset({"desconhecida"}),
                limite=1.0, relogio=iter([0.0, 0.0, 0.0, 5.0, 5.0, 5.0]).__next__, dormir=lambda _s: None,
            )
            return 1

        with tempfile.TemporaryDirectory() as estado, patch.dict(os.environ, {"SIAA_STATE_DIR": estado}), \
                patch.object(prova_sessao, "_conduzir_prova", conduzir):
            prova_sessao.main(["480"])
        self.assertEqual(tentativas, ["prova ja ativa"])


if __name__ == "__main__":
    unittest.main()
