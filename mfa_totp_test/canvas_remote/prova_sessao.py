"""Prova desde o Chrome fechado. Reusa o launcher, o login e a coleta.

Fechar o Chrome encerra o CDP: a porta deixa de responder e o executor
não reaproveita uma conexão antiga. playwright.stop() só solta o cliente.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from pathlib import Path

CDP_URL = "http://127.0.0.1:9222"
LAUNCHER = Path(__file__).resolve().parents[1] / "abrir_chrome_cdp_inspect.ps1"


def script_linux() -> Path:
    return Path(__file__).resolve().parents[2] / "linux" / "executor" / "abrir_chrome.sh"


def comando_navegador(plataforma: str, launcher: Path, script: Path) -> list[str]:
    """O Windows continua no PowerShell. O Linux usa o script do serviço."""
    if plataforma == "win32":
        return [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(launcher),
        ]
    return ["sh", str(script)]


def argumentos_prova(argv: list[str]) -> tuple[float, str | None]:
    prazo = 360.0
    ate = None
    posicional: list[str] = []
    indice = 0
    while indice < len(argv):
        item = argv[indice]
        if item == "--sem-login":
            indice += 1  # lido em ``main``
            continue
        if item == "--modulos":
            # Lido por ``modulos_da_prova``; aqui só é pulado.
            if indice + 1 >= len(argv):
                raise RuntimeError("modulos ausente")
            indice += 2
            continue
        if item == "--ate":
            if indice + 1 >= len(argv):
                raise RuntimeError("ate ausente")
            ate = argv[indice + 1]
            indice += 2
            continue
        posicional.append(item)
        indice += 1
    if posicional:
        prazo = float(posicional[0])
    if ate not in (None, "autenticado"):
        raise RuntimeError("ate desconhecido")
    return prazo, ate
def modulos_da_prova(argv: list[str]) -> tuple[str, ...] | None:
    """``--modulos academico,financeiro`` (renovação seletiva). Sem a opção: None = os dois."""
    if "--modulos" not in argv:
        return None
    indice = argv.index("--modulos")
    if indice + 1 >= len(argv):
        raise RuntimeError("modulos ausente")
    from canvas_remote.collect_flow import modulos_pedidos

    return modulos_pedidos([m for m in argv[indice + 1].split(",") if m])


_LOGIN_BUDGET = 180.0


def cdp_available(url: str = CDP_URL, *, opener=None) -> bool:
    """Falso quando o Chrome fechou e a porta de depuração caiu."""
    target = url.rstrip("/") + "/json/version"
    try:
        if opener is not None:
            opener(target)
        else:
            with urllib.request.urlopen(target, timeout=2):
                return True
        return True
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def ensure_browser(
    *,
    probe,
    launch,
    deadline: float,
    sleep=time.sleep,
    now=time.monotonic,
) -> str:
    """Não conecta antes do CDP. Se a porta caiu, abre o perfil dedicado."""
    if probe():
        return "ja_ativo"
    launch()
    while now() < deadline:
        if probe():
            return "iniciado"
        sleep(0.4)
    raise RuntimeError("cdp indisponivel")


def run_proof(
    *,
    probe,
    launch,
    login,
    collect,
    timeout_sec: float = 360.0,
    now=time.monotonic,
    sleep=time.sleep,
    mark=None,
) -> int:
    """Login validado e, só se ele concluir, a coleta validada."""
    started = now()
    deadline = started + timeout_sec

    def note(message: str) -> None:
        if mark is not None:
            mark(message)

    try:
        opened = ensure_browser(
            probe=probe, launch=launch, deadline=deadline, sleep=sleep, now=now
        )
    except RuntimeError as exc:
        note(f"parado {exc}")
        return 1
    note(f"chrome {opened}")
    remaining = max(0.0, deadline - now())
    if remaining <= 0:
        note("parado tempo esgotado")
        return 1
    login_code = login(min(_LOGIN_BUDGET, remaining))
    if login_code != 0:
        note("parado login nao concluido")
        return login_code
    note("login concluido")
    remaining = max(0.0, deadline - now())
    if remaining <= 0:
        note("parado tempo esgotado antes da coleta")
        return 1
    code = collect(remaining)
    note("coleta concluida" if code == 0 else "parado coleta nao concluida")
    return code


def _entrada_do_processo() -> tuple[str, str]:
    """Chave presente no processo prevalece, mesmo vazia. Ausente vem do arquivo."""
    from canvas_remote.login_gate import resolver_entrada

    return resolver_entrada()


_LAB_PUBLISH_URL = "https://banco-siaa-session-https-lab.6tqx2r.easypanel.host"
_URL_PRODUCAO_PUBLICACAO = "https://siaa-session-prod.6tqx2r.easypanel.host"


def _destino_https_exato(url: str) -> bool:
    from urllib.parse import urlsplit

    partes = urlsplit(url)
    if partes.scheme != "https" or not partes.hostname:
        return False
    if partes.username or partes.password or partes.query or partes.fragment or partes.path not in ("", "/"):
        return False
    return url == f"https://{partes.hostname}"


def urls_de_publicacao_permitidas() -> tuple[str, ...]:
    """Somente o laboratório e a API de produção, ambos em HTTPS e sem redirecionar o texto."""
    return tuple(
        url
        for url in (_LAB_PUBLISH_URL, _URL_PRODUCAO_PUBLICACAO)
        if _destino_https_exato(url)
    )


def _preparacao_recusada() -> str:
    """Motivo para não abrir o navegador. Vazio quando a preparação está aceita."""
    from canvas_remote.login_gate import direct_entry
    from canvas_remote.session_publish import capture_publish_config, effective_publish_flag
    from login_password_store import has_stored_password
    from protected_store import has_stored_secret

    flag = effective_publish_flag()
    if flag != "0":
        config = capture_publish_config()
        if (
            flag != "1"
            or config.erro
            or not config.token
            or config.url not in urls_de_publicacao_permitidas()
        ):
            return "publicacao diferente de 0"
    link, conta = _entrada_do_processo()
    if not link:
        return "link ausente"
    if not direct_entry(link):
        return "link invalido"
    if "@" not in conta:
        return "conta ausente"
    if not has_stored_password():
        return "cofre senha ausente"
    if not has_stored_secret():
        return "cofre totp ausente"
    return ""


def main(argv: list[str] | None = None) -> int:
    import sys

    from canvas_remote.session_publish import capture_publish_config
    from canvas_remote.trava_executor import prova_exclusiva

    config = capture_publish_config()
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        timeout_sec, ate = argumentos_prova(args)
        modulos = modulos_da_prova(args)
    except RuntimeError as exc:
        print(f"parado {exc}", flush=True)
        return 1
    started = time.perf_counter()

    def mark(message: str) -> None:
        print(f"t={time.perf_counter() - started:.1f}s {message}", flush=True)

    try:
        with prova_exclusiva():
            if "--sem-login" in args:
                return _conduzir_sem_login(config, timeout_sec, mark, modulos)
            return _conduzir_prova(config, timeout_sec, ate, mark, modulos)
    except RuntimeError as exc:
        if str(exc) == "prova ja ativa":
            mark("parado prova ja ativa")
            return 1
        mark(f"parado {exc}")
        return 1


def _parada_por_disponibilidade(config) -> str:
    """Motivo de parada pela disponibilidade informada pela API, ou vazio."""
    if not (config.url and config.token):
        return ""
    from canvas_remote.availability import consultar_availability

    situacao = consultar_availability(config.url, config.token)
    estado = str(situacao.get("estado") or "")
    motivo = str(situacao.get("motivo") or "")
    if estado == "desconhecido":
        return "parado disponibilidade desconhecida"
    if estado == "pausa":
        return "parado pausa do siaa" if motivo == "indisponivel_siaa" else "parado pausa controlada"
    return ""


def _conduzir_sem_login(config, timeout_sec: float, mark, modulos) -> int:
    """Só a coleta, no portal já autenticado. Não abre navegador nem link e não chama o login."""
    from canvas_remote import sem_login
    from canvas_remote.collect_flow import run as collect_run

    if not sem_login.proibido() or modulos is None:
        # Sem a trava dos cofres no processo, ou sem módulos pedidos, este modo não roda.
        mark("parado sem login nao preparado")
        return 1
    parada = _preparacao_recusada() or config.erro
    if parada:
        mark(f"parado {parada}")
        return 1
    parada = _parada_por_disponibilidade(config)
    if parada:
        mark(parada)
        return 1
    fim = time.monotonic() + timeout_sec
    if not cdp_available() or not sem_login.confirmar_portal(CDP_URL, mark, min(fim, time.monotonic() + 60.0)):
        mark("parado exige login")
        return 1
    mark("sem_login portal autenticado")
    mark("login concluido")
    mark("coleta e consultas")
    code = collect_run(CDP_URL, timeout_sec=max(0.0, fim - time.monotonic()), publish_config=config, modulos=modulos)
    mark("coleta concluida" if code == 0 else "parado coleta nao concluida")
    return code


def _conduzir_prova(config, timeout_sec: float, ate: str | None, mark, modulos=None) -> int:
    import subprocess
    import sys

    from canvas_remote.collect_flow import run as collect_run
    from canvas_remote.login_actions import execute

    recusa = _preparacao_recusada()
    if recusa:
        mark(f"parado {recusa}")
        return 1

    if config.erro:
        mark(f"parado {config.erro}")
        return 1

    parada = _parada_por_disponibilidade(config)
    if parada:
        mark(parada)
        return 1

    def launch() -> None:
        mark("abrindo chrome dedicado")
        completed = subprocess.run(
            comando_navegador(sys.platform, LAUNCHER, script_linux()),
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError("launcher do chrome falhou")

    def login(timeout_sec: float) -> int:
        mark("login remoto")
        return execute(CDP_URL, timeout_sec=timeout_sec)

    if ate == "autenticado":
        from canvas_remote.session_publish import effective_publish_flag

        if effective_publish_flag() != "0":
            mark("parado publicacao diferente de 0")
            return 1
        try:
            opened = ensure_browser(
                probe=cdp_available,
                launch=launch,
                deadline=time.monotonic() + timeout_sec,
            )
        except RuntimeError as exc:
            mark(f"parado {exc}")
            return 1
        mark(f"chrome {opened}")
        login_code = login(min(_LOGIN_BUDGET, timeout_sec))
        if login_code != 0:
            mark("parado login nao concluido")
            return login_code
        mark("parado antes da coleta")
        return 0

    def collect(timeout_sec: float) -> int:
        mark("coleta e consultas")
        if modulos is None:
            return collect_run(CDP_URL, timeout_sec=timeout_sec, publish_config=config)
        return collect_run(CDP_URL, timeout_sec=timeout_sec, publish_config=config, modulos=modulos)

    try:
        return run_proof(
            probe=cdp_available,
            launch=launch,
            login=login,
            collect=collect,
            timeout_sec=timeout_sec,
            mark=mark,
        )
    except RuntimeError as exc:
        mark(f"parado {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
