"""Reconexão do Windows App e estado do canvas na etapa do recurso. Opção ``SIAA_RECONEXAO_WINDOWS_APP``.

Incidentes de 22/12 e 23/12/2026 (aberturas das 07:30): depois do login Microsoft local, o canvas do
cliente apareceu com caixa 1919x959. A captura (``canvas_actions.refresh``, ``loc.screenshot`` de
15 s) esperou o canvas ficar visível e estourou com ``playwright TimeoutError`` ("element is not
visible"). Essa exceção não é ``RuntimeError``, derrubou a prova com rc=1 e virou ``saida_inesperada``.
A aba ficou no diálogo "Desconectado" ("Sua sessão foi desconectada…", botões "Reconectar" e
"Capturar logs"), com os quatro canvas ``display:none`` e a classe ``unused``. Em 23/12, às 09:08 BRT,
um único clique em Reconectar levou a "Status da conexão: Abrindo porta remota" (2 s) e ao login do
recurso (5 s), caminho normal das aberturas boas. Em 14/11/2026 o mesmo botão deixou o canvas preto
(2 de 2). Por isso o clique é único, só antes de qualquer credencial do recurso, e um canvas que não
fica utilizável depois dele para com diagnóstico, sem nova tentativa.

Com a opção desligada (padrão), nada aqui é chamado e ``open_resource`` segue igual ao implantado.
"""

from __future__ import annotations

import os

OPCAO = "SIAA_RECONEXAO_WINDOWS_APP"

# Prazo restante do login necessário para valer a pena reconectar: login do recurso (~10 s) e
# login remoto (~80 s nas medições de 21/12 e 23/12). Abaixo disso, a parada é imediata e explícita.
RESERVA_RECONEXAO_S = 90.0
# Canvas existente mas não utilizável, sem diálogo nem fase de conexão reconhecida: espera curta
# (a troca normal de canvas leva até ~1 s; o "abrindo porta" tem espera própria).
LIMITE_CANVAS_OCULTO_S = 30.0

ESTADOS_CANVAS = ("ausente", "existente", "visivel", "utilizavel")


def ligada() -> bool:
    return os.environ.get(OPCAO, "").strip() == "1"


def e_timeout_playwright(exc: BaseException) -> bool:
    """Só o ``TimeoutError`` do Playwright (não o embutido do Python nem outros erros do Playwright)."""
    tipo = type(exc)
    return tipo.__name__ == "TimeoutError" and tipo.__module__.split(".")[0] == "playwright"


# Leitura só do DOM local (o Edge remoto é pixel). Sem texto da página na saída: só marcadores.
_JS_CANVAS = r"""() => {
  const fold = v => (v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const visivel = el => { const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) !== 0 && r.width >= 2 && r.height >= 2; };
  const canvases = [...document.querySelectorAll('canvas')].map(c => {
    const r = c.getBoundingClientRect();
    let opaco = true;
    for (let p = c; p; p = p.parentElement) { const s = getComputedStyle(p);
      if (s.display === 'none' || s.visibility === 'hidden' || Number(s.opacity) === 0) { opaco = false; break; } }
    const cv = c.checkVisibility ? c.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : opaco;
    return {w: Math.round(r.width), h: Math.round(r.height), visivel: !!(cv && opaco),
            unused: (c.className || '').toString().split(/\s+/).includes('unused'),
            marca: (c.id || '').toLowerCase().startsWith('watermark')};
  });
  let desconectado = false, reconectar = 0, fase = '';
  for (const el of document.querySelectorAll('body *')) {
    if (!visivel(el)) continue;
    const proprio = fold([...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent || '').join(' ')).trim();
    if (!proprio) continue;
    if (proprio === 'desconectado' || proprio === 'disconnected' || proprio.includes('sessao foi desconectada')
        || proprio.includes('session was disconnected') || proprio.includes('session has been disconnected')) desconectado = true;
    if ((proprio === 'reconectar' || proprio === 'reconnect')) {
      const b = el.closest('button,[role=button]'); if (b && visivel(b) && !b.disabled) reconectar += 1; }
    if (proprio.includes('maquina virtual') || proprio.includes('virtual machine')) fase = 'inicializando_vm';
    else if (!fase && (proprio.includes('status da conexao') || proprio.includes('connection status')
             || proprio.includes('iniciando') || proprio.includes('starting'))) fase = 'conectando';
  }
  return {canvases, desconectado, reconectar, fase};
}"""


def ler(page) -> dict | None:
    """Leitura única do frame principal; None se a página não responder. Nenhuma ação."""
    try:
        leitura = page.evaluate(_JS_CANVAS)
    except Exception:
        return None
    return leitura if isinstance(leitura, dict) else None


def estado_canvas(leitura: dict | None) -> str:
    """``ausente``: nenhum canvas de sessão no DOM. ``existente``: no DOM sem caixa útil (``display:none``,
    ``unused``). ``visivel``: caixa útil e visível, mas não identificado sem ambiguidade. ``utilizavel``:
    exatamente um canvas de sessão (não marca-d'água) visível com caixa ≥ 400x300 e sem ``unused``."""
    if not leitura:
        return "ausente"
    sessao = [c for c in leitura.get("canvases") or () if not c.get("marca")]
    if not sessao:
        return "ausente"
    grandes = [c for c in sessao if c.get("w", 0) >= 400 and c.get("h", 0) >= 300]
    visiveis = [c for c in grandes if c.get("visivel") is True]
    if not visiveis:
        return "existente"
    prontos = [c for c in visiveis if not c.get("unused")]
    return "utilizavel" if len(prontos) == 1 else "visivel"


def dialogo_desconectado(leitura: dict | None) -> bool:
    """O diálogo real: aviso de desconexão visível e exatamente um botão Reconectar habilitado."""
    return bool(leitura) and leitura.get("desconectado") is True and leitura.get("reconectar") == 1


def decidir_desconexao(*, reconectado: bool, credencial_recurso: bool, dialogo: bool,
                       restante: float) -> str:
    """``reconectar`` ou o motivo da parada (texto curto, vai para ``parado desconectado <motivo>``)."""
    if reconectado:
        return "persistente apos reconectar"
    if credencial_recurso:
        return "apos credencial do recurso"
    if not dialogo:
        return "sem dialogo reconhecido"
    if restante < RESERVA_RECONEXAO_S:
        return f"sem prazo para reconectar restante={restante:.0f}s"
    return "reconectar"


def clicar_reconectar(page) -> None:
    """Um clique no único botão Reconectar visível e habilitado; qualquer ambiguidade levanta erro."""
    botao = page.get_by_role("button", name="Reconectar", exact=True)
    if botao.count() != 1 or not botao.first.is_visible() or not botao.first.is_enabled():
        raise RuntimeError("reconectar nao localizado")
    botao.first.click(timeout=5000)
