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


_REAL = f"""<div id="app"><div id="fundo"></div>
<div id="cartao">{_AVISO}<button id="real">Reconectar</button></div>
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


def tearDownModule():  # noqa: N802
    if _NAV is not None:
        _NAV.close()
        _PW.stop()


if __name__ == "__main__":
    unittest.main()
