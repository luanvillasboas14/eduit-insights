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

def tearDownModule():  # noqa: N802
    if _NAV is not None:
        _NAV.close()
        _PW.stop()


if __name__ == "__main__":
    unittest.main()
