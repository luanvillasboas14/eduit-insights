"""Ping AJAX JSF (execute=@none) do keepalive: formulário, ViewState e classificação.

Mecanismo adaptado de https://github.com/mfpi1209/keepalive-siaa (scripts/siaa.mjs):
o POST "vazio" ``javax.faces.partial.execute=@none`` / ``render=@none`` com o
ViewState mais recente da visão, e a extração do ViewState do ``<update>`` do
partial-response ou do ``<input>`` da página. O resto (Postgres, fila, agenda,
UI) não é usado.

Este módulo não faz rede nem grava nada. Nunca devolve nem registra valores de
cookie ou de ViewState em mensagens: só nomes, classes e motivos.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import urljoin, urlsplit

# Formulário esperado por módulo. Não se presume que o financeiro use o mesmo
# identificador do acadêmico:
# - acadêmico: ``formPrincipal`` (cliente siaa_http_client: busca e carga
#   enviam ``formPrincipal``; respostas capturadas atualizam ``formPrincipal``);
# - financeiro: ``form`` (capturas de consultaTesouraria.jsf de 2026-06-29:
#   ``<form id="form">`` com action consultaTesouraria.jsf e um ViewState;
#   o cliente atual não faz POST JSF nesse módulo). Validar ao vivo.
# - inscricoes: o exemplo de cURL indica ``formParametros``, ainda não validado
#   ao vivo. Por isso o formulário é IDENTIFICADO na página (ver
#   ``FORMULARIOS_IDENTIFICADOS``) e ``formParametros`` é só a preferência.
FORMULARIOS = {
    "academico": "formPrincipal",
    "financeiro": "form",
    "inscricoes": "formParametros",
}

# Módulos cujo formulário é escolhido na página: o único formulário POST com
# ViewState cuja action é a página permitida; se houver vários, o preferido.
FORMULARIOS_IDENTIFICADOS = frozenset({"inscricoes"})
_FORM_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_:\-]{0,63}$")

# Prefixo de caminho que a action do formulário precisa ter, por módulo.
PREFIXOS = {
    "academico": "/siaa_academico/",
    "financeiro": "/siaa_financeiro/",
    "inscricoes": "/siaa_vestibular/",
}

# Caminho exato exigido (além do prefixo), por módulo. Sem entrada, só o prefixo.
CAMINHOS_EXATOS = {
    "inscricoes": "/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf",
}

HOST_SIAA = "siaa.cruzeirodosul.edu.br"

# Timeout explícito do ping (conexão, leitura), em segundos.
TIMEOUT_PING = (10, 30)

# Classes do resultado do ping. As três primeiras são as mesmas do GET.
DISPONIVEL = "disponivel"
SESSAO_EXPIRADA = "sessao_expirada"
INDISPONIVEL = "indisponivel_siaa"
VISAO_EXPIRADA = "visao_expirada"
INCONCLUSIVO = "inconclusivo"

# Marcas estruturais de login (F5 APM / Entra / container): formulário ou
# destino de autenticação. "login" sozinho não basta: aparece em textos comuns.
_LOGIN = (
    "j_username",
    "j_password",
    "j_security_check",
    "my.policy",
    "/my.logon",
    "login.microsoftonline",
)
# Frases de login/sessão. Só valem em página HTML (não partial-response) e
# depois da checagem de ViewExpired: a mensagem de uma visão expirada costuma
# dizer "sessão expirou" sem que seja preciso novo login.
_LOGIN_TEXTO = (
    "faca o login",
    "faça o login",
    "sessao expir",
    "sessão expir",
)
_COMENTARIO_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_JSESSIONID_PATH_RE = re.compile(r";jsessionid=[^?#]*", re.IGNORECASE)
_ACESSO_NEGADO = ("access_denied", "access denied")
_VIEW_EXPIRED = "viewexpiredexception"

_FORM_RE = re.compile(r"<form\b([^>]*)>(.*?)</form>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r'([\w:.-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_INPUT_RE = re.compile(r"<input\b([^>]*)>", re.IGNORECASE)
_UPDATE_RE = re.compile(
    r'<update\b[^>]*\bid\s*=\s*["\']([^"\']*)["\'][^>]*>(.*?)</update>',
    re.IGNORECASE | re.DOTALL,
)
_CDATA_RE = re.compile(r"^\s*<!\[CDATA\[(.*?)\]\]>\s*$", re.DOTALL)
_REDIRECT_RE = re.compile(r'<redirect\b[^>]*\burl\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
_ERROR_NAME_RE = re.compile(r"<error-name>(.*?)</error-name>", re.IGNORECASE | re.DOTALL)
_ERROR_MSG_RE = re.compile(r"<error-message>(.*?)</error-message>", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class Visao:
    """Formulário e ViewState de uma visão. ``repr`` não mostra o ViewState."""

    form_id: str
    action: str
    referer: str
    view_state: str

    def __repr__(self) -> str:  # pragma: no cover - só proteção de log
        return f"Visao(form_id={self.form_id!r}, view_state=<{len(self.view_state)} chars>)"


@dataclass(frozen=True)
class ResultadoPing:
    classe: str
    motivo: str
    status: int
    view_state: str = ""

    def __repr__(self) -> str:  # pragma: no cover - só proteção de log
        return f"ResultadoPing(classe={self.classe!r}, motivo={self.motivo!r}, status={self.status})"


def _attrs(texto: str) -> dict[str, str]:
    return {
        m.group(1).lower(): unescape(m.group(2) if m.group(2) is not None else m.group(3))
        for m in _ATTR_RE.finditer(texto or "")
    }


def _sem_cdata(texto: str) -> str:
    m = _CDATA_RE.match(texto or "")
    return m.group(1) if m else (texto or "")


def _action_valida(module: str, action_abs: str) -> bool:
    partes = urlsplit(action_abs)
    try:
        porta = partes.port
    except ValueError:
        return False
    exato = CAMINHOS_EXATOS.get(module)
    return (
        partes.scheme == "https"
        and (partes.hostname or "").lower() == HOST_SIAA
        and not partes.username
        and not partes.password
        and porta in (None, 443)
        and partes.path.startswith(PREFIXOS[module])
        and (exato is None or partes.path == exato)
    )


def form_id_aceito(module: str, form_id: str) -> bool:
    """Formulário guardado ainda serve para o ping deste módulo."""
    if module in FORMULARIOS_IDENTIFICADOS:
        return bool(_FORM_ID_RE.match(form_id or ""))
    return form_id == FORMULARIOS[module]


def ids_de_formulario(html: str) -> list[str]:
    """Ids (só os que parecem identificadores) dos formulários da página, para diagnóstico."""
    ids = []
    for m in _FORM_RE.finditer(_COMENTARIO_RE.sub("", html or "")):
        fid = _attrs(m.group(1)).get("id") or ""
        if _FORM_ID_RE.match(fid) and fid not in ids:
            ids.append(fid)
    return ids[:10]


def _view_states(corpo: str) -> list[str]:
    estados = []
    for inp in _INPUT_RE.finditer(corpo):
        a = _attrs(inp.group(1))
        if a.get("name") == "javax.faces.ViewState" and a.get("value"):
            estados.append(a["value"])
    return estados


def _action_absoluta(attrs: dict, page_url: str) -> str:
    return _JSESSIONID_PATH_RE.sub("", urljoin(page_url, attrs.get("action") or page_url))


def _identificar_formulario(module: str, formularios: list, page_url: str) -> tuple[list, str]:
    """Candidatos: POST, id válido, action da página permitida e ViewState presente."""
    candidatos = []
    for attrs, corpo in formularios:
        if not _FORM_ID_RE.match(attrs.get("id") or ""):
            continue
        if (attrs.get("method") or "post").lower() != "post":
            continue
        if not _action_valida(module, _action_absoluta(attrs, page_url)):
            continue
        if not _view_states(corpo):
            continue
        candidatos.append((attrs, corpo))
    if not candidatos:
        return [], "formulario_ausente"
    if len(candidatos) > 1:
        preferidos = [c for c in candidatos if c[0].get("id") == FORMULARIOS[module]]
        if len(preferidos) != 1:
            return [], "formulario_ambiguo"
        candidatos = preferidos
    return candidatos, ""


def extrair_visao(module: str, html: str, page_url: str) -> tuple[Visao | None, str]:
    """Formulário do módulo e o ViewState de dentro dele.

    Devolve (visão, "") ou (None, motivo). Nos módulos de formulário fixo, não
    troca o esperado por outro: se ele não estiver na página, o modo JSF não tem
    como pingar. Nos módulos de ``FORMULARIOS_IDENTIFICADOS`` o formulário é o
    único candidato válido da página (ou o preferido, entre vários).
    """
    if module in FORMULARIOS_IDENTIFICADOS and not _action_valida(module, page_url):
        return None, "pagina_fora_do_modulo"
    formularios = [
        (_attrs(m.group(1)), m.group(2))
        for m in _FORM_RE.finditer(_COMENTARIO_RE.sub("", html or ""))
    ]
    if module in FORMULARIOS_IDENTIFICADOS:
        encontrados, motivo = _identificar_formulario(module, formularios, page_url)
        if motivo:
            return None, motivo
        form_id = encontrados[0][0]["id"]
    else:
        form_id = FORMULARIOS[module]
        encontrados = [(a, c) for a, c in formularios if a.get("id") == form_id]
    if not encontrados:
        return None, "formulario_ausente"
    if len(encontrados) > 1:
        return None, "formulario_duplicado"
    attrs, corpo = encontrados[0]
    if (attrs.get("method") or "post").lower() != "post":
        return None, "formulario_sem_post"
    estados = _view_states(corpo)
    if not estados:
        return None, "viewstate_ausente"
    if len(set(estados)) > 1:
        return None, "viewstate_ambiguo"
    # O cookie leva o JSESSIONID; a action guardada não carrega valor de sessão.
    action = _action_absoluta(attrs, page_url)
    if not _action_valida(module, action):
        return None, "action_fora_do_modulo"
    return Visao(form_id=form_id, action=action, referer=page_url, view_state=estados[0]), ""


def corpo_do_ping(visao: Visao) -> dict[str, str]:
    """POST AJAX vazio: nada é processado nem renderizado além do ViewState."""
    return {
        "javax.faces.partial.ajax": "true",
        "javax.faces.source": visao.form_id,
        "javax.faces.partial.execute": "@none",
        "javax.faces.partial.render": "@none",
        visao.form_id: visao.form_id,
        "javax.faces.ViewState": visao.view_state,
    }


def _tem_login(texto: str) -> bool:
    t = (texto or "").lower()
    return any(marca in t for marca in _LOGIN)


def _view_state_do_partial(updates: list[tuple[str, str]]) -> tuple[str, str]:
    """(view_state, motivo). Só o update cujo id é o do ViewState, conteúdo puro."""
    valores = []
    for uid, conteudo in updates:
        if "javax.faces.viewstate" in uid.lower():
            valor = _sem_cdata(conteudo).strip()
            if valor and "<" not in valor:
                valores.append(valor)
    if not valores:
        return "", "viewstate_ausente"
    if len(set(valores)) > 1:
        return "", "viewstate_ambiguo"
    return valores[0], ""


def classificar_ping(status: int, headers: dict[str, str] | None, body: str) -> ResultadoPing:
    """Classe do ping. HTTP 200 sozinho não confirma nada.

    Ordem: rede/servidor, redirecionamento HTTP, corpo que não é
    partial-response, redirect JSF, login dentro do XML (inclusive CDATA),
    ViewExpiredException, outro erro JSF e, por fim, a exigência de um
    ViewState novo.
    """
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    body = body or ""
    lower = body.lower()
    location = (headers.get("location") or "").lower()

    if status == 0:
        return ResultadoPing(INDISPONIVEL, "rede", 0)
    if 500 <= status <= 599:
        return ResultadoPing(INDISPONIVEL, f"http_{status}", status)
    if 300 <= status < 400:
        if _tem_login(location) or any(m in location for m in _ACESSO_NEGADO):
            return ResultadoPing(SESSAO_EXPIRADA, "redirect_login", status)
        return ResultadoPing(INCONCLUSIVO, "redirect_outro", status)
    if status in (401, 403):
        if _tem_login(lower):
            return ResultadoPing(SESSAO_EXPIRADA, f"http_{status}_login", status)
        return ResultadoPing(INCONCLUSIVO, f"http_{status}", status)
    if status != 200:
        return ResultadoPing(INCONCLUSIVO, f"http_{status}", status)

    if "<partial-response" not in lower:
        if _tem_login(lower):
            return ResultadoPing(SESSAO_EXPIRADA, "pagina_de_login", status)
        if _VIEW_EXPIRED in lower:
            return ResultadoPing(VISAO_EXPIRADA, "view_expired_html", status)
        if any(frase in lower for frase in _LOGIN_TEXTO):
            return ResultadoPing(SESSAO_EXPIRADA, "pagina_de_login", status)
        return ResultadoPing(INCONCLUSIVO, "resposta_incompativel", status)

    redirect = _REDIRECT_RE.search(body)
    if redirect:
        destino = redirect.group(1).lower()
        caminho = urlsplit(destino).path
        if (
            _tem_login(destino)
            or any(m in destino for m in _ACESSO_NEGADO)
            or "login" in caminho.rsplit("/", 1)[-1]
        ):
            return ResultadoPing(SESSAO_EXPIRADA, "redirect_jsf_login", status)
        return ResultadoPing(INCONCLUSIVO, "redirect_jsf", status)

    # ViewExpired antes das marcas de login: a mensagem dela pode falar em
    # sessão sem que a sessão do SIAA tenha caído.
    nomes = " ".join(_sem_cdata(m.group(1)) for m in _ERROR_NAME_RE.finditer(body)).lower()
    mensagens = " ".join(_sem_cdata(m.group(1)) for m in _ERROR_MSG_RE.finditer(body)).lower()
    if _VIEW_EXPIRED in nomes or _VIEW_EXPIRED in mensagens or _VIEW_EXPIRED in lower:
        return ResultadoPing(VISAO_EXPIRADA, "view_expired", status)

    if _tem_login(lower):
        return ResultadoPing(SESSAO_EXPIRADA, "login_no_xml", status)

    if nomes or "<error" in lower:
        return ResultadoPing(INCONCLUSIVO, "erro_jsf", status)

    updates = [(m.group(1), m.group(2)) for m in _UPDATE_RE.finditer(body)]
    view_state, motivo = _view_state_do_partial(updates)
    if not view_state:
        return ResultadoPing(INCONCLUSIVO, motivo, status)
    return ResultadoPing(DISPONIVEL, "ping_ok", status, view_state)


def classe_para_disponibilidade(classe: str) -> str:
    """Visão expirada não é falta de login: para a disponibilidade, é inconclusivo."""
    return INCONCLUSIVO if classe == VISAO_EXPIRADA else classe
