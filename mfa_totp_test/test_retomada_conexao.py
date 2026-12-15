"""Retomada única da conexão local (15/12/2026, prova do candidato #80 às 17:44Z).

Sequência real reproduzida: canvas inicialmente disponível (a etapa do recurso devolve "canvas") →
o canvas desaparece → o diálogo local "Nas configurações da sessão" (``.rdp-conn-modal`` com
``#resources-connect``) aparece → volta controlada, uma única vez, à etapa do recurso (que clica
Conectar). Recusas: segunda retomada, credencial já enviada, Conectar já acionado, diálogo desconhecido.

As fronteiras (CDP, captura do canvas, etapa do recurso, laço remoto e ``drive``) são simuladas; o
``execute`` real roda inteiro. Leituras locais só com marcadores (sem texto da tela).
"""

from __future__ import annotations

import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from canvas_remote import canvas_actions as ca
from canvas_remote import login_actions as la
from canvas_remote import login_gate as lg
from canvas_remote import resource_connect as rc
from canvas_remote import windows_app_estado as wae

_URL = "https://windows.cloud.microsoft/webclient/avd/a/b"
_SEM_CANVAS = {"url": _URL, "modal_conexao": False, "conectar_visivel": False, "senha_visivel": False,
               "modais": 0, "desconectado": False, "carregando": False,
               "canvases": [{"w": 0, "h": 0, "unused": True}] * 4}
_DIALOGO = {**_SEM_CANVAS, "modal_conexao": True, "conectar_visivel": True, "modais": 1}
_OUTRO = {**_SEM_CANVAS, "modais": 1}


class _PW:
    def stop(self):
        pass


class _Pagina:
    url = _URL


def _rodar_sem_estado_inicial(recurso, modos, leituras=None):
    return _rodar(recurso, modos, leituras, estado_inicial=False)


def _rodar(recurso, modos, leituras=None, estado_inicial=True):
    """``recurso``: retornos de ``open_resource`` por passagem. ``modos`` por chamada do laço remoto:
    ``dialogo`` (lê até a camada local interromper), ``abre`` (tela remota reconhecida) ou
    ``senha_herdada`` (abertura já depois da senha, e o canvas some durante o ``drive``)."""
    chamadas = {"recurso": 0, "remoto": 0}
    modos = list(modos)

    def open_resource(page, expected, deadline, *, mark):
        chamadas["recurso"] += 1
        return recurso[chamadas["recurso"] - 1]

    def wait_known_remote(read, deadline, mark, ajustar=None, diagnosticar=None):
        chamadas["remoto"] += 1
        modo = modos.pop(0)
        if modo == "dialogo":
            for _ in range(10):
                read()  # captura falha (canvas sumiu) → confere a camada local
            raise AssertionError("a camada local deveria ter interrompido")
        estado = "aprovar_solicitacao" if modo == "senha_herdada" else "escolha_conta"
        return SimpleNamespace(state_id=estado)

    def drive(read, perform, **kw):
        if kw.get("sent"):
            for _ in range(10):
                read()
        return la.Outcome("concluido", "login concluido", 3)

    seq = list(leituras) if leituras is not None else None

    def ler(_page, timeout_ms=1500):
        return seq.pop(0) if seq and len(seq) > 1 else (seq[0] if seq else _DIALOGO)

    saida = io.StringIO()
    with contextlib.ExitStack() as pilha:
        for alvo, nome, valor in (
            (ca, "open_direct_link", lambda cdp, target: (_PW(), _Pagina(), False)),
            (ca, "refresh", lambda page, **k: (_ for _ in ()).throw(RuntimeError("canvas remoto sem dimensao valida"))),
            (lg, "readiness_line", lambda: "pronto"),
            (la, "configured_entry", lambda: _URL),
            (la, "configured_account", lambda: "conta"),
            (la, "settle_after_local", lambda page, *a, **k: page),
            (la, "_diagnosticar_windows_app", lambda page, mark: None),
            (la, "_wait_known_remote", wait_known_remote),
            (la, "drive", drive),
            (la, "_registrar_parada", lambda *a, **k: None),
            (la, "_guardar_diagnostico", lambda *a, **k: False),
            (rc, "fluxo_linux", lambda: True),
            (rc, "read_resource_snapshot", lambda page, expected: None),
            (rc, "canvas_dispensa_recurso", lambda up, snap: False),
            (rc, "open_resource", open_resource),
            (wae, "ler", ler),
        ):
            pilha.enter_context(patch.object(alvo, nome, valor))
        if estado_inicial:
            pilha.enter_context(patch.object(la, "estado_inicial", lambda *a, **k: "sessao_ativa"))
        pilha.enter_context(contextlib.redirect_stdout(saida))
        rc_ = la.execute("http://127.0.0.1:9222", timeout_sec=120)
    return rc_, chamadas, saida.getvalue()


class SequenciaDe15DezTest(unittest.TestCase):

    def test_canvas_some_dialogo_aparece_e_retoma_uma_vez(self) -> None:
        rc_, n, log = _rodar([("canvas", set(), False), ("canvas", {"configuracoes_sessao"}, False)],
                             ["dialogo", "abre"], leituras=[_SEM_CANVAS, _DIALOGO])
        self.assertEqual(rc_, 0, log)
        self.assertEqual((n["recurso"], n["remoto"]), (2, 2))
        self.assertIn("observado camada local dialogo:configuracoes_sessao", log)
        self.assertEqual(log.count("retomada conexao local unica"), 1)
        self.assertNotIn("parado", log)

    def test_segunda_retomada_recusada(self) -> None:
        rc_, n, log = _rodar([("canvas", set(), False), ("canvas", {"configuracoes_sessao"}, False)],
                             ["dialogo", "dialogo"])
        self.assertEqual(rc_, 1)
        self.assertEqual(n["recurso"], 2)
        self.assertIn("retomada recusada retomada ja feita", log)
        self.assertIn("parado camada local ativa dialogo:configuracoes_sessao", log)

    def test_recusa_com_credencial_do_recurso_enviada(self) -> None:
        rc_, n, log = _rodar([("canvas", {"login_recurso"}, True)], ["dialogo"])
        self.assertEqual((rc_, n["recurso"]), (1, 1))
        self.assertIn("retomada recusada credencial ja enviada", log)

    def test_recusa_com_senha_remota_ja_enviada(self) -> None:
        rc_, n, log = _rodar([("canvas", set(), False)], ["senha_herdada"])
        self.assertEqual((rc_, n["recurso"]), (1, 1))
        self.assertIn("retomada recusada credencial ja enviada", log)

    def test_recusa_com_conectar_ja_acionado(self) -> None:
        rc_, n, log = _rodar([("canvas", {"configuracoes_sessao"}, False)], ["dialogo"])
        self.assertEqual((rc_, n["recurso"]), (1, 1))
        self.assertIn("retomada recusada conectar ja acionado", log)

    def test_dialogo_desconhecido_interrompe_sem_retomar(self) -> None:
        rc_, n, log = _rodar([("canvas", set(), False)], ["dialogo"], leituras=[_OUTRO])
        self.assertEqual((rc_, n["recurso"]), (1, 1))
        self.assertIn("retomada recusada estado dialogo:outro nao retomavel", log)
        self.assertIn("parado camada local ativa dialogo:outro", log)

    def test_sessao_desconectada_interrompe_sem_retomar(self) -> None:
        rc_, _n, log = _rodar([("canvas", set(), False)], ["dialogo"],
                              leituras=[{**_SEM_CANVAS, "desconectado": True}])
        self.assertEqual(rc_, 1)
        self.assertIn("parado camada local ativa desconectada", log)


class EscolhaPeloEstadoInicialTest(unittest.TestCase):

    def test_dialogo_estavel_no_inicio_vai_ao_recurso_sem_dispensa_por_canvas(self) -> None:
        with patch.object(la, "estado_inicial", lambda *a, **k: "dialogo:configuracoes_sessao"), \
                patch.object(rc, "canvas_dispensa_recurso", lambda up, snap: True):
            rc_, n, log = _rodar_sem_estado_inicial([("canvas", {"configuracoes_sessao"}, False)], ["abre"])
        self.assertEqual((rc_, n["recurso"]), (0, 1), log)
        self.assertIn("estado inicial dialogo:configuracoes_sessao; etapa do recurso", log)
        self.assertNotIn("conexao do recurso nao repetida", log)

    def test_ambiguidade_inicial_para_sem_acao(self) -> None:
        with patch.object(la, "estado_inicial", lambda *a, **k: None):
            rc_, n, _log = _rodar_sem_estado_inicial([("canvas", set(), False)], ["abre"])
        self.assertEqual((rc_, n["recurso"], n["remoto"]), (1, 0, 0))


class MotivoSemRetomadaTest(unittest.TestCase):

    def test_regras(self) -> None:
        exc = la.CamadaLocalAtiva("dialogo:configuracoes_sessao")
        base = dict(retomada_feita=False, credencial_enviada=False, conectar_acionado=False, prazo_esgotado=False)
        self.assertIsNone(la.motivo_sem_retomada(exc, **base))
        self.assertEqual(la.motivo_sem_retomada(RuntimeError("tempo esgotado"), **base), "nao e camada local")
        self.assertEqual(la.motivo_sem_retomada(exc, **{**base, "prazo_esgotado": True}), "prazo esgotado")
        self.assertEqual(la.motivo_sem_retomada(la.CamadaLocalAtiva("dialogo:login_recurso"), **base),
                         "estado dialogo:login_recurso nao retomavel")


class EstadoInicialTest(unittest.TestCase):

    def _relogio(self):
        t = {"v": 0.0}
        return (lambda: t["v"]), (lambda s: t.__setitem__("v", t["v"] + s))

    def test_instavel_espera_e_segue_no_dialogo_estavel(self) -> None:
        agora, dormir = self._relogio()
        ativa = {**_SEM_CANVAS, "canvases": [{"w": 1919, "h": 959}]}
        seq = iter([ativa, _SEM_CANVAS, ativa, _DIALOGO, _DIALOGO])
        marcas = []
        estado = la.estado_inicial(lambda: next(seq), marcas.append, 1e9, dormir=dormir, agora=agora)
        self.assertEqual(estado, "dialogo:configuracoes_sessao")
        self.assertTrue(any(m.startswith("windows_app estado=instavel") for m in marcas))

    def test_ambiguidade_persistente_interrompe(self) -> None:
        agora, dormir = self._relogio()
        dois = {**_SEM_CANVAS, "canvases": [{"w": 1918, "h": 838}, {"w": 1919, "h": 959}]}
        marcas = []
        self.assertIsNone(la.estado_inicial(lambda: dois, marcas.append, 1e9, dormir=dormir, agora=agora))
        self.assertEqual(marcas[-1], "parado windows_app estado canvas_ambiguo")

    def test_pagina_em_branco_ou_ilegivel_segue_o_fluxo_existente(self) -> None:
        for leitura in (_SEM_CANVAS, None):
            agora, dormir = self._relogio()
            marcas = []
            self.assertEqual(la.estado_inicial(lambda: leitura, marcas.append, 1e9, dormir=dormir, agora=agora),
                             "indefinido")
            self.assertFalse(any(m.startswith("parado") for m in marcas))

    def test_dialogo_desconhecido_inicial_interrompe(self) -> None:
        agora, dormir = self._relogio()
        marcas = []
        self.assertIsNone(la.estado_inicial(lambda: _OUTRO, marcas.append, 1e9, dormir=dormir, agora=agora))
        self.assertEqual(marcas[-1], "parado windows_app estado dialogo:outro")

    def test_renovador_mapeia(self) -> None:
        from canvas_remote import renovador
        r = renovador.resultado_da_prova(["login remoto", "parado windows_app estado canvas_ambiguo"], 1)
        self.assertEqual((r.erro, r.credenciais_enviadas), ("tela_desconhecida", False))


if __name__ == "__main__":
    unittest.main()
