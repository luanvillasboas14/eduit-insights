"""Estado do Windows App pela página LOCAL (DOM do cliente web), sem OCR e sem ação.

15/12/2026 (prova do candidato #80, 17:44Z): o executor entrou no reconhecimento remoto com um canvas
1919x959 visível; segundos depois o Windows App voltou ao diálogo "Nas configurações da sessão"
(``div.rdp-conn-modal`` com ``#resources-connect``) e os quatro canvas do cliente ficaram
``display:none`` com a classe ``unused`` (``canvas#canvas a0``/``b0`` e ``watermarkingCanvas a``/``b``,
estrutura normal do cliente, não resíduo). O laço remoto só olhava o canvas e tratou o diálogo como
"canvas ausente/carregando" até a parada de 20 s.

Este módulo classifica a camada local em:
``autenticacao_microsoft``, ``catalogo``, ``carregando``, ``desconectada``,
``dialogo:configuracoes_sessao``, ``dialogo:login_recurso``, ``dialogo:outro``, ``sessao_ativa`` e
``desconhecido``. Só lê o DOM do Windows App (o Edge remoto é pixel dentro do canvas e nunca é lido).
A leitura não devolve texto da tela: só marcadores booleanos, contagens e tamanhos.
"""

from __future__ import annotations

import time
from urllib.parse import urlsplit

ESTADOS = (
    "autenticacao_microsoft", "catalogo", "carregando", "desconectada", "dialogo:configuracoes_sessao",
    "dialogo:login_recurso", "dialogo:outro", "sessao_ativa", "desconhecido",
)
LOCAIS_CONHECIDOS = ("desconectada", "dialogo:configuracoes_sessao", "dialogo:login_recurso")

_JS = r"""() => {
  const visivel = el => { if (!el) return false; const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el); return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden'; };
  const texto = ((document.body && document.body.innerText) || '').toLowerCase();
  const modais = [...document.querySelectorAll('.rdp-conn-modal,[role=dialog],[role=alertdialog],[aria-modal=true],dialog[open]')].filter(visivel);
  const conectar = document.querySelector('#resources-connect');
  const senha = [...document.querySelectorAll('input[type=password]')].some(visivel);
  const canvases = [...document.querySelectorAll('canvas')].map(c => { const r = c.getBoundingClientRect();
    return {w: Math.round(r.width), h: Math.round(r.height),
            unused: (c.className || '').toString().split(/\s+/).includes('unused')}; });
  return {
    modal_conexao: !!document.querySelector('.rdp-conn-modal') && visivel(document.querySelector('.rdp-conn-modal')),
    conectar_visivel: visivel(conectar),
    senha_visivel: senha,
    modais: modais.length,
    desconectado: texto.includes('desconectado') || texto.includes('disconnected'),
    carregando: /carregar seu aplicativo|loading your app|conectando|connecting|iniciando sess|starting/.test(texto),
    canvases: canvases,
    carregada_ha_s: Math.round((Date.now() - performance.timeOrigin) / 1000),
  };
}"""


def ler(page, timeout_ms: int = 1500) -> dict | None:
    """Leitura única do DOM local; None se a página não responder. Nenhuma ação."""
    try:
        return {"url": page.url or "", **page.evaluate(_JS)}
    except Exception:
        return None


def classificar(leitura: dict | None) -> str:
    """Função pura sobre a leitura (testável offline). A ordem vai do mais específico ao mais geral."""
    if not leitura:
        return "desconhecido"
    partes = urlsplit(leitura.get("url") or "")
    host, caminho = (partes.hostname or "").lower(), partes.path or ""
    if host.startswith("login.") and ("microsoftonline" in host or "live.com" in host):
        return "autenticacao_microsoft"
    if host != "windows.cloud.microsoft":
        return "desconhecido"
    if leitura.get("senha_visivel"):
        return "dialogo:login_recurso"
    if leitura.get("conectar_visivel") or leitura.get("modal_conexao"):
        return "dialogo:configuracoes_sessao"
    if "/webclient/avd/" not in caminho:
        return "catalogo"
    if leitura.get("desconectado"):
        return "desconectada"
    if leitura.get("modais", 0) > 0:
        return "dialogo:outro"
    ativos = [c for c in leitura.get("canvases") or () if c.get("w", 0) >= 400 and c.get("h", 0) >= 300]
    if len(ativos) == 1:
        return "sessao_ativa"
    if not ativos and leitura.get("carregando"):
        return "carregando"
    return "desconhecido"


def estado_estavel(ler_uma, *, leituras: int = 4, intervalo: float = 1.0, dormir=time.sleep) -> tuple[str, str]:
    """(estado, nota). Estável = duas leituras seguidas iguais; senão ``instavel`` com a sequência.
    Só leitura: serve ao diagnóstico inicial antes de qualquer decisão."""
    vistos: list[str] = []
    for i in range(leituras):
        if i:
            dormir(intervalo)
        vistos.append(classificar(ler_uma()))
        if len(vistos) >= 2 and vistos[-1] == vistos[-2]:
            return vistos[-1], ",".join(vistos)
    return "instavel", ",".join(vistos)
