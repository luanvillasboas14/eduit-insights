"""Extensão F no executor (desligada por padrão). Sem rede, navegador ou subprocesso real.

Três lados sincronizados: a prova comprova (DOM ``inicializando_vm``), o renovador pede o total
ABSOLUTO à API e grava o confirmado num arquivo da execução, e a prova só estende com
min(comprovado, confirmado). Sem confirmação, tudo para no prazo de antes.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from canvas_remote import extensao_vm
from canvas_remote import reconexao as rx
from canvas_remote import renovador as rv
from canvas_remote import resource_connect
from test_reconexao_windows_app import (
    _CANVAS_CAIXA_OCULTA,
    _CANVAS_OCULTOS,
    _CANVAS_PRONTO,
    _LOGIN_VAZIO,
    _Cena,
    _conexao_normal,
    _leitura,
    _parada,
    _snap,
)
from test_renovador import _EXEC, _P10_OK, ApiFalsa, Base, ProcessoFalso

_VM = lambda: (_leitura(_CANVAS_CAIXA_OCULTA, fase="inicializando_vm"), _snap(), "", "carregando")  # noqa: E731


class ExtensaoUnidadeTest(unittest.TestCase):
    def test_maximo_do_ambiente(self) -> None:
        for valor, esperado in (("", 0), ("0", 0), ("240", 240), ("60", 60), ("241", 0), ("-5", 0),
                                ("abc", 0), (" 120 ", 120), ("1e2", 0)):
            self.assertEqual(extensao_vm.maximo_do_ambiente({extensao_vm.ENV_MAX: valor}), esperado, valor)
        self.assertEqual(extensao_vm.maximo_do_ambiente({}), 0)

    def test_degraus_continuidade_teto_e_encerramento(self) -> None:
        e = extensao_vm.Extensao(60)
        novos = [e.observar_vm(t * 0.8) for t in range(0, 200)]
        self.assertEqual([n for n in novos if n is not None], [10, 20, 30, 40, 50, 60])
        self.assertEqual(e.total, 60)
        e2 = extensao_vm.Extensao(240)
        for t in (0.0, 4.0, 8.0):  # 8 s contínuos
            e2.observar_vm(t)
        e2.pausar()
        for t in (30.0, 34.0):  # novo trecho: o salto 8 → 30 não conta
            e2.observar_vm(t)
        self.assertEqual((e2.comprovado, e2.total), (12.0, 10))
        e2.observar_vm(45.0)  # intervalo > 5 s: recomeça o trecho, não soma 11 s
        self.assertEqual(e2.comprovado, 12.0)
        e2.encerrar()
        self.assertFalse(e2.ativa)
        self.assertIsNone(e2.observar_vm(46.0))

    def test_desligada_nao_conta_nada(self) -> None:
        e = extensao_vm.Extensao(0)
        self.assertIsNone(e.observar_vm(0.0))
        self.assertIsNone(e.observar_vm(100.0))
        self.assertEqual((e.total, e.efetiva()), (0, 0))

    def test_efetiva_e_o_minimo_entre_comprovado_e_confirmado(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            arq = str(Path(d) / "x.extensao")
            e = extensao_vm.Extensao(240, arq)
            for t in range(0, 80):
                e.observar_vm(t * 0.8)  # ~63 s → 60
            self.assertEqual(e.total, 60)
            self.assertEqual(e.efetiva(), 0)  # sem arquivo
            extensao_vm.gravar_confirmado(arq, 40)
            self.assertEqual(e.efetiva(), 40)
            extensao_vm.gravar_confirmado(arq, 200)  # API não confirma além do comprovado aqui
            self.assertEqual(e.efetiva(), 60)
            for conteudo in ("{", '{"extensao_s": "60"}', '{"extensao_s": 999}', "[]"):
                Path(arq).write_text(conteudo, encoding="utf-8")
                self.assertEqual(e.efetiva(), 0, conteudo)


class RecursoTest(unittest.TestCase):
    """open_resource com a cena simulada do #118 (relógio falso)."""

    def _rodar(self, passos, prazo, *, maximo, confirmar):
        """``confirmar``: função(total comprovado) -> total confirmado (simula renovador + API)."""
        ext = extensao_vm.reiniciar(maximo, "")
        self.addCleanup(extensao_vm.reiniciar, 0, "")
        cena = _Cena(passos)
        with patch.object(extensao_vm, "ler_confirmado", lambda _a: confirmar(ext.total)):
            status, _f, marcas = cena.rodar(prazo, opcao=True)
        return status, marcas, cena, ext

    def test_desligada_vm_longa_para_no_prazo_de_antes(self) -> None:
        status, marcas, cena, _e = self._rodar(lambda t, c: _VM(), 150.0, maximo=0, confirmar=lambda tot: tot)
        self.assertEqual(status, "parado")
        self.assertTrue(_parada(marcas).startswith("parado tempo esgotado inicializando_vm"))
        self.assertFalse([m for m in marcas if "extensao" in m])
        self.assertAlmostEqual(cena.t, 150.0, delta=1.0)

    def test_confirmada_vm_lenta_que_termina_segue(self) -> None:
        def passos(t, c):
            if t < 260:
                return _VM()
            return _conexao_normal(t - 260 + 2, c)

        status, marcas, cena, ext = self._rodar(passos, 150.0, maximo=240, confirmar=lambda tot: tot)
        self.assertEqual(status, "canvas")
        self.assertEqual((cena.preenchimentos, cena.reconexoes), (1, 0))
        self.assertIn("observado extensao vm total=10s", marcas)
        self.assertGreaterEqual(ext.total, 110)
        self.assertTrue(ext.encerrada)  # credencial do recurso encerrou a extensão

    def test_sem_confirmacao_para_no_prazo_de_antes(self) -> None:
        status, marcas, cena, ext = self._rodar(lambda t, c: _VM(), 150.0, maximo=240, confirmar=lambda tot: 0)
        self.assertEqual(status, "parado")
        self.assertAlmostEqual(cena.t, 150.0, delta=1.0)
        self.assertGreater(ext.total, 0)  # comprovado, mas não confirmado: não estende
        self.assertEqual(cena.preenchimentos, 0)

    def test_teto_de_240(self) -> None:
        status, marcas, cena, ext = self._rodar(lambda t, c: _VM(), 150.0, maximo=240, confirmar=lambda tot: tot)
        self.assertEqual(status, "parado")
        self.assertEqual(ext.total, 240)
        self.assertAlmostEqual(cena.t, 150.0 + 240.0, delta=2.0)
        self.assertEqual([m for m in marcas if m.startswith("observado extensao")][-1], "observado extensao vm total=240s")

    def test_sem_evidencia_de_vm_nao_estende(self) -> None:
        # Canvas oculto/ausente sem a fase: espera curta do #118, sem nenhuma extensão.
        status, marcas, _c, ext = self._rodar(
            lambda t, c: (_leitura(_CANVAS_OCULTOS), _snap(), "", "carregando"), 150.0, maximo=240,
            confirmar=lambda tot: tot)
        self.assertEqual(status, "parado")
        self.assertEqual(ext.total, 0)
        self.assertFalse([m for m in marcas if "extensao" in m])

    def test_vm_depois_da_credencial_do_recurso_nao_estende(self) -> None:
        def passos(t, c):
            if not c.entrou:
                return _conexao_normal(max(t, 2.0), c)
            return _VM()

        status, _m, cena, ext = self._rodar(passos, 150.0, maximo=240, confirmar=lambda tot: tot)
        self.assertEqual(status, "parado")
        self.assertTrue(ext.encerrada)
        self.assertEqual(ext.total, 0)
        self.assertLess(cena.t, 152.0)



class MensagemDeErroDaVmTest(unittest.TestCase):
    """Leitura REAL do DOM (Chromium local, ``reconexao.ler``) dentro da cena do recurso: mensagem de
    erro que cita a máquina virtual nunca conta tempo para a extensão; a partida afirmada conta."""

    @classmethod
    def setUpClass(cls) -> None:
        import test_reconexao_navegador as nav
        if nav._NAV is None or not nav._NAV.is_connected():
            raise unittest.SkipTest("sem Chromium local")
        cls.nav = nav

    def _leitura_real(self, texto: str) -> dict:
        pagina = self.nav._pagina(
            '<div id="app"><canvas style="display:none" width="1919" height="959"></canvas>'
            f"<p>{texto}</p></div>")
        try:
            return rx.ler(pagina)
        finally:
            pagina.close()

    def _rodar(self, leitura: dict):
        ext = extensao_vm.reiniciar(240, "")
        self.addCleanup(extensao_vm.reiniciar, 0, "")
        cena = _Cena(lambda t, c: (leitura, _snap(), "", "carregando"))
        with patch.object(extensao_vm, "ler_confirmado", lambda _a: ext.total):
            status, _f, marcas = cena.rodar(150.0, opcao=True)
        return status, marcas, cena, ext

    def test_erro_que_cita_a_vm_nao_estende_e_para_no_prazo_de_antes(self) -> None:
        for texto in self.nav._VM_ERRO:
            leitura = self._leitura_real(texto)
            self.assertNotEqual(leitura["fase"], "inicializando_vm", texto)
            status, marcas, cena, ext = self._rodar(leitura)
            self.assertEqual(status, "parado", texto)
            self.assertEqual(ext.total, 0, texto)
            self.assertFalse([m for m in marcas if "extensao" in m], texto)
            self.assertLess(cena.t, 152.0, texto)
            self.assertEqual(cena.preenchimentos, 0, texto)

    def test_partida_afirmada_estende(self) -> None:
        leitura = self._leitura_real("Iniciando a máquina virtual...")
        self.assertEqual(leitura["fase"], "inicializando_vm")
        status, marcas, cena, ext = self._rodar(leitura)
        self.assertEqual((status, ext.total), ("parado", 240))
        self.assertAlmostEqual(cena.t, 390.0, delta=2.0)

    def test_partida_com_erro_na_tela_nao_estende(self) -> None:
        leitura = self._leitura_real("Iniciando a máquina virtual...</p><h2>Erro</h2><p>")
        self.assertEqual(leitura["vm"], "bloqueada")
        _s, _m, cena, ext = self._rodar(leitura)
        self.assertEqual(ext.total, 0)
        self.assertLess(cena.t, 152.0)


class InicializacaoReal1912Test(unittest.TestCase):
    """Texto REAL de 19/12 ("Status da conexão: Inicialização da máquina virtual") lido no Chromium
    local e entregue à cena do recurso: só a inicialização em andamento conta tempo para F."""

    @classmethod
    def setUpClass(cls) -> None:
        import test_reconexao_navegador as nav
        if nav._NAV is None or not nav._NAV.is_connected():
            raise unittest.SkipTest("sem Chromium local")
        cls.nav = nav

    def _leitura_real(self, corpo: str, canvas: str = "") -> dict:
        canvas = canvas or '<canvas style="display:none" width="1919" height="959"></canvas>'
        pagina = self.nav._pagina(f'<div id="app">{canvas}{corpo}</div>')
        try:
            return rx.ler(pagina)
        finally:
            pagina.close()

    def _rodar(self, passos):
        ext = extensao_vm.reiniciar(240, "")
        self.addCleanup(extensao_vm.reiniciar, 0, "")
        cena = _Cena(passos)
        with patch.object(extensao_vm, "ler_confirmado", lambda _a: ext.total):
            status, _f, marcas = cena.rodar(150.0, opcao=True)
        return status, marcas, cena, ext

    def _so_leitura(self, leitura):
        return self._rodar(lambda t, c: (leitura, _snap(), "", "carregando"))

    def test_texto_real_estende_ate_o_teto(self) -> None:
        for corpo in self.nav._INICIALIZACAO:
            leitura = self._leitura_real(corpo)
            self.assertEqual(leitura["fase"], "inicializando_vm", corpo)
            status, marcas, cena, ext = self._so_leitura(leitura)
            self.assertEqual((status, ext.total), ("parado", 240), corpo)
            self.assertAlmostEqual(cena.t, 390.0, delta=2.0)

    def test_inicializacao_encerrada_nunca_estende(self) -> None:
        for frase in self.nav._INICIALIZACAO_ENCERRADA:
            for corpo in self.nav._formas(frase):
                leitura = self._leitura_real(corpo)
                _s, marcas, cena, ext = self._so_leitura(leitura)
                self.assertEqual(ext.total, 0, corpo)
                self.assertFalse([m for m in marcas if "extensao" in m], corpo)
                self.assertLess(cena.t, 152.0, corpo)
                self.assertEqual(cena.preenchimentos, 0, corpo)

    def test_desconexao_e_dialogo_de_erro_tem_prioridade(self) -> None:
        for extra in (self.nav._AVISO, "<h2>Erro</h2>", "<h2>Something went wrong</h2>"):
            leitura = self._leitura_real(f"{extra}<p>{self.nav._REAL_19_12}</p>")
            self.assertNotEqual(leitura["fase"], "inicializando_vm", extra)
            _s, _m, cena, ext = self._so_leitura(leitura)
            self.assertEqual(ext.total, 0, extra)

    def test_mensagem_persistente_com_a_sessao_pronta_nao_estende(self) -> None:
        pronto = '<canvas style="width:800px;height:600px;display:block"></canvas>'
        leitura = self._leitura_real(f"<p>{self.nav._REAL_19_12}</p>", canvas=pronto)
        self.assertEqual(rx.estado_canvas(leitura), "utilizavel")
        # A cena devolve uma captura falsa (sem dimensões para o OCR): o reconhecimento é injetado aqui
        # e testado com o OCR real em test_reconexao_windows_app.FasePersistenteComSessaoProntaTest.
        with patch.object(resource_connect, "_tela_remota_reconhecida", lambda _p: "entrar_office"):
            status, marcas, cena, ext = self._so_leitura(leitura)
        self.assertEqual(ext.total, 0)
        self.assertFalse([m for m in marcas if "extensao" in m])
        # 26/12: a tela remota reconhecida em 2 conferências libera a etapa, sem esperar o prazo e sem
        # extensão.
        self.assertEqual(status, "canvas", marcas)
        self.assertLess(cena.t, 20.0)
        self.assertTrue([m for m in marcas if m.startswith("observado sessao pronta com fase conectando")])

    def test_defesa_no_python_fase_antiga_com_canvas_pronto_nao_estende(self) -> None:
        # Leitura forjada: o DOM diria inicializando_vm com a sessão já pronta (o JS não deixa).
        leitura = _leitura(_CANVAS_PRONTO, fase="inicializando_vm")
        _s, marcas, _c, ext = self._so_leitura(leitura)
        self.assertEqual(ext.total, 0)
        self.assertFalse([m for m in marcas if "extensao" in m])

    def test_tela_de_senha_vence_a_espera_e_encerra_a_extensao(self) -> None:
        leitura = self._leitura_real(f"<p>{self.nav._REAL_19_12}</p>")
        self.assertEqual(leitura["fase"], "inicializando_vm")

        def passos(t, c):
            if c.entrou:
                return leitura, _snap(), "", "carregando"  # mensagem que reaparece depois da senha
            return leitura, _LOGIN_VAZIO, "", "carregando"

        _s, _m, cena, ext = self._rodar(passos)
        self.assertEqual(cena.preenchimentos, 1)
        self.assertTrue(cena.entrou)
        self.assertTrue(ext.encerrada)
        self.assertEqual(ext.total, 0)
        self.assertLess(cena.t, 152.0)

    def test_canvas_oculto_com_a_inicializacao_estende(self) -> None:
        leitura = self._leitura_real(f"<p>{self.nav._REAL_19_12}</p>")
        self.assertIn(rx.estado_canvas(leitura), ("ausente", "existente"))
        _s, _m, _c, ext = self._so_leitura(leitura)
        self.assertEqual(ext.total, 240)


class _ApiExt(ApiFalsa):
    def __init__(self, *, confirma=True, **kw) -> None:
        super().__init__(**kw)
        self.confirma = confirma
        self.guardado = 0

    def progresso_extensao(self, execucao_id, etapa, extensao_s):
        self.chamadas.append(("progresso_ext", execucao_id, etapa, extensao_s))
        if not self.disponivel or self.confirma is False:
            return ("ok" if self.disponivel else "falha"), None
        if self.confirma == "encerrada":
            return "encerrada", None
        self.guardado = max(self.guardado, min(extensao_s or 0, 240))
        return "ok", self.guardado

    def pedidos(self):
        return [c[3] for c in self.chamadas if c[0] == "progresso_ext"]


class _Relogio:
    def __init__(self, passo=25.0):
        self.t, self.passo = 0.0, passo

    def __call__(self):
        self.t += self.passo
        return self.t


class _Proc(ProcessoFalso):
    def __init__(self, relogio, *a, **k):
        super().__init__(*a, **k)
        self.relogio, self.sinal_em = relogio, None

    def send_signal(self, s):
        self.sinal_em = self.relogio.t
        super().send_signal(s)

    def terminate(self):
        if self.sinal_em is None:
            self.sinal_em = self.relogio.t
        super().terminate()


_ANTES_DO_RECURSO = _P10_OK[:5]  # até "link direto aberto"
_RECURSO = _P10_OK[5:7]  # preencher senha + entrar no recurso


# F só existe sobre a C negociada: opção C local ligada E prazo_s=660 vindo da API.
_FC = {rv.EXTENSAO_VM_ENV: "1", rv.PRAZOS_C_ENV: "1"}
_OFERTA = {"prazo_s": 660, "extensao_max_s": 240}

class RenovadorTest(Base):
    def _executar(self, env, resposta_extra, linhas, *, api_cls=_ApiExt, travar=True, execucao=_EXEC, **api_kw):
        relogio = _Relogio()
        proc = _Proc(relogio, linhas, 0, travar=travar)
        api = api_cls(sondar={"acao": "renovar", "execucao_id": execucao, "prazo_s": 480, **resposta_extra}, **api_kw)
        ren = self.renovador(api, proc, agora=relogio, espera_sigint_s=0.05, espera_sigterm_s=0.05,
                             espera_sigkill_s=0.05)
        with patch.dict(os.environ, env):
            for chave in (rv.EXTENSAO_VM_ENV, rv.PRAZOS_C_ENV):
                if chave not in env:
                    os.environ.pop(chave, None)
            ren.ciclo()
        return api, proc, (self.iniciados[-1] if self.iniciados else None)

    def test_desligada_com_oferta_da_api_e_identica(self) -> None:
        api, proc, (argv, filho) = self._executar({}, {"extensao_max_s": 240},
                                                  _ANTES_DO_RECURSO + ["observado extensao vm total=60s"],
                                                  api_cls=ApiFalsa)
        self.assertEqual(argv[3], "480")
        self.assertFalse([k for k in filho if "EXTENSAO" in k])
        self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25)
        self.assertNotIn("progresso_ext", api.nomes())

    def test_ligada_sem_oferta_da_api_e_identica(self) -> None:
        for n, extra in enumerate(({}, {"extensao_max_s": 0}, {"extensao_max_s": 300}, {"extensao_max_s": "240"})):
            with self.subTest(extra=extra):
                api, proc, (argv, filho) = self._executar(
                    {rv.EXTENSAO_VM_ENV: "1"}, extra, _ANTES_DO_RECURSO + ["observado extensao vm total=60s"],
                    api_cls=ApiFalsa, execucao=f"rn-0a1b2c3d4e{n:02d}")
                self.assertFalse([k for k in filho if "EXTENSAO" in k])
                self.assertNotIn("progresso_ext", api.nomes())
                self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25)

    def test_servico_nao_vaza_extensao_para_o_filho(self) -> None:
        base = {"PATH": "/usr/bin", "SIAA_PROVA_EXTENSAO_VM_MAX": "240", "SIAA_PROVA_EXTENSAO_VM_ARQUIVO": "/x"}
        self.assertFalse([k for k in rv.ambiente_filho(base) if "EXTENSAO" in k])

    def test_confirmada_estende_o_prazo_duro_e_grava_o_arquivo(self) -> None:
        # Poucas linhas: o relógio falso avança 25 s por leitura e o prazo de 720 s (C) não pode chegar antes.
        linhas = ["t=2.1s login remoto", "2026-12-23T09:00:00 t=40.0s observado extensao vm total=10s",
                                      "observado extensao vm total=120s", "observado extensao vm total=120s"]
        arquivos = []
        original = extensao_vm.gravar_confirmado

        def espiar(caminho, valor):
            arquivos.append((Path(caminho).name, valor))
            original(caminho, valor)

        with patch.object(extensao_vm, "gravar_confirmado", espiar):
            api, proc, (argv, filho) = self._executar(_FC, _OFERTA, linhas)
        self.assertEqual(filho["SIAA_PROVA_EXTENSAO_VM_MAX"], "240")
        self.assertEqual(Path(filho["SIAA_PROVA_EXTENSAO_VM_ARQUIVO"]).name, f"{_EXEC}.extensao")
        self.assertEqual(api.guardado, 120)
        # Granularidade: o relógio falso anda 25 s por leitura (até 4 leituras por volta com envio).
        self.assertTrue(720 + 120 <= proc.sinal_em < 720 + 120 + 4 * 25, proc.sinal_em)
        self.assertEqual(arquivos[0], (f"{_EXEC}.extensao", 0))
        self.assertIn((f"{_EXEC}.extensao", 120), arquivos)
        self.assertFalse(Path(filho["SIAA_PROVA_EXTENSAO_VM_ARQUIVO"]).exists())  # removido no fim
        self.assertEqual(max(api.pedidos()), 120)
        self.assertEqual(sum(1 for c in api.chamadas if c[0] == "concluir"), 1)

    def test_sem_confirmacao_nao_estende(self) -> None:
        api, proc, _i = self._executar(_FC, _OFERTA,
                                       _ANTES_DO_RECURSO + ["observado extensao vm total=200s"], confirma=False)
        self.assertTrue(720 <= proc.sinal_em < 720 + 4 * 25, proc.sinal_em)  # 4 leituras por volta com envio
        self.assertIn(200, api.pedidos())  # pedido reenviado no heartbeat, nunca confirmado

    def test_pedido_depois_da_credencial_do_recurso_e_ignorado(self) -> None:
        linhas = _ANTES_DO_RECURSO + _RECURSO + ["observado extensao vm total=200s"]
        api, proc, _i = self._executar(_FC, _OFERTA, linhas)
        self.assertEqual(max(api.pedidos()), 0)
        self.assertTrue(720 <= proc.sinal_em < 720 + 4 * 25, proc.sinal_em)  # 4 leituras por volta com envio
        corpo = api.conclusao()
        self.assertEqual((corpo["estado"], corpo["erro"]), ("incerta", "prazo_excedido"))

    def test_pedido_acima_do_teto_e_limitado(self) -> None:
        api, _p, _i = self._executar(_FC, {"prazo_s": 660, "extensao_max_s": 60},
                                     _ANTES_DO_RECURSO + ["observado extensao vm total=200s"])
        self.assertEqual(max(api.pedidos()), 60)

    def test_execucao_fantasma_continua_cancelada(self) -> None:
        # Encerrada já no primeiro progresso: a prova nem é criada (fix/execucao-fantasma).
        api, proc, iniciado = self._executar(_FC, _OFERTA, _P10_OK[:3], confirma="encerrada")
        self.assertIsNone(iniciado)
        self.assertEqual(proc.sinais, [])
        self.assertEqual(api.conclusao()["estado"], "cancelada")

    def test_com_c_os_prazos_somam(self) -> None:
        api, proc, (argv, filho) = self._executar(
            {rv.EXTENSAO_VM_ENV: "1", rv.PRAZOS_C_ENV: "1"}, {"prazo_s": 660, "extensao_max_s": 240},
            _ANTES_DO_RECURSO + ["observado extensao vm total=240s"])
        self.assertEqual((argv[3], filho["SIAA_PROVA_LOGIN_S"]), ("660", "300"))
        self.assertTrue(720 + 240 <= proc.sinal_em < 720 + 240 + 3 * 25, proc.sinal_em)

    def test_falha_de_disco_no_arquivo_nao_estende_nem_derruba(self) -> None:
        def falhar(_c, _v):
            raise OSError("disco cheio")

        with patch.object(extensao_vm, "gravar_confirmado", falhar):
            api, proc, _i = self._executar(_FC, _OFERTA,
                                           ["t=2.1s login remoto", "observado extensao vm total=120s"])
        self.assertEqual(api.guardado, 120)  # a API guardou, mas sem o arquivo nada se estende aqui
        self.assertTrue(720 <= proc.sinal_em < 720 + 4 * 25, proc.sinal_em)
        self.assertEqual(sum(1 for c in api.chamadas if c[0] == "concluir"), 1)

    def test_fantasma_no_primeiro_progresso_com_f_nao_cria_prova_nem_deixa_arquivo(self) -> None:
        api = _ApiExt(sondar={"acao": "renovar", "execucao_id": _EXEC, **_OFERTA}, confirma="encerrada",
                      concluir="recusado")
        ren = self.renovador(api, _Proc(_Relogio(), _P10_OK, 0))
        with patch.dict(os.environ, _FC):
            self.assertEqual(ren.ciclo(), "cancelada")
        self.assertEqual(self.iniciados, [])
        self.assertEqual(api.conclusao()["estado"], "cancelada")
        self.assertFalse((self.dir / f"{_EXEC}.extensao").exists())
        self.assertFalse((self.dir / "atual.json").exists())

    def test_oferta_sobre_perfil_a_e_ignorada(self) -> None:
        # Versões misturadas e ativação parcial: em todos, o perfil negociado é A.
        casos = (
            ("F local, C local desligada, API A+F", {rv.EXTENSAO_VM_ENV: "1"}, {"extensao_max_s": 240}),
            ("F local, C local desligada, API C+F", {rv.EXTENSAO_VM_ENV: "1"}, _OFERTA),
            ("F e C locais, API sem a C (480) com F", _FC, {"extensao_max_s": 240}),
            ("F e C locais, API com prazo inválido", _FC, {"prazo_s": 600, "extensao_max_s": 240}),
        )
        for n, (nome, env, extra) in enumerate(casos):
            with self.subTest(nome):
                api, proc, (argv, filho) = self._executar(
                    env, extra, _ANTES_DO_RECURSO + ["observado extensao vm total=200s"],
                    execucao=f"rn-0a1b2c3d4f{n:02d}")
                self.assertEqual(argv[3], "480", nome)
                self.assertFalse([k for k in filho if "EXTENSAO" in k], nome)
                self.assertNotIn("progresso_ext", api.nomes(), nome)
                self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25, (nome, proc.sinal_em))
                self.assertIn("extensao ignorada perfil=A", self.saida.getvalue(), nome)

    def test_c_negociada_sem_f_local_e_so_a_c(self) -> None:
        api, proc, (argv, filho) = self._executar({rv.PRAZOS_C_ENV: "1"}, _OFERTA,
                                                  _ANTES_DO_RECURSO + ["observado extensao vm total=200s"])
        self.assertEqual(argv[3], "660")
        self.assertFalse([k for k in filho if "EXTENSAO" in k])
        self.assertNotIn("progresso_ext", api.nomes())
        self.assertTrue(720 <= proc.sinal_em < 720 + 4 * 25, proc.sinal_em)  # 4 leituras por volta com envio

    def test_executar_direto_com_perfil_a_ignora_extensao(self) -> None:
        relogio = _Relogio()
        proc = _Proc(relogio, _ANTES_DO_RECURSO + ["observado extensao vm total=200s"], 0, travar=True)
        api = _ApiExt()
        ren = self.renovador(api, proc, agora=relogio, espera_sigint_s=0.05, espera_sigterm_s=0.05,
                             espera_sigkill_s=0.05)
        with patch.dict(os.environ, _FC):
            ren.executar(_EXEC, None, rv.PERFIL_A, extensao_max=240)
        self.assertNotIn("progresso_ext", api.nomes())
        self.assertFalse([k for k in self.iniciados[-1][1] if "EXTENSAO" in k])
        self.assertTrue(510 <= proc.sinal_em < 510 + 3 * 25, proc.sinal_em)

    def test_linha_de_extensao_nao_muda_etapa_nem_credencial(self) -> None:
        self.assertIsNone(rv.etapa_da_linha("observado extensao vm total=60s"))
        self.assertFalse(rv.credenciais_na_linha("observado extensao vm total=60s"))


class ProvaGlobalTest(unittest.TestCase):
    def test_prazo_global_soma_so_a_efetiva(self) -> None:
        from canvas_remote import prova_sessao as ps

        relogio = {"t": 0.0}
        recebidos = {}

        def login(timeout):
            relogio["t"] += 400.0  # login (com VM lenta) gastou 400 s
            return 0

        def collect(timeout):
            recebidos["coleta"] = timeout
            return 0

        for efetiva, esperado in ((0, 80.0), (120, 200.0)):
            relogio["t"] = 0.0
            with patch.object(extensao_vm.Extensao, "efetiva", lambda self, v=efetiva: v):
                ps.run_proof(probe=lambda: True, launch=lambda: None, login=login, collect=collect,
                             timeout_sec=480.0, now=lambda: relogio["t"], sleep=lambda s: None, mark=lambda m: None)
            self.assertAlmostEqual(recebidos["coleta"], esperado, delta=0.5)


if __name__ == "__main__":
    unittest.main()
