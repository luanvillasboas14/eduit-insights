"""Classificação da resposta do SIAA. Não consulta a rede e não grava cookies."""

from __future__ import annotations


def _body_hints(body: str, limit: int = 4000) -> tuple[str, ...]:
    chunk = (body or "")[:limit].lower()
    keys = (
        "login",
        "authok",
        "access_denied",
        "access denied",
        "my.policy",
        "ssoid",
        "big-ip",
        "f5",
        "request rejected",
        "csrf",
        "viewstate",
        "javax.faces",
        "consultaacademico",
        "consultatesouraria",
        "erro",
        "forbidden",
    )
    return tuple(k for k in keys if k in chunk)


def classify_probe_response(
    status: int,
    headers: dict[str, str],
    body: str,
    *,
    module: str,
) -> str:
    """Classificacao conservadora — 403 nao implica automaticamente sessao expirada."""
    from src.session_keepalive import _DEAD_KEYWORDS

    del module
    location = (headers.get("Location") or headers.get("location") or "").lower()
    hints = _body_hints(body)
    body_l = (body or "")[:4000].lower()

    if status in (200, 404):
        if any(k in location for k in _DEAD_KEYWORDS):
            return "redirect_login_no_location_header"
        if any(k in body_l for k in _DEAD_KEYWORDS):
            return "body_indica_login_ou_apm"
        if status == 404 and ("viewstate" in body_l or "javax.faces" in body_l):
            return "provavel_vivo_404_jsf"
        if status == 200 and ("viewstate" in body_l or "javax.faces" in body_l):
            return "provavel_vivo_200_jsf"
        if status == 200:
            return "http_200_sem_marcadores_jsf"
        return "http_404_sem_marcadores"

    if 300 <= status < 400:
        if any(k in location for k in _DEAD_KEYWORDS):
            return "redirect_sessao_expirada_ou_apm"
        return "redirect_outro"

    if status == 401:
        return "http_401_nao_autorizado"

    if status == 403:
        if "access denied" in body_l or "access_denied" in hints:
            return "http_403_access_denied"
        if "big-ip" in body_l or "f5" in body_l or "request rejected" in body_l:
            return "http_403_infra_ou_waf"
        return "http_403_inconclusivo"

    if status == 0:
        return "falha_rede"

    if 500 <= status <= 599:
        return "indisponivel_siaa"

    return f"http_{status}_outro"


_LOGIN_EXPLICITO = ("j_username", "j_password", "my.policy", "faca o login", "sessao expir")
_MANUTENCAO = ("em manutenção", "em manutencao", "under maintenance", "manutenção programada")
_SESSAO_CONFIRMADA = {"provavel_vivo_200_jsf", "provavel_vivo_404_jsf"}


def situacao_operacional(
    status: int,
    headers: dict[str, str] | None,
    body: str,
    *,
    module: str = "academico",
) -> str:
    """Sessão confirmada exige JSF. HTTP recebido sem essa prova fica inconclusivo."""
    if status == 0:
        return "indisponivel_siaa"
    classe = classify_probe_response(status, headers or {}, body or "", module=module)
    if classe in {"falha_rede", "indisponivel_siaa"} or classe.startswith("http_5"):
        return "indisponivel_siaa"
    if status == 403 or classe.startswith("http_403"):
        return "http_403"
    texto = f"{(headers or {}).get('Location', '')} {(headers or {}).get('location', '')} {body or ''}".lower()
    if any(marca in texto for marca in _LOGIN_EXPLICITO):
        return "sessao_expirada"
    if "access_denied" in texto or "access denied" in texto:
        # Redirect para access_denied e o que o APM faz com cookie invalido
        # (AGENTS 2026-10-30): sessao morta, nao pausa do SIAA. O 403 cru segue
        # ambiguo (WAF) e ja saiu acima como http_403.
        if 300 <= status < 400:
            return "sessao_expirada"
        return "http_403"
    if any(marca in texto for marca in _MANUTENCAO):
        return "inconclusivo"
    if classe in _SESSAO_CONFIRMADA:
        return "disponivel"
    return "inconclusivo"
