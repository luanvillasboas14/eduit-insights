"""Worker de keep-alive para sessões do SIAA (F5 BIG-IP APM).

O BIG-IP APM rotaciona os cookies `TS01...` e `f5_cspm` a cada requisição
autenticada. Um GET periódico captura os novos valores via `Set-Cookie` e
regrava os arquivos de cookie, mantendo a sessão viva por renovação deslizante.

Módulos suportados: `academico` e `financeiro` (JSSESSIONIDs separados,
sessions isoladas, arquivos de cookie independentes).

Uso:
    python -m src.session_keepalive --once            # um ciclo e sai
    python -m src.session_keepalive --interval 300    # loop a cada 5 min (padrão)
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import random
import re
import socket
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests

from src.env_loader import get_project_root, load_project_env
from src.siaa_http_client import (
    BROWSER_BASE_HEADERS,
    ENDPOINT,
    FIN_BASE,
    GET_EXTRA_HEADERS,
    _ajax_headers,
    _load_cookie_header,
)
from src import session_store

load_project_env()

log = logging.getLogger("session_keepalive")

# Arquivo de status legível: mostra se a sessão está viva e quando caiu.
_STATUS_FILE = get_project_root() / "cookies" / "keepalive_status.txt"

# Histórico TSV de checagens (uma linha por módulo por ciclo).
_HISTORY_FILE = get_project_root() / "cookies" / "keepalive_history.tsv"
_HISTORY_MAX_LINES = 5000  # linhas de dados (fora o cabeçalho)

# Porta local usada só como trava de instância única (não abre serviço de rede).
_LOCK_PORT = 53517
_lock_socket: socket.socket | None = None


def _acquire_single_instance_lock() -> bool:
    """Garante que só exista UM worker rodando.

    Tenta reservar uma porta local; se já estiver reservada, é sinal de que
    outro keep-alive está ativo e este deve sair. O socket fica aberto pela
    vida do processo (guardado em global) para segurar a trava.
    """
    global _lock_socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", _LOCK_PORT))
    except OSError:
        s.close()
        return False
    _lock_socket = s
    return True

# Palavras-chave que indicam que a sessão caiu (redirect de autenticação do F5)
_DEAD_KEYWORDS = ("login", "authok", "access_denied", "my.policy", "ssoid")

# Status HTTP considerados como "sessão viva" (o F5 deixou passar)
_ALIVE_STATUSES = {200, 404}

# URL de prova por módulo
_MODULE_URLS: dict[str, str] = {
    "academico": ENDPOINT,
    "financeiro": FIN_BASE + "consultaTesouraria.jsf?init=1&cod_empr=12&cod_inst=18",
    # Consulta de inscrições: módulo manual (cURL no painel), sempre no modo JSF.
    "inscricoes": "https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf",
}


def probe_url(module: str) -> str:
    """URL real do módulo. Não há origem alternativa."""
    url = _MODULE_URLS.get(module)
    if url is None:
        raise ValueError(
            f"Módulo desconhecido: {module!r}. Válidos: {list(_MODULE_URLS)}"
        )
    return url


def _seed_jar(session: requests.Session, header: str) -> None:
    """Semeia o cookie jar da session a partir de um header Cookie plano.

    Cada `nome=valor` separado por `;` vira um cookie no jar com domain
    `.cruzeirodosul.edu.br`. NÃO fixa `session.headers["Cookie"]` para
    que o requests gerencie a rotação via Set-Cookie automaticamente.
    """
    for part in header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if name:
            session.cookies.set(name, value, domain=".cruzeirodosul.edu.br")


def _header_do_jar(session: requests.Session, host: str) -> str:
    """Um nome por cookie. O valor do host da resposta prevalece sobre a semente."""
    host = (host or "").lower()
    ordem: list[str] = []
    valores: dict[str, str] = {}
    nota: dict[str, int] = {}
    for cookie in session.cookies:
        dominio = (cookie.domain or "").lstrip(".").lower()
        if dominio == host:
            peso = 2
        elif dominio and host.endswith("." + dominio):
            peso = 1
        else:
            peso = 0
        if cookie.name not in valores:
            ordem.append(cookie.name)
            valores[cookie.name] = cookie.value
            nota[cookie.name] = peso
        elif peso >= nota[cookie.name]:
            valores[cookie.name] = cookie.value
            nota[cookie.name] = peso
    return "; ".join(f"{nome}={valores[nome]}" for nome in ordem)


def _is_dead(status: int, headers: dict, body: str) -> bool:
    """Retorna True se a resposta indica sessão expirada / redirect de autenticação."""
    if status in _ALIVE_STATUSES:
        # Mesmo com 200/404, verifica o corpo e o Location por precaução
        location = headers.get("Location", "").lower()
        body_lower = body[:2000].lower()
        for kw in _DEAD_KEYWORDS:
            if kw in location or kw in body_lower:
                return True
        return False

    # 3xx: redirect — pode ser redirect de auth
    if 300 <= status < 400:
        location = headers.get("Location", "").lower()
        for kw in _DEAD_KEYWORDS:
            if kw in location:
                return True
        # Redirect genérico também conta como morto
        return True

    # 401 / 403: acesso negado explícito
    if status in (401, 403):
        return True

    # Qualquer outro status inesperado: conservador, trata como morto
    return True


def jitter_padrao() -> float:
    """Variação do worker, em minutos. O teto de espera continua em 45."""
    return random.uniform(0, 5)


def _resolver_jitter(jitter, jitter_minutos: float | None) -> float:
    if jitter is not None:
        return max(0.0, float(jitter()))
    if jitter_minutos is not None:
        return max(0.0, float(jitter_minutos))
    return max(0.0, float(jitter_padrao()))


# Versões da última sonda de cada módulo, só hashes: a testada (lida pela própria sonda) e a
# persistida (devolvida pelo commit CAS, calculada sob a trava do módulo). O worker roda um módulo
# por vez num processo; ``executar_ciclo`` limpa e lê a entrada em volta de cada sonda.
# 30/11/2026: o TS01 rotaciona a cada 200, então a versão testada nunca é a gravada depois; a
# renovação precisa das duas para encadear sondas sem aceitar uma publicação concorrente.
_VERSOES: dict[str, dict[str, str]] = {}
# Diagnóstico da resposta que decidiu o ciclo de cada módulo (ver ``diagnostico_resposta``).
_DIAG: dict[str, dict] = {}


def _commit_probe(module: str, new_header: str, original: str):
    gravada = session_store.commit_probe_result(module, new_header, original)
    if isinstance(gravada, str) and gravada:
        _VERSOES.setdefault(module, {})["persistida"] = gravada
    return gravada


def _commit_jsf(module: str, new_header: str, original: str, view):
    gravada = session_store.commit_jsf_result(module, new_header, original, view)
    if isinstance(gravada, str) and gravada:
        _VERSOES.setdefault(module, {})["persistida"] = gravada
    return gravada


def keepalive_once(
    module: str,
    *,
    agora_ms: int | None = None,
    jitter_minutos: float | None = None,
    jitter=None,
    transport=None,
    modo: str = "get",
) -> dict:
    """Executa uma sonda de keep-alive para o módulo indicado.

    ``modo="get"`` (padrão) é o GET de página de sempre. ``modo="jsf"`` faz o
    ping AJAX JSF (ver ``_ciclo_jsf``); os dois nunca rodam no mesmo ciclo.

    Carrega o cookie atual, cria uma session isolada, faz um GET leve e,
    se a sessão ainda estiver viva, captura os cookies rotacionados e
    regrava o arquivo do módulo.

    Retorna::

        {
            "module":  str,          # nome do módulo
            "alive":   bool,         # True = sessão viva
            "status":  int,          # código HTTP recebido
            "rotated": list[str],    # nomes de cookies que mudaram de valor
        }

    Nunca loga valores de cookie — apenas nomes e contagens.
    """
    url = probe_url(module)
    manual = session_store.modulo_manual(module)
    if manual:
        # Módulo manual: sempre JSF; respeita a pausa global (só lê), nunca a
        # abre nem a encerra, e nunca pega a reserva da sonda de disponibilidade.
        modo = "jsf"

    agora = int(time.time() * 1000) if agora_ms is None else int(agora_ms)
    jitter_minutos = _resolver_jitter(jitter, jitter_minutos)
    pausa = session_store.ler_disponibilidade()
    if pausa.get("estado") == "desconhecido":
        return _adiado(module, "desconhecido")
    em_pausa = pausa.get("estado") == "pausa"
    geracao = int(pausa.get("geracao") or 0)
    if manual and em_pausa:
        # Só a pausa por SIAA fora do ar segura o módulo manual. Pausa por
        # 403/inconclusivo é do cookie de acadêmico/financeiro: o manual segue o
        # ping dele (sem reserva e sem gravar a disponibilidade).
        if pausa.get("motivo") == "indisponivel_siaa":
            return _adiado(module)
        em_pausa = False
    if em_pausa and agora < int(pausa.get("proxima_sonda") or 0):
        return _adiado(module)
    if (not manual or session_store.modulo_renovavel(module)) and not em_pausa:
        # Módulo expirado/bloqueado: espaçamento próprio (PR 3, desligado por padrão). Inscrições
        # entra só com a renovação automática dela ligada (30/11/2026: bloqueada e sondada a cada ciclo).
        from src import espacamento_pings

        if espacamento_pings.decidir(module, agora) is not None:
            return _adiado(module)
    if not manual and not em_pausa and session_store.modulo_espacado(module, agora):
        # Falha HTTP isolada deste módulo: espera própria; os outros seguem o ritmo normal.
        return _adiado(module)

    # Versão e header saem da mesma leitura. A sonda só grava se ela permanecer.
    versao_original = session_store.read_module_cookies(module)
    header_original = versao_original.strip()
    if not header_original and manual:
        # Sem sessão cadastrada: nenhuma requisição ao SIAA.
        return _adiado(module, "nao_configurada")
    if not header_original:
        try:
            header_original = _load_cookie_header(module=module)
        except ValueError as exc:
            log.warning(
                "[%s] Não foi possível carregar os cookies: %s. "
                "Rode: python semear_sessao.py %s",
                module, exc, module,
            )
            return {"module": module, "alive": False, "status": 0, "rotated": [], "classe": "falha"}
        versao_original = session_store.read_module_cookies(module)

    if versao_original.strip():
        # Mesma leitura usada como base do CAS: é esta versão que a sonda testa.
        _VERSOES[module] = {"testada": session_store.hash_cookie(versao_original)}

    reserva = None
    if em_pausa:
        reserva = session_store.adquirir_reserva(agora)
        if reserva is None:
            return _adiado(module)
        geracao = int(reserva.get("geracao") or 0)

    # Mapa nome → valor ANTES da requisição (para detectar rotação)
    original_values: dict[str, str] = {}
    for part in header_original.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, _, value = part.partition("=")
        original_values[name.strip()] = value.strip()

    # --- Session ISOLADA para este módulo ---
    session = requests.Session()
    session.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(session, header_original)

    if modo == "jsf":
        return _ciclo_jsf(
            module,
            session,
            url,
            versao_original,
            original_values,
            reserva,
            agora,
            jitter_minutos,
            geracao,
            transport,
        )

    # --- GET de prova ---
    try:
        if transport is not None:
            resp = transport(url)
        else:
            resp = session.get(
                url,
                headers={**GET_EXTRA_HEADERS},
                timeout=60,
                allow_redirects=False,
            )
    except requests.RequestException as exc:
        log.error("[%s] Falha de rede na sonda: %s", module, exc)
        return _apos_sonda(
            module,
            "indisponivel_siaa",
            0,
            reserva,
            agora,
            jitter_minutos,
            geracao,
            versao_original,
        )

    status = resp.status_code
    resp_headers = dict(resp.headers)
    from src.session_situacao import situacao_operacional

    classe = situacao_operacional(status, resp_headers, resp.text, module=module)
    if classe != "disponivel":
        if classe == "sessao_expirada":
            log.warning(
                "[%s] Sessão expirada por evidência de login (status=%d).",
                module,
                status,
            )
        return _apos_sonda(
            module,
            classe,
            status,
            reserva,
            agora,
            jitter_minutos,
            geracao,
            versao_original,
        )

    # --- Sessão VIVA: um nome por cookie; o host da resposta vence a semente ---
    new_header = _header_do_jar(session, urlsplit(url).hostname or "")
    gravados = {
        nome.strip(): valor.strip()
        for parte in new_header.split(";")
        if "=" in parte
        for nome, _, valor in [parte.partition("=")]
    }
    rotated = [
        nome
        for nome, valor in gravados.items()
        if nome in original_values and valor != original_values[nome]
    ]

    if not _pausa_confirmada(
        module, reserva, agora, jitter_minutos, "disponivel", geracao, versao_original
    ):
        log.warning("[%s] Sonda descartada: o estado de disponibilidade mudou", module)
        return {
            "module": module,
            "alive": True,
            "status": status,
            "rotated": rotated,
            "persisted": False,
            "classe": "disponivel",
        }
    # Regrava somente se houver conteúdo (proteção extra)
    if new_header:
        if not _commit_probe(module, new_header, versao_original):
            log.warning(
                "[%s] Sonda descartada: a sessão foi substituída durante a prova",
                module,
            )
            return {
                "module": module,
                "alive": True,
                "status": status,
                "rotated": rotated,
                "persisted": False,
            }
        log.debug("[%s] Cookie regravado (%d nomes rotacionados)", module, len(rotated))
    else:
        log.warning("[%s] Jar vazio após GET — arquivo NÃO regravado", module)

    return {
        "module": module,
        "alive": True,
        "status": status,
        "rotated": rotated,
        "classe": "disponivel",
        "persisted": bool(new_header),
    }


def _adiado(module: str, classe: str = "pausa") -> dict:
    return {
        "module": module,
        "alive": classe not in ("desconhecido", "nao_configurada"),
        "status": None,
        "rotated": [],
        "classe": classe,
        "persisted": False,
        "adiado": True,
    }


def _pausa_confirmada(
    module: str,
    reserva,
    agora: int,
    jitter_minutos: float,
    resultado: str,
    geracao: int,
    versao: str,
    status_http: int = 0,
) -> bool:
    automatico = not session_store.modulo_manual(module)
    if automatico and resultado == "indisponivel_siaa" and status_http and reserva is None:
        # Resposta HTTP de falha (ex.: 503) de UM módulo: espaçamento só dele. A pausa global só
        # abre se outro módulo também estiver falhando (falha compartilhada). Falha de rede (sem
        # resposta HTTP, status 0) continua abrindo a pausa global como antes. Indisponibilidade
        # nunca é evidência de sessão expirada: não dispara login.
        if not session_store.registrar_falha_modulo(module, agora, jitter_minutos):
            log.warning("[%s] Indisponibilidade isolada (status=%s); só este módulo fica espaçado.",
                        module, status_http)
            return session_store.read_module_cookies(module) == versao
    elif automatico and resultado != "indisponivel_siaa":
        session_store.limpar_falha_modulo(module)
    if session_store.modulo_manual(module):
        # Módulo manual não grava a disponibilidade global: a falha dele não
        # pausa nem expira acadêmico e financeiro. A gravação do cookie e da
        # visão continua protegida pela trava e pelo CAS de ``commit_jsf_result``.
        return session_store.read_module_cookies(module) == versao
    return session_store.aplicar_resultado_sonda(
        module,
        versao,
        resultado,
        agora,
        jitter_minutos,
        geracao,
        reserva,
    )


def _apos_sonda(
    module: str,
    classe: str,
    status: int,
    reserva,
    agora: int,
    jitter_minutos: float,
    geracao: int,
    versao: str,
) -> dict:
    _pausa_confirmada(module, reserva, agora, jitter_minutos, classe, geracao, versao, status)
    return {
        "module": module,
        "alive": False,
        "status": status,
        "rotated": [],
        "classe": classe,
        "persisted": False,
    }


def _rotacionados(session: requests.Session, url: str, original_values: dict[str, str]) -> tuple[str, list[str]]:
    new_header = _header_do_jar(session, urlsplit(url).hostname or "")
    gravados = {
        nome.strip(): valor.strip()
        for parte in new_header.split(";")
        if "=" in parte
        for nome, _, valor in [parte.partition("=")]
    }
    rotated = [
        nome
        for nome, valor in gravados.items()
        if nome in original_values and valor != original_values[nome]
    ]
    return new_header, rotated


def _motivo_descarte(module: str, versao_original: str) -> str:
    """Por que o resultado não foi aplicado: outra escrita no cookie ou mudança de disponibilidade."""
    if session_store.read_module_cookies(module) != versao_original:
        return "substituida"
    return "disponibilidade_mudou"


# Estado de um cookie na resposta, comparado em memória com o valor enviado (nunca persistido).
COOKIE_NAO_RECEBIDO = "nao_recebido"
COOKIE_REEMITIDO_IGUAL = "reemitido_igual"
COOKIE_ALTERADO = "alterado"
COOKIE_INDETERMINADO = "indeterminado"
_COOKIES_DIAG = {"jsessionid": "JSESSIONID", "afinidade": "INGRESSCOOKIE"}


def _destino(alvo: str) -> str | None:
    from src import session_jsf as jsf

    if not alvo:
        return None
    partes = urlsplit(alvo.strip())
    host = (partes.hostname or "").lower()
    caminho = (partes.path or "").lower()
    if host.endswith("microsoftonline.com") or host.endswith("login.microsoft.com"):
        return "entra"
    if "/my.policy" in caminho or "/vdesk" in caminho or "my.logout" in caminho:
        return "apm"
    if not host or "cruzeirodosul" in host:
        return "siaa_login" if jsf._tem_login(caminho) or "login" in caminho or "oauth" in caminho else "siaa_outro"
    return "outro"


def _set_cookies(headers) -> list[tuple[str, str]] | None:
    """Pares (NOME, valor) de todos os Set-Cookie; None se não der para ler com segurança."""
    get_all = getattr(headers, "get_all", None) or getattr(headers, "getlist", None)
    if callable(get_all):
        brutos = list(get_all("Set-Cookie") or [])
    else:
        unico = headers.get("Set-Cookie") if hasattr(headers, "get") else None
        if unico is None and hasattr(headers, "get"):
            unico = headers.get("set-cookie")
        # Vários Set-Cookie juntados por vírgula (requests): separa só antes de "nome=".
        brutos = re.split(r",(?=\s*[A-Za-z0-9_\-]+=)", unico) if unico else []
    pares = []
    for bruto in brutos:
        if not isinstance(bruto, str):
            return None
        nome, sep, resto = bruto.partition("=")
        if not sep:
            continue
        pares.append((nome.strip().upper(), resto.split(";", 1)[0].strip()))
    return pares


def _estado_cookie(pares, nome: str, enviados: dict[str, str]) -> str:
    if pares is None:
        return COOKIE_INDETERMINADO
    valores = {v for n, v in pares if n == nome}
    if not valores:
        return COOKIE_NAO_RECEBIDO
    enviado = next((v for n, v in enviados.items() if n.strip().upper() == nome), None)
    if len(valores) != 1 or enviado is None:
        return COOKIE_INDETERMINADO  # mais de um valor, ou nada enviado para comparar
    return COOKIE_REEMITIDO_IGUAL if valores.pop() == enviado else COOKIE_ALTERADO


def diagnostico_resposta(status, headers, body: str = "", enviados: dict[str, str] | None = None,
                         module: str | None = None, etapa: str = "get") -> dict:
    """Classes fixas sobre uma resposta, sem URL, query, valor nem identificador.

    ``destino``: só para 3xx (Location) ou partial-response JSF com ``<redirect url>``.
    ``jsessionid`` / ``afinidade``: JSESSIONID / INGRESSCOOKIE da resposta comparado, em memória,
    com o valor enviado (``nao_recebido``, ``reemitido_igual``, ``alterado``, ``indeterminado``).
    Um cookie alterado não prova sessão nova nem troca de servidor: é só o que o servidor emitiu."""
    from src import session_jsf as jsf

    headers = headers if headers is not None else {}
    alvo = ""
    if isinstance(status, int) and 300 <= status < 400:
        alvo = (headers.get("Location") or headers.get("location") or "") if hasattr(headers, "get") else ""
    elif isinstance(body, str) and "<partial-response" in body[:2000].lower():
        achado = jsf._REDIRECT_RE.search(body)
        alvo = achado.group(1) if achado else ""
    pares = _set_cookies(headers)
    enviados = enviados or {}
    diag = {
        "destino": _destino(alvo),
        **{chave: _estado_cookie(pares, nome, enviados) for chave, nome in _COOKIES_DIAG.items()},
    }
    try:
        # X1 (classificacao_quedas): onde e qual evidência, classe do caminho, formato do ViewState.
        from src import classificacao_quedas

        diag.update(classificacao_quedas.sinais_resposta(status, headers, body, module, etapa))
    except Exception as exc:  # noqa: BLE001 - os sinais novos nunca derrubam os do #85
        diag["sinais_falha"] = True
        aviso_diagnostico("sinais", exc)
    try:
        # Fase 0 (17/12/2026): classes dos Set-Cookie e do redirect, só em 3xx. Falha isolada.
        from src import classificacao_quedas

        diag.update(classificacao_quedas.sinais_set_cookie(status, headers, module))
    except Exception as exc:  # noqa: BLE001
        diag["sinais_falha"] = True
        aviso_diagnostico("set_cookie", exc)
    return diag


def _registrar_diag(module: str, etapa: str, resp, enviados: dict[str, str]) -> None:
    """Guarda o diagnóstico de ``etapa`` ("ping" ou "get"). Isolado: qualquer erro vira só a marca
    ``falha`` e nunca muda o resultado do keepalive."""
    try:
        headers = getattr(getattr(resp, "raw", None), "headers", None) or resp.headers
        diag = diagnostico_resposta(resp.status_code, headers, getattr(resp, "text", "") or "", enviados,
                                    module=module, etapa=etapa)
    except Exception:  # noqa: BLE001 - instrumentação nunca derruba o ciclo
        diag = {"falha": True}
    try:
        _DIAG.setdefault(module, {})[etapa] = diag
    except Exception:  # noqa: BLE001
        pass


_CHAVES_SET_COOKIE = ("sc_familias", "sc_js_path", "sc_js_validade", "sc_js_flags", "location_forma", "no_store")


def diagnostico_para_evento(diag) -> dict:
    """Campos planos do evento (``ping_*`` e ``get_*``); vazio se não houver ou se falhar."""
    try:
        campos = {}
        for etapa in ("ping", "get"):
            d = (diag or {}).get(etapa)
            if not isinstance(d, dict):
                continue
            if d.get("falha"):
                campos["diag_falha"] = True
                continue
            for chave in ("destino", "jsessionid", "afinidade"):
                campos[f"{etapa}_{chave}"] = d.get(chave)
            for chave in ("marca", "familia", "caminho"):  # X1: só quando a resposta foi classificada
                if chave in d:
                    campos[f"{etapa}_{chave}"] = d.get(chave)
            for chave in _CHAVES_SET_COOKIE:  # Fase 0: só em respostas 3xx
                if chave in d:
                    campos[f"{etapa}_{chave}"] = d.get(chave)
            if etapa == "ping" and d.get("vs_formato"):
                campos["ping_vs_formato"] = d.get("vs_formato")
            if d.get("sinais_falha"):
                campos["diag_falha"] = True
        return campos
    except Exception:  # noqa: BLE001
        return {"diag_falha": True}


_AVISOS_DIAGNOSTICO: set[str] = set()


def aviso_diagnostico(etapa: str, exc: BaseException) -> None:
    """Registro técnico sanitizado da degradação do diagnóstico: só a etapa e o tipo da exceção (nunca a
    mensagem, que poderia carregar caminho, cabeçalho ou cookie). Uma vez por etapa e processo."""
    if etapa in _AVISOS_DIAGNOSTICO:
        return
    _AVISOS_DIAGNOSTICO.add(etapa)
    try:
        log.warning("diagnostico_quedas indisponivel etapa=%s erro=%s (keepalive segue sem ele)",
                    etapa, type(exc).__name__)
    except Exception:  # noqa: BLE001
        pass


class RastreadorInerte:
    """Substituto quando ``classificacao_quedas`` não importa ou não constrói: não observa nada."""

    inerte = True

    def observar(self, *_a, **_k) -> dict:
        return {}


def criar_rastreador():
    try:
        from src import classificacao_quedas
    except Exception as exc:  # noqa: BLE001
        aviso_diagnostico("import", exc)
        return RastreadorInerte()
    try:
        return classificacao_quedas.Rastreador()
    except Exception as exc:  # noqa: BLE001
        aviso_diagnostico("construcao", exc)
        return RastreadorInerte()


def _identidade(module: str, conteudo: str):
    """X2 (classificacao_quedas): identidade da versão sondada, só para comparação em memória."""
    try:
        from src import classificacao_quedas

        return classificacao_quedas.identidade_da_versao(module, conteudo)
    except Exception:  # noqa: BLE001
        return None


def _resultado_jsf(module: str, classe: str, status, motivo: str, etapa: str, **extra) -> dict:
    return {
        "module": module,
        "alive": classe == "disponivel",
        "status": status,
        "rotated": [],
        "classe": classe,
        "persisted": False,
        "modo": "jsf",
        "etapa": etapa,
        "motivo": motivo,
        **extra,
    }


def _ciclo_jsf(
    module: str,
    session: requests.Session,
    url: str,
    versao_original: str,
    original_values: dict[str, str],
    reserva,
    agora: int,
    jitter_minutos: float,
    geracao: int,
    transport,
) -> dict:
    """Um ciclo do modo JSF: uma única requisição por módulo.

    Sem visão guardada para a sessão atual (JSESSIONID), o ciclo é o GET
    inicial da página protegida, que confirma a sessão como no modo GET e
    guarda formulário e ViewState. Com visão, o ciclo é só o POST AJAX
    ``execute=@none``. Cookie e visão são gravados juntos e só sobre a versão
    lida no início (CAS): publicação ou semeadura durante o ping vence.
    """
    from src import session_jsf as jsf

    guardada = session_store.read_jsf_view(module, versao_original)
    if not guardada:
        return _jsf_get_inicial(
            module, session, url, versao_original, original_values,
            reserva, agora, jitter_minutos, geracao, transport,
        )
    visao = jsf.Visao(
        form_id=str(guardada["form_id"]),
        action=str(guardada["action"]),
        referer=str(guardada.get("referer") or url),
        view_state=str(guardada["view_state"]),
    )
    if not jsf.form_id_aceito(module, visao.form_id) or not jsf._action_valida(module, visao.action):
        return _jsf_get_inicial(
            module, session, url, versao_original, original_values,
            reserva, agora, jitter_minutos, geracao, transport,
        )

    headers = {**_ajax_headers(), "Referer": visao.referer}
    try:
        resp = session.post(
            visao.action,
            data=jsf.corpo_do_ping(visao),
            headers=headers,
            timeout=jsf.TIMEOUT_PING,
            allow_redirects=False,
        )
    except requests.Timeout:
        res = jsf.ResultadoPing(jsf.INDISPONIVEL, "timeout", 0)
    except requests.RequestException:
        res = jsf.ResultadoPing(jsf.INDISPONIVEL, "rede", 0)
    else:
        res = jsf.classificar_ping(resp.status_code, dict(resp.headers), resp.text)
        _registrar_diag(module, "ping", resp, original_values)

    if res.classe == jsf.SESSAO_EXPIRADA:
        # Sinal de login no ping NÃO basta para declarar a sessão expirada: o
        # aplicativo pode responder a uma visão inválida com redirect para o
        # login (incidente de 19/11). Confirma com o GET da página protegida.
        log.warning("[%s] Ping JSF com sinal de login (%s, status=%s); confirmando por GET.",
                    module, res.motivo, res.status)
        return _confirmar_login_por_get(
            module, url, versao_original, original_values,
            reserva, agora, jitter_minutos, geracao, transport, res,
        )

    if res.classe == jsf.INDISPONIVEL:
        # Mesmo tratamento do GET: não grava cookie nem visão.
        log.error("[%s] Ping JSF sem resposta útil do SIAA (%s).", module, res.motivo)
        _pausa_confirmada(module, reserva, agora, jitter_minutos, res.classe, geracao, versao_original,
                          res.status if isinstance(res.status, int) else 0)
        return _resultado_jsf(module, res.classe, res.status, res.motivo, "ping")

    if res.classe != jsf.DISPONIVEL:
        # Visão expirada ou resposta inconclusiva: não é falta de login. Nada
        # da resposta é aceito (nem cookie) e a visão é descartada.
        novo_jsid = any(c.name == "JSESSIONID" for c in session.cookies if c.value != original_values.get("JSESSIONID"))
        log.warning(
            "[%s] Ping JSF %s (%s, status=%s%s); a visão será refeita por GET.",
            module, res.classe, res.motivo, res.status,
            ", com JSESSIONID novo na resposta" if novo_jsid else "",
        )
        if res.classe == jsf.VISAO_EXPIRADA:
            # O GET inicial decide, já neste ciclo, se a sessão vale (e conclui
            # a reserva de pausa, se houver). Jar novo, semeado da versão
            # gravada: nenhum cookie da resposta expirada é usado.
            if not _commit_jsf(module, "", versao_original, None):
                return _resultado_jsf(module, res.classe, res.status, "substituida", "ping", alive=False)
            limpa = requests.Session()
            limpa.headers.update(BROWSER_BASE_HEADERS)
            _seed_jar(limpa, versao_original.strip())
            resultado = _jsf_get_inicial(
                module, limpa, url, versao_original, original_values,
                reserva, agora, jitter_minutos, geracao, transport,
            )
            resultado["visao_expirada"] = True
            resultado["jsessionid_novo"] = novo_jsid
            return resultado
        _pausa_confirmada(
            module, reserva, agora, jitter_minutos,
            jsf.classe_para_disponibilidade(res.classe), geracao, versao_original,
        )
        _commit_jsf(module, "", versao_original, None)
        return _resultado_jsf(
            module, res.classe, res.status, res.motivo, "ping",
            alive=False, jsessionid_novo=novo_jsid,
        )

    new_header, rotated = _rotacionados(session, url, original_values)
    if not _pausa_confirmada(module, reserva, agora, jitter_minutos, "disponivel", geracao, versao_original):
        motivo = _motivo_descarte(module, versao_original)
        log.warning("[%s] Ping descartado (%s)", module, motivo)
        return _resultado_jsf(module, "disponivel", res.status, motivo, "ping", rotated=rotated)
    nova = {
        "form_id": visao.form_id,
        "action": visao.action,
        "referer": visao.referer,
        "view_state": res.view_state,
        "atualizado_em": agora,
    }
    if not _commit_jsf(module, new_header, versao_original, nova):
        log.warning("[%s] Ping descartado: a sessão foi substituída durante o ping", module)
        return _resultado_jsf(module, "disponivel", res.status, "substituida", "ping", rotated=rotated)
    return _resultado_jsf(module, "disponivel", res.status, res.motivo, "ping", rotated=rotated, persisted=True)


def _confirmar_login_por_get(
    module: str,
    url: str,
    versao_original: str,
    original_values: dict[str, str],
    reserva,
    agora: int,
    jitter_minutos: float,
    geracao: int,
    transport,
    ping,
) -> dict:
    """Ping com sinal de login: descarta a visão e decide pelo GET da página, no mesmo ciclo.

    - A visão que provocou o redirect é descartada antes do GET (CAS sobre a versão
      lida no início): nunca é reutilizada. Publicação nova no meio vence.
    - O GET usa um jar NOVO semeado com essa versão: nenhum cookie da resposta
      suspeita do ping é aproveitado.
    - GET com página JSF válida: visão refeita, módulo disponível, sem renovação.
    - GET com evidência de login: sessão expirada confirmada.
    - GET com rede, 403, 5xx ou inconclusivo: a classe do GET vale (não é
      ``sessao_expirada``), portanto não autoriza renovação.
    """
    if not _commit_jsf(module, "", versao_original, None):
        log.warning("[%s] Confirmação descartada: a sessão foi substituída durante o ping", module)
        return _resultado_jsf(module, _jsf_inconclusivo(), ping.status, "substituida", "ping", alive=False)
    limpa = requests.Session()
    limpa.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(limpa, versao_original.strip())
    resultado = _jsf_get_inicial(
        module, limpa, url, versao_original, original_values,
        reserva, agora, jitter_minutos, geracao, transport, login_amplo=True,
    )
    resultado["ping_login"] = ping.motivo
    if session_store.read_module_cookies(module) != versao_original and resultado.get("classe") != "disponivel":
        # Publicação nova durante o GET: a resposta antiga não decide nada sobre ela.
        resultado.update({"classe": _jsf_inconclusivo(), "motivo": "substituida", "alive": False})
        return resultado
    classe = resultado.get("classe")
    if classe == "sessao_expirada":
        resultado["motivo"] = "login_confirmado_get"
    elif classe == "disponivel" and resultado.get("motivo") == "visao_aberta":
        # Só quando a visão foi de fato refeita; sem formulário o motivo do GET é mantido.
        resultado["motivo"] = "visao_refeita_apos_login"
    log.warning("[%s] Confirmação por GET após sinal de login no ping: %s (%s).",
                module, classe, resultado.get("motivo"))
    return resultado


def _login_no_get(status: int, headers: dict, body: str) -> bool:
    """Marcas de login do ping aplicadas à resposta do GET (redirect 3xx ou página HTML de login)."""
    from src import session_jsf as jsf

    if 300 <= status < 400:
        destino = (headers.get("Location") or headers.get("location") or "").lower()
        ultimo = urlsplit(destino).path.rsplit("/", 1)[-1]
        return jsf._tem_login(destino) or "login" in ultimo
    if status == 200 and "<partial-response" not in (body or "").lower():
        return jsf.classificar_ping(status, headers, body).classe == jsf.SESSAO_EXPIRADA
    return False


def _jsf_inconclusivo() -> str:
    from src import session_jsf as jsf

    return jsf.INCONCLUSIVO


def _jsf_get_inicial(
    module: str,
    session: requests.Session,
    url: str,
    versao_original: str,
    original_values: dict[str, str],
    reserva,
    agora: int,
    jitter_minutos: float,
    geracao: int,
    transport,
    *,
    login_amplo: bool = False,
) -> dict:
    """GET da página protegida: confirma a sessão (critério do modo GET) e abre a visão.

    ``login_amplo`` (só na confirmação de um ping com sinal de login): uma resposta que
    o critério do modo GET deixaria ``inconclusivo`` vira ``sessao_expirada`` se tiver as
    mesmas marcas de login que o ping reconhece (``_login_no_get``). Página JSF válida
    nunca é rebaixada.
    """
    from src import session_jsf as jsf
    from src.session_situacao import situacao_operacional

    try:
        if transport is not None:
            resp = transport(url)
        else:
            resp = session.get(
                url,
                headers={**GET_EXTRA_HEADERS},
                timeout=60,
                allow_redirects=False,
            )
    except requests.RequestException:
        log.error("[%s] Falha de rede no GET inicial do modo JSF", module)
        _pausa_confirmada(module, reserva, agora, jitter_minutos, "indisponivel_siaa", geracao, versao_original)
        return _resultado_jsf(module, "indisponivel_siaa", 0, "rede", "get_inicial")

    status = resp.status_code
    # Guardado à parte do ping: na confirmação por GET a sequência completa fica no evento.
    _registrar_diag(module, "get", resp, original_values)
    classe = situacao_operacional(status, dict(resp.headers), resp.text, module=module)
    if login_amplo and classe == "inconclusivo" and _login_no_get(status, dict(resp.headers), resp.text):
        classe = "sessao_expirada"
    if classe != "disponivel":
        if classe == "sessao_expirada":
            log.warning("[%s] Sessão expirada por evidência de login (status=%d).", module, status)
        _pausa_confirmada(module, reserva, agora, jitter_minutos, classe, geracao, versao_original, status)
        return _resultado_jsf(module, classe, status, "get_inicial", "get_inicial")

    visao, motivo = jsf.extrair_visao(module, resp.text, url)
    new_header, rotated = _rotacionados(session, url, original_values)
    if not _pausa_confirmada(module, reserva, agora, jitter_minutos, "disponivel", geracao, versao_original):
        motivo = _motivo_descarte(module, versao_original)
        log.warning("[%s] Sonda descartada (%s)", module, motivo)
        return _resultado_jsf(module, "disponivel", status, motivo, "get_inicial", rotated=rotated)
    nova = None
    if visao is None:
        # A sessão foi confirmada pelo GET, mas sem o formulário esperado não
        # há como pingar: o módulo segue tocado por GET a cada ciclo.
        log.warning("[%s] Modo JSF sem visão (%s); ciclo feito pelo GET inicial.", module, motivo)
    else:
        nova = {
            "form_id": visao.form_id,
            "action": visao.action,
            "referer": visao.referer,
            "view_state": visao.view_state,
            "atualizado_em": agora,
        }
    if not _commit_jsf(module, new_header, versao_original, nova):
        log.warning("[%s] Sonda descartada: a sessão foi substituída durante a prova", module)
        return _resultado_jsf(module, "disponivel", status, "substituida", "get_inicial", rotated=rotated)
    return _resultado_jsf(
        module, "disponivel", status, motivo or "visao_aberta", "get_inicial",
        rotated=rotated, persisted=bool(nova or rotated),
    )


def probe_cookie(module: str, cookie_header: str) -> dict:
    """Sonda a validade de um cookie SEM gravar nada. Retorna {module, alive, status}.

    Reusa a mesma lógica de prova do keep-alive (GET leve + _is_dead), mas nunca
    persiste cookies. Nunca loga valores de cookie.
    """
    url = probe_url(module)

    session = requests.Session()
    session.headers.update(BROWSER_BASE_HEADERS)
    _seed_jar(session, cookie_header)

    try:
        resp = session.get(
            url,
            headers={**GET_EXTRA_HEADERS},
            timeout=60,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        log.error("[%s] Falha de rede na sonda de teste: %s", module, exc)
        return {
            "module": module,
            "alive": False,
            "status": 0,
            "classe": "indisponivel_siaa",
        }

    status = resp.status_code
    from src.session_situacao import situacao_operacional

    classe = situacao_operacional(status, dict(resp.headers), resp.text, module=module)
    return {
        "module": module,
        "alive": classe == "disponivel",
        "status": status,
        "classe": classe,
    }


def _cookie_hash(module: str) -> str:
    """Retorna os 8 primeiros hexdigits do SHA-1 do conteúdo atual do cookie.

    Nunca loga o valor do cookie; apenas um hash curto para detectar rotação.
    Retorna "" se o arquivo não existir, estiver vazio ou ocorrer qualquer erro.
    """
    try:
        fp = session_store.COOKIE_FILES.get(module)
        if fp is None or not fp.exists():
            return ""
        conteudo = fp.read_text(encoding="utf-8").strip()
        if not conteudo:
            return ""
        # Hash canônico: ordena os pares nome=valor para que a ordem de
        # serialização do jar não gere hashes diferentes com os mesmos valores.
        partes = sorted(p.strip() for p in conteudo.split(";") if p.strip())
        canonico = ";".join(partes)
        return hashlib.sha1(canonico.encode("utf-8")).hexdigest()[:8]
    except Exception:
        return ""


_HISTORY_HEADER = "ts_utc\tmodule\tstatus\testado\trotated_count\trotated\thash"


def _append_history(resultados: list[dict], *, ciclos: int = 0) -> None:
    """Anexa uma linha TSV por módulo ao arquivo de histórico de checagens.

    Nunca loga valores de cookie — apenas nomes rotacionados e um hash curto.
    Falhas de I/O são silenciadas via log.debug para não derrubar o loop.
    """
    try:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        novas_linhas: list[str] = []
        for r in resultados:
            estado = r.get("classe") or ("VIVO" if r["alive"] else "falha")
            rotated_names = r.get("rotated") or []
            rotated_str = ",".join(rotated_names) if rotated_names else "-"
            linha = "\t".join([
                ts,
                r["module"],
                str(r["status"]),
                estado,
                str(len(rotated_names)),
                rotated_str,
                _cookie_hash(r["module"]),
            ])
            novas_linhas.append(linha)

        _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)

        escrever_cabecalho = not _HISTORY_FILE.exists() or _HISTORY_FILE.stat().st_size == 0
        with _HISTORY_FILE.open("a", encoding="utf-8") as fh:
            if escrever_cabecalho:
                fh.write(_HISTORY_HEADER + "\n")
            for linha in novas_linhas:
                fh.write(linha + "\n")

        # Cap de tamanho: corta a cada 50 ciclos ou sempre que ultrapassar o limite.
        if ciclos % 50 == 0:
            try:
                texto = _HISTORY_FILE.read_text(encoding="utf-8")
                todas = texto.splitlines()
                if not todas:
                    return
                cabecalho = todas[0]
                dados = todas[1:]
                if len(dados) > _HISTORY_MAX_LINES:
                    dados = dados[-_HISTORY_MAX_LINES:]
                    _HISTORY_FILE.write_text(
                        cabecalho + "\n" + "\n".join(dados) + "\n",
                        encoding="utf-8",
                    )
            except OSError as exc:
                log.debug("Não foi possível cortar o histórico: %s", exc)
    except OSError as exc:
        log.debug("Não foi possível anexar ao histórico: %s", exc)


def _rotulo_estado(resultado: dict) -> str:
    classe = resultado.get("classe") or ""
    if classe == "pausa":
        return "pausa"
    if classe == "indisponivel_siaa":
        return "SIAA indisponivel"
    if classe == "sessao_expirada":
        return "sessao expirada"
    if classe == "http_403":
        return "403 isolado"
    if classe == "visao_expirada":
        return "visao JSF expirada"
    if classe == "inconclusivo":
        return "inconclusivo"
    if resultado.get("alive"):
        return "VIVO"
    return "falha"


def _write_status(
    resultados: list[dict],
    *,
    inicio: str,
    ciclos: int,
    primeira_morte: str | None,
) -> None:
    """Grava um arquivo de status legível para consulta a qualquer momento.

    Mostra desde quando o worker roda, a última verificação, o estado de
    cada módulo e — se a sessão caiu — o instante exato da primeira morte.
    """
    agora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    linhas = [
        "=== Keep-alive da sessão SIAA ===",
        f"Iniciado em:        {inicio}",
        f"Última verificação: {agora}",
        f"Ciclos executados:  {ciclos}",
        "",
    ]
    for r in resultados:
        estado = _rotulo_estado(r)
        linhas.append(
            f"  {r['module']:<11} {estado}  (status HTTP={r['status']})"
        )
    linhas.append("")
    if any(r.get("classe") == "sessao_expirada" and r.get("module") in session_store.VALID_MODULES
           for r in resultados):
        linhas.append(">>> SESSÃO EXPIROU — o próximo login é humano, sem MFA automático.")
        if primeira_morte:
            linhas.append(f">>> Primeira queda detectada em: {primeira_morte}")
    else:
        linhas.append("Tudo certo: sessão viva e cookies sendo renovados automaticamente.")

    try:
        _STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _STATUS_FILE.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    except OSError as exc:
        log.debug("Não foi possível gravar o status: %s", exc)


def executar_ciclo(
    *,
    agora_ms: int | None = None,
    jitter=None,
    transport=None,
    modo: str = "get",
) -> list[dict]:
    """Um ciclo real do worker. O jitter padrão varia; os testes podem injetá-lo."""
    resultados: list[dict] = []
    pausa_ativa = False
    for module in modulos_do_ciclo():
        if pausa_ativa:
            resultados.append(_adiado(module))
            continue
        t0 = time.monotonic()
        _VERSOES.pop(module, None)
        _DIAG.pop(module, None)
        # Versão sondada (só o hash, só para o status interno): lida ANTES da
        # sonda; se uma publicação acontecer no meio, o hash fica o antigo e a
        # evidência é recusada pela renovação (direção segura).
        try:
            atual = session_store.read_module_cookies(module).strip()
            versao_hash = session_store.hash_cookie(atual) if atual else None
        except Exception:
            atual, versao_hash = "", None
        identidade = _identidade(module, atual)
        try:
            resultado = keepalive_once(
                module,
                agora_ms=agora_ms,
                jitter=jitter,
                transport=transport,
                modo=modo,
            )
        except Exception as exc:
            log.error("[%s] Erro inesperado na sonda: %s", module, type(exc).__name__)
            resultado = {
                "module": module,
                "alive": False,
                "status": 0,
                "rotated": [],
                "classe": "falha",
            }
        # Duração por módulo (só para o status estruturado; o TSV não muda).
        resultado["duracao_ms"] = int((time.monotonic() - t0) * 1000)
        versoes = _VERSOES.pop(module, {})
        diag = _DIAG.pop(module, None)
        if diag:
            resultado.setdefault("diagnostico", diag)
        # A versão lida pela própria sonda vale mais que a leitura acima (publicação entre as duas).
        resultado["versao_hash"] = versoes.get("testada") or versao_hash
        # X2: identidade só em memória (hash do JSESSIONID e vínculo); vale só se for a versão sondada.
        if identidade is not None and versoes.get("testada") and versoes.get("testada") != versao_hash:
            identidade = None
        resultado["identidade"] = identidade
        # Persistida só quando a sonda autenticada gravou (CAS) sobre a versão testada.
        resultado["versao_persistida_hash"] = (
            versoes.get("persistida")
            if resultado.get("persisted") is True and resultado.get("classe", "disponivel") == "disponivel"
            and resultado.get("alive") and versoes.get("testada")
            else None
        )
        resultados.append(resultado)
        if session_store.bloqueia_acao_automatica():
            pausa_ativa = True
    return resultados


def modulos_do_ciclo() -> tuple[str, ...]:
    """Acadêmico e financeiro sempre; módulos manuais só depois de configurados."""
    manuais = tuple(m for m in session_store.MODULOS_MANUAIS if session_store.modulo_configurado(m))
    return session_store.VALID_MODULES + manuais


MODOS = ("get", "jsf")


def modo_configurado(valor: str | None = None) -> str:
    """Modo do worker: ``SIAA_KEEPALIVE_MODO`` (get|jsf). Ausente ou inválido = get."""
    bruto = (os.environ.get("SIAA_KEEPALIVE_MODO", "") if valor is None else valor).strip().lower()
    if not bruto:
        return "get"
    if bruto not in MODOS:
        log.warning("SIAA_KEEPALIVE_MODO inválido; usando o modo get.")
        return "get"
    return bruto


TICK_MAX_S = 10
_EVENTOS_CORTE_A_CADA = 50


class Agendador:
    """Decide, a cada tick (≤10 s), se o worker toca o SIAA.

    Lê agenda e pausa manual (arquivos locais, barato) em todo tick:
    pausa manual ou agenda ativa e fechada -> nenhuma requisição; senão roda
    ``executar_ciclo`` quando a próxima execução agendada vence. Ao reabrir
    (fechada->aberta ou fim da pausa manual) faz uma verificação imediata com
    ``origem=reabertura``; o primeiro ciclo após subir é ``origem=inicio``.
    Uma única thread, sem laços paralelos. Tempo (``relogio``), ciclo
    (``ciclo``) e aleatoriedade (``aleatorio``, com ``randint``) injetáveis.

    Agendamento (``docs/CONTRATO-INTERVALO-DIAGNOSTICO.md``): ao concluir cada
    ciclo sorteia UMA vez o próximo intervalo (fixo: o fixo; aleatório: inteiro
    uniforme em ``[min*60, max*60]`` s) e grava em ``worker.agendamento`` do
    status. Ticks, leituras e reinícios não sorteiam de novo; o agendamento
    gravado é retomado na subida. No modo fixo a próxima execução continua
    sendo ``fim do ciclo + intervalo fixo vigente`` (como antes: mudar o
    intervalo fixo vale no tick seguinte). No aleatório, mudança de configuração
    só limita a próxima execução a ``agora + máximo vigente``.
    """

    def __init__(self, interval_seconds: int, modo: str, *, relogio=None, ciclo=None, aleatorio=None) -> None:
        from src import conexao

        self._cx = conexao
        self.intervalo_comando = int(interval_seconds)
        self.modo = modo
        self.relogio = relogio or conexao.agora_utc
        self._ciclo = ciclo or (lambda: executar_ciclo(modo=self.modo))
        self._aleatorio = aleatorio or random.SystemRandom()
        self.iniciado_em = self.relogio()
        self.inicio_txt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.ciclos = 0
        self.primeira_morte: str | None = None
        self.estado_worker: str | None = None
        self.origem_pendente: str | None = "inicio"
        self.ultimo_fim: datetime | None = None
        self.ativo_desde: datetime | None = None
        self.avisos: list[str] = []
        # Por módulo: hash da versão do cookie sondada, início do ciclo e o ``em``
        # do resultado. Só no arquivo de status interno (nunca no status público,
        # nos eventos ou no histórico); a renovação amarra a evidência a ele.
        self.sondas: dict[str, dict] = {}
        self._sem_requisicao = {m: None for m in session_store.TODOS_MODULOS}
        # X2: falha aberta e retorno por módulo (não muda decisão nenhuma). Diagnóstico indisponível
        # (import ou construção) degrada para um rastreador inerte: o keepalive sobe igual.
        self._rastreador = criar_rastreador()
        self._anexos = 0
        anterior = conexao.ler_status() or {}
        # Agendamento gravado pelo processo anterior: retomado, nunca sorteado de novo.
        self.agendamento: dict | None = conexao.agendamento_do_status(anterior)
        if self.agendamento is not None:
            self.ultimo_fim = self.agendamento["base"]
        self.ultimo_sorteado: int | None = self.agendamento["intervalo_sorteado_s"] if self.agendamento else None
        # Último ciclo adiado por pausa de disponibilidade: o worker rodou no prazo, só não
        # sondou por desenho. Só no status interno; usado na regra de ``desatualizada``.
        self.ultimo_adiado_pausa: datetime | None = conexao.parse_iso(anterior.get("ultimo_adiado_pausa"))
        self.limites: dict = conexao.limites_intervalo({}, self.intervalo_comando)
        salvos = anterior.get("modulos") if isinstance(anterior.get("modulos"), dict) else {}
        self.modulos: dict[str, dict] = {}
        sondas = anterior.get("sondas") if isinstance(anterior.get("sondas"), dict) else {}
        self.sondas = {m: dict(v) for m, v in sondas.items()
                       if m in session_store.VALID_MODULES and isinstance(v, dict)}
        for m in session_store.TODOS_MODULOS:
            base = conexao.modulo_vazio()
            dados = salvos.get(m) if isinstance(salvos.get(m), dict) else {}
            for chave in base:
                if chave in dados:
                    base[chave] = dados[chave]
            base["proxima_execucao"] = None
            self.modulos[m] = base
        try:
            conexao.anexar_eventos([], cortar=True)
        except Exception as exc:
            log.debug("Não foi possível cortar os eventos: %s", type(exc).__name__)

    # --- leitura da configuração ---------------------------------------------

    def _config(self):
        cx = self._cx
        try:
            agenda, ag_il = cx.ler_agenda()
        except Exception:
            agenda, ag_il = cx.agenda_padrao(), True
        try:
            pausa, pa_il = cx.ler_pausa()
        except Exception:
            pausa, pa_il = cx.pausa_padrao(), True
        avisos = [nome for nome, flag in (("agenda_ilegivel", ag_il), ("pausa_ilegivel", pa_il)) if flag]
        if avisos != self.avisos:
            if avisos:
                log.warning("Configuração da conexão ilegível (%s); tratada como inativa.", ",".join(avisos))
            self.avisos = avisos
        return agenda, pausa

    # --- persistência ----------------------------------------------------------

    def _anexar(self, eventos: list[dict]) -> None:
        if not eventos:
            return
        self._anexos += 1
        try:
            self._cx.anexar_eventos(eventos, cortar=self._anexos % _EVENTOS_CORTE_A_CADA == 0)
        except Exception as exc:
            log.debug("Não foi possível anexar eventos: %s", type(exc).__name__)

    def _agendamento_gravavel(self) -> dict | None:
        ag = self.agendamento
        if ag is None:
            return None
        cx = self._cx
        return {
            "proxima_execucao": cx.iso(ag["proxima_execucao"], ms=True),
            "intervalo_sorteado_s": ag["intervalo_sorteado_s"],
            "modo": ag["modo"],
            "base": cx.iso(ag["base"], ms=True),
            "config_versao": ag["config_versao"],
        }

    def _gravar(self, agora: datetime, intervalo: int) -> None:
        cx = self._cx
        lim = self.limites
        status = {
            "worker": {
                "visto_em": cx.iso(agora),
                "iniciado_em": cx.iso(self.iniciado_em),
                "modo": self.modo,
                "intervalo_s": intervalo,
                "intervalo_modo": lim["modo"],
                "intervalo_min_s": lim["min_s"],
                "intervalo_max_s": lim["max_s"],
                "intervalo_fixo_s": lim["fixo_s"],
                "agendamento": self._agendamento_gravavel(),
                "avisos": list(self.avisos),
            },
            "estado_worker": self.estado_worker,
            "ativo_desde": cx.iso(self.ativo_desde),
            "ultimo_adiado_pausa": cx.iso(self.ultimo_adiado_pausa),
            "modulos": self.modulos,
            "sondas": self.sondas,
        }
        try:
            cx.gravar_status(status)
        except Exception as exc:
            log.debug("Não foi possível gravar o status estruturado: %s", type(exc).__name__)

    # --- laço -------------------------------------------------------------------

    def _sortear(self, lim: dict) -> int:
        """Um sorteio por ciclo concluído (fixo: o próprio intervalo, sem sorteio)."""
        if lim["modo"] != "aleatorio":
            return lim["fixo_s"]
        valor = int(self._aleatorio.randint(lim["min_s"], lim["max_s"]))
        return min(lim["max_s"], max(lim["min_s"], valor))

    def _agendar(self, fim: datetime, lim: dict, versao) -> None:
        sorteado = self._sortear(lim)
        self.ultimo_sorteado = sorteado
        self.agendamento = {
            "proxima_execucao": fim + timedelta(seconds=sorteado),
            "intervalo_sorteado_s": sorteado,
            "modo": lim["modo"],
            "base": fim,
            "config_versao": versao,
        }

    def _intervalo_efetivo(self, lim: dict) -> int:
        """``worker.intervalo_s``: fixo = o fixo; aleatório = o último sorteado (ou o máximo)."""
        if lim["modo"] != "aleatorio":
            return lim["fixo_s"]
        return self.ultimo_sorteado or lim["max_s"]

    def _ajustar_agendamento(self, agora: datetime, lim: dict) -> datetime | None:
        """Próxima execução vigente, sem novo sorteio. None = executar já."""
        ag = self.agendamento
        if ag is None or self.ultimo_fim is None:
            return None
        if agora < ag["base"]:
            # Relógio voltou (NTP/VM): não esperar o relógio alcançar o passado.
            return None
        if lim["modo"] == "fixo" and ag["modo"] == "fixo":
            # Fixo: como antes, fim do ciclo + intervalo fixo vigente.
            proxima = ag["base"] + timedelta(seconds=lim["fixo_s"])
            ag["intervalo_sorteado_s"] = lim["fixo_s"]
        else:
            proxima = ag["proxima_execucao"]
            teto = agora + timedelta(seconds=lim["max_s"])
            if proxima > teto:
                proxima = teto  # config encurtada ou agendamento incoerente: nunca adia além do máximo
        ag["proxima_execucao"] = proxima
        return proxima

    def tick(self) -> dict:
        cx = self._cx
        agora = self.relogio()
        agenda, pausa = self._config()
        lim = cx.limites_intervalo(agenda, self.intervalo_comando)
        self.limites = lim
        intervalo = self._intervalo_efetivo(lim)

        if pausa["ativa"]:
            estado = "pausa_manual"
        elif not cx.janela_aberta(agenda, agora):
            estado = "fora_da_agenda"
        else:
            estado = "ativo"

        if estado != "ativo":
            if estado != self.estado_worker:
                motivo = "pausa_manual" if estado == "pausa_manual" else "janela_fechada"
                self._anexar([
                    {"em": cx.iso(agora, ms=True), "modulo": m, "classe": estado, "motivo": motivo,
                     "modo": None, "origem": None}
                    for m in modulos_do_ciclo()
                ])
                self._sem_requisicao = {m: estado for m in session_store.TODOS_MODULOS}
                ate = cx.iso(cx.proxima_mudanca(agenda, agora)) if estado == "fora_da_agenda" else None
                print(
                    f"{datetime.now().strftime('%H:%M:%S')} {estado}: sem requisicoes ao SIAA"
                    + (f" (proxima mudanca {ate})" if ate else ""),
                    flush=True,
                )
            self.estado_worker = estado
            # Fechado ou pausado: nenhuma sonda e nenhum agendamento.
            self.agendamento = None
            self.ultimo_fim = None
            for dados in self.modulos.values():
                dados["proxima_execucao"] = None
            self._gravar(agora, intervalo)
            return {"acao": estado, "dormir": TICK_MAX_S}

        if self.estado_worker in ("pausa_manual", "fora_da_agenda"):
            self.origem_pendente = "reabertura"
            self.ultimo_fim = None
            self.agendamento = None
        if self.estado_worker != "ativo":
            self.ativo_desde = agora
        self.estado_worker = "ativo"

        vence = self._ajustar_agendamento(agora, lim)
        if vence is not None and agora < vence:
            for dados in self.modulos.values():
                dados["proxima_execucao"] = cx.iso(vence)
            self._gravar(agora, intervalo)
            falta = (vence - agora).total_seconds()
            return {"acao": "aguardando", "dormir": max(0.5, min(TICK_MAX_S, falta))}

        origem = self.origem_pendente or "agendada"
        self.origem_pendente = None
        inicio_ciclo = agora
        versao = agenda.get("versao")
        try:
            resultados = self._ciclo()
        except Exception:
            # Falha fora das sondas: conta como ciclo feito para não repetir
            # a cada tick (o próximo vem só depois do intervalo sorteado).
            self.ultimo_fim = self.relogio()
            self._agendar(self.ultimo_fim, lim, versao)
            raise
        fim = self.relogio()
        self.ultimo_fim = fim
        self.ciclos += 1
        self._agendar(fim, lim, versao)
        intervalo = self._intervalo_efetivo(lim)
        self._depois_do_ciclo(resultados)
        self._registrar(resultados, fim, origem, intervalo, inicio_ciclo)
        self._gravar(fim, intervalo)
        return {"acao": "ciclo", "origem": origem, "resultados": resultados,
                "dormir": max(0.5, min(TICK_MAX_S, intervalo))}

    def _depois_do_ciclo(self, resultados: list[dict]) -> None:
        """Saídas de sempre: queda, linha impressa, status texto e histórico TSV."""
        automaticos = [r for r in resultados if r.get("module") in session_store.VALID_MODULES]
        if self.primeira_morte is None and any(r.get("classe") == "sessao_expirada" for r in automaticos):
            self.primeira_morte = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log.warning("*** PRIMEIRA QUEDA DA SESSÃO detectada em %s ***", self.primeira_morte)

        ts = datetime.now().strftime("%H:%M:%S")
        partes: list[str] = []
        for r in resultados:
            estado = r.get("classe") or ("vivo" if r["alive"] else "falha")
            parte = (
                f"{r['module']} {estado} status={r['status']} "
                f"rotacionados={len(r['rotated'])}"
            )
            if r.get("modo") == "jsf":
                parte += f" jsf={r.get('etapa')}:{r.get('motivo')}"
            partes.append(parte)
        print(f"{ts} " + " | ".join(partes), flush=True)

        _write_status(
            resultados, inicio=self.inicio_txt, ciclos=self.ciclos, primeira_morte=self.primeira_morte,
        )
        _append_history(resultados, ciclos=self.ciclos)

    def _modo_usado(self, r: dict) -> str:
        if self.modo != "jsf" and not session_store.modulo_manual(r.get("module") or ""):
            return "get"
        return "jsf" if r.get("etapa") == "ping" else "get_fallback"

    def _registrar(self, resultados: list[dict], fim: datetime, origem: str, intervalo: int,
                   inicio: datetime | None = None) -> None:
        cx = self._cx
        em = cx.iso(fim, ms=True)
        ag = self.agendamento
        proxima = cx.iso(ag["proxima_execucao"] if ag else fim + timedelta(seconds=intervalo))
        eventos = []
        for r in resultados:
            m = r.get("module")
            if m not in self.modulos:
                continue
            dados = self.modulos[m]
            dados["proxima_execucao"] = proxima
            if r.get("adiado"):
                if r.get("classe") == "pausa":
                    self.ultimo_adiado_pausa = fim
                if self._sem_requisicao.get(m) != "adiado":
                    motivo = {"pausa": "pausa_indisponibilidade", "nao_configurada": "nao_configurada"}.get(
                        r.get("classe"), "disponibilidade_desconhecida")
                    eventos.append({"em": em, "modulo": m, "classe": "adiado", "motivo": motivo,
                                    "modo": None, "origem": origem})
                    self._sem_requisicao[m] = "adiado"
                continue
            self._sem_requisicao[m] = None
            classe = r.get("classe") or ("disponivel" if r.get("alive") else "falha")
            modo_usado = self._modo_usado(r)
            if r.get("motivo"):
                motivo = r["motivo"]
            else:
                motivo = "get_ok" if classe == "disponivel" else classe
            status_http = r.get("status")
            campos_diag = diagnostico_para_evento(r.get("diagnostico"))
            try:
                transicao = self._rastreador.observar(m, classe, fim, r.get("identidade"), campos_diag)
            except Exception as exc:  # noqa: BLE001 - classificação passiva nunca derruba o registro
                transicao = {}
                aviso_diagnostico("observar", exc)
            ev = cx.evento(
                em=em, modulo=m, classe=classe, motivo=motivo,
                etapa=r.get("etapa") or "get", modo=modo_usado,
                status_http=status_http if type(status_http) is int else None,
                duracao_ms=r.get("duracao_ms"), origem=origem,
                **campos_diag, **transicao,
            )
            eventos.append(ev)
            ultimo = dict(ev)
            ultimo.pop("modulo", None)
            dados["ultimo_resultado"] = ultimo
            if session_store.modulo_manual(m) and not session_store.modulo_renovavel(m):
                # Módulo manual: sem evidência para a renovação e sem "precisa_renovacao".
                # Com a renovação de Inscrições ligada, segue o caminho dos automáticos abaixo
                # (só a evidência; pausa e disponibilidade continuam as do módulo manual).
                dados["ultima_verificacao"] = cx.iso(fim)
                dados["modo_usado"] = modo_usado
                dados["precisa_renovacao"] = False
                if ev["classe"] == "disponivel":
                    dados["ultima_confirmacao"] = cx.iso(fim)
                continue
            versao_hash = r.get("versao_hash")
            persistida = r.get("versao_persistida_hash")
            self.sondas[m] = {
                "hash_versao": versao_hash if isinstance(versao_hash, str) and len(versao_hash) == 64 else None,
                "hash_persistido": persistida if isinstance(persistida, str) and len(persistida) == 64 else None,
                "inicio_ciclo": cx.iso(inicio or fim, ms=True),
                "em": em,
            }
            dados["ultima_verificacao"] = cx.iso(fim)
            dados["modo_usado"] = modo_usado
            dados["precisa_renovacao"] = ev["classe"] == "sessao_expirada"
            if ev["classe"] == "disponivel":
                dados["ultima_confirmacao"] = cx.iso(fim)
        self._anexar(eventos)


def run_forever(
    interval_seconds: int = 300,
    modo: str = "get",
    *,
    relogio=None,
    dormir=time.sleep,
    max_ticks: int | None = None,
) -> None:
    """Loop de keep-alive para ambos os módulos, governado por agenda e pausa.

    A cada tick (≤10 s) o ``Agendador`` decide se roda ``executar_ciclo``.
    Com agenda inativa e sem pausa manual o comportamento é o de sempre: um
    ciclo a cada ``interval_seconds``. Exceções não derrubam o loop.
    """
    log.info(
        "Keep-alive iniciado (intervalo=%ds, modo=%s, módulos=%s)",
        interval_seconds,
        modo,
        list(session_store.VALID_MODULES),
    )
    agendador = Agendador(interval_seconds, modo, relogio=relogio)
    ticks = 0
    while max_ticks is None or ticks < max_ticks:
        ticks += 1
        try:
            resposta = agendador.tick()
        except Exception as exc:
            log.error("Erro inesperado no tick do keep-alive: %s", type(exc).__name__)
            resposta = {"dormir": TICK_MAX_S}
        dormir(resposta["dormir"])


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada CLI para `python -m src.session_keepalive`."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )

    parser = argparse.ArgumentParser(
        description="Worker de keep-alive de sessão do SIAA.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exemplos:\n"
            "  python -m src.session_keepalive --once\n"
            "  python -m src.session_keepalive --interval 600\n"
        ),
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=300,
        metavar="SEGUNDOS",
        help="Intervalo entre ciclos no modo contínuo (padrão: 300s).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Executa um único ciclo para todos os módulos e sai.",
    )
    parser.add_argument(
        "--modo",
        choices=MODOS,
        default=None,
        help="get (padrão) ou jsf. Sem a opção, vale SIAA_KEEPALIVE_MODO.",
    )
    args = parser.parse_args(argv)
    modo = args.modo or modo_configurado()

    if args.once:
        resultados: list[dict] = []
        for module in session_store.VALID_MODULES:
            resultado = keepalive_once(module, modo=modo)
            resultados.append(resultado)
            print(
                f"[{module}] alive={resultado['alive']} "
                f"status={resultado['status']} "
                f"rotacionados={resultado['rotated']}",
                flush=True,
            )
        # Retorna código 0 mesmo que alguma sessão esteja morta (para não
        # quebrar pipelines; o alerta já foi logado dentro de keepalive_once)
        return 0

    if not _acquire_single_instance_lock():
        print(
            "[AVISO] Já existe um keep-alive rodando. Este processo vai sair.",
            flush=True,
        )
        log.warning("Outra instância do keep-alive já está ativa; encerrando.")
        return 0

    run_forever(interval_seconds=args.interval, modo=modo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
