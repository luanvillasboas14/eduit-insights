"""API e executor REAIS em versões escolhidas, pelo ciclo completo do renovador (sondar, progresso, concluir).
Reaproveita ponta_a_ponta.py e acrescenta abertura normal, coleta de 26/12 e recusas explícitas, com logs reais.
PP_API, PP_EXEC, PP_FLAGS como lá. PP_PASTA: logs reais. Sai: execuções por dia | envios de credencial por dia."""
import contextlib, io, os, sys, tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
os.fsync = lambda _fd: None  # só velocidade: não simula queda do servidor aqui
sys.path.insert(0, os.environ["PP_DIR"])
import ponta_a_ponta as pp
from src import session_store
rv, ab, renovacao = pp.rv, pp.ab, pp.renovacao
P = Path(os.environ["PP_PASTA"])
def log(pref):
    l = next(P.glob(pref + "*.log")).read_text(encoding="utf-8", errors="replace").splitlines()
    return [x for x in l if not x.startswith("renovador rc=")]
def rec(frase, antes): return (antes + [f"t=60.0s parado {frase}"] + pp.FIM, False, None)
B, R = pp.L23, pp.L23 + pp.REMOTO + pp.SENHA_R
LOCAL = [x for x in pp.L23 if "recurso" not in x]
novos = {
 "N1 abertura normal, login completo (24/12)": (log("rn-82cd"), False, None),
 "N2 sessão reaproveitada (27/12)": (log("rn-55e0"), False, None),
 "T26 coleta não concluída, real de 26/12": (log("rn-4463"), False, None),
 "E1 exceção depois da senha remota": (R + pp.TRACE, False, None),
 "E2 exceção depois do TOTP remoto": (R + pp.TOTP_R + pp.TRACE, False, None),
 "R1 credencial rejeitada, remoto": rec("credencial rejeitada", R),
 "R2 código rejeitado, remoto": rec("erro de codigo", R + pp.TOTP_R),
 "R3 conta bloqueada, remoto": rec("conta bloqueada", R),
 "R4 credencial rejeitada, recurso": rec("credencial rejeitada", B),
 "R5 credencial rejeitada, local": rec("credencial rejeitada", LOCAL),
 "R6 desafio expirado, remoto": rec("desafio expirado", R),
}
for d, a in (("22", "rn-466e5649.txt"), ("23", "rn-db5c5aef.txt"), ("25", "rn-97450b26.txt")):
    inteiro = [x for x in (pp.LOGS / a).read_text(encoding="utf-8").splitlines() if not x.startswith("renovador rc=")]
    novos[f"Q{d} log real inteiro de {d}/12"] = (inteiro, False, None)
pp.CENARIOS.update(novos)
SUCESSO = ("N1", "N2")
CRED = []
class T(pp.Transporte):
    def __call__(self, url, json=None, **k):
        if url.endswith("/sondar"): return pp.Resposta(200, self.oferta)
        return super().__call__(url, json=json, **k)
def rodar(self, ex_id, t, dur, corpo):
    linhas, travar, defeito = pp.CENARIOS[self.cenario]
    if corpo.get("estado") == "concluida":  # depois de "falha só na primeira": abertura normal
        linhas, travar, defeito = pp.CENARIOS["N1 abertura normal, login completo (24/12)"]
    sol = self.oferta["modulos"]
    tr = T(t, defeito); tr.oferta = self.oferta
    rc = 0 if any("coleta concluida" in x for x in linhas) else 1
    class Proc(pp.Processo):
        def poll(self): return rc if self._fim.is_set() else None
    real = tr._api
    def api(funcao, *a):
        if funcao is renovacao.concluir:
            for m, d in (a[1].get("modulos") or {}).items():
                if d.get("publicacao") == "ok" and m in sol:
                    self.serie += 1
                    session_store.save_module_cookies(m, f"JSESSIONID=ficticio{self.serie}", publicacao_id=f"{self.serie:032x}")
        r = real(funcao, *a)
        if r.status_code != 200: self.recusas.append((funcao.__name__, r._corpo))
        return r
    tr._api = api
    with tempfile.TemporaryDirectory() as pasta, contextlib.redirect_stdout(io.StringIO()):
        dep = rv.Dependencias(api=rv.ApiRenovacao("http://api", "t", post=tr), diretorio=Path(pasta), executor_id="a" * 32,
              trava_livre=lambda: True, iniciar=lambda argv, env: Proc(linhas, travar), env_base={},
              prazo_total_s=1.0 if travar else 60.0, espera_sigint_s=0.2)
        self.ciclos.add(rv.Renovador(dep).ciclo())
    c = tr.corpo or {}
    if not c: raise SystemExit(f"sem relato: {self.ciclos}")
    corpo.clear(); corpo.update(c); corpo["modulos"] = {m: c["modulos"][m] for m in sol if m in c["modulos"]}
    corpo.setdefault("credenciais_enviadas", False)
    self.creds += bool(corpo.get('credenciais_enviadas'))
    if not self.relato_1:
        ev = c.get("evidencia") or {}
        self.relato_1 = (c["estado"], c.get("login"), c.get("erro"), ev.get("etapa"), ev.get("credencial_na_etapa"), ev.get("falha_tecnica"))
    return max(tr.t, t + timedelta(seconds=dur))
pp.PontaAPonta.rodar = rodar
def simular(nome, so1):
    novas = {"T": "SIAA_RENOVACAO_CLASSIFICACAO_TECNICA", "D": "SIAA_RENOVACAO_TECNICA_UMA_POR_DIA"}
    ab.NOMES = sorted(set(ab.NOMES) | set(novas.values()))
    flags = {**ab.PROPOSTA, **{v: "1" for k, v in novas.items() if k in pp.FLAGS}}
    h = pp.PontaAPonta(); h.cenario = nome; h.recusas, h.ciclos, h.relato_1 = [], set(), None; h.creds = 0
    h.setUp()
    try:
        vazio = lambda sol: (60, {"erro": "x", "login": "falhou", "credenciais_enviadas": False, "modulos": ab._mods(sol)})
        with patch.dict(ab.CENARIOS, {"x": (ab.AMBOS, None, [vazio] * (1 if so1 else 30), None)}):
            d, c = [], []
            for i, dia in enumerate((17, 18, 19, 20)[: 2 if so1 else 4]):
                h.vivo = dict.fromkeys(ab.AMBOS, False)
                r = h.manha("x", flags, dia=dia, ate=(10, 0), novo=i == 0); d.append(r['execs']); c.append(h.creds - sum(c))
        return d, c, h
    finally: h.tearDown()
for nome in [n for n in pp.CENARIOS if len(sys.argv) < 2 or n.split()[0] in sys.argv[1:]]:
    d, c, h = simular(nome, False)
    x = "" if nome.startswith("N") else f" R={simular(nome, True)[0]}"
    print(f"{nome} | exec={d} cred={c}{x} | {h.relato_1} | recusas_api={h.recusas[:2]} | {h.ciclos}", flush=True)
