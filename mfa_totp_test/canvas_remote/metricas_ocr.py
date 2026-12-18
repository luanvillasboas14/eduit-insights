"""Tempo por componente de OCR e por etapa (18/12/2026). Só mede: nenhuma decisão muda.

Desligado por padrão; liga com ``SIAA_METRICAS_OCR=1``. Com ele desligado, cada ponto medido custa uma
comparação. O registro traz só nomes de função, etapa, contagens e tempos: nunca texto lido, imagem,
endereço ou valor de campo.

Pontos medidos:
- ``ocr``: cada chamada ao Tesseract (processo novo a cada leitura, então inclui a inicialização);
- ``preparo``: ampliação e contraste antes dela;
- ``captura``: ``refresh`` do canvas;
- ``espera``: ``_pause``.
``cache`` conta as leituras respondidas pela mesma captura, sem custo. O que sobra da etapa
(interpretação, cliques, espera do próprio SIAA) aparece como ``resto``.
"""

from __future__ import annotations

import os
import sys
import time
from collections import defaultdict
from contextlib import contextmanager

_INTERNAS = frozenset({
    "medir", "ponto", "_ponto", "__enter__", "__exit__", "wrapper", "_componente", "_ocr_from_tesseract_gray", "_read_crop_gray",
    "ocr_region_from_bgr_crop", "ocr_lines_from_bgr_crop", "ocr_page_from_bgr", "ocr_account_line_plain",
    "read_ocr", "read_region", "read_words", "<listcomp>", "<genexpr>", "<lambda>",
})


def ligado() -> bool:
    return os.environ.get("SIAA_METRICAS_OCR", "").strip() == "1"


class Medidor:
    def __init__(self, agora=time.perf_counter):
        self.agora = agora
        self.etapa = "fora_de_etapa"
        self.dados: dict[tuple[str, str, str], list[float]] = defaultdict(list)
        self.duracao: dict[str, float] = defaultdict(float)
        self.cache: dict[str, int] = defaultdict(int)

    def somar(self, tipo: str, componente: str, segundos: float) -> None:
        self.dados[(self.etapa, tipo, componente)].append(segundos)

    def linhas(self) -> list[str]:
        out = []
        etapas = list(dict.fromkeys([*self.duracao, *(k[0] for k in self.dados)]))
        for etapa in etapas:
            itens = {k: v for k, v in self.dados.items() if k[0] == etapa}
            por_tipo = defaultdict(float)
            for (_e, tipo, _c), v in itens.items():
                por_tipo[tipo] += sum(v)
            total = self.duracao.get(etapa, 0.0)
            medido = sum(por_tipo.values())
            partes = " ".join(f"{t}={por_tipo[t]:.1f}s" for t in ("captura", "preparo", "ocr", "espera") if t in por_tipo)
            resto = f" resto={max(0.0, total - medido):.1f}s total={total:.1f}s" if total else ""
            out.append(f"metricas etapa={etapa} {partes}{resto} cache={self.cache.get(etapa, 0)}")
            for (_e, tipo, comp), v in sorted(itens.items(), key=lambda kv: -sum(kv[1])):
                if tipo == "ocr":
                    out.append(f"metricas_ocr etapa={etapa} componente={comp} n={len(v)} total={sum(v):.1f}s max={max(v):.1f}s")
        return out


_medidor: Medidor | None = None


def iniciar(agora=time.perf_counter) -> Medidor | None:
    """Zera o medidor no começo da execução. ``None`` (nada é medido) se a opção está desligada."""
    global _medidor
    _medidor = Medidor(agora) if ligado() else None
    return _medidor


def atual() -> Medidor | None:
    return _medidor


def _componente() -> str:
    """Nome da primeira função fora do núcleo de OCR na pilha (ex.: ``ler_lista``, ``_facts``)."""
    quadro = sys._getframe(1)
    while quadro is not None:
        nome = quadro.f_code.co_name
        if nome not in _INTERNAS and "contextlib" not in quadro.f_code.co_filename:
            return nome
        quadro = quadro.f_back
    return "desconhecido"


@contextmanager
def _medindo(m: Medidor, tipo: str, componente: str):
    t = m.agora()
    try:
        yield
    finally:
        m.somar(tipo, componente, m.agora() - t)


class _Nada:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


_NADA = _Nada()


def ponto(tipo: str, componente: str | None = None):
    """``with ponto("ocr"):`` — sem efeito (objeto fixo) quando desligado."""
    m = _medidor
    if m is None:
        return _NADA
    return _medindo(m, tipo, componente or _componente())


def leitura_em_cache() -> None:
    if _medidor is not None:
        _medidor.cache[_medidor.etapa] += 1


def entrar_etapa(nome: str) -> str:
    """Devolve a etapa anterior (as etapas podem ser aninhadas)."""
    if _medidor is None:
        return ""
    anterior, _medidor.etapa = _medidor.etapa, nome
    return anterior


def sair_etapa(nome: str, anterior: str, segundos: float) -> None:
    if _medidor is None:
        return
    _medidor.duracao[nome] += segundos
    _medidor.etapa = anterior or "fora_de_etapa"


def relatar(saida=print) -> None:
    """Imprime o resumo. Nunca levanta: medir não pode derrubar uma coleta."""
    if _medidor is None:
        return
    try:
        for linha in _medidor.linhas():
            saida(linha)
    except Exception as exc:  # noqa: BLE001
        saida(f"metricas indisponiveis {type(exc).__name__}")
