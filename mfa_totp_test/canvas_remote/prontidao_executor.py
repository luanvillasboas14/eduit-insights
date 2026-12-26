"""Prontidão do executor depois de um reinício ou deploy, antes de aceitar a primeira renovação.

Três renovações pedidas 46 a 70 s depois de um reinício falharam (``rn-280df26f``, ``rn-f1dc7cff``,
``rn-f85bf395``); as pedidas com 2 min 35 s ou mais funcionaram. As três pararam no lado **remoto**
(desconectado, em branco, carregando), que só existe depois de Conectar: nenhuma leitura local o comprova.
Por isso a liberação pede as duas coisas:

1. provas objetivas do que é local: segredos e configuração, navegador, página do Windows App carregada e
   estável em leituras seguidas, OCR lendo de verdade e API respondendo;
2. um tempo mínimo desde a subida (``MINIMO_S``), para o lado remoto encerrar a sessão anterior. É o menor
   valor que já funcionou, não uma causa comprovada.

Só lê: nenhum clique, navegação ou credencial. Enquanto não está pronto, o renovador continua sondando com
``trava_livre=false``: a API vê o executor vivo e não atribui nada (contrato atual, sem mudança na API).
Em ``LIMITE_S`` libera se só falta o que a renovação contorna (``_essencial``): a página, que ela mesma
reabre pelo link, ou OCR lento, que ainda lê certo. Configuração, navegador, OCR que não lê, checagem travada
e API continuam segurando: a renovação falharia e gastaria uma tentativa. Essa espera não tem prazo, mas é
refeita a cada ciclo e libera assim que o problema some; fica em ``prontidao.json`` (``aguardando_essencial``).

Desligada por padrão: ``SIAA_PRONTIDAO_EXECUTOR=1`` liga. Vale uma vez por processo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ATIVA_ENV = "SIAA_PRONTIDAO_EXECUTOR"
MINIMO_S = 150.0
LIMITE_S = 300.0
LEITURAS_PAGINA = 3
OCR_MAX_S = 10.0
PROCESSO_MAX_S = 30.0
_TEXTO_OCR = "CONSULTA 2468"

_JS = """() => ({pronto: document.readyState === 'complete',
  texto: ((document.body && document.body.innerText) || '').trim().length,
  controles: document.querySelectorAll('button,input,a,[role=button]').length})"""


def ligada() -> bool:
    return os.environ.get(ATIVA_ENV, "").strip() == "1"


# --- checagens: cada uma devolve "" quando está certa, ou um motivo curto e fixo -----------------

def checar_preparacao() -> str:
    from canvas_remote.prova_sessao import _preparacao_recusada

    return _preparacao_recusada().replace(" ", "_")


def checar_navegador() -> str:
    from canvas_remote.prova_sessao import cdp_available

    return "" if cdp_available() else "cdp_sem_resposta"


def checar_ocr(agora: Callable[[], float] = time.monotonic) -> str:
    """Lê um texto conhecido, desenhado na hora. Prova binário, idioma e tempo, não só a presença."""
    import cv2
    import numpy as np

    from canvas_remote.canvas_actions import View
    from canvas_remote.login_gate import _ocr_page

    img = np.full((600, 900, 3), 255, np.uint8)
    cv2.putText(img, _TEXTO_OCR, (120, 300), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 0), 4)
    inicio = agora()
    lido = _ocr_page(View(None, 900.0, 600.0, 900, 600, img, 0, 0, capture_id=1)).blob
    if "consulta" not in lido.lower() or "2468" not in lido:
        return "ocr_nao_leu"
    return "ocr_lento" if agora() - inicio > OCR_MAX_S else ""


def ler_pagina() -> tuple[str, int, int] | None:
    """(estado local, tamanho do texto, controles) da aba do Windows App; None se ainda não dá para ler."""
    from canvas_remote import windows_app_estado as wae
    from canvas_remote.prova_sessao import CDP_URL
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        navegador = pw.chromium.connect_over_cdp(CDP_URL, timeout=5000)
        for ctx in navegador.contexts:
            for page in ctx.pages:
                estado = wae.classificar(wae.ler(page))
                if estado in ("desconhecido", "carregando"):
                    continue
                d = page.evaluate(_JS)
                if d["pronto"] and d["texto"] > 0 and d["controles"] > 0:
                    return estado, int(d["texto"]), int(d["controles"])
    return None


CHECAGENS = (("preparacao", checar_preparacao), ("navegador", checar_navegador), ("ocr", checar_ocr))


def observar(com_ocr: bool = True, checagens=CHECAGENS, pagina=ler_pagina) -> dict:
    """Uma rodada de checagens. Checagem que falha é "ainda não pronto", nunca exceção."""
    faltas = []
    for nome, checar in checagens:
        if nome == "ocr" and not com_ocr:
            continue
        try:
            motivo = checar()
        except Exception as exc:  # noqa: BLE001
            motivo = f"erro_{type(exc).__name__}"
        if motivo:
            faltas.append(f"{nome}:{motivo}")
    try:
        lida = pagina()
    except Exception:  # noqa: BLE001
        lida = None
    return {"faltas": faltas, "pagina": list(lida) if lida else None}


def observar_em_processo(com_ocr: bool = True, *, rodar=subprocess.run) -> dict:
    """``observar`` em processo próprio, com tempo máximo: uma página travada não prende o renovador."""
    argv = [sys.executable, "-m", "canvas_remote.prontidao_executor"] + ([] if com_ocr else ["--sem-ocr"])
    try:
        saida = rodar(argv, capture_output=True, text=True, timeout=PROCESSO_MAX_S, stdin=subprocess.DEVNULL).stdout
        dados = json.loads(saida.strip().splitlines()[-1])
        if isinstance(dados["faltas"], list) and (dados["pagina"] is None or isinstance(dados["pagina"], list)):
            return dados
    except subprocess.TimeoutExpired:
        return {"faltas": ["checagem:sem_resposta"], "pagina": None}
    except Exception:  # noqa: BLE001
        pass
    return {"faltas": ["checagem:ilegivel"], "pagina": None}


def _essencial(falta: str) -> bool:
    return not falta.startswith("pagina:") and falta != "ocr:ocr_lento"


@dataclass
class Prontidao:
    """Avaliada a cada ciclo do renovador (~30 s). Liberada uma vez, não volta atrás."""

    diretorio: Path
    registrar: Callable[[str], None]
    agora: Callable[[], float] = time.monotonic
    observar: Callable[[bool], dict] = observar_em_processo
    minimo_s: float = MINIMO_S
    limite_s: float = LIMITE_S
    inicio: float = field(default=0.0)
    liberado: bool = False
    api_respondeu: bool = False
    _paginas: list = field(default_factory=list)
    _ocr_certo: bool = False
    _essenciais: list = field(default_factory=list)

    def __post_init__(self) -> None:
        self.inicio = self.agora()

    def faltando(self) -> list[str]:
        dados = self.observar(not self._ocr_certo)
        faltas = list(dados["faltas"])
        if not any(f.startswith(("ocr:", "checagem:")) for f in faltas):
            self._ocr_certo = True  # uma leitura certa basta; não gasta CPU a cada ciclo
        estado = dados["pagina"][0] if dados["pagina"] else None
        self._paginas = (self._paginas + [estado])[-LEITURAS_PAGINA:]
        if estado is None:
            faltas.append("pagina:nao_carregada")
        elif len(self._paginas) < LEITURAS_PAGINA or len(set(self._paginas)) != 1:
            faltas.append("pagina:ainda_instavel")
        if not self.api_respondeu:
            faltas.append("api:sem_resposta")
        if self.agora() - self.inicio < self.minimo_s:
            faltas.append("tempo:minimo")
        return faltas

    def pronto(self) -> bool:
        if self.liberado:
            return True
        faltas = self.faltando()
        idade = self.agora() - self.inicio
        if not faltas:
            self._liberar("pronto", idade, faltas)
        elif idade >= self.limite_s and not any(map(_essencial, faltas)):
            self._liberar("liberado_no_limite", idade, faltas)
        else:
            essenciais = [f for f in faltas if _essencial(f)]
            if idade >= self.limite_s and essenciais != self._essenciais:
                self._essenciais = essenciais
                self._gravar("aguardando_essencial", idade, faltas)
            self.registrar(f"prontidao aguardando idade={idade:.0f}s faltam={','.join(faltas)}")
        return self.liberado

    def _liberar(self, resultado: str, idade: float, faltas: list[str]) -> None:
        self.liberado = True
        self.registrar(f"prontidao {resultado} idade={idade:.0f}s faltam={','.join(faltas) or 'nada'}")
        self._gravar(resultado, idade, faltas)

    def _gravar(self, resultado: str, idade: float, faltas: list[str]) -> None:
        try:
            destino = self.diretorio / "prontidao.json"
            tmp = destino.with_suffix(".tmp")
            tmp.write_text(json.dumps({"resultado": resultado, "idade_s": round(idade), "faltam": faltas}), "utf-8")
            os.replace(tmp, destino)
        except OSError:
            self.registrar("prontidao registro nao gravado")


if __name__ == "__main__":
    print(json.dumps(observar("--sem-ocr" not in sys.argv[1:])), flush=True)
