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
# Captura uniforme (preta, branca, uma cor só): a sessão ainda não desenhou nada. Espera sem ação.
# Vale também depois do login do recurso (em 23/12 o canvas levou 31 s para aparecer; preto visível
# não é o normal). Ao fim, parada ``canvas nao ficou pronto uniforme_<cor>`` (canvas_indisponivel).
LIMITE_CANVAS_UNIFORME_S = 45.0
# Depois do clique em Reconectar, o diálogo pode continuar visível por alguns segundos. Só conta
# como nova desconexão se ele sumir e voltar, ou se continuar visível além deste prazo.
ESPERA_DIALOGO_SAIR_S = 15.0
# Uniforme: >= 99 % dos pixels no mesmo tom (faixas de 8 níveis) e desvio < 6. Medido nas capturas
# reais: a mais uniforme com conteúdo é o Edge em branco (94,8 %, desvio 40).
_UNIFORME_FRACAO = 0.99
_UNIFORME_DESVIO = 6.0

# Estado da execução (um processo ``prova_sessao`` por execução): a reconexão única e a credencial
# do recurso valem para a prova inteira, mesmo que ``open_resource`` seja chamado de novo.
_EXECUCAO = {"reconectado": False, "credencial_recurso": False}


def reiniciar_execucao() -> None:
    """Só para testes (no executor, cada execução é um processo novo)."""
    _EXECUCAO.update(reconectado=False, credencial_recurso=False)


def ja_reconectou() -> bool:
    return _EXECUCAO["reconectado"]


def registrar_reconexao() -> None:
    _EXECUCAO["reconectado"] = True


def credencial_recurso_enviada() -> bool:
    return _EXECUCAO["credencial_recurso"]


def registrar_credencial_recurso() -> None:
    _EXECUCAO["credencial_recurso"] = True

ESTADOS_CANVAS = ("ausente", "existente", "visivel", "utilizavel")


def ligada() -> bool:
    return os.environ.get(OPCAO, "").strip() == "1"


def e_timeout_playwright(exc: BaseException) -> bool:
    """Só o ``TimeoutError`` do Playwright (não o embutido do Python nem outros erros do Playwright)."""
    tipo = type(exc)
    return tipo.__name__ == "TimeoutError" and tipo.__module__.split(".")[0] == "playwright"


# Leitura só do DOM local (o Edge remoto é pixel). Sem texto da página na saída: só marcadores.
# O "diálogo" é o MENOR recipiente comum ao botão e a um aviso de desconexão visível. Ele vale só
# se não for body/html e se o botão for o ÚNICO elemento interativo visível dentro dele: um botão de
# fora compartilha com o aviso um recipiente maior, que contém também outros controles (ou é o
# body), e é recusado (revisão de 23/12: subir 8 ancestrais aceitava botão externo).
_JS_COMUM = r"""
  const NOMES = ['reconectar', 'reconnect'];
  const fold = v => (v || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const visivel = el => { const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) !== 0 && r.width >= 2 && r.height >= 2; };
  const proprio = el => fold([...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent || '').join(' ')).trim();
  const AVISO = t => t === 'desconectado' || t === 'disconnected' || t.includes('sessao foi desconectada')
    || t.includes('session was disconnected') || t.includes('session has been disconnected');
  const INTERATIVOS = 'button,[role=button],a[href],input,select,textarea,[tabindex]:not([tabindex="-1"])';
  const NO_DIALOGO = b => {
    const avisos = [...document.querySelectorAll('body *')].filter(el => visivel(el) && AVISO(proprio(el)));
    for (const a of avisos) {
      let p = b.parentElement;
      while (p && !p.contains(a)) p = p.parentElement;
      if (!p || p === document.body || p === document.documentElement) continue;
      const controles = [...p.querySelectorAll(INTERATIVOS)].filter(visivel);
      if (controles.length === 1 && controles[0] === b) return true;
    }
    return false; };
"""

_JS_CANVAS = r"""() => {""" + _JS_COMUM + r"""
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
    const texto = proprio(el);
    if (!texto) continue;
    if (AVISO(texto)) desconectado = true;
    if (NOMES.includes(texto)) {
      const b = el.closest('button,[role=button]');
      if (b && visivel(b) && !b.disabled && NO_DIALOGO(b)) reconectar += 1; }
    if (texto.includes('maquina virtual') || texto.includes('virtual machine')) fase = 'inicializando_vm';
    else if (!fase && (texto.includes('status da conexao') || texto.includes('connection status')
             || texto.includes('iniciando') || texto.includes('starting'))) fase = 'conectando';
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


_NOMES_RECONECTAR = ("reconectar", "reconnect")
_JS_BOTAO = r"""b => {""" + _JS_COMUM + r"""
  const nome = fold(b.innerText || b.textContent || '').trim();
  return {nome: nome, no_dialogo: NO_DIALOGO(b), conectado: b.isConnected === true,
          habilitado: !b.disabled && b.getAttribute('aria-disabled') !== 'true', visivel: visivel(b)};
}"""
_MAX_BOTOES = 200


def _valido(info) -> bool:
    return (isinstance(info, dict) and info.get("nome") in _NOMES_RECONECTAR and info.get("no_dialogo") is True
            and info.get("conectado") is True and info.get("habilitado") is True and info.get("visivel") is True)


def clicar_reconectar(page) -> None:
    """Um clique no único botão "Reconectar"/"Reconnect" (nome exato) visível, habilitado e dentro
    do diálogo de desconexão. Nenhum, mais de um ou qualquer leitura duvidosa: erro, sem clique.

    A identificação guarda o PRÓPRIO elemento (``ElementHandle``), não a posição ``nth(i)``: se o DOM
    for reordenado, o clique continua no mesmo nó. O nó é conferido de novo logo antes do clique;
    removido, substituído, fora do diálogo ou coberto (o Playwright exige que o ponto do clique
    alcance o próprio elemento), não há clique em nenhum outro elemento: erro."""
    botoes = page.locator("button, [role=button]")
    total = botoes.count()
    if total > _MAX_BOTOES:
        raise RuntimeError("reconectar nao localizado")
    alvos = []
    for i in range(total):
        try:
            h = botoes.nth(i).element_handle(timeout=1500)
            if h is None:
                continue
            info = h.evaluate(_JS_BOTAO)
        except Exception:
            continue
        if _valido(info):
            alvos.append(h)
    if len(alvos) != 1:
        raise RuntimeError("reconectar nao localizado")
    alvo = alvos[0]
    try:
        if not _valido(alvo.evaluate(_JS_BOTAO)):
            raise RuntimeError("reconectar mudou antes do clique")
        alvo.click(timeout=5000)
    except RuntimeError:
        raise
    except Exception as exc:  # nó removido, coberto ou sem resposta: nada foi clicado em outro elemento
        raise RuntimeError(f"reconectar nao clicado {type(exc).__name__}") from None


def imagem_uniforme(bgr) -> str:
    """``preto``, ``branco`` ou ``uniforme`` se a captura não tem conteúdo; vazio se tem."""
    import cv2
    import numpy as np

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return "uniforme"
    cinza = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    faixas = np.bincount((cinza // 8).ravel(), minlength=32)
    if faixas.max() / cinza.size < _UNIFORME_FRACAO or float(cinza.std()) >= _UNIFORME_DESVIO:
        return ""
    media = float(cinza.mean())
    return "preto" if media < 24 else "branco" if media > 232 else "uniforme"


_JS_ESCOLHIDO = r"""el => ({id: el.id || '', marca: (el.id || '').toLowerCase().startsWith('watermark'),
  unused: (el.className || '').toString().split(/\s+/).includes('unused')})"""


def canvas_escolhido_valido(loc) -> bool:
    """O canvas que o ``refresh`` escolheu é o da sessão (nem marca-d'água nem ``unused``)."""
    try:
        info = loc.evaluate(_JS_ESCOLHIDO, timeout=1500)
    except Exception:
        return False
    return isinstance(info, dict) and info.get("marca") is False and info.get("unused") is False
