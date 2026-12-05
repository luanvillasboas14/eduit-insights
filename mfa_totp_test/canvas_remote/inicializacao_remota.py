"""Cronologia sanitizada da inicialização do Edge remoto, depois de Entrar no recurso.

05/12/2026 (p60-20261205): depois de Entrar no recurso o canvas ficou preto, sem janela de
aplicativo remoto na barra do Windows App, e a prova parou no limite de 20 s de estado
desconhecido. Cerca de 4 min depois, a mesma sessão mostrava o Edge recém-iniciado na página de
login do SIAA. O quanto a abertura demorou não estava medido: 21 execuções reconheceram a tela
6,8–12,9 s depois do primeiro estado desconhecido e 8 pararam no limite, sem caso intermediário.

Este módulo só observa e registra; não muda decisão nem prazo:
- durante a espera, cada mudança dos sinais vira uma linha ``inicializacao ...`` com o tempo
  desde o início da espera (canvas preto/claro, número de janelas remotas na barra, se uma
  delas é o Edge, texto de logon do Windows);
- depois do limite, a prova ainda para, mas antes observa por um tempo limitado, sem clique,
  sem tecla e sem navegação, dentro da mesma ``prova.lock`` (a prova inteira roda em
  ``prova_exclusiva``), e registra quando o aplicativo surge e quando a tela é reconhecida.

Sanitização: nenhum texto da tela, título de janela, conta ou URL é registrado; só contagens,
booleanos, estado classificado e tempos.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

# Observação depois do limite de estado desconhecido. Limitada também pelo prazo da prova.
OBSERVACAO_APOS_LIMITE = 90.0
INTERVALO = 2.0
# Canvas "preto": menos de 2 % dos pixels acima do nível 16 (a captura da parada de 05/12 tinha
# 0,17 %; a tela carregada, 99,8 %).
_NIVEL_PRETO = 16
_FRACAO_PRETO = 0.02

# Barra do Windows App: cada janela de aplicativo remoto é um botão com este data-testid (DOM lido
# em 05/12/2026, só leitura). Só a contagem e se uma delas é o Edge saem daqui; o título não.
_JS_APLICATIVOS = r"""() => {
  const abas = [...document.querySelectorAll('[data-testid="remote-app-tab"]')];
  return {n: abas.length, edge: abas.some(a => /microsoft\W*edge/i.test(a.getAttribute('aria-label') || ''))};
}"""


@dataclass(frozen=True)
class Sinais:
    canvas: str  # "preto", "claro" ou "ausente"
    aplicativos: int | None  # janelas de aplicativo remoto na barra; None = ilegível
    edge: bool | None
    logon: bool  # texto de logon/logoff do Windows lido no canvas

    def linha(self) -> str:
        apps = "?" if self.aplicativos is None else str(self.aplicativos)
        edge = "?" if self.edge is None else ("sim" if self.edge else "nao")
        return f"canvas={self.canvas} aplicativos={apps} edge={edge} logon={'sim' if self.logon else 'nao'}"

    @property
    def aplicativo_presente(self) -> bool:
        return bool(self.aplicativos)


def canvas_do_bgr(bgr) -> str:
    """'preto' ou 'claro' pela fração de pixels acima do nível de preto."""
    import cv2

    if bgr is None or getattr(bgr, "size", 0) == 0:
        return "ausente"
    cinza = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    fracao = float((cinza > _NIVEL_PRETO).mean())
    return "preto" if fracao < _FRACAO_PRETO else "claro"


def aplicativos_da_barra(page) -> tuple[int | None, bool | None]:
    """Contagem de janelas remotas na barra do Windows App. Só lê o DOM."""
    try:
        dado = page.evaluate(_JS_APLICATIVOS)
        return int(dado["n"]), bool(dado["edge"])
    except Exception:
        return None, None


def texto_de_logon(blob: str) -> bool:
    from canvas_remote.login_actions import _STATUS_LOGON
    from remoteapp_ocr import normalize_text

    texto = normalize_text(blob or "")
    return any(token in texto for token in _STATUS_LOGON)


def ler_sinais(page, vista, blob: str) -> Sinais:
    canvas = canvas_do_bgr(getattr(vista, "bgr", None)) if vista is not None else "ausente"
    aplicativos, edge = aplicativos_da_barra(page)
    return Sinais(canvas, aplicativos, edge, texto_de_logon(blob))


class Cronologia:
    """Marca só as transições, com o tempo desde o início da espera."""

    def __init__(self, mark, relogio=time.monotonic) -> None:
        self._mark = mark
        self._relogio = relogio
        self.inicio = relogio()
        self.ultimo: Sinais | None = None
        self.aplicativo_em: float | None = None
        self.claro_em: float | None = None
        self.reconhecida_em: float | None = None

    def decorrido(self) -> float:
        return self._relogio() - self.inicio

    def registrar(self, sinais: Sinais | None) -> None:
        if sinais is None:
            return
        t = self.decorrido()
        if self.aplicativo_em is None and sinais.aplicativo_presente:
            self.aplicativo_em = t
            self._mark(f"inicializacao aplicativo surgiu +{t:.1f}s {sinais.linha()}")
        if self.claro_em is None and sinais.canvas == "claro":
            self.claro_em = t
        if sinais != self.ultimo:
            self._mark(f"inicializacao +{t:.1f}s {sinais.linha()}")
            self.ultimo = sinais

    def reconhecida(self, estado: str) -> None:
        if self.reconhecida_em is None:
            self.reconhecida_em = self.decorrido()
            self._mark(f"inicializacao reconhecida estado={estado} +{self.reconhecida_em:.1f}s")

    def resumo(self) -> str:
        def fmt(valor):
            return "nao" if valor is None else f"+{valor:.1f}s"

        return (
            f"aplicativo={fmt(self.aplicativo_em)} canvas_claro={fmt(self.claro_em)} "
            f"reconhecida={fmt(self.reconhecida_em)}"
        )


def observar_apos_limite(
    read,
    sinais,
    cronologia: Cronologia,
    mark,
    *,
    deadline: float,
    ruido,
    limite: float = OBSERVACAO_APOS_LIMITE,
    relogio=time.monotonic,
    dormir=time.sleep,
) -> str:
    """Depois do limite de estado desconhecido: só lê, até reconhecer a tela ou esgotar o tempo.

    ``read`` captura e classifica (nenhum clique); ``sinais(obs)`` lê os sinais sanitizados.
    Não chama ajuste de janela nem ação. Devolve 'reconhecida', 'nao_reconhecida' ou
    'interrompida' (prazo da prova ou falha de leitura). Quem chama mantém a decisão de parar.
    """
    fim = min(relogio() + max(limite, 0.0), deadline)
    mark(f"inicializacao observacao sem acao limite={max(0.0, fim - relogio()):.0f}s")
    resultado = "nao_reconhecida"
    while relogio() < fim:
        try:
            obs = read()
        except Exception:
            resultado = "interrompida"
            break
        try:
            cronologia.registrar(sinais(obs))
        except Exception:
            pass
        if obs.canvas_present and obs.state_id not in ruido:
            cronologia.reconhecida(obs.state_id)
            resultado = "reconhecida"
            break
        dormir(INTERVALO)
    mark(f"inicializacao observacao encerrada resultado={resultado} {cronologia.resumo()}")
    return resultado
