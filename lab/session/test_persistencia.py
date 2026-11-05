"""Persistência do header completo no volume do laboratório.

Compara o cookie lido depois da recuperação com o cookie lido depois do
reinício. A comparação anterior, que falhou, pedia só JSESSIONID=publicacao-nova
e encontrou JSESSIONID=publicacao-nova; TS01=laboratorio.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:15056"
TOKEN = "laboratorio-token"
RAIZ = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-f", "lab/session/docker-compose.yml"]
ANTERIOR_ESPERADO = "JSESSIONID=publicacao-nova"
ANTERIOR_OBTIDO = "JSESSIONID=publicacao-nova; TS01=laboratorio"


def _api(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + TOKEN,
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.status, json.loads(exc.read().decode() or "{}")


def _compose(*args: str, timeout: int = 120) -> str:
    proc = subprocess.run(
        COMPOSE + list(args),
        cwd=RAIZ,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout)[-800:])
    return proc.stdout


def _exec(code: str) -> str:
    proc = subprocess.run(
        COMPOSE + ["exec", "-T", "keepalive", "python", "-c", code],
        cwd=RAIZ,
        text=True,
        capture_output=True,
        timeout=90,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout)[-800:])
    return proc.stdout.strip()


def _esperar_health() -> None:
    limite = time.time() + 60
    while time.time() < limite:
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=3) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(1)
    raise RuntimeError("api do laboratorio indisponivel")


def _esperar_ciclo_inicial() -> None:
    limite = time.time() + 60
    while time.time() < limite:
        logs = _compose("logs", "keepalive", "--no-color")
        if "academico" in logs and "status=" in logs:
            return
        time.sleep(0.5)
    raise RuntimeError("ciclo inicial do keepalive nao apareceu")


def _cookie(modulo: str) -> str:
    status, corpo = _api("GET", "/session/" + modulo)
    if status != 200:
        raise RuntimeError(f"leitura {modulo} HTTP {status}")
    return str(corpo.get("cookie") or "")


def main() -> int:
    print("comparacao anterior")
    print("esperado=" + ANTERIOR_ESPERADO)
    print("obtido=" + ANTERIOR_OBTIDO)
    print("resultado=falha")
    _compose("up", "-d")
    _esperar_health()
    _esperar_ciclo_inicial()
    origens = _exec(
        "from src.session_keepalive import probe_url\n"
        "print(probe_url('academico'))\n"
        "print(probe_url('financeiro'))"
    )
    if "mock-siaa:8080" not in origens or "cruzeirodosul" in origens:
        raise RuntimeError("sonda fora do mock: " + origens.replace("\n", " "))
    for modulo, cookie in (
        ("academico", "JSESSIONID=publicacao-nova"),
        ("financeiro", "JSESSIONID=lab-financeiro"),
    ):
        status, _corpo = _api("POST", "/session/" + modulo, {"cookie": cookie})
        if status != 200:
            raise RuntimeError(f"publicacao {modulo} HTTP {status}")
    _exec(
        "import time\n"
        "from src import session_store\n"
        "from src.session_keepalive import keepalive_once\n"
        "session_store.encerrar_pausa(int(time.time()*1000))\n"
        "keepalive_once('academico')\n"
        "keepalive_once('financeiro')\n"
    )
    antes = {"academico": _cookie("academico"), "financeiro": _cookie("financeiro")}
    if "TS01=laboratorio" not in antes["academico"] or "JSESSIONID=publicacao-nova" not in antes["academico"]:
        raise RuntimeError("header academico incompleto apos a recuperacao")
    if "JSESSIONID=lab-financeiro" not in antes["financeiro"]:
        raise RuntimeError("header financeiro incompleto apos a recuperacao")
    _exec(
        "import time\n"
        "from src import session_store\n"
        "session_store.iniciar_pausa(int(time.time()*1000), 0)\n"
    )
    _compose("restart", timeout=180)
    _esperar_health()
    depois = {"academico": _cookie("academico"), "financeiro": _cookie("financeiro")}
    print("comparacao corrigida")
    aprovado = True
    for modulo in ("academico", "financeiro"):
        igual = antes[modulo] == depois[modulo]
        aprovado = aprovado and igual
        print(f"{modulo} antes={antes[modulo]}")
        print(f"{modulo} depois={depois[modulo]}")
        print(f"{modulo} igual={igual}")
    print("resultado=" + ("aprovado" if aprovado else "falha"))
    return 0 if aprovado else 1


if __name__ == "__main__":
    raise SystemExit(main())
