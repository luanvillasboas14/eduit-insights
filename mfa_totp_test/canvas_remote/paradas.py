"""Cópia preservada de cada parada, uma por execução, sem sobrescrever.

`diagnostics/parada-decisao.{png,txt}` (ao lado do código) continua sendo a última parada e é
sobrescrito a cada execução; por isso as capturas das falhas anteriores se perdiam. Aqui cada
parada ganha um par próprio no diretório de estado persistente
(`<SIAA_STATE_DIR>/diagnostics/paradas/<UTC>-<pid>-<origem>.{png,txt}`), criado em modo
exclusivo: um nome já existente nunca é reaberto para escrita.

Só recebe imagem já sanitizada pelo chamador (`_ocultar_captura`, e no recurso também os campos
de senha cobertos) e o texto da decisão (motivo e caixas). Nunca credencial, cookie, token ou
conta. Falha de gravação não muda o resultado da prova.

Retenção: no máximo `MAX_PARADAS` paradas. Acima disso, saem as mais antigas, e só as que têm
mais de `IDADE_MINIMA_DIAS` dias; uma parada recente nunca é apagada nem sobrescrita (o limite
pode ser excedido temporariamente se muitas paradas recentes se acumularem).
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

_MAX_SUFIXO = 50
MAX_PARADAS = 200
IDADE_MINIMA_DIAS = 14


def _origem_segura(origem: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", origem.lower()).strip("-")[:40] or "parada"


def preservar(
    png: bytes | None,
    texto: str,
    *,
    origem: str,
    estado: Path | None = None,
    agora: datetime | None = None,
    pid: int | None = None,
) -> str | None:
    """Grava o par (txt, png) com nome único. Devolve o nome base ou None se não gravou."""
    from canvas_remote.trava_executor import diretorio_estado

    try:
        pasta = diretorio_estado(estado) / "diagnostics" / "paradas"
        pasta.mkdir(parents=True, exist_ok=True)
        carimbo = (agora or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
        base = f"{carimbo}-{pid if pid is not None else os.getpid()}-{_origem_segura(origem)}"
        for indice in range(1, _MAX_SUFIXO + 1):
            nome = base if indice == 1 else f"{base}-{indice}"
            try:
                with open(pasta / f"{nome}.txt", "x", encoding="utf-8") as saida:
                    saida.write(texto.strip() + "\n")
            except FileExistsError:
                continue
            if png:
                with open(pasta / f"{nome}.png", "xb") as saida:
                    saida.write(png)
            aplicar_retencao(pasta, manter=nome)
            return nome
    except Exception:
        return None
    return None


def aplicar_retencao(pasta: Path, *, manter: str = "", agora: float | None = None) -> int:
    """Apaga os pares mais antigos acima de `MAX_PARADAS`, só se tiverem mais de 14 dias."""
    import time

    try:
        nomes = sorted(arquivo.stem for arquivo in pasta.glob("*.txt"))
        excesso = len(nomes) - MAX_PARADAS
        if excesso <= 0:
            return 0
        limite = (agora if agora is not None else time.time()) - IDADE_MINIMA_DIAS * 86400
        apagados = 0
        for nome in nomes:
            if apagados >= excesso:
                break
            if nome == manter:
                continue
            texto = pasta / f"{nome}.txt"
            if texto.stat().st_mtime > limite:
                break  # em ordem cronológica: daqui em diante só há paradas recentes
            (pasta / f"{nome}.png").unlink(missing_ok=True)
            texto.unlink(missing_ok=True)
            apagados += 1
        return apagados
    except Exception:
        return 0
