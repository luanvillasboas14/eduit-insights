"""Teste integrado da renovação seletiva: API real (processo local, HTTP em 127.0.0.1) →
renovador real (cliente HTTP real) → prova com coleta real (collect_flow.run) sobre tela,
consulta e publicação simuladas → resultado → status/execuções da API (salvos para o painel).

Roda dentro da imagem do executor, sem rede externa. Dados fictícios. Nenhum SIAA.
Uso: python integracao_seletiva.py <dir_api> <rotulo> <cenarios...>
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, "/exec/mfa_totp_test")
sys.path.insert(0, "/exec")
os.chdir("/exec/mfa_totp_test")

from canvas_remote import collect_flow as cf  # noqa: E402
from canvas_remote import prova_sessao as ps  # noqa: E402
from canvas_remote import renovador as rv  # noqa: E402
from canvas_remote.session_publish import PublishConfig, PublishResult  # noqa: E402
from test_renovador import ProcessoFalso  # noqa: E402

TOKEN = "tok-integracao-ficticio"
EXECUTOR = "ab12cd34ef56"
COOKIE = {"academico": "JSESSIONID=acad-ficticio; TS01x=t1", "financeiro": "JSESSIONID=fin-ficticio; TS01x=t2"}
SAIDA = Path("/out")


def iso(dt, ms=True):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3 + 0 if not ms else -3] + "Z" if ms \
        else dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_ms(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def porta_livre() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Api:
    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz
        self.cookies = raiz / "cookies"
        self.porta = porta_livre()
        env = dict(os.environ, SIAA_SESSION_TOKEN=TOKEN, PYTHONPATH=str(raiz), PYTHONDONTWRITEBYTECODE="1")
        codigo = (f"import sys; sys.path.insert(0, {str(raiz)!r}); from src.session_service import app; "
                  f"app.run(host='127.0.0.1', port={self.porta}, threaded=True)")
        self.proc = subprocess.Popen([sys.executable, "-c", codigo], cwd=str(raiz), env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import requests

        for _ in range(100):
            try:
                requests.get(self.url + "/health", timeout=1)
                return
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        raise RuntimeError("api nao subiu")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.porta}"

    def req(self, metodo, rota, corpo=None):
        import requests

        r = requests.request(metodo, self.url + rota, json=corpo, headers={"Authorization": f"Bearer {TOKEN}"},
                             timeout=10)
        return r.status_code, r.json()

    def parar(self) -> None:
        self.proc.terminate()
        self.proc.wait(timeout=5)


def preparar_cookies(api: Api) -> None:
    api.cookies.mkdir(parents=True, exist_ok=True)
    for m, c in COOKIE.items():
        (api.cookies / f"{m}.txt").write_text(c, encoding="utf-8")


def keepalive(api: Api, classes: dict, *, atraso_s: int = 5) -> None:
    """Status do keepalive como o Agendador grava (evidência amarrada à versão atual do cookie)."""
    agora = datetime.now(timezone.utc)
    em = agora - timedelta(seconds=atraso_s)
    modulos, sondas = {}, {}
    for m in ("academico", "financeiro"):
        c = classes.get(m, "disponivel")
        conteudo = (api.cookies / f"{m}.txt").read_text(encoding="utf-8").strip()
        sondas[m] = {"hash_versao": hashlib.sha256(conteudo.encode()).hexdigest(),
                     "inicio_ciclo": iso_ms(em - timedelta(seconds=1)), "em": iso_ms(em)}
        modulos[m] = {"ultima_confirmacao": None, "ultima_verificacao": iso_ms(em)[:19] + "Z",
                      "proxima_execucao": None, "modo_usado": "jsf", "precisa_renovacao": c == "sessao_expirada",
                      "ultimo_resultado": {"em": iso_ms(em), "classe": c, "motivo": c, "etapa": "ping", "modo": "jsf",
                                           "status_http": 200, "duracao_ms": 10, "origem": "agendada"}}
    status = {"worker": {"visto_em": iso_ms(agora)[:19] + "Z", "iniciado_em": iso_ms(agora - timedelta(hours=1))[:19] + "Z",
                         "modo": "jsf", "intervalo_s": 300, "avisos": []},
              "estado_worker": "ativo", "ativo_desde": iso_ms(agora - timedelta(hours=1))[:19] + "Z",
              "modulos": modulos, "sondas": sondas}
    (api.cookies / "conexao_status.json").write_text(json.dumps(status), encoding="utf-8")


class Prova:
    """Substitui o processo da prova: roda collect_flow.run de verdade com tela/consulta/publicação simuladas."""

    def __init__(self, falha_coleta=None) -> None:
        self.falha_coleta = falha_coleta or {}
        self.acoes: list[tuple[str, str]] = []
        self.argv = None

    def iniciar(self, argv, env):
        self.argv = list(argv)
        modulos = ps.modulos_da_prova(argv[3:])

        def coletar(_page, spec, _log, _deadline, ate=None):
            m = spec["modulo"]
            self.acoes.append(("coleta", m))
            if m in self.falha_coleta:
                raise RuntimeError(self.falha_coleta[m])
            return {"modulo": m, "cookie": "sim", "http": "200", "classe": "provavel_vivo_200_jsf",
                    "autenticado": "sim"}, COOKIE[m] + "-novo"

        def consultar(m, _header):
            # Mesmo formato da consulta funcional real (valores fictícios).
            self.acoes.append(("consulta", m))
            if m == "academico":
                return "consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4"
            return "consulta buscar_financeiro_aluno http=200 login=nao vencidos=0 a_vencer=0 pagos=30"

        def publicar(cookies, **_kw):
            for m in cookies:
                self.acoes.append(("publicacao", m))
            return [PublishResult(m, "ok") for m in cookies]

        cfg = PublishConfig(enabled=True, url="https://session.test", token=TOKEN)
        buf = io.StringIO()
        with redirect_stdout(buf), \
                patch.object(cf, "connect_avd", return_value=(type("P", (), {"stop": lambda s: None})(), object())), \
                patch.object(cf, "prepare_start"), patch.object(cf, "clear_clipboard"), \
                patch.object(cf, "_coletar_modulo", coletar), patch.object(cf, "_consulta_funcional", consultar), \
                patch.object(cf, "publish_validated", publicar):
            rc = cf.run("http://127.0.0.1:9", publish_config=cfg, modulos=modulos, timeout_sec=480)
        linhas = ["t=1.0s login remoto", "t=1.5s acao senha senha do cofre", "t=60.0s login concluido",
                  "t=60.1s coleta e consultas"] + buf.getvalue().splitlines()
        linhas.append("t=200.0s coleta concluida" if rc == 0 else "t=200.0s parado coleta nao concluida")
        return ProcessoFalso(linhas, rc=rc)


def renovador(api: Api, prova: Prova, diretorio: Path, *, ignorar_modulos=False) -> rv.Renovador:
    cliente = rv.ApiRenovacao(api.url, TOKEN)
    if ignorar_modulos:  # executor antigo: não conhece `modulos`
        original = cliente.sondar

        def sondar(executor_id, trava_livre):
            r = original(executor_id, trava_livre)
            if r:
                r.pop("modulos", None)
            return r
        cliente.sondar = sondar
    diretorio.mkdir(parents=True, exist_ok=True)
    dep = rv.Dependencias(api=cliente, diretorio=diretorio, executor_id=EXECUTOR, trava_livre=lambda: True,
                          iniciar=prova.iniciar, env_base={"PATH": "/usr/bin"})
    return rv.Renovador(dep)


def resumo_exec(ex):
    return {"estado": ex["estado"], "resultado": ex.get("resultado"),
            "solicitados": ex.get("modulos_solicitados"),
            "situacao": {m: d.get("situacao") for m, d in ex["modulos"].items()},
            "publicacao": {m: d.get("publicacao") for m, d in ex["modulos"].items()},
            "erro": ex.get("erro")}


def ciclo(api, prova, d, **kw):
    out = io.StringIO()
    with redirect_stdout(out):
        r = renovador(api, prova, d, **kw).ciclo()
    return r


def cenario(api: Api, nome: str, expirados, *, falha=None, liberar_depois=False, ignorar_modulos=False):
    preparar_cookies(api)
    keepalive(api, {})  # sessões válidas antes de limpar: nenhum episódio herdado do cenário anterior
    for f in ("renovacao_estado.json", "renovacao_execucoes.jsonl"):
        (api.cookies / f).unlink(missing_ok=True)
    st, cfg = api.req("GET", "/renovacao/status")
    api.req("PUT", "/renovacao/config", {"ativa": True, "versao": cfg["config"]["versao"]})
    keepalive(api, {m: "sessao_expirada" for m in expirados})
    prova = Prova(falha)
    d = Path(f"/tmp/ren-{nome}")
    r = ciclo(api, prova, d, ignorar_modulos=ignorar_modulos)
    _, st = api.req("GET", "/renovacao/status")
    ult = st.get("ultima_execucao") or {}
    rel = {"cenario": nome, "ciclo": r, "argv_modulos": prova.argv[-1] if prova.argv and "--modulos" in prova.argv else None,
           "acoes": prova.acoes, "execucao": resumo_exec(ult) if ult else None,
           "episodio": st.get("episodio"), "alvos": st.get("alvos"), "estado": st.get("estado"),
           "motivo_estado": st.get("motivo_estado")}
    if liberar_depois:
        _, ex1 = api.req("GET", "/renovacao/execucoes?limite=5")
        SAIDA.mkdir(exist_ok=True)
        (SAIDA / f"{nome}_1-status.json").write_text(json.dumps(st), encoding="utf-8")
        (SAIDA / f"{nome}_1-execucoes.json").write_text(json.dumps(ex1), encoding="utf-8")
    if liberar_depois and st.get("episodio"):
        _, lib = api.req("POST", "/renovacao/liberar", {"episodio_id": st["episodio"]["id"], "versao": st["config"]["versao"]})
        rel["liberados"] = lib.get("modulos_liberados")
        keepalive(api, {m: "sessao_expirada" for m in ("academico", "financeiro")}, atraso_s=2)
        prova2 = Prova()
        rel["ciclo2"] = ciclo(api, prova2, d)
        rel["acoes2"] = prova2.acoes
        _, st2 = api.req("GET", "/renovacao/status")
        rel["execucao2"] = resumo_exec(st2["ultima_execucao"]) if st2.get("ultima_execucao") else None
        st = st2
    _, execs = api.req("GET", "/renovacao/execucoes?limite=5")
    SAIDA.mkdir(exist_ok=True)
    (SAIDA / f"{nome}-status.json").write_text(json.dumps(st), encoding="utf-8")
    (SAIDA / f"{nome}-execucoes.json").write_text(json.dumps(execs), encoding="utf-8")
    return rel


def migracao(raiz_old: Path, raiz_new: Path) -> dict:
    """Estado gravado pela API antiga (episódio inteiro bloqueado) lido pela API nova."""
    import shutil

    old = Api(raiz_old)
    try:
        r = cenario(old, "migracao-api_antiga", ["academico", "financeiro"],
                    falha={"financeiro": "filtro da rede nao recebeu o texto"})
    finally:
        old.parar()
    destino = raiz_new / "cookies"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(raiz_old / "cookies", destino)
    new = Api(raiz_new)
    try:
        _, st = new.req("GET", "/renovacao/status")
        _, execs = new.req("GET", "/renovacao/execucoes?limite=5")
        rel = {"cenario": "migracao", "antes_na_api_antiga": {"execucao": r["execucao"], "estado": r["estado"]},
               "nova_status": {"estado": st["estado"], "motivo": st["motivo_estado"], "alvos": st["alvos"],
                               "modulos_estado": st["episodio"]["modulos_estado"] if st.get("episodio") else None},
               "nova_execucao_antiga": resumo_exec(execs["itens"][0]) if execs["itens"] else None}
        _, lib = new.req("POST", "/renovacao/liberar", {"episodio_id": st["episodio"]["id"], "versao": st["config"]["versao"]})
        rel["liberados"] = lib.get("modulos_liberados")
        keepalive(new, {"academico": "sessao_expirada", "financeiro": "sessao_expirada"}, atraso_s=2)
        prova = Prova()
        rel["ciclo_apos_liberar"] = ciclo(new, prova, Path("/tmp/ren-migracao"))
        rel["acoes_apos_liberar"] = prova.acoes
        return rel
    finally:
        new.parar()


def nao_executado(api: Api, nome: str) -> dict:
    """Acadêmico falha primeiro: o Financeiro, pedido, não é tentado (Não executado, bloqueio conservador)."""
    r = cenario(api, nome, ["academico", "financeiro"], falha={"academico": "clipboard nao mudou"})
    _, st = api.req("GET", "/renovacao/status")
    ult = st["ultima_execucao"]
    r["motivo_situacao"] = {m: d.get("motivo_situacao") for m, d in ult["modulos"].items()}
    r["bloqueios"] = {m: (d["bloqueado"], d["bloqueio_motivo"]) for m, d in st["episodio"]["modulos_estado"].items()}
    return r


def reexpira(api: Api, nome: str) -> dict:
    """Acadêmico resolvido, Financeiro bloqueado, Acadêmico expira de novo: o que recupera o Acadêmico."""
    r = cenario(api, nome, ["academico", "financeiro"], falha={"financeiro": "filtro da rede nao recebeu o texto"})
    rel = {"cenario": nome, "parcial": r["execucao"]}
    # O acadêmico (cookie publicado na execução) expira de novo; o financeiro continua expirado.
    (api.cookies / "academico.txt").write_text(COOKIE["academico"] + "-publicado", encoding="utf-8")
    keepalive(api, {"academico": "sessao_expirada", "financeiro": "sessao_expirada"}, atraso_s=2)
    _, st = api.req("GET", "/renovacao/status")
    me = st["episodio"]["modulos_estado"]
    rel["depois_da_reexpiracao"] = {"estado": st["estado"], "motivo": st["motivo_estado"], "alvos": st["alvos"],
                                    "modulos": {m: (d["resolvido"], d["bloqueado"]) for m, d in me.items()}}
    prova = Prova()
    rel["automatica_dispara"] = ciclo(api, prova, Path(f"/tmp/ren-{nome}-2"))
    rel["acoes_automaticas"] = prova.acoes
    # Ação existente: "Atualizar sessão SIAA" (cURL manual do Acadêmico) = POST /session/academico, a mesma rota
    # que o card do painel usa. Sem SIAA aqui, a sonda síncrona da API não alcança o SIAA (só neste ambiente).
    codigo, corpo = api.req("POST", "/session/academico", {"cookie": "JSESSIONID=acad-semeado-manual; TS01x=t9"})
    rel["semeadura_manual_http"] = codigo
    rel["semeadura_manual_gravada"] = bool(corpo.get("publicacao", {}).get("gravada"))
    keepalive(api, {"financeiro": "sessao_expirada"}, atraso_s=1)  # acadêmico volta a validar no cookie novo
    _, st2 = api.req("GET", "/renovacao/status")
    me2 = st2["episodio"]["modulos_estado"] if st2.get("episodio") else {}
    rel["depois_da_semeadura"] = {"estado": st2["estado"], "alvos": st2["alvos"],
                                  "modulos": {m: (d["resolvido"], d["bloqueado"]) for m, d in me2.items()},
                                  "execucao_nova": st2.get("execucao_atual") is not None}
    return rel


def main() -> None:
    if sys.argv[1] == "migracao":
        print(json.dumps(migracao(Path(sys.argv[2]), Path(sys.argv[3])), ensure_ascii=False))
        return
    raiz = Path(sys.argv[1])
    rotulo = sys.argv[2]
    pedidos = sys.argv[3:]
    api = Api(raiz)
    try:
        cenarios = {
            "so_academico": lambda: cenario(api, f"{rotulo}-so_academico", ["academico"]),
            "so_financeiro": lambda: cenario(api, f"{rotulo}-so_financeiro", ["financeiro"]),
            "ambos": lambda: cenario(api, f"{rotulo}-ambos", ["academico", "financeiro"]),
            "parcial": lambda: cenario(api, f"{rotulo}-parcial", ["academico", "financeiro"],
                                       falha={"financeiro": "filtro da rede nao recebeu o texto"},
                                       liberar_depois=True),
            "executor_antigo": lambda: cenario(api, f"{rotulo}-executor_antigo", ["academico"], ignorar_modulos=True),
            "nao_executado": lambda: nao_executado(api, f"{rotulo}-nao_executado"),
            "reexpira": lambda: reexpira(api, f"{rotulo}-reexpira"),
        }
        for nome in pedidos:
            print(json.dumps(cenarios[nome](), ensure_ascii=False))
    finally:
        api.parar()


if __name__ == "__main__":
    main()
