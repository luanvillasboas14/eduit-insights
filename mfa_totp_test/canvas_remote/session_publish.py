"""Entrega cookies já validados à session-api. Desligada por padrão.

O contrato é o de src/session_service.py: POST /session/<modulo>,
Authorization: Bearer e JSON {"cookie": header}. Não grava arquivo local.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlsplit

from src.env_loader import get_env_file
from src.session_store import jsessionid_value

_TIMEOUT = 6.0
_KEYS = ("SIAA_SESSION_PUBLISH", "SIAA_SESSION_URL", "SIAA_SESSION_TOKEN")
_PROCESSO: dict[str, str] | None = None


@dataclass(frozen=True)
class PublishConfig:
    enabled: bool
    url: str
    token: str
    erro: str = ""


@dataclass(frozen=True)
class PublishResult:
    """`motivo` e `http_leitura` só explicam um `incerto`; nunca carregam valores."""

    module: str
    status: str
    http: int | None = None
    motivo: str = ""
    http_leitura: int | None = None
    sonda_api: str = ""
    vinculo: str = ""


# Motivos padronizados de `incerto`. Só constantes: nada da resposta entra aqui.
MOTIVO_TRANSPORTE = "leitura_falha_transporte"
MOTIVO_HTTP = "leitura_http_inesperado"
MOTIVO_INCOMPATIVEL = "leitura_resposta_incompativel"
MOTIVO_MESMO_JSESSIONID = "mesmo_jsessionid_cabecalho_diferente"
MOTIVO_JSESSIONID_DIFERENTE = "jsessionid_diferente_apos_timeout"
MOTIVO_SUBSTITUIDA = "substituida_por_outra_escrita"
MOTIVO_VINCULO_INDETERMINADO = "vinculo_indeterminado"
MOTIVO_SONDA_TROCOU_JSESSIONID = "sonda_trocou_jsessionid"
# A session-api de produção sonda o SIAA dentro do POST e, com a sessão viva, regrava o
# arquivo (cookies rotacionados, um nome por cookie). Só a classe da sonda é registrada.
SONDAS_API = frozenset(
    {"disponivel", "sessao_expirada", "http_403", "inconclusivo", "indisponivel_siaa", "falha",
     "pausa", "desconhecido", "ausente"}
)
MOTIVOS = frozenset(
    {
        MOTIVO_TRANSPORTE,
        MOTIVO_HTTP,
        MOTIVO_INCOMPATIVEL,
        MOTIVO_MESMO_JSESSIONID,
        MOTIVO_JSESSIONID_DIFERENTE,
        MOTIVO_SUBSTITUIDA,
        MOTIVO_VINCULO_INDETERMINADO,
        MOTIVO_SONDA_TROCOU_JSESSIONID,
    }
)


@dataclass(frozen=True)
class _Leitura:
    resultado: str
    motivo: str = ""
    http: int | None = None


def linha_publicacao(result: PublishResult) -> str:
    """Linha de log da publicação. Só módulo, status, códigos HTTP e motivo padronizado."""
    http = "-" if result.http is None else str(result.http)
    linha = f"publicacao {result.module} {result.status} http={http}"
    if result.status == "ok" and result.vinculo == "sonda_da_publicacao":
        linha += " vinculo=sonda_da_publicacao"
    if result.status == "divergente" and result.motivo in MOTIVOS:
        linha += f" motivo={result.motivo}"
    if result.status == "incerto":
        motivo = result.motivo if result.motivo in MOTIVOS else "nao_registrado"
        leitura = "-" if result.http_leitura is None else str(result.http_leitura)
        sonda = "-" if not result.sonda_api else result.sonda_api if result.sonda_api in SONDAS_API else "outra"
        linha += f" motivo={motivo} leitura_http={leitura} sonda_api={sonda}"
    return linha


def effective_publish_flag() -> str:
    """Valor efetivo da publicação. A variável do processo vence o arquivo."""
    processo = {key: os.environ[key] for key in _KEYS if key in os.environ}
    return _merge(processo, _arquivo_env())["SIAA_SESSION_PUBLISH"].strip()


_NOME_TOKEN = "session_token"
_PADRAO = object()


def _token_do_arquivo(raiz) -> str:
    """Token no diretório de segredos (Linux: SIAA_SECRET_DIR). Vazio se ausente ou ilegível."""
    if raiz is None:
        return ""
    from secret_files import ler_texto

    try:
        return ler_texto(raiz, _NOME_TOKEN)
    except (OSError, UnicodeError):
        return ""


def capture_publish_config(
    env: Mapping[str, str] | None = None,
    *,
    file_values: Mapping[str, str] | None = None,
    segredos=_PADRAO,
) -> PublishConfig:
    """Configuração efetiva. Variável explícita do processo vence o arquivo.

    Com a publicação ligada e sem token na configuração, o token vem do arquivo
    `session_token` no diretório de segredos (o mesmo de `senha` e `totp`). Com a
    publicação desligada nenhum segredo é lido.
    """
    if env is not None and file_values is None:
        resolved = {key: str(env.get(key, "") or "") for key in _KEYS}
    else:
        resolved = _merge(
            _processo_explicito() if env is None else env,
            _arquivo_env() if file_values is None else file_values,
        )
    enabled = resolved["SIAA_SESSION_PUBLISH"].strip() == "1"
    url = resolved["SIAA_SESSION_URL"].strip()
    token = resolved["SIAA_SESSION_TOKEN"].strip()
    if enabled and not token:
        if segredos is _PADRAO:
            from secret_files import diretorio_segredos

            segredos = diretorio_segredos()
        token = _token_do_arquivo(segredos)
    erro = ""
    if enabled and (urlsplit(url).scheme.lower() != "https" or not token):
        erro = "configuracao de publicacao recusada"
    return PublishConfig(enabled=enabled, url=url, token=token, erro=erro)


def cookie_para_publicar(item: dict, header: str) -> str:
    """Só o header de um módulo com probe e cookie aceitos. Senão, vazio."""
    if item.get("autenticado") != "sim" or item.get("cookie") != "sim":
        return ""
    if not jsessionid_value(header):
        return ""
    return header.strip()


def candidatos_publicaveis(aceitos: dict[str, str], motivo: str | None) -> dict[str, str]:
    """Expiração da sessão compartilhada invalida candidatos já coletados."""
    if motivo == "sessao expirada":
        return {}
    return dict(aceitos)


def publish_validated(
    cookies: dict[str, str],
    *,
    config: PublishConfig | None = None,
    env: dict | None = None,
    post=None,
    get=None,
    timeout: float = _TIMEOUT,
) -> list[PublishResult]:
    """Um POST por módulo, com a configuração já capturada. Sem novo login."""
    efetiva = config or capture_publish_config(env)
    results: list[PublishResult] = []
    for module, header in cookies.items():
        if module not in {"academico", "financeiro", "inscricoes"} or not jsessionid_value(header):
            results.append(PublishResult(module, "recusado"))
            continue
        if efetiva.erro or not efetiva.enabled or not efetiva.token:
            results.append(PublishResult(module, "recusado"))
            continue
        results.append(
            _post_one(efetiva.url, module, header.strip(), efetiva.token, post, get, timeout)
        )
    return results


def _processo_explicito() -> dict[str, str]:
    global _PROCESSO
    if _PROCESSO is None:
        _PROCESSO = {key: os.environ[key] for key in _KEYS if key in os.environ}
    return _PROCESSO


def _arquivo_env() -> dict[str, str]:
    path = get_env_file()
    found: dict[str, str] = {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError:
        return found
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key in _KEYS:
            found[key] = value.strip().strip('"').strip("'")
    return found


def _merge(processo: Mapping[str, str], arquivo: Mapping[str, str]) -> dict[str, str]:
    resolved = {key: str(arquivo.get(key, "") or "") for key in _KEYS}
    for key in _KEYS:
        if key in processo and processo[key] is not None:
            resolved[key] = str(processo[key])
    return resolved


def _post_one(base, module, header, token, post, get, timeout) -> PublishResult:
    import requests

    sender = post or requests.post
    url = base.rstrip("/") + f"/session/{module}"
    publicacao_id = uuid.uuid4().hex
    corpo = {"cookie": header, "publicacao_id": publicacao_id}
    if module == "inscricoes":
        # Módulo manual na API: o Salvar só aceita cURL. Vai um cURL mínimo (URL exata + Cookie
        # já normalizado como a API normaliza): o hash do recibo confere com ``header``.
        from canvas_remote.inscricoes_flow import curl_minimo

        curl = curl_minimo(header)
        if not curl:
            return PublishResult(module, "recusado")
        corpo = {"curl": curl, "publicacao_id": publicacao_id}
    try:
        response = sender(
            url,
            json=corpo,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            verify=True,
            allow_redirects=False,
        )
    except (requests.Timeout, TimeoutError):
        return _apos_timeout(base, module, header, token, get, timeout, publicacao_id)
    except requests.RequestException:
        return PublishResult(module, "falha")
    resultado = _interpretar(response, module, header, publicacao_id)
    if resultado.status != "ok":
        return resultado
    leitura = _confirmar(base, module, header, token, get, timeout, publicacao_id)
    if leitura.resultado == "igual":
        return resultado
    if leitura.resultado == "vinculada":
        return PublishResult(module, "ok", resultado.http, sonda_api=resultado.sonda_api, vinculo="sonda_da_publicacao")
    if leitura.resultado == "divergente":
        return PublishResult(module, "divergente", resultado.http, leitura.motivo)
    motivo = leitura.motivo
    if leitura.resultado == "ausente":
        motivo = MOTIVO_HTTP
    return PublishResult(module, "incerto", resultado.http, motivo, leitura.http, resultado.sonda_api)


def _apos_timeout(base, module, header, token, get, timeout, publicacao_id="") -> PublishResult:
    """A resposta pode ter se perdido depois da gravação. Não reenvia."""
    leitura = _confirmar(base, module, header, token, get, timeout, publicacao_id)
    if leitura.resultado == "igual":
        return PublishResult(module, "ok")
    if leitura.resultado == "vinculada":
        return PublishResult(module, "ok", vinculo="sonda_da_publicacao")
    if leitura.resultado == "ausente":
        return PublishResult(module, "falha")
    motivo = leitura.motivo
    if leitura.resultado == "divergente":
        motivo = leitura.motivo or MOTIVO_JSESSIONID_DIFERENTE
    return PublishResult(module, "incerto", None, motivo, leitura.http)


def _confirmar(base, module, header, token, get, timeout, publicacao_id="") -> _Leitura:
    import requests

    sender = get or requests.get
    url = base.rstrip("/") + f"/session/{module}"
    try:
        response = sender(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            verify=True,
            allow_redirects=False,
        )
    except (requests.RequestException, TimeoutError, OSError):
        return _Leitura("indeterminado", MOTIVO_TRANSPORTE)
    code = int(getattr(response, "status_code", 0) or 0)
    if code == 404:
        return _Leitura("ausente", MOTIVO_HTTP, code)
    if code != 200:
        return _Leitura("indeterminado", MOTIVO_HTTP, code or None)
    body = _json_de(response)
    if body is None:
        return _Leitura("indeterminado", MOTIVO_INCOMPATIVEL, code)
    stored = body.get("cookie")
    if not isinstance(stored, str) or body.get("module") != module:
        return _Leitura("indeterminado", MOTIVO_INCOMPATIVEL, code)
    stored = stored.strip()
    if stored == header:
        return _Leitura("igual", "", code)
    enviado = jsessionid_value(header)
    lido = jsessionid_value(stored)
    vinculo = body.get("publicacao")
    if isinstance(vinculo, dict) and publicacao_id:
        # Contrato com vínculo: a API diz, da mesma leitura, de qual publicação a
        # versão atual descende. O hash amarra o registro ao conteúdo devolvido.
        consistente = vinculo.get("consistente") is True and vinculo.get("hash") == _hash(stored)
        if not consistente:
            motivo = MOTIVO_MESMO_JSESSIONID if enviado and enviado == lido else ""
            if motivo:
                return _Leitura("sem_origem", MOTIVO_VINCULO_INDETERMINADO, code)
            return _Leitura("divergente", "", code)
        if vinculo.get("publicacao_id") != publicacao_id:
            return _Leitura("divergente", MOTIVO_SUBSTITUIDA, code)
        if vinculo.get("origem") == "sonda":
            if enviado and enviado == lido:
                return _Leitura("vinculada", "", code)
            return _Leitura("sem_origem", MOTIVO_SONDA_TROCOU_JSESSIONID, code)
        return _Leitura("sem_origem", MOTIVO_VINCULO_INDETERMINADO, code)
    if enviado and enviado == lido:
        return _Leitura("sem_origem", MOTIVO_MESMO_JSESSIONID, code)
    return _Leitura("divergente", "", code)


def _hash(header: str) -> str:
    return hashlib.sha256(header.strip().encode("utf-8")).hexdigest()


def _interpretar(response, module: str, header: str, publicacao_id: str = "") -> PublishResult:
    code = int(getattr(response, "status_code", 0) or 0)
    if code == 401:
        return PublishResult(module, "nao_autorizado", code)
    if code != 200:
        return PublishResult(module, "falha", code or None)
    body = _json_de(response)
    if (
        body is None
        or body.get("ok") is not True
        or body.get("module") != module
        or body.get("length") != len(header)
    ):
        return PublishResult(module, "incompativel", code)
    recibo = body.get("publicacao")
    if recibo is not None and (
        not isinstance(recibo, dict)
        or recibo.get("id") != publicacao_id
        or recibo.get("gravada") is not True
        or recibo.get("hash_recebido") != _hash(header)
    ):
        # A API com recibo não gravou exatamente o que foi enviado com este id.
        return PublishResult(module, "incompativel", code)
    return PublishResult(module, "ok", code, sonda_api=_classe_da_sonda(body))


def _classe_da_sonda(body: dict) -> str:
    """Classe da sonda que a API rodou no POST. `ausente` se a API não informou."""
    sonda = body.get("sonda")
    if not isinstance(sonda, dict):
        return "ausente"
    if sonda.get("adiado"):
        return sonda.get("classe") if sonda.get("classe") in {"pausa", "desconhecido"} else "pausa"
    classe = sonda.get("classe")
    return classe if isinstance(classe, str) and classe in SONDAS_API else "outra"


def _json_de(response) -> dict | None:
    if hasattr(response, "get_data"):
        text = response.get_data(as_text=True)
    else:
        text = getattr(response, "text", "") or ""
    if not text or text.lstrip().startswith("<"):
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
