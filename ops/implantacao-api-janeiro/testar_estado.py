"""Estado real copiado, sem rede. fluxo.py ler | parcial | fim"""
import json, sys
from src import renovacao as r
m = sys.argv[1]; E = "a" * 32
def st(rot):
    s = r.status(); ex = s.get("execucao_atual") or {}
    print(rot, "estado=", s["estado"], "atual=", ex.get("estado"), "ep=", (s.get("episodio") or {}).get("bloqueado"), "versao=", s["config"]["versao"], "ativa=", s["config"]["ativa"])
st("leitura")
if m == "parcial":
    print(r.solicitar({"pedido_id": "b" * 32, "confirmacao": "substituir_sessoes"})[0])
    d = r.sondar({"executor_id": E, "trava_livre": True}); print("sondar", d["acao"], d.get("prazo_s"), d.get("modulos"))
    for e in ("preparacao", "login_remoto", "autenticado", "coleta_academico"): r.progresso(d["execucao_id"], {"etapa": e})
    st("meio")
if m == "fim":
    i = r.status()["execucao_atual"]["id"]
    r.progresso(i, {"etapa": "finalizando"})
    mod = {"coleta": "falhou", "http": None, "publicacao": "nao_executada", "vinculo": None}
    print(json.dumps(r.concluir(i, {"estado": "falhou", "login": "ok", "erro": "coleta_falhou", "credenciais_enviadas": False, "modulos": {"academico": dict(mod), "financeiro": dict(mod, coleta="nao_executada")}}))[:260])
    st("final")
