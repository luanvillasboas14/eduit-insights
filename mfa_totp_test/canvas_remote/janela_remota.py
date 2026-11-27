"""Janela do Edge remoto restaurada (pequena) no início do login remoto.

Falhas de 27/11/2026 10:31 e 22:17 UTC: o Edge do RemoteApp abriu em janela restaurada, com o
aviso "Restaurar páginas" por cima, e a página de login do SIAA ficou cortada (o botão
"Entrar com Office365" fora da área visível). A tela nunca era reconhecida e a prova parava.

Antes de qualquer credencial remota:
- maximiza só com identificação positiva da janela do Edge remoto (janela restaurada, botão
  maximizar vazado, cabeçalho com aba/endereço do SIAA ou do login Microsoft e o X de fechar à
  direita do maximizar), com um único clique;
- qualquer outra tela (logon do Windows/FSLogix, carregamento, janela sem controles
  identificáveis ou que não é do fluxo) só aguarda, sem clique; a espera limitada já existente
  para estado desconhecido decide a parada (implantação de 27/11 22:58 UTC parou na hora numa
  tela de logon "Aguarde o(a) FSLogix Apps Services");
- depois de clicar, confirma pela captura seguinte que a janela ocupa a tela; senão para;
- a tela é reclassificada antes de qualquer credencial.

O aviso "Restaurar páginas" não é tocado: as capturas reais de login com a janela maximizada
têm o mesmo aviso e foram reconhecidas. Nada é clicado no aviso (nem o X, nem Restaurar).

Nenhuma coordenada fixa: tudo sai da captura atual. A maximização acontece no máximo uma vez
por execução.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from canvas_remote.canvas_actions import View, maximize_glyph, read_region, restored_window
from canvas_remote.network_panel import compact_mark
from remoteapp_ocr import normalize_text

# Texto que identifica a janela do Edge remoto do fluxo (aba ou endereço).
_TOKENS_EDGE = ("cruzeiro", "siaa", "microsoftonline", "office")
_ALTURA_CABECALHO = 80
_PRAZO_CONFIRMACAO = 6.0
_INTERVALO = 0.5


@dataclass(frozen=True)
class JanelaRestaurada:
    rect: tuple[int, int, int, int]
    maximizar: tuple[float, float]
    fechar: tuple[float, float]


def tela_cheia(view: View) -> bool:
    """A área útil da captura está ocupada (janela maximizada), sem faixas pretas em volta."""
    import numpy as np

    topo, base = int(view.shot_h * 0.08), int(view.shot_h * 0.80)
    faixa = view.bgr[topo:base]
    if faixa.size == 0:
        return False
    return float((faixa.max(axis=2) > 12).mean()) >= 0.90


def _cabecalho(view: View, rect, ler) -> list:
    _x0, y0, x1, _y1 = rect
    return ler(view, (0, y0, x1, min(view.shot_h, y0 + _ALTURA_CABECALHO)), psm=11)


def _fechar_da_janela(view: View, rect, maximizar, linhas) -> tuple[float, float] | None:
    """X de fechar à direita do maximizar, na mesma faixa do cabeçalho."""
    mx, my = maximizar
    _x0, y0, x1, _y1 = rect
    candidatos = [
        linha
        for linha in linhas
        if normalize_text(linha.text).replace(" ", "") in {"x", "xx"}
        and mx + 10 < linha.center_x <= x1
        and abs(linha.center_y - my) <= 14
    ]
    if candidatos:
        linha = max(candidatos, key=lambda item: item.center_x)
        return linha.center_x, linha.center_y
    esquerda = int(mx + 14)
    if x1 - esquerda < 12:
        return None
    local = compact_mark(view.bgr[y0 : y0 + 36, esquerda:x1])
    if local is None:
        return None
    return esquerda + local[0], y0 + local[1]


def janela_restaurada(view: View, ler=read_region) -> tuple[str, JanelaRestaurada | None]:
    """Situação da janela nesta captura.

    `restaurada` (Edge do fluxo identificado, com os controles), `maximizada`, `indefinida`
    (carregando, logon do Windows ou outra coisa), `sem_controles` ou `nao_e_edge`. Só
    `restaurada` traz alvo de clique; as demais só aguardam.
    """
    rect = restored_window(view)
    if rect is None:
        return ("maximizada" if tela_cheia(view) else "indefinida"), None
    maximizar = maximize_glyph(view, rect)
    if maximizar is None:
        return "sem_controles", None
    linhas = _cabecalho(view, rect, ler)
    texto = normalize_text(" ".join(linha.text for linha in linhas))
    if not any(token in texto for token in _TOKENS_EDGE):
        return "nao_e_edge", None
    fechar = _fechar_da_janela(view, rect, maximizar, linhas)
    if fechar is None:
        return "sem_controles", None
    return "restaurada", JanelaRestaurada(rect, maximizar, fechar)


class PreparoJanela:
    """Ajuste único da janela do Edge remoto antes das credenciais remotas.

    `ajustar(view, conhecido)` recebe a captura já lida pelo login. Devolve True quando clicou
    (a tela deve ser reclassificada). Sem identificação positiva do Edge, não clica e devolve
    False: o login continua esperando dentro do prazo existente. Levanta RuntimeError só quando
    clicou em maximizar e a captura seguinte não confirmou.
    """

    def __init__(
        self,
        capturar,
        clicar,
        mark,
        *,
        ler=read_region,
        esperar=time.sleep,
        agora=time.monotonic,
        prazo_confirmacao: float = _PRAZO_CONFIRMACAO,
    ) -> None:
        self.capturar = capturar
        self.clicar = clicar
        self.mark = mark
        self.ler = ler
        self.esperar = esperar
        self.agora = agora
        self.prazo_confirmacao = prazo_confirmacao
        self.maximizacao = "pendente"
        self._ultima_espera = ""

    def ajustar(self, view: View, conhecido: bool) -> bool:
        if self.maximizacao != "pendente":
            return False
        situacao, janela = janela_restaurada(view, self.ler)
        if situacao == "restaurada":
            self.mark("observado janela edge remota restaurada")
            self.maximizacao = "clicada"
            self.clicar(view, janela.maximizar)
            self.mark("acao maximizar janela edge remota")
            self._confirmar_maximizada()
            self.maximizacao = "feita"
            return True
        if situacao == "maximizada" and conhecido:
            self.maximizacao = "nao_necessaria"
            return False
        if situacao in ("sem_controles", "nao_e_edge") and situacao != self._ultima_espera:
            # Tela transitória ou janela não identificada: aguarda sem clicar.
            self.mark(f"observado janela {situacao.replace('_', ' ')}; aguardando sem clique")
        self._ultima_espera = situacao
        return False

    def _confirmar_maximizada(self) -> View:
        limite = self.agora() + self.prazo_confirmacao
        while self.agora() < limite:
            self.esperar(_INTERVALO)
            try:
                view = self.capturar()
            except RuntimeError:
                continue
            if restored_window(view) is None and tela_cheia(view):
                self.mark("observado janela edge remota maximizada")
                return view
        raise RuntimeError("janela edge remota nao maximizada")
