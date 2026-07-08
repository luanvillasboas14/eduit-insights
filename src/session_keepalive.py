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
import socket
import sys
import time
from datetime import datetime, timezone

import requests

from src.env_loader import get_project_root, load_project_env
from src.siaa_http_client import (
    BROWSER_BASE_HEADERS,
    ENDPOINT,
    FIN_BASE,
    GET_EXTRA_HEADERS,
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
}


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


def keepalive_once(module: str) -> dict:
    """Executa uma sonda de keep-alive para o módulo indicado.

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
    url = _MODULE_URLS.get(module)
    if url is None:
        raise ValueError(
            f"Módulo desconhecido: {module!r}. "
            f"Válidos: {list(_MODULE_URLS)}"
        )

    # --- Carrega cookie atual ---
    try:
        header_original = _load_cookie_header(module=module)
    except ValueError as exc:
        log.warning(
            "[%s] Não foi possível carregar os cookies: %s. "
            "Rode: python semear_sessao.py %s",
            module, exc, module,
        )
        return {"module": module, "alive": False, "status": 0, "rotated": []}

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

    # --- GET de prova ---
    try:
        resp = session.get(
            url,
            headers={**GET_EXTRA_HEADERS},
            timeout=60,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        log.error("[%s] Falha de rede na sonda: %s", module, exc)
        return {"module": module, "alive": False, "status": 0, "rotated": []}

    status = resp.status_code
    resp_headers = dict(resp.headers)

    # --- Avalia vivo/morto ---
    dead = _is_dead(status, resp_headers, resp.text)

    if dead:
        log.warning(
            "[RE-LOGIN NECESSÁRIO] módulo %s: sessão caiu (status=%d). "
            "Faça login no SIAA e rode: python semear_sessao.py %s",
            module, status, module,
        )
        return {"module": module, "alive": False, "status": status, "rotated": []}

    # --- Sessão VIVA: serializa o jar atualizado e detecta rotações ---
    new_header = "; ".join(
        f"{c.name}={c.value}" for c in session.cookies
    )

    rotated: list[str] = []
    for c in session.cookies:
        if c.name in original_values and c.value != original_values[c.name]:
            rotated.append(c.name)

    # Regrava somente se houver conteúdo (proteção extra)
    if new_header:
        saved = session_store.save_module_cookies(module, new_header)
        log.debug("[%s] Cookie regravado em %s (%d nomes rotacionados)", module, saved, len(rotated))
    else:
        log.warning("[%s] Jar vazio após GET — arquivo NÃO regravado", module)

    return {
        "module": module,
        "alive": True,
        "status": status,
        "rotated": rotated,
    }


def probe_cookie(module: str, cookie_header: str) -> dict:
    """Sonda a validade de um cookie SEM gravar nada. Retorna {module, alive, status}.

    Reusa a mesma lógica de prova do keep-alive (GET leve + _is_dead), mas nunca
    persiste cookies. Nunca loga valores de cookie.
    """
    url = _MODULE_URLS.get(module)
    if url is None:
        raise ValueError(f"Módulo desconhecido: {module!r}. Válidos: {list(_MODULE_URLS)}")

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
        return {"module": module, "alive": False, "status": 0}

    status = resp.status_code
    dead = _is_dead(status, dict(resp.headers), resp.text)
    return {"module": module, "alive": (not dead), "status": status}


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
            estado = "VIVO" if r["alive"] else "MORTO"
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
    algum_morto = any(not r["alive"] for r in resultados)

    linhas = [
        "=== Keep-alive da sessão SIAA ===",
        f"Iniciado em:        {inicio}",
        f"Última verificação: {agora}",
        f"Ciclos executados:  {ciclos}",
        "",
    ]
    for r in resultados:
        estado = "VIVO" if r["alive"] else "MORTO (precisa re-login)"
        linhas.append(
            f"  {r['module']:<11} {estado}  (status HTTP={r['status']})"
        )
    linhas.append("")
    if algum_morto:
        linhas.append(">>> SESSÃO CAIU — faça login no SIAA e rode: python semear_sessao.py <modulo>")
        if primeira_morte:
            linhas.append(f">>> Primeira queda detectada em: {primeira_morte}")
    else:
        linhas.append("Tudo certo: sessão viva e cookies sendo renovados automaticamente.")

    try:
        _STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _STATUS_FILE.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    except OSError as exc:
        log.debug("Não foi possível gravar o status: %s", exc)


def run_forever(interval_seconds: int = 300) -> None:
    """Loop infinito de keep-alive para ambos os módulos.

    A cada `interval_seconds` chama `keepalive_once` para `academico` e
    `financeiro`, loga uma linha concisa com timestamp e dorme. Exceções
    de rede não derrubam o loop.
    """
    inicio = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info(
        "Keep-alive iniciado (intervalo=%ds, módulos=%s)",
        interval_seconds,
        list(session_store.VALID_MODULES),
    )
    ciclos = 0
    primeira_morte: str | None = None
    while True:
        ciclos += 1
        resultados: list[dict] = []
        for module in session_store.VALID_MODULES:
            try:
                resultado = keepalive_once(module)
            except Exception as exc:
                log.error("[%s] Erro inesperado na sonda: %s", module, exc)
                resultado = {
                    "module": module,
                    "alive": False,
                    "status": 0,
                    "rotated": [],
                }
            resultados.append(resultado)

        # Registra o instante da primeira queda detectada
        if primeira_morte is None and any(not r["alive"] for r in resultados):
            primeira_morte = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log.warning("*** PRIMEIRA QUEDA DA SESSÃO detectada em %s ***", primeira_morte)

        # Linha de status concisa com timestamp
        ts = datetime.now().strftime("%H:%M:%S")
        partes: list[str] = []
        for r in resultados:
            estado = "vivo" if r["alive"] else "MORTO"
            partes.append(
                f"{r['module']} {estado} status={r['status']} "
                f"rotacionados={len(r['rotated'])}"
            )
        print(f"{ts} " + " | ".join(partes), flush=True)

        _write_status(
            resultados, inicio=inicio, ciclos=ciclos, primeira_morte=primeira_morte,
        )
        _append_history(resultados, ciclos=ciclos)

        time.sleep(interval_seconds)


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
    args = parser.parse_args(argv)

    if args.once:
        resultados: list[dict] = []
        for module in session_store.VALID_MODULES:
            resultado = keepalive_once(module)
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

    run_forever(interval_seconds=args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
