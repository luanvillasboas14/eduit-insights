"""Espaçamento dos pings por módulo expirado ou bloqueado (PR 3).

Desligado por padrão; liga com ``SIAA_KEEPALIVE_ESPACAMENTO=1`` no worker do keepalive.

Decide, antes de cada ping de um módulo automático, se ele sonda agora ou espera:

- **normal** (5–8 min da agenda, sem mudança): módulo válido, sem episódio, resolvido, aguardando a
  primeira tentativa, ou confirmando uma recuperação (precisa das duas sondas autenticadas);
- **aguardando a repetição** (política ativa): não sonda até ``orcamento.proxima_em``; nessa hora
  sonda (conferência antes da tentativa) e volta ao ritmo normal até a execução;
- **bloqueado** (bloqueio, orçamento esgotado ou tentativa consumida sem política): sonda e espera
  15, depois 30, depois 60 min (teto), sem login nenhum.

Uma publicação nova (hash do cookie diferente do registrado) restaura o ritmo normal na hora e o
mantém enquanto a sessão publicada não aparecer expirada num ping posterior à publicação. O
módulo saudável nunca é espaçado por causa do outro. Qualquer falha de leitura = ritmo normal
(falha segura: nunca deixa de sondar por erro daqui).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from src import session_store

ENV = "SIAA_KEEPALIVE_ESPACAMENTO"
DEGRAUS_BLOQUEADO_MIN = (15, 30, 60)


def ativo() -> bool:
    return os.environ.get(ENV, "").strip() == "1"


def _arquivo() -> Path:
    return Path(session_store.COOKIES_DIR) / "pings_modulo.json"


def ler() -> dict:
    try:
        dados = json.loads(_arquivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    saida = {}
    if isinstance(dados, dict):
        for m, d in dados.items():
            if (m in session_store.TODOS_MODULOS and isinstance(d, dict)
                    and type(d.get("degrau")) is int and type(d.get("proxima_sonda")) is int):
                saida[m] = {"degrau": d["degrau"], "proxima_sonda": d["proxima_sonda"],
                            "hash": d.get("hash") if isinstance(d.get("hash"), str) else None,
                            "publicado_em": d.get("publicado_em") if type(d.get("publicado_em")) is int else None}
    return saida


def _gravar(dados: dict) -> None:
    caminho = _arquivo()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, sort_keys=True), encoding="utf-8")
    os.replace(tmp, caminho)


def _expirou_depois(module: str, desde_ms: int) -> bool:
    """O último ping do módulo (status do keepalive) mostrou sessão expirada depois de ``desde_ms``."""
    from src import conexao

    try:
        ultimo = ((conexao.ler_status() or {}).get("modulos") or {}).get(module, {}).get("ultimo_resultado") or {}
        em = conexao.parse_iso(ultimo.get("em"))
    except Exception:
        return False
    return ultimo.get("classe") == "sessao_expirada" and em is not None and int(em.timestamp() * 1000) > desde_ms


def situacao(module: str, agora_ms: int) -> tuple[str, int | None]:
    """(``normal`` | ``aguardando_repeticao`` | ``bloqueado``, próxima sonda em ms ou None)."""
    from src import renovacao
    from src.conexao import parse_iso

    estado, ilegivel = renovacao.ler_estado()
    if ilegivel:
        return "normal", None
    ep = estado.get("episodio")
    d = (ep or {}).get("modulos_estado", {}).get(module)
    if not ep or d is None or d.get("resolvido") or d.get("recuperacao_vista_em"):
        return "normal", None
    if d.get("bloqueado"):
        return "bloqueado", None
    orc = ep.get("orcamento") or {}
    if renovacao.repeticao_ativa() and d.get("repetir"):
        if renovacao.orcamento_por_modulo():
            from datetime import datetime, timezone

            agora = datetime.fromtimestamp(agora_ms / 1000, tz=timezone.utc)
            if not renovacao.modulo_com_saldo(estado, ep, module, agora):
                return "bloqueado", None
        elif orc.get("execucoes", 0) >= orc.get("limite", renovacao.LIMITE_EXECUCOES_AUTOMATICAS):
            return "bloqueado", None
        proxima = parse_iso(orc.get("proxima_em"))
        if proxima is not None and agora_ms < int(proxima.timestamp() * 1000):
            return "aguardando_repeticao", int(proxima.timestamp() * 1000)
        return "normal", None
    if d.get("tentativas_automaticas", 0) > 0:
        # Tentativa consumida e nada automático previsto: espera ação humana.
        return "bloqueado", None
    return "normal", None


def decidir(module: str, agora_ms: int) -> dict | None:
    """None = sondar agora. Senão, ``{"motivo", "proxima_sonda"}`` (não sondar)."""
    # Inscrições (manual) só é espaçada com a renovação automática dela ligada; desligada, segue o
    # ritmo do módulo manual, como antes.
    if not ativo() or not session_store.modulo_renovavel(module):
        return None
    try:
        agora = int(agora_ms)
        sit, proxima = situacao(module, agora)
        hash_atual = session_store.read_module_state(module)[1].get("hash")
        with session_store._disponibilidade_lock():
            dados = ler()
            ent = dados.get(module)
            if ent is not None and ent["hash"] != hash_atual:
                # Publicação nova: ritmo normal até a sessão publicada aparecer expirada.
                dados[module] = {"degrau": -1, "proxima_sonda": 0, "hash": hash_atual, "publicado_em": agora}
                _gravar(dados)
                return None
            if ent is not None and ent.get("publicado_em") is not None:
                if sit != "bloqueado" or not _expirou_depois(module, ent["publicado_em"]):
                    return None
                ent = None  # a sessão publicada também expirou: o espaçamento recomeça
                dados.pop(module, None)
            if sit == "normal":
                if module in dados:
                    dados.pop(module)
                    _gravar(dados)
                return None
            if sit == "aguardando_repeticao":
                if module in dados:
                    dados.pop(module)
                    _gravar(dados)
                return {"motivo": sit, "proxima_sonda": proxima}
            # bloqueado
            if ent is not None and agora < ent["proxima_sonda"]:
                return {"motivo": sit, "proxima_sonda": ent["proxima_sonda"]}
            degrau = 0 if ent is None else min(max(ent["degrau"] + 1, 0), len(DEGRAUS_BLOQUEADO_MIN) - 1)
            dados[module] = {"degrau": degrau, "proxima_sonda": agora + DEGRAUS_BLOQUEADO_MIN[degrau] * 60_000,
                             "hash": hash_atual}
            _gravar(dados)
            return None
    except Exception:
        return None
