"""Consulta GET /availability. Não sonda o SIAA e não carrega cookies."""

from __future__ import annotations

from typing import Callable


def consultar_availability(url: str, token: str, get: Callable | None = None, timeout: float = 6):
    """Estado da pausa. Falha de consulta é desconhecida e não declara o SIAA indisponível."""
    base = (url or "").strip().rstrip("/")
    segredo = (token or "").strip()
    if not base or not segredo:
        return {"estado": "nao_configurado", "motivo": ""}
    pedido = get
    if pedido is None:
        import requests

        def pedido(endereco, **kwargs):
            return requests.get(endereco, **kwargs)

    try:
        resposta = pedido(
            f"{base}/availability",
            headers={"Authorization": f"Bearer {segredo}"},
            timeout=timeout,
            allow_redirects=False,
        )
    except Exception:
        return {"estado": "desconhecido", "motivo": "falha_session_api"}
    status = getattr(resposta, "status_code", 0)
    if status != 200:
        return {"estado": "desconhecido", "motivo": "falha_session_api"}
    try:
        corpo = resposta.json()
    except Exception:
        return {"estado": "desconhecido", "motivo": "falha_session_api"}
    if not isinstance(corpo, dict) or "estado" not in corpo:
        return {"estado": "desconhecido", "motivo": "falha_session_api"}
    return corpo
