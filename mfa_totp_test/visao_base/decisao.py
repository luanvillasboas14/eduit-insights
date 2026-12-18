"""Decisão por campo a partir de textos lidos. É a MESMA regra para todos os motores.

Regra de ouro: um texto só vira valor conhecido se for IGUAL a ele depois de normalizar maiúsculas,
acentos, espaços e pontuação. Nenhuma aproximação por distância: "208" nunca vira "200" e
"consultaAcademica.jsf" nunca vira "consultaAcademico.jsf". A única exceção é a do executor atual no
menu (raiz e grupo com semelhança >= 0,85 e unicidade), que não é flexibilizada nem ampliada aqui.
"""
from __future__ import annotations

from canvas_remote.visao import CONTRADITORIO, DESCONHECIDO, ILEGIVEL, UNICO, letras
from canvas_remote.visao import valor as _valor

_DA_CAMADA = ("rede_status", "rede_tipo", "rede_nome", "menu_item")


def valor(componente: str, texto: str) -> tuple[str, str | None]:
    """Regra da camada visual; nos componentes que ela não decide, o próprio texto em letras."""
    if componente in _DA_CAMADA:
        return _valor(componente, texto)
    return (UNICO, letras(texto)) if letras(texto) else (ILEGIVEL, None)


def verdade(a: dict) -> tuple[str, str | None]:
    """O que uma leitura perfeita decidiria."""
    return valor(a["componente"], a["esperado"])


def combinar(componente: str, textos: list[str]) -> tuple[str, str | None]:
    """Vários textos da mesma região: um único valor conhecido vale; dois diferentes é contradição.
    Um texto desconhecido não vence nem corrige; só não confirma."""
    vs = [valor(componente, t) for t in textos]
    achados = {v for e, v in vs if e == UNICO}
    if len(achados) == 1:
        return UNICO, next(iter(achados))
    if len(achados) > 1:
        return CONTRADITORIO, None
    return (ILEGIVEL if all(e == ILEGIVEL for e, _ in vs) else DESCONHECIDO), None


def confirmado(componente: str, grupos: list[list[str]], minimo: int = 2) -> tuple[str, str | None]:
    """Concordância entre motores independentes: pelo menos ``minimo`` motores com o MESMO valor e
    nenhum com valor conhecido diferente."""
    por = [combinar(componente, g) for g in grupos]
    if any(e == CONTRADITORIO for e, _ in por):
        return CONTRADITORIO, None
    vals = [v for e, v in por if e == UNICO]
    if len(set(vals)) > 1:
        return CONTRADITORIO, None
    return (UNICO, vals[0]) if len(vals) >= minimo else (ILEGIVEL, None)
