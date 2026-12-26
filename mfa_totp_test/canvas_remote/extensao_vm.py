"""Extensão condicional do prazo durante a inicialização da VM (proposta F; desligada por padrão).

Fonte única, dentro do processo da prova, do tempo comprovado de inicialização da VM. Regras:

- Só existe quando o renovador repassa ``SIAA_PROVA_EXTENSAO_VM_MAX`` (1 a 240), o que ele só faz com
  a própria opção ligada E a API tendo concedido ``extensao_max_s`` nesta execução.
- Só conta tempo com evidência POSITIVA no DOM: a fase ``inicializando_vm`` lida por
  ``reconexao.ler`` (texto visível "máquina virtual"/"virtual machine"; sem OCR). Tela desconhecida,
  canvas preto, "conectando" ou "abrindo porta" não contam.
- Conta só leituras contínuas (intervalo ≤ 5 s); a fase que some e volta recomeça a contagem do trecho.
- Em degraus de 10 s, até o máximo concedido. O total só cresce e é ABSOLUTO (nunca um incremento):
  repetir, atrasar ou perder uma mensagem não duplica nada.
- Encerrada de vez na primeira credencial do recurso: depois dela, nada mais se estende.
- O prazo da prova só cresce com o total EFETIVO = mínimo entre o comprovado aqui e o confirmado
  pela API, que o renovador grava em ``SIAA_PROVA_EXTENSAO_VM_ARQUIVO`` (um arquivo por execução).
  Sem confirmação (API fora, rede perdida, resposta atrasada), a prova para no prazo normal: nunca
  avança para credenciais contando com um tempo que o renovador e a API não concederam.

Um processo de prova = uma execução: o estado não atravessa execuções nem reinícios.
"""

from __future__ import annotations

import json
import os

ENV_MAX = "SIAA_PROVA_EXTENSAO_VM_MAX"
ENV_ARQUIVO = "SIAA_PROVA_EXTENSAO_VM_ARQUIVO"
MAX_S = 240
PASSO_S = 10
CONTINUIDADE_S = 5.0


def maximo_do_ambiente(env=None) -> int:
    valor = (os.environ if env is None else env).get(ENV_MAX, "").strip()
    if not valor.isdigit():
        return 0
    n = int(valor)
    return n if 0 < n <= MAX_S else 0


def ler_confirmado(caminho: str | None) -> int:
    """Total confirmado pela API (gravado pelo renovador). Qualquer problema = 0."""
    if not caminho:
        return 0
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            valor = json.load(arquivo).get("extensao_s")
    except (OSError, ValueError, AttributeError):
        return 0
    return valor if type(valor) is int and 0 <= valor <= MAX_S else 0


def gravar_confirmado(caminho, valor: int) -> None:
    """Gravação atômica (renovador)."""
    destino = os.fspath(caminho)
    temporario = destino + ".tmp"
    with open(temporario, "w", encoding="utf-8") as arquivo:
        json.dump({"extensao_s": int(valor)}, arquivo)
    os.replace(temporario, destino)


class Extensao:
    def __init__(self, maximo: int, arquivo: str | None = None) -> None:
        self.maximo = maximo if isinstance(maximo, int) and 0 < maximo <= MAX_S else 0
        self.arquivo = arquivo if self.maximo else None
        self.total = 0
        self.comprovado = 0.0
        self.encerrada = False
        self._ultimo: float | None = None

    @property
    def ativa(self) -> bool:
        return self.maximo > 0 and not self.encerrada

    def observar_vm(self, agora: float) -> int | None:
        """Uma leitura com a fase de VM comprovada. Devolve o novo total quando ele cresce."""
        if not self.ativa:
            return None
        if self._ultimo is not None and 0.0 <= agora - self._ultimo <= CONTINUIDADE_S:
            self.comprovado += agora - self._ultimo
        self._ultimo = agora
        novo = min(self.maximo, int(self.comprovado // PASSO_S) * PASSO_S)
        if novo > self.total:
            self.total = novo
            return novo
        return None

    def efetiva(self) -> int:
        """O que de fato estende o prazo: comprovado aqui E confirmado pela API."""
        if not self.maximo or not self.total:
            return 0
        return min(self.total, self.maximo, ler_confirmado(self.arquivo))

    def pausar(self) -> None:
        """Leitura sem a fase de VM: o próximo trecho recomeça (o total já comprovado fica)."""
        self._ultimo = None

    def encerrar(self) -> None:
        """Primeira credencial do recurso: nada mais se estende nesta execução."""
        self.encerrada = True
        self._ultimo = None


_ATUAL: Extensao | None = None


def atual() -> Extensao:
    global _ATUAL
    if _ATUAL is None:
        _ATUAL = Extensao(maximo_do_ambiente(), os.environ.get(ENV_ARQUIVO) or None)
    return _ATUAL


def reiniciar(maximo: int | None = None, arquivo: str | None = None) -> Extensao:
    """Só para testes (e para isolar execuções num mesmo processo de teste)."""
    global _ATUAL
    _ATUAL = Extensao(maximo_do_ambiente() if maximo is None else maximo,
                      arquivo if arquivo is not None else (os.environ.get(ENV_ARQUIVO) or None))
    return _ATUAL
