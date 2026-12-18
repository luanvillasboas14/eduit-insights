"""Edge remoto aberto e em branco: espera própria, sem clique e sem credencial.

10/12/2026 (``rn-f1dc7cff``): depois de Conectar e Entrar, a janela do Edge remoto ficou uniforme, sem nada
para ler, e a prova parou nos 20 s da tela desconhecida. 28 min depois a mesma janela estava carregada. A
causa da demora não foi comprovada; o instante em que carregou não foi medido.

Desligado por padrão (``SIAA_ESPERA_EDGE_BRANCO=1`` liga). Quatro situações ficam separadas:

| Tela | Como é reconhecida | O que acontece |
|---|---|---|
| em branco, carregando | área do Edge uniforme e clara, com a sessão local ativa | espera até ``LIMITE_S`` |
| desconhecida | tem conteúdo, mas nenhuma tela conhecida | 20 s, como hoje |
| desconectada | estado ``desconectado`` ou camada local do Windows App | regras atuais, sem espera |
| erro da página | frase explícita de erro do Edge | 20 s, com diagnóstico próprio |

A espera nunca termina antes do que a regra de 20 s terminaria, nunca entra na reserva do login remoto
depois desses 20 s e não muda o prazo global.
"""

from __future__ import annotations

import os

ATIVA_ENV = "SIAA_ESPERA_EDGE_BRANCO"
LIMITE_S = 60.0
# Medido em 45 capturas reais: a tela em branco tem 100 % da área no mesmo tom; a segunda mais uniforme
# (lista da Rede quase vazia) tem 94,2 %. Uma linha de texto já tira a tela deste grupo.
UNIFORME_MIN = 0.998
TOLERANCIA = 8
TOM_MINIMO = 200  # só claro: canvas preto é imagem ainda não desenhada, não é o Edge em branco
# Barra do Windows App (40 px) e barra de idioma (até ~62 px) ficam no topo do canvas e não contam.
TOPO = 0.12

_ERRO = (
    r"\berr_[a-z_]{4,}",
    r"nao e possivel acessar (?:esta|essa) pagina",
    r"nao conseguimos acessar (?:esta|essa) pagina",
    r"(?:esta|essa) pagina (?:esta com|tem) um problema",
    r"can.?t reach this page",
    r"this page is having a problem",
)


def ligada() -> bool:
    return os.environ.get(ATIVA_ENV, "").strip() == "1"


def em_branco(vista) -> bool:
    """A área da janela é de um tom só, claro. Função pura sobre a captura já classificada."""
    import numpy as np

    bgr = getattr(vista, "bgr", None)
    if bgr is None or bgr.ndim != 3:
        return False
    h, w = bgr.shape[:2]
    if w < 800 or h < 500:
        return False
    area = bgr[int(h * TOPO):int(h * 0.97), int(w * 0.01):int(w * 0.99)].astype("int16")
    tom = np.median(area.reshape(-1, 3), axis=0)
    if tom.min() < TOM_MINIMO:
        return False
    return float((np.abs(area - tom).max(axis=2) <= TOLERANCIA).mean()) >= UNIFORME_MIN


def erro_da_pagina(blob: str) -> bool:
    """Erro explícito do Edge. Textos conhecidos do navegador; ainda não há captura real deste caso."""
    from siaa_login_states import _match

    return _match(blob or "", *_ERRO)
