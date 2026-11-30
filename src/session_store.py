"""Armazenamento compartilhado dos cookies de sessao do SIAA.

Centraliza o caminho dos arquivos de cookie, a separacao por modulo
(academico / financeiro pelos paths /siaa_academico e /siaa_financeiro)
e a validacao do token usado para proteger o endpoint de atualizacao.

Usado tanto pelo endpoint HTTP (src/demo.py) quanto pelo coletor de
sessao via Playwright (src/session_collector.py).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.env_loader import get_project_root

_PROJECT_ROOT = get_project_root()
COOKIES_DIR = _PROJECT_ROOT / "cookies"

COOKIE_FILES = {
    "academico": COOKIES_DIR / "academico.txt",
    "financeiro": COOKIES_DIR / "financeiro.txt",
    "inscricoes": COOKIES_DIR / "inscricoes.txt",
}

# Módulos da renovação automática, da disponibilidade global e do executor.
# ``VALID_MODULES`` mantém o nome antigo e continua sendo só estes dois: tudo o
# que já iterava por ele (renovação, pausa, sonda de disponibilidade) segue igual.
MODULOS_AUTOMATICOS = ("academico", "financeiro")
VALID_MODULES = MODULOS_AUTOMATICOS

# Módulos só de atualização manual (cURL colado no painel). Nunca entram na
# renovação automática nem gravam a disponibilidade global; o keepalive só os
# toca depois de configurados.
MODULOS_MANUAIS = ("inscricoes",)
TODOS_MODULOS = MODULOS_AUTOMATICOS + MODULOS_MANUAIS


def modulo_manual(module: str) -> bool:
    return module in MODULOS_MANUAIS


# Renovação automática de Inscrições (desligada por padrão). Com "1", Inscrições entra no gatilho,
# no episódio, nas tentativas e no critério de sucesso da renovação, além do fluxo manual (cURL no
# painel), que continua igual. Ler a cada chamada: vale o ambiente do processo.
INSCRICOES_RENOVACAO_ENV = "SIAA_RENOVACAO_INSCRICOES"


def inscricoes_renovaveis() -> bool:
    return os.environ.get(INSCRICOES_RENOVACAO_ENV, "").strip() == "1"


def modulos_renovacao() -> tuple:
    """Módulos que a renovação automática trata agora (ordem estável).

    Inscrições só entra com a configuração ligada e com sessão já cadastrada: sem sessão não há
    sonda nem evidência, e o episódio de acadêmico/financeiro não pode ficar esperando por ela."""
    if inscricoes_renovaveis() and modulo_configurado("inscricoes"):
        return MODULOS_AUTOMATICOS + ("inscricoes",)
    return MODULOS_AUTOMATICOS


def modulo_renovavel(module: str) -> bool:
    return module in modulos_renovacao()


def configurado_em(module: str):
    """Última gravação do arquivo do módulo (datetime UTC) ou None. Sem rede."""
    caminho = COOKIE_FILES.get(module)
    try:
        if caminho is None or not caminho.is_file():
            return None
        return datetime.fromtimestamp(caminho.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def modulo_configurado(module: str) -> bool:
    """Há sessão gravada para o módulo (arquivo existe e não está vazio). Sem rede."""
    caminho = COOKIE_FILES.get(module)
    if caminho is None:
        return False
    try:
        return caminho.is_file() and bool(caminho.read_text(encoding="utf-8").strip())
    except OSError:
        return False

# Path prefixes usados para decidir a quais modulos um cookie pertence.
_MODULE_PATH_PREFIX = {
    "academico": "/siaa_academico",
    "financeiro": "/siaa_financeiro",
}


def is_valid_module(module: str) -> bool:
    return module in COOKIE_FILES


class SessionReplaced(RuntimeError):
    """A versão lida pela sonda já foi substituída por outra gravação."""


def jsessionid_value(cookie_header: str) -> str:
    """Valor de um par cujo nome é exatamente JSESSIONID. Vazio se ausente."""
    for part in (cookie_header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name.strip() == "JSESSIONID" and value.strip():
            return value.strip()
    return ""


def read_module_cookies(module: str) -> str:
    """Conteúdo atual do arquivo do módulo, inclusive vazio se não existir."""
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    with _module_lock(module):
        return _read_unlocked(module)


_PUBLICACAO_ID = re.compile(r"[0-9a-f]{32}")


def publicacao_id_valido(valor) -> bool:
    return isinstance(valor, str) and bool(_PUBLICACAO_ID.fullmatch(valor))


def hash_cookie(cookie_header: str) -> str:
    """sha256 do header como é guardado. Identifica a versão sem expor valores."""
    return hashlib.sha256((cookie_header or "").strip().encode("utf-8")).hexdigest()


def read_module_state(module: str) -> tuple[str, dict]:
    """Conteúdo e vínculo da mesma leitura, sob a trava do módulo.

    O vínculo diz de qual publicação a versão atual descende (``publicacao_id``),
    se ela é a gravação da publicação ou uma regravação da sonda (``origem``) e
    se o registro corresponde ao conteúdo (``consistente``). Nunca contém valores.
    """
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    with _module_lock(module):
        conteudo = _read_unlocked(module).strip()
        meta = _read_meta_unlocked(module)
    atual = hash_cookie(conteudo) if conteudo else ""
    consistente = bool(conteudo) and meta.get("hash") == atual
    return conteudo, {
        "publicacao_id": meta.get("publicacao_id") if consistente else None,
        "origem": meta.get("origem") if consistente else None,
        "hash": atual or None,
        "consistente": consistente,
    }


def save_module_cookies(
    module: str,
    cookie_header: str,
    *,
    expected: str | None = None,
    publicacao_id: str | None = None,
) -> Path:
    """Grava o header Cookie do módulo.

    ``expected`` é a versão lida antes de uma sonda. A gravação só ocorre se
    o arquivo ainda tiver exatamente esse conteúdo. Sem ``expected``, a
    publicação substitui o arquivo. Levanta SessionReplaced se a versão mudou.
    """
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    cookie_header = (cookie_header or "").strip()
    if not cookie_header:
        raise ValueError("cookie_header vazio")

    target = COOKIE_FILES[module]
    target.parent.mkdir(parents=True, exist_ok=True)
    with _module_lock(module):
        base = _read_unlocked(module)
        if expected is not None and base != expected:
            raise SessionReplaced(module)
        _gravar_unlocked(module, cookie_header, base, expected, publicacao_id)
    if expected is None:
        # Publicação (não rotação do keepalive): sessão nova, o espaçamento por indisponibilidade
        # isolada deste módulo não vale mais; o próximo ciclo sonda no ritmo normal.
        try:
            limpar_falha_modulo(module)
        except Exception:
            pass
    return target


def _gravar_unlocked(
    module: str,
    cookie_header: str,
    base: str,
    expected: str | None,
    publicacao_id: str | None,
) -> None:
    """Grava conteúdo e registro de vínculo. O chamador segura a trava do módulo."""
    meta = _meta_da_gravacao(module, base, expected, publicacao_id)
    meta["hash"] = hash_cookie(cookie_header)
    _replace_unlocked(COOKIE_FILES[module], cookie_header)
    try:
        _replace_unlocked(_meta_path(module), json.dumps(meta))
    except OSError:
        # O conteúdo já foi gravado. Sem registro novo, a leitura sai
        # inconsistente (vínculo indeterminado) em vez de falsa.
        try:
            _meta_path(module).unlink()
        except OSError:
            pass


# --- Visão JSF do ping (modo opcional do keepalive) -------------------------
#
# O ViewState pertence a uma visão de uma sessão (JSESSIONID), não ao arquivo
# de cookie inteiro. O registro guarda só o hash do JSESSIONID a que a visão
# pertence; nunca o valor. O arquivo fica no diretório dos cookies, criado
# com permissão restrita (mkstemp), e não é lido por nenhum consumidor da API.


def hash_jsessionid(cookie_header: str) -> str:
    valor = jsessionid_value(cookie_header)
    return hashlib.sha256(valor.encode("utf-8")).hexdigest() if valor else ""


def _jsf_view_path(module: str) -> Path:
    return COOKIE_FILES[module].parent / f".{module}.jsf_view.json"


def read_jsf_view(module: str, cookie_header: str) -> dict:
    """Visão guardada, só se pertencer à sessão (JSESSIONID) de ``cookie_header``."""
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    with _module_lock(module):
        try:
            view = json.loads(_jsf_view_path(module).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    if not isinstance(view, dict):
        return {}
    sessao = hash_jsessionid(cookie_header)
    if not sessao or view.get("jsessionid_sha") != sessao:
        return {}
    if not view.get("view_state") or not view.get("form_id") or not view.get("action"):
        return {}
    return view


def commit_jsf_result(module: str, new_header: str, original: str, view: dict | None) -> str:
    """Conclui um ciclo JSF: cookie e visão, juntos, só sobre a versão ``original``.

    Se outra escrita (publicação, semeadura, sonda da API) trocou o cookie
    durante o ping, nada é gravado: nem o cookie nem a visão. Cookie
    inalterado não é regravado (o vínculo da publicação fica como está);
    cookie rotacionado é gravado como sonda, herdando o vínculo pelo CAS.
    ``view`` None descarta a visão guardada.

    Retorna o hash da versão vigente depois do commit (a gravada pela sonda ou a mesma, sem
    rotação), calculado sob a trava; ``""`` se nada foi gravado. Verdadeiro/falso como antes.
    """
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    novo = (new_header or "").strip()
    registro = None
    if view:
        # Validado antes de qualquer gravação: erro aqui não deixa cookie
        # novo com visão velha.
        registro = {
            "form_id": str(view["form_id"]),
            "action": str(view["action"]),
            "referer": str(view.get("referer") or ""),
            "view_state": str(view["view_state"]),
            "atualizado_em": int(view.get("atualizado_em") or 0),
        }
    with _module_lock(module):
        base = _read_unlocked(module)
        if base != original:
            return ""
        if novo and novo != base.strip():
            _gravar_unlocked(module, novo, base, original, None)
            vigente = novo
        else:
            vigente = base
        caminho = _jsf_view_path(module)
        if registro is not None:
            registro["jsessionid_sha"] = hash_jsessionid(vigente)
            try:
                _replace_unlocked(caminho, json.dumps(registro))
            except OSError:
                try:
                    caminho.unlink()
                except OSError:
                    pass
        else:
            try:
                caminho.unlink()
            except OSError:
                pass
    return hash_cookie(vigente)


def _meta_da_gravacao(module: str, base: str, expected: str | None, publicacao_id: str | None) -> dict:
    """Vínculo da nova versão.

    A sonda (gravação com ``expected``) herda o vínculo só se o registro anterior
    corresponder exatamente à versão-base que ela comparou. Qualquer outra
    gravação sem ``publicacao_id`` rompe o vínculo.
    """
    if expected is not None:
        anterior = _read_meta_unlocked(module)
        if base.strip() and anterior.get("hash") == hash_cookie(base) and anterior.get("publicacao_id"):
            return {"publicacao_id": anterior["publicacao_id"], "origem": "sonda"}
        return {"publicacao_id": None, "origem": "sonda"}
    if publicacao_id_valido(publicacao_id):
        return {"publicacao_id": publicacao_id, "origem": "publicacao"}
    return {"publicacao_id": None, "origem": "manual"}


def _meta_path(module: str) -> Path:
    return COOKIE_FILES[module].parent / f".{module}.publicacao.json"


def _read_meta_unlocked(module: str) -> dict:
    try:
        data = json.loads(_meta_path(module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def commit_probe_result(module: str, new_header: str, original: str) -> str:
    """Conclui a sonda só se o arquivo ainda for a versão original.

    Retorna o hash da versão gravada (a mesma calculada sob a trava por ``_gravar_unlocked``)
    ou ``""`` se outra escrita venceu. Verdadeiro/falso como antes."""
    try:
        save_module_cookies(module, new_header, expected=original)
    except SessionReplaced:
        return ""
    return hash_cookie((new_header or "").strip())


def _read_unlocked(module: str) -> str:
    target = COOKIE_FILES[module]
    if not target.is_file():
        return ""
    return target.read_text(encoding="utf-8")


def _replace_unlocked(target: Path, cookie_header: str) -> None:
    fd, tmp_path = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        os.write(fd, cookie_header.encode("utf-8"))
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp_path, target)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


@contextmanager
def _module_lock(module: str):
    """Trava entre processos, compartilhada pela API e pelo keepalive."""
    path = COOKIE_FILES[module].parent / f".{module}.session.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, b"\0")
            os.close(fd)
        except FileExistsError:
            pass
    handle = open(path, "r+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def split_cookies_by_module(
    cookies: Iterable[dict],
) -> dict[str, str]:
    """Separa uma lista de cookies (estilo Playwright) por modulo.

    Cada cookie e um dict com ao menos 'name', 'value' e 'path'.
    Cookies de path "/" (raiz) sao considerados genericos e vao para
    todos os modulos. Cookies com path especifico vao apenas ao seu modulo.

    Retorna {"academico": "<header>", "financeiro": "<header>"}.
    """
    per_module: dict[str, list[tuple[str, str]]] = {m: [] for m in VALID_MODULES}
    seen: dict[str, set[str]] = {m: set() for m in VALID_MODULES}

    for c in cookies:
        name = (c.get("name") or "").strip()
        value = c.get("value") or ""
        if not name:
            continue
        path = (c.get("path") or "/").rstrip("/") or "/"

        for module, prefix in _MODULE_PATH_PREFIX.items():
            belongs = path == "/" or path.startswith(prefix)
            if belongs and name not in seen[module]:
                per_module[module].append((name, value))
                seen[module].add(name)

    return {
        module: "; ".join(f"{n}={v}" for n, v in pairs)
        for module, pairs in per_module.items()
    }


DEGRAUS_MINUTOS = (5, 15, 30, 45)
TETO_MINUTOS = 45
RESERVA_MS = 90_000


_CHAVES_ESTADO = (
    "estado",
    "motivo",
    "degrau",
    "proxima_sonda",
    "atualizado_em",
    "reserva_id",
    "reserva_ate",
    "geracao",
    "modulo",
)
_MOTIVOS_CONTROLADOS = {"indisponivel_siaa", "inconclusivo", "http_403"}


def _disponibilidade_vazia() -> dict:
    return {
        "estado": "disponivel",
        "motivo": "",
        "degrau": 0,
        "proxima_sonda": 0,
        "atualizado_em": 0,
        "reserva_id": "",
        "reserva_ate": 0,
        "geracao": 0,
        "modulo": "",
        "_origem": "ausente",
    }


def _desconhecido() -> dict:
    estado = _disponibilidade_vazia()
    estado["estado"] = "desconhecido"
    estado["motivo"] = "estado_invalido"
    estado["_origem"] = "invalido"
    return estado


def _inteiro_json(valor) -> int | None:
    if type(valor) is not int:
        return None
    return valor


def _estrutura_valida(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    obrigatorias = _CHAVES_ESTADO[:7]  # geracao e modulo sao opcionais (estado antigo)
    if any(chave not in data for chave in obrigatorias):
        return False
    if data["estado"] not in {"disponivel", "pausa", "expirada"}:
        return False
    if not isinstance(data["motivo"], str) or not isinstance(data["reserva_id"], str):
        return False
    degrau = _inteiro_json(data["degrau"])
    if degrau is None or not 0 <= degrau <= len(DEGRAUS_MINUTOS) - 1:
        return False
    for chave in ("proxima_sonda", "atualizado_em", "reserva_ate"):
        numero = _inteiro_json(data[chave])
        if numero is None or numero < 0:
            return False
    if "geracao" in data:
        geracao = _inteiro_json(data["geracao"])
        if geracao is None or geracao < 0:
            return False
    if data["estado"] == "pausa" and data["motivo"] not in _MOTIVOS_CONTROLADOS:
        return False
    if "modulo" in data and not isinstance(data["modulo"], str):
        return False
    return True


def minutos_de_espera(degrau: int, jitter_minutos: float = 0) -> float:
    """Degrau 5, 15, 30 ou 45. O jitter não empurra a espera além de 45."""
    indice = min(max(int(degrau), 0), len(DEGRAUS_MINUTOS) - 1)
    espera = DEGRAUS_MINUTOS[indice] + max(0.0, float(jitter_minutos))
    return float(min(TETO_MINUTOS, espera))


def _estado_path() -> Path:
    return COOKIES_DIR / "disponibilidade.json"


def _ler_estado() -> dict:
    path = _estado_path()
    if not path.is_file():
        return _disponibilidade_vazia()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _desconhecido()
    if not _estrutura_valida(data):
        return _desconhecido()
    base = _disponibilidade_vazia()
    for key in _CHAVES_ESTADO:
        if key in data:
            base[key] = data[key]
    base["geracao"] = int(data.get("geracao") or 0)
    base["_origem"] = "valido"
    return base


def _persistivel(estado: dict) -> dict:
    corpo = {chave: estado[chave] for chave in _CHAVES_ESTADO}
    return corpo


def _gravar_estado(estado: dict) -> None:
    path = _estado_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        corpo = json.dumps(_persistivel(estado), ensure_ascii=True, sort_keys=True).encode("utf-8")
        os.write(fd, corpo)
        os.fsync(fd)
        os.close(fd)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


@contextmanager
def _disponibilidade_lock():
    path = COOKIES_DIR / ".disponibilidade.session.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, b"\0")
            os.close(fd)
        except FileExistsError:
            pass
    handle = open(path, "r+b")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


# ---------------------------------------------------------------------------
# Indisponibilidade por módulo (falha HTTP de UM módulo, sem evidência compartilhada)
# ---------------------------------------------------------------------------

DEGRAUS_MODULO_MINUTOS = (5, 15, 30, 60)
# Falha de outro módulo só conta como compartilhada se for recente (sem sucesso depois).
FALHA_COMPARTILHADA_MAX_MS = 2 * 60 * 60 * 1000


def _modulos_indisponiveis_path() -> Path:
    return COOKIES_DIR / "indisponibilidade_modulos.json"


def _ler_modulos_indisponiveis() -> dict:
    path = _modulos_indisponiveis_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    saida = {}
    if isinstance(data, dict):
        for m, d in data.items():
            if m in MODULOS_AUTOMATICOS and isinstance(d, dict) and all(
                    type(d.get(k)) is int and d[k] >= 0 for k in ("degrau", "proxima_sonda", "ultima_falha")):
                saida[m] = {k: d[k] for k in ("degrau", "proxima_sonda", "ultima_falha")}
    return saida


def _gravar_modulos_indisponiveis(dados: dict) -> None:
    path = _modulos_indisponiveis_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def registrar_falha_modulo(module: str, agora_ms: int, jitter_minutos: float = 0) -> bool:
    """Falha HTTP (ex.: 503) de um módulo. Devolve True se a falha é compartilhada (outro módulo
    automático também está falhando, sem sucesso depois): o chamador abre a pausa global.

    Sem falha compartilhada, só este módulo recebe espaçamento próprio (5, 15, 30 e 60 min); os
    outros seguem o ritmo normal. Não usa o 200 antigo de outro módulo como prova de nada.
    """
    agora = int(agora_ms)
    with _disponibilidade_lock():
        dados = _ler_modulos_indisponiveis()
        compartilhada = any(
            m != module and agora - d["ultima_falha"] <= FALHA_COMPARTILHADA_MAX_MS for m, d in dados.items()
        )
        if compartilhada:
            # A pausa global assume (com a sonda reservada dela); nenhum espaçamento por módulo
            # sobra para atrasar a retomada depois que ela acabar.
            _gravar_modulos_indisponiveis({})
            return True
        anterior = dados.get(module)
        degrau = 0 if anterior is None else min(anterior["degrau"] + 1, len(DEGRAUS_MODULO_MINUTOS) - 1)
        espera = DEGRAUS_MODULO_MINUTOS[degrau] + max(0.0, float(jitter_minutos))
        dados[module] = {"degrau": degrau, "proxima_sonda": agora + int(espera * 60_000), "ultima_falha": agora}
        _gravar_modulos_indisponiveis(dados)
        return False


def limpar_falha_modulo(module: str) -> None:
    """Resposta útil do módulo (válida ou expirada): o espaçamento próprio acaba."""
    with _disponibilidade_lock():
        dados = _ler_modulos_indisponiveis()
        if module in dados:
            dados.pop(module)
            _gravar_modulos_indisponiveis(dados)


def modulo_espacado(module: str, agora_ms: int) -> bool:
    """O módulo está em espaçamento próprio e ainda não chegou a hora da próxima sonda."""
    with _disponibilidade_lock():
        d = _ler_modulos_indisponiveis().get(module)
    return d is not None and int(agora_ms) < d["proxima_sonda"]


def ler_modulos_indisponiveis() -> dict:
    with _disponibilidade_lock():
        return _ler_modulos_indisponiveis()


def ler_disponibilidade() -> dict:
    with _disponibilidade_lock():
        return _ler_estado()


def disponibilidade_publica(agora_ms: int | None = None) -> dict:
    """Estado sem reserva, sem cookie e sem segredo."""
    estado = ler_disponibilidade()
    proxima = int(estado.get("proxima_sonda") or 0)
    atualizado = int(estado.get("atualizado_em") or 0)
    return {
        "estado": estado.get("estado") or "disponivel",
        "motivo": estado.get("motivo") or "",
        "origem": estado.get("_origem") or "ausente",
        "degrau_minutos": int(minutos_de_espera(int(estado.get("degrau") or 0), 0))
        if estado.get("estado") == "pausa"
        else 0,
        "proxima_sonda": _iso(proxima),
        "atualizado_em": _iso(atualizado),
        "sonda_liberada": bool(
            estado.get("estado") == "pausa"
            and agora_ms is not None
            and int(agora_ms) >= proxima
            and not _reserva_vigente(estado, int(agora_ms))
        ),
    }


def _geracao_confere(estado: dict, geracao_esperada: int | None) -> bool:
    if geracao_esperada is None:
        return True
    return int(estado.get("geracao") or 0) == int(geracao_esperada)


def _aplicar(anterior: dict, novo: dict) -> dict:
    novo["geracao"] = int(anterior.get("geracao") or 0) + 1
    novo["_origem"] = "valido"
    _gravar_estado(novo)
    return dict(novo)


def _estado_bloqueado(estado: dict, geracao_esperada: int | None) -> bool:
    return estado.get("estado") == "desconhecido" or not _geracao_confere(estado, geracao_esperada)


def _abrir_pausa_unlocked(
    estado: dict,
    agora_ms: int,
    jitter_minutos: float,
    geracao_esperada: int | None,
) -> dict | None:
    if _estado_bloqueado(estado, geracao_esperada):
        return None
    if estado["estado"] == "pausa" and estado["motivo"] in _MOTIVOS_CONTROLADOS:
        return dict(estado)
    espera_ms = int(minutos_de_espera(0, jitter_minutos) * 60_000)
    novo = _disponibilidade_vazia()
    novo.update(
        {
            "estado": "pausa",
            "motivo": "indisponivel_siaa",
            "degrau": 0,
            "proxima_sonda": int(agora_ms) + espera_ms,
            "atualizado_em": int(agora_ms),
        }
    )
    return _aplicar(estado, novo)


def _marcar_expirada_unlocked(
    estado: dict,
    agora_ms: int,
    geracao_esperada: int | None,
    module: str = "",
) -> dict | None:
    if _estado_bloqueado(estado, geracao_esperada):
        return None
    novo = _disponibilidade_vazia()
    novo.update(
        {
            "estado": "expirada",
            "motivo": "sessao_expirada",
            "modulo": module,
            "atualizado_em": int(agora_ms),
        }
    )
    return _aplicar(estado, novo)


def _expirada_de_outro_modulo(estado: dict, module: str) -> bool:
    """A expiracao e do modulo gravado; um outro modulo vivo nao a limpa."""
    return (
        estado.get("estado") == "expirada"
        and bool(estado.get("modulo"))
        and bool(module)
        and estado.get("modulo") != module
    )


def _encerrar_pausa_unlocked(
    estado: dict,
    agora_ms: int,
    geracao_esperada: int | None,
    module: str = "",
) -> dict | None:
    if _estado_bloqueado(estado, geracao_esperada):
        return None
    if _expirada_de_outro_modulo(estado, module):
        return dict(estado)
    novo = _disponibilidade_vazia()
    novo["atualizado_em"] = int(agora_ms)
    return _aplicar(estado, novo)


def iniciar_pausa(
    agora_ms: int,
    jitter_minutos: float = 0,
    geracao_esperada: int | None = None,
) -> dict | None:
    """Abre a pausa no primeiro sinal. Não reinicia o relógio se ela já vale."""
    with _disponibilidade_lock():
        return _abrir_pausa_unlocked(_ler_estado(), agora_ms, jitter_minutos, geracao_esperada)


def marcar_sessao_expirada(agora_ms: int, geracao_esperada: int | None = None) -> dict | None:
    with _disponibilidade_lock():
        return _marcar_expirada_unlocked(_ler_estado(), agora_ms, geracao_esperada)


def encerrar_pausa(agora_ms: int, geracao_esperada: int | None = None) -> dict | None:
    """Encerra só se a geração vista antes da sonda continuar igual."""
    with _disponibilidade_lock():
        return _encerrar_pausa_unlocked(_ler_estado(), agora_ms, geracao_esperada)


def aplicar_resultado_sonda(
    module: str,
    versao_esperada: str,
    resultado: str,
    agora_ms: int,
    jitter_minutos: float = 0,
    geracao_esperada: int | None = None,
    reserva: dict | None = None,
) -> bool:
    """Aplica o resultado só se o cookie e a geração ainda são os da sonda.

    A conferência e a gravação acontecem sob as travas. O chamador não as
    segura durante o HTTP.
    """
    module = (module or "").strip().lower()
    if not is_valid_module(module):
        raise ValueError(
            f"module deve ser um de {VALID_MODULES}, recebido: {module!r}"
        )
    with _module_lock(module):
        if _read_unlocked(module) != versao_esperada:
            return False
        with _disponibilidade_lock():
            estado = _ler_estado()
            if reserva is None:
                if resultado == "indisponivel_siaa":
                    return _abrir_pausa_unlocked(
                        estado, agora_ms, jitter_minutos, geracao_esperada
                    ) is not None
                if resultado == "sessao_expirada":
                    return _marcar_expirada_unlocked(
                        estado, agora_ms, geracao_esperada, module
                    ) is not None
                if resultado == "disponivel":
                    return _encerrar_pausa_unlocked(
                        estado, agora_ms, geracao_esperada, module
                    ) is not None
                return True
            if _estado_bloqueado(estado, geracao_esperada):
                return False
            return _concluir_reserva_unlocked(
                estado,
                str(reserva.get("reserva_id") or ""),
                int(reserva.get("proxima_sonda") or 0),
                resultado,
                int(agora_ms),
                jitter_minutos,
                module,
            )


def adquirir_reserva(agora_ms: int, validade_ms: int = RESERVA_MS) -> dict | None:
    """Reserva a única sonda. A trava é solta antes de o chamador fazer HTTP."""
    with _disponibilidade_lock():
        estado = _ler_estado()
        agora = int(agora_ms)
        if estado["estado"] != "pausa" or estado["motivo"] not in _MOTIVOS_CONTROLADOS:
            return None
        if agora < int(estado["proxima_sonda"]):
            return None
        if _reserva_vigente(estado, agora):
            return None
        estado["reserva_id"] = uuid.uuid4().hex
        estado["reserva_ate"] = agora + int(validade_ms)
        estado["atualizado_em"] = agora
        return _aplicar(estado, estado)


def _pausa_reagendada(estado: dict, agora: int, motivo: str, jitter_minutos: float) -> dict:
    degrau = min(int(estado.get("degrau") or 0) + 1, len(DEGRAUS_MINUTOS) - 1)
    novo = _disponibilidade_vazia()
    novo.update(
        {
            "estado": "pausa",
            "motivo": motivo,
            "degrau": degrau,
            "proxima_sonda": agora + int(minutos_de_espera(degrau, jitter_minutos) * 60_000),
            "atualizado_em": agora,
        }
    )
    return novo


def _concluir_reserva_unlocked(
    estado: dict,
    reserva_id: str,
    proxima_esperada: int,
    resultado: str,
    agora_ms: int,
    jitter_minutos: float,
    module: str = "",
) -> bool:
    if estado.get("estado") == "desconhecido":
        return False
    if estado.get("reserva_id") != reserva_id:
        return False
    if int(estado.get("proxima_sonda") or 0) != int(proxima_esperada):
        return False
    if estado.get("estado") != "pausa":
        return False
    agora = int(agora_ms)
    if resultado == "disponivel":
        novo = _disponibilidade_vazia()
        novo["atualizado_em"] = agora
    elif resultado == "indisponivel_siaa":
        novo = _pausa_reagendada(estado, agora, "indisponivel_siaa", jitter_minutos)
    elif resultado == "sessao_expirada":
        novo = _disponibilidade_vazia()
        novo.update(
            {
                "estado": "expirada",
                "motivo": "sessao_expirada",
                "modulo": module,
                "atualizado_em": agora,
            }
        )
    elif resultado in {"inconclusivo", "http_403"}:
        novo = _pausa_reagendada(estado, agora, resultado, jitter_minutos)
    else:
        return False
    _aplicar(estado, novo)
    return True


def concluir_reserva(
    reserva_id: str,
    proxima_esperada: int,
    resultado: str,
    agora_ms: int,
    jitter_minutos: float = 0,
    geracao_esperada: int | None = None,
) -> bool:
    """Aplica o resultado só se a reserva, a geração e a próxima sonda continuam as mesmas."""
    with _disponibilidade_lock():
        estado = _ler_estado()
        if not _geracao_confere(estado, geracao_esperada):
            return False
        return _concluir_reserva_unlocked(
            estado,
            reserva_id,
            proxima_esperada,
            resultado,
            agora_ms,
            jitter_minutos,
        )


def em_pausa_siaa(agora_ms: int | None = None) -> bool:
    estado = ler_disponibilidade()
    return estado.get("estado") == "pausa"


def bloqueia_acao_automatica(agora_ms: int | None = None) -> bool:
    """Estado ilegível ou pausa por SIAA fora do ar. Não autoriza login nem sonda automática.

    Pausa por ``http_403``/``inconclusivo`` e problema da sessao (cookie), nao do
    SIAA: o teste manual com cookie novo precisa poder rodar para sair dela.
    """
    del agora_ms
    estado = ler_disponibilidade()
    if estado.get("estado") == "desconhecido":
        return True
    return estado.get("estado") == "pausa" and estado.get("motivo") == "indisponivel_siaa"


def liberar_sonda(agora_ms: int) -> dict | None:
    """Cookie novo publicado: a proxima sonda pode rodar ja.

    Zera o backoff e a reserva de uma pausa por ``http_403``/``inconclusivo``.
    Pausa por ``indisponivel_siaa`` (SIAA fora) e estado ``expirada`` ficam como
    estao: o primeiro nao depende do cookie, o segundo ja nao atrasa a sonda.
    """
    with _disponibilidade_lock():
        estado = _ler_estado()
        if estado.get("estado") != "pausa" or estado.get("motivo") == "indisponivel_siaa":
            return None
        novo = dict(estado)
        novo.update(
            {
                "degrau": 0,
                "proxima_sonda": int(agora_ms),
                "reserva_id": "",
                "reserva_ate": 0,
                "atualizado_em": int(agora_ms),
            }
        )
        return _aplicar(estado, novo)


def _reserva_vigente(estado: dict, agora_ms: int) -> bool:
    reserva = estado.get("reserva_id") or ""
    return bool(reserva) and int(estado.get("reserva_ate") or 0) > int(agora_ms)


def _iso(epoch_ms: int) -> str:
    if not epoch_ms:
        return ""
    momento = datetime.fromtimestamp(int(epoch_ms) / 1000, timezone.utc)
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


def expected_token() -> str:
    """Token esperado. Vazio não abre o serviço."""
    return (os.environ.get("SIAA_SESSION_TOKEN", "") or "").strip()


def unauthenticated_allowed() -> bool:
    """Modo local sem token, somente com opção explícita."""
    return (os.environ.get("SIAA_SESSION_ALLOW_UNAUTHENTICATED", "") or "").strip() == "1"


def token_required() -> bool:
    return bool(expected_token()) or not unauthenticated_allowed()


def require_session_auth() -> None:
    """Impede o processo de subir sem token, fora do modo local explícito."""
    if expected_token() or unauthenticated_allowed():
        return
    raise SystemExit(
        "SIAA_SESSION_TOKEN ausente. "
        "Para uso local sem autenticacao, defina SIAA_SESSION_ALLOW_UNAUTHENTICATED=1."
    )


def check_token(provided: str | None) -> bool:
    """Compara o token em tempo constante.

    Sem token configurado, só aceita chamada se o modo local explícito estiver ligado.
    """
    expected = expected_token()
    if not expected:
        return unauthenticated_allowed()
    if not provided:
        return False
    return hmac.compare_digest(provided.strip(), expected)
