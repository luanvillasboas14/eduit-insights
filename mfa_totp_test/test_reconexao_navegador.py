"""Botão Reconectar num Chromium real (Playwright local) com HTML sintético. Sem rede e sem produção.

O HTML imita o diálogo observado em 23/12 (texto lido do DOM da aba do executor): cartão com ícone,
"Desconectado", a frase de desconexão e o botão "Reconectar"; o link "Capturar logs" fica fora do
cartão, no rodapé da página. A estrutura exata do DOM do Windows App não foi capturada: os casos
cobrem a estrutura plausível e as variações adversas pedidas na revisão.

Cada clique registra o ``id`` do elemento em ``window.cliques``: o teste confere qual elemento
recebeu o clique, não só se algum recebeu.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from canvas_remote import reconexao as rx

try:
    from playwright.sync_api import sync_playwright

    _PW = sync_playwright().start()
    _NAV = _PW.chromium.launch()
except Exception:  # pragma: no cover - sem Chromium local: pula
    _PW = _NAV = None

_AVISO = """<img alt="" src="data:,"><h2>Desconectado</h2>
<p>Sua sessão foi desconectada. Se isso continuar acontecendo, peça ajuda ao seu administrador ou ao suporte técnico.</p>"""
_CABECA = """<style>button,a{display:inline-block;margin:4px;padding:6px}</style>
<script>window.cliques=[];document.addEventListener('click',e=>{const t=e.target.closest('[id]');
window.cliques.push(t?t.id:'?')},true);</script>"""


def _pagina(corpo: str):
    pagina = _NAV.new_page()
    pagina.set_content(f"<html><head>{_CABECA}</head><body>{corpo}</body></html>")
    return pagina


# Cartão como na captura de 23/12: superfície escura de 600x466 centralizada.
_CARTAO = "background:#2b2b2b;color:#fff;width:600px;min-height:300px;margin:120px auto;padding:24px"
_REAL = f"""<div id="app"><div id="fundo"></div>
<div id="cartao" style="{_CARTAO}">{_AVISO}<button id="real">Reconectar</button></div>
<a id="logs" href="#">Capturar logs</a></div>"""


class _Prox:
    """Repassa tudo ao objeto do Playwright; antes do clique, roda ``mutacao`` na página."""

    def __init__(self, alvo, pagina, mutacao):
        self._alvo, self._pagina, self._mutacao = alvo, pagina, mutacao

    def __getattr__(self, nome):
        return getattr(self._alvo, nome)

    def nth(self, i):
        return _Prox(self._alvo.nth(i), self._pagina, self._mutacao)

    def element_handle(self, *a, **k):
        h = self._alvo.element_handle(*a, **k)
        return None if h is None else _Prox(h, self._pagina, self._mutacao)

    def click(self, *a, **k):
        if self._mutacao:
            self._pagina.evaluate(self._mutacao)
        return self._alvo.click(*a, **k)


class _PaginaComMutacao:
    def __init__(self, pagina, mutacao):
        self._pagina, self._mutacao = pagina, mutacao

    def __getattr__(self, nome):
        return getattr(self._pagina, nome)

    def locator(self, sel):
        return _Prox(self._pagina.locator(sel), self._pagina, self._mutacao)


@unittest.skipIf(_NAV is None, "Chromium do Playwright indisponível")
class BotaoNoNavegadorTest(unittest.TestCase):
    def _clicar(self, corpo, mutacao=None):
        pagina = _pagina(corpo)
        try:
            alvo = _PaginaComMutacao(pagina, mutacao) if mutacao else pagina
            erro = None
            try:
                rx.clicar_reconectar(alvo)
            except RuntimeError as exc:
                erro = str(exc)
            leitura = pagina.evaluate(rx._JS_CANVAS)
            return erro, pagina.evaluate("window.cliques"), leitura
        finally:
            pagina.close()

    def test_dialogo_real_clica_o_botao_do_cartao(self) -> None:
        erro, cliques, leitura = self._clicar(_REAL)
        self.assertIsNone(erro)
        self.assertEqual(cliques, ["real"])
        self.assertTrue(rx.dialogo_desconectado(leitura))

    def test_reconnect_em_ingles(self) -> None:
        corpo = _REAL.replace(">Reconectar<", ">Reconnect<").replace("Desconectado", "Disconnected")
        erro, cliques, _l = self._clicar(corpo)
        self.assertEqual((erro, cliques), (None, ["real"]))

    def test_botao_externo_sem_botao_no_cartao_nao_e_aceito(self) -> None:
        corpo = f"""<div id="app"><div id="barra"><button id="externo">Reconectar</button></div>
<div id="cartao">{_AVISO}</div><a id="logs" href="#">Capturar logs</a></div>"""
        erro, cliques, leitura = self._clicar(corpo)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)
        self.assertFalse(rx.dialogo_desconectado(leitura))

    def test_botao_externo_direto_no_body_nao_e_aceito(self) -> None:
        corpo = f"""<button id="externo">Reconectar</button><div id="cartao">{_AVISO}</div>"""
        erro, cliques, leitura = self._clicar(corpo)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)
        self.assertFalse(rx.dialogo_desconectado(leitura))

    def test_botao_externo_e_botao_do_cartao_clica_so_o_do_cartao(self) -> None:
        # O externo divide com o aviso só o #app, que tem outros controles: recusado. O do cartão vale.
        corpo = _REAL.replace('<div id="fundo"></div>', '<div id="fundo"><button id="externo">Reconectar</button></div>')
        erro, cliques, leitura = self._clicar(corpo)
        self.assertEqual((erro, cliques), (None, ["real"]))
        self.assertEqual(leitura["reconectar"], 1)

    def test_botao_externo_em_conteiner_intermediario_sem_outros_controles_nao_e_aceito(self) -> None:
        # Revisão de 23/12 (3ª): o botão fica fora do cartão pintado, mas divide com o aviso um
        # contêiner intermediário que não tem nenhum outro controle visível.
        corpo = f"""<div id="app"><div id="meio">
<div id="cartao" style="{_CARTAO}">{_AVISO}</div><button id="externo">Reconectar</button></div>
<a id="logs" href="#">Capturar logs</a></div>"""
        erro, cliques, leitura = self._clicar(corpo)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)
        self.assertFalse(rx.dialogo_desconectado(leitura))

    def test_sem_superficie_pintada_nao_clica(self) -> None:
        # Nenhum ancestral do aviso pinta um cartão: não há como saber onde termina o diálogo.
        corpo = _REAL.replace(f' style="{_CARTAO}"', "")
        erro, cliques, _l = self._clicar(corpo)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)

    def test_cartao_com_dois_controles_nao_clica(self) -> None:
        # Estrutura real não capturada: um cartão com outro controle ao lado do botão é recusado
        # (parada segura, sem clique), não adivinhado.
        corpo = _REAL.replace('<button id="real">Reconectar</button>',
                              '<button id="real">Reconectar</button><button id="fechar">Fechar</button>')
        erro, cliques, _l = self._clicar(corpo)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)

    def test_reordenacao_antes_do_clique_nunca_clica_outro_elemento(self) -> None:
        corpo = _REAL.replace('<div id="fundo"></div>',
                              '<div id="fundo"><button id="sair">Sair</button><button id="config">Configurações</button></div>')
        # Entre a identificação e o clique, o botão real vai para o fim e outro ocupa a posição dele.
        mutacao = """() => { const r = document.getElementById('real'), s = document.getElementById('sair');
          document.getElementById('fundo').insertBefore(r, s); r.parentElement.insertBefore(s, r);
          const c = document.getElementById('config'); document.getElementById('cartao').appendChild(c);
          window.ordem = [...document.querySelectorAll('button')].map(b => b.id); }"""
        erro, cliques, _l = self._clicar(corpo, mutacao)
        self.assertNotIn("sair", cliques)
        self.assertNotIn("config", cliques)
        self.assertIn(cliques, ([], ["real"]))

    def test_IMPLANTADO_reordenacao_troca_o_alvo_de_nth(self) -> None:
        # Prova de que a mutação acima muda o elemento na posição do botão real (índice 2).
        pagina = _pagina(_REAL.replace('<div id="fundo"></div>',
                         '<div id="fundo"><button id="sair">Sair</button><button id="config">Configurações</button></div>'))
        try:
            antes = pagina.evaluate("[...document.querySelectorAll('button')].map(b => b.id)")
            pagina.evaluate("""() => { const r = document.getElementById('real'), s = document.getElementById('sair');
              document.getElementById('fundo').insertBefore(r, s); r.parentElement.insertBefore(s, r);
              const c = document.getElementById('config'); document.getElementById('cartao').appendChild(c); }""")
            depois = pagina.evaluate("[...document.querySelectorAll('button')].map(b => b.id)")
            self.assertEqual(antes.index("real"), 2)
            self.assertNotEqual(depois[2], "real")
        finally:
            pagina.close()

    def test_botao_substituido_antes_do_clique_nao_clica_o_novo(self) -> None:
        mutacao = """() => { const r = document.getElementById('real'); const n = document.createElement('button');
          n.id = 'novo'; n.textContent = 'Encerrar sessão'; r.replaceWith(n); }"""
        erro, cliques, _l = self._clicar(_REAL, mutacao)
        self.assertEqual(cliques, [])
        self.assertIsNotNone(erro)

    def test_botao_coberto_antes_do_clique_nao_clica_a_cobertura(self) -> None:
        mutacao = """() => { const c = document.createElement('div'); c.id = 'cobertura';
          c.style.cssText = 'position:fixed;inset:0;z-index:9;background:rgba(0,0,0,.01)';
          document.body.appendChild(c); }"""
        erro, cliques, _l = self._clicar(_REAL, mutacao)
        self.assertNotIn("cobertura", cliques)
        self.assertEqual(cliques, [])


_FIXTURE = Path(__file__).resolve().parent / "canvas_remote" / "fixtures" / "desconectado_20261223.html"


@unittest.skipIf(_NAV is None, "Chromium do Playwright indisponível")
class FixtureDoIncidenteTest(unittest.TestCase):
    """Reconstrução sanitizada do diálogo de 23/12 (ver o cabeçalho da fixture: o que é fato e o
    que é inferido). Viewport igual ao da captura."""

    def _pagina(self, html: str):
        pagina = _NAV.new_page(viewport={"width": 1919, "height": 879})
        pagina.set_content(html)
        return pagina

    def _rodar(self, html: str, mutacao=None):
        pagina = self._pagina(html)
        try:
            antes = pagina.evaluate(rx._JS_CANVAS)
            alvo = _PaginaComMutacao(pagina, mutacao) if mutacao else pagina
            erro = None
            try:
                rx.clicar_reconectar(alvo)
            except RuntimeError as exc:
                erro = str(exc)
            return antes, erro, pagina.evaluate("window.cliques")
        finally:
            pagina.close()

    def test_fixture_reconecta_uma_vez_no_botao_do_cartao(self) -> None:
        antes, erro, cliques = self._rodar(_FIXTURE.read_text(encoding="utf-8"))
        self.assertTrue(rx.dialogo_desconectado(antes))
        self.assertEqual(antes["reconectar"], 1)
        self.assertNotEqual(rx.estado_canvas(antes), "utilizavel")
        self.assertEqual(len(antes["canvases"]), 4)
        self.assertEqual((erro, cliques), (None, ["real"]))

    def test_fixture_decisao_completa_e_reconectar(self) -> None:
        antes, _e, _c = self._rodar(_FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(rx.decidir_desconexao(reconectado=False, credencial_recurso=False, dialogo=rx.dialogo_desconectado(antes), restante=300.0), "reconectar")

    def test_fixture_com_fundo_em_camada_irma_e_recusada(self) -> None:
        # Se o fundo escuro estivesse numa camada irmã (não no elemento do texto), não há superfície
        # identificável: recusa, com diagnóstico estrutural, e nenhum clique.
        html = _FIXTURE.read_text(encoding="utf-8").replace("background: #2b2b2b;", "background: none;")
        antes, erro, cliques = self._rodar(html)
        self.assertEqual(cliques, [])
        self.assertFalse(rx.dialogo_desconectado(antes))
        self.assertIn("candidatos=1 validos=0 [sup=n/", erro)

    def test_fixture_botao_externo_no_rodape_com_o_aviso_nao_clica(self) -> None:
        # Um "Reconectar" no rodapé (onde fica "Capturar logs"), fora do cartão: recusado.
        html = _FIXTURE.read_text(encoding="utf-8").replace(
            '<button id="real">Reconectar</button>', "").replace(
            '<a id="capturar" href="#">Capturar logs</a>', '<button id="externo">Reconectar</button>')
        antes, erro, cliques = self._rodar(html)
        self.assertEqual(cliques, [])
        self.assertFalse(rx.dialogo_desconectado(antes))

    def test_fixture_reordenada_antes_do_clique_nao_clica_outro(self) -> None:
        mutacao = """() => { const c = document.getElementById('cartao'), m = document.getElementById('minimizar');
          c.insertBefore(m, c.firstChild); }"""
        _a, erro, cliques = self._rodar(_FIXTURE.read_text(encoding="utf-8"), mutacao)
        self.assertNotIn("minimizar", cliques)
        self.assertIn(cliques, ([], ["real"]))



# 26/12: o texto real da inicialização da VM não foi capturado. A fase ``inicializando_vm`` (única que
# conta tempo para a extensão F) exige o verbo de partida no texto da VM e nenhum sinal contrário.
_VM_INICIO = (
    "Iniciando a máquina virtual...",
    "A máquina virtual está sendo iniciada. Isso pode levar alguns minutos.",
    "A máquina virtual está sendo preparada",
    "Inicializando a máquina virtual",
    "Starting the virtual machine",
    "Your virtual machine is being prepared",
    "Waking up the virtual machine",
)
_VM_ERRO = (
    "Não foi possível iniciar a máquina virtual.",
    "Falha ao iniciar a máquina virtual",
    "A máquina virtual está indisponível",
    "A máquina virtual não está disponível no momento",
    "A máquina virtual foi desalocada",
    "A máquina virtual está desligada",
    "Desligando a máquina virtual",
    "A máquina virtual está parada",
    "Erro ao iniciar a máquina virtual. Tente novamente.",
    "O tempo limite para iniciar a máquina virtual expirou",
    "The virtual machine could not be started",
    "We couldn\u2019t start the virtual machine",
    "Failed to start the virtual machine",
    "Starting the virtual machine failed. Try again.",
    "Error starting virtual machine",
    "The virtual machine is unavailable",
    "Virtual machine stopped",
    "Starting the virtual machine timed out",
    "The virtual machine is shutting down",
    "Unable to start the virtual machine",
    "The virtual machine was deallocated",
)


@unittest.skipIf(_NAV is None, "sem Chromium local")
class FaseDaMaquinaVirtualTest(unittest.TestCase):
    def _ler(self, corpo: str) -> dict:
        pagina = _pagina(f'<div id="app">{corpo}<canvas width="1" height="1"></canvas></div>')
        try:
            return rx.ler(pagina)
        finally:
            pagina.close()

    def test_partida_afirmada_e_inicializacao(self) -> None:
        for texto in _VM_INICIO:
            leitura = self._ler(f"<p>{texto}</p>")
            self.assertEqual((leitura["fase"], leitura["vm"]), ("inicializando_vm", ""), texto)

    def test_mensagem_de_erro_que_cita_a_vm_nunca_e_inicializacao(self) -> None:
        for texto in _VM_ERRO:
            leitura = self._ler(f"<p>{texto}</p>")
            self.assertNotEqual(leitura["fase"], "inicializando_vm", texto)
            self.assertEqual(leitura["vm"], "erro", texto)

    def test_erro_em_outro_elemento_anula_a_partida(self) -> None:
        for extra in ("<p>Não foi possível iniciar a máquina virtual.</p>",
                      "<p>The virtual machine is unavailable</p>"):
            leitura = self._ler(f"<p>Iniciando a máquina virtual...</p>{extra}")
            self.assertEqual((leitura["fase"], leitura["vm"]), ("", "erro"), extra)

    def test_titulo_de_erro_ou_aviso_de_desconexao_anula_a_partida(self) -> None:
        for extra in ("<h2>Erro</h2>", "<h2>Something went wrong</h2>", "<h2>Ocorreu um erro</h2>", _AVISO):
            leitura = self._ler(f"{extra}<p>Starting the virtual machine</p>")
            self.assertNotEqual(leitura["fase"], "inicializando_vm", extra)
            self.assertEqual(leitura["vm"], "bloqueada", extra)

    def test_texto_da_vm_sem_partida_espera_como_conectando(self) -> None:
        for texto in ("Conectando à máquina virtual", "Connecting to the virtual machine"):
            leitura = self._ler(f"<p>{texto}</p>")
            self.assertEqual((leitura["fase"], leitura["vm"]), ("conectando", ""), texto)

    def test_erro_oculto_nao_conta(self) -> None:
        leitura = self._ler('<p style="display:none">Falha ao iniciar a máquina virtual</p>'
                            "<p>Iniciando a máquina virtual...</p>")
        self.assertEqual((leitura["fase"], leitura["vm"]), ("inicializando_vm", ""))

    def test_sem_texto_da_vm_nada_muda(self) -> None:
        self.assertEqual(self._ler("<p>Status da conexão</p>")["fase"], "conectando")
        self.assertEqual(self._ler("<p>Erro</p>")["fase"], "")
        self.assertEqual(self._ler("<p>Erro</p>")["vm"], "")


# REAL (19/12, acesso manual, captura do Windows App): "Status da conexão: Inicialização da máquina
# virtual". As variações de caixa, acento, espaço e divisão em elementos são SINTÉTICAS: a estrutura
# exata do DOM daquela tela não foi capturada.
_REAL_19_12 = "Status da conexão: Inicialização da máquina virtual"
_INICIALIZACAO = (
    f"<p>{_REAL_19_12}</p>",
    "<p>STATUS DA CONEXÃO: INICIALIZAÇÃO DA MÁQUINA VIRTUAL</p>",
    "<p>status da conexão: inicialização da máquina virtual</p>",
    "<p>Status da conexão:&nbsp;&nbsp; Inicialização \n  da\tmáquina   virtual </p>",
    "<p>Status da conexa\u0303o: Inicializac\u0327a\u0303o da ma\u0301quina virtual</p>",  # NFD
    "<p>Status da conexao: Inicializacao da maquina virtual</p>",
    "<div><span>Status da conexão:</span> <span>Inicialização da máquina virtual</span></div>",
    "<p>Status da conexão: <strong>Inicialização</strong> da <em>máquina virtual</em></p>",
    "<div><div>Status da conexão:</div><div><span>Inicialização</span><span> da máquina virtual</span></div></div>",
    "<p><span>Inicialização da</span><span> máquina </span><span>virtual</span></p>",
)
# Pedidos na revisão de 26/12: citam a inicialização, mas ela não está em andamento.
_INICIALIZACAO_ENCERRADA = (
    "Falha na inicialização da máquina virtual.",
    "Erro durante a inicialização da máquina virtual.",
    "Inicialização da máquina virtual cancelada.",
    "Tempo limite de inicialização da máquina virtual.",
    "Inicialização da máquina virtual concluída.",
    "Inicialização da máquina virtual interrompida.",
)
_CANVAS_SESSAO = '<canvas id="sessao" style="width:800px;height:600px;display:block"></canvas>'


def _formas(frase: str) -> tuple[str, ...]:
    """A frase inteira, com o prefixo do status e dividida em elementos (palavra final à parte)."""
    inicio, _, fim = frase.rstrip(".").rpartition(" ")
    return (f"<p>{frase}</p>",
            f"<p>Status da conexão: {frase}</p>",
            f"<p><span>{inicio}</span> <span>{fim}</span></p>",
            f"<div><span>Status da conexão:</span> <b>{inicio}</b> <i>{fim}</i></div>")


@unittest.skipIf(_NAV is None, "sem Chromium local")
class InicializacaoDaVmTest(unittest.TestCase):
    def _ler_html(self, corpo: str) -> dict:
        pagina = _pagina(corpo)
        try:
            return rx.ler(pagina)
        finally:
            pagina.close()

    def _ler(self, corpo: str) -> dict:
        return self._ler_html(f'<div id="app">{corpo}<canvas width="1" height="1"></canvas></div>')

    def test_texto_real_de_19_12_e_inicializacao_em_andamento(self) -> None:
        for corpo in _INICIALIZACAO:
            leitura = self._ler(corpo)
            self.assertEqual((leitura["fase"], leitura["vm"]), ("inicializando_vm", ""), corpo)

    def test_inicializacao_que_falhou_terminou_ou_parou_nunca_estende(self) -> None:
        for frase in _INICIALIZACAO_ENCERRADA:
            for corpo in _formas(frase):
                leitura = self._ler(corpo)
                self.assertNotEqual(leitura["fase"], "inicializando_vm", corpo)

    def test_desfecho_em_elemento_irmao_distante_anula_a_partida(self) -> None:
        longe = "<p>" + "texto neutro " * 40 + "</p>"
        for desfecho in ("Concluída", "Cancelada", "Interrompida", "Falha", "Tempo limite"):
            leitura = self._ler(f"<p>{_REAL_19_12}</p>{longe}<p>{desfecho}</p>")
            self.assertNotEqual(leitura["fase"], "inicializando_vm", desfecho)

    def test_falha_e_erros_encerrados_ainda_contam_como_erro(self) -> None:
        for frase in ("Falha na inicialização da máquina virtual.",
                      "Erro durante a inicialização da máquina virtual.",
                      "Inicialização da máquina virtual cancelada.",
                      "Tempo limite de inicialização da máquina virtual.",
                      "Inicialização da máquina virtual interrompida."):
            self.assertEqual(self._ler(f"<p>{frase}</p>")["vm"], "erro", frase)

    def test_erro_direto_em_conteiner_com_blocos_filhos_continua_erro(self) -> None:
        # Regra anterior a 26/12 (texto próprio do elemento) preservada ao lado do bloco-folha.
        for corpo in ("<div>Falha ao iniciar a máquina virtual<p>Detalhes técnicos</p></div>",
                      "<div>Inicialização da máquina virtual cancelada<p>Código 0x1</p></div>"):
            leitura = self._ler(f"<p>{_REAL_19_12}</p>{corpo}")
            self.assertEqual((leitura["fase"], leitura["vm"]), ("", "erro"), corpo)

    def test_mensagem_oculta_ou_fora_da_tela_nao_conta(self) -> None:
        for estilo in ("display:none", "visibility:hidden", "opacity:0",
                       "position:absolute;left:-10000px;top:0", "position:absolute;top:-5000px"):
            leitura = self._ler(f'<div style="{estilo}"><p>{_REAL_19_12}</p></div>')
            self.assertNotEqual(leitura["fase"], "inicializando_vm", estilo)

    def test_parte_oculta_nao_completa_a_frase(self) -> None:
        leitura = self._ler('<p>Status da conexão: <span style="display:none">Inicialização</span>'
                            " da máquina virtual</p>")
        self.assertNotEqual(leitura["fase"], "inicializando_vm")

    def test_mensagem_persistente_com_a_sessao_pronta_nao_estende(self) -> None:
        leitura = self._ler_html(f"<div><p>{_REAL_19_12}</p>{_CANVAS_SESSAO}</div>")
        self.assertEqual(rx.estado_canvas(leitura), "utilizavel")
        self.assertNotEqual(leitura["fase"], "inicializando_vm")
        self.assertEqual(rx.fase_efetiva(leitura), leitura["fase"])

    def test_mensagem_persistente_com_a_sessao_pronta_so_autoriza_conferir(self) -> None:
        # 26/12: o DOM real entrega os sinais; só sem nenhum sinal contrário a tela remota é conferida.
        for texto in (_REAL_19_12, "Status da conexão: Conectando"):
            leitura = self._ler_html(f"<div><p>{texto}</p>{_CANVAS_SESSAO}</div>")
            self.assertEqual((leitura["bloqueio"], leitura["desfecho"]), (False, False), texto)
            self.assertTrue(rx.fase_persistente_com_sessao(leitura), texto)
        for extra in (_AVISO, "<h2>Erro</h2>", "<p>Cancelada</p>", "<p>Falha</p>"):
            leitura = self._ler_html(f"<div>{extra}<p>{_REAL_19_12}</p>{_CANVAS_SESSAO}</div>")
            self.assertFalse(rx.fase_persistente_com_sessao(leitura), extra)
        for corpo in _INICIALIZACAO_ENCERRADA:
            # Concluída não é erro: com a sessão pronta, a tela pode ser conferida. Os outros desfechos
            # (falha, erro, cancelada, tempo limite, interrompida) nunca autorizam.
            leitura = self._ler_html(f"<div><p>{corpo}</p>{_CANVAS_SESSAO}</div>")
            esperado = "conclu" in corpo.lower()
            self.assertEqual(rx.fase_persistente_com_sessao(leitura), esperado, corpo)
        leitura = self._ler_html(f"<div><p>{_REAL_19_12}</p>{_CANVAS_SESSAO}"
                                 f'<canvas style="width:800px;height:600px;display:block"></canvas></div>')
        self.assertFalse(rx.fase_persistente_com_sessao(leitura))  # dois canvases: ambíguo

    def test_canvas_oculto_com_a_inicializacao_espera_com_extensao(self) -> None:
        oculto = '<canvas style="width:800px;height:600px;display:none"></canvas>'
        leitura = self._ler_html(f"<div><p>{_REAL_19_12}</p>{oculto}</div>")
        self.assertIn(rx.estado_canvas(leitura), ("ausente", "existente"))
        self.assertEqual(leitura["fase"], "inicializando_vm")

    def test_desconexao_ou_dialogo_de_erro_tem_prioridade(self) -> None:
        for extra in (_AVISO, "<h2>Erro</h2>", "<h2>Ocorreu um erro</h2>", "<h2>Something went wrong</h2>"):
            leitura = self._ler(f"{extra}<p>{_REAL_19_12}</p>")
            self.assertNotEqual(leitura["fase"], "inicializando_vm", extra)
            self.assertEqual(leitura["vm"], "bloqueada", extra)

    def test_tela_de_senha_nao_muda_a_leitura_da_fase(self) -> None:
        # A prioridade entre a senha do recurso e a espera é do laço de resource_connect (a ação de
        # clicar vem antes da espera); aqui só se confirma que a leitura do DOM não esconde a senha.
        leitura = self._ler(f'<p>{_REAL_19_12}</p><input type="password">')
        self.assertEqual(leitura["fase"], "inicializando_vm")


class FaseEfetivaTest(unittest.TestCase):
    """Defesa no Python, sem navegador: com a sessão pronta, a inicialização lida não vale mais."""

    _PRONTO = [{"w": 1919, "h": 959, "visivel": True, "unused": False, "marca": False}]
    _OCULTO = [{"w": 1919, "h": 959, "visivel": False, "unused": False, "marca": False}]

    def test_canvas_pronto_rebaixa_a_inicializacao_para_conectando(self) -> None:
        leitura = {"canvases": self._PRONTO, "fase": "inicializando_vm"}
        self.assertEqual(rx.fase_efetiva(leitura), "conectando")

    def test_canvas_oculto_mantem_a_inicializacao(self) -> None:
        leitura = {"canvases": self._OCULTO, "fase": "inicializando_vm"}
        self.assertEqual(rx.fase_efetiva(leitura), "inicializando_vm")

    def test_outras_fases_e_leitura_vazia(self) -> None:
        self.assertEqual(rx.fase_efetiva({"canvases": self._PRONTO, "fase": "conectando"}), "conectando")
        self.assertEqual(rx.fase_efetiva(None), "")
        self.assertEqual(rx.fase_efetiva({"canvases": [], "fase": None}), "")

def tearDownModule():  # noqa: N802
    if _NAV is not None:
        _NAV.close()
        _PW.stop()


if __name__ == "__main__":
    unittest.main()
