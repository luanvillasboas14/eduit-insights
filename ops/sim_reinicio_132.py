"""Queda do executor em cada ponto relevante de logs reais: renovador REAL (#135 + #132) contra a API REAL (main).
O renovador morre de verdade no meio de ``executar`` (exceção que ninguém trata); os arquivos ficam na pasta e um
renovador novo sobe, resolve a pendência e o dia continua até 23:50. Depois vem a abertura seguinte.
PP_DIR, PP_API, PP_EXEC, PP_PASTA como em combinacao_api_executor.py. Uso: sim_reinicio_132.py <log> <modo> <parte/partes>
modo: normal | perdido (o aviso causado pela última linha não chega) | sem_registro (atual.json e executadas somem)
      | api_fora (nenhum aviso chega: API e executor caem juntos)
      | todo_dia (a mesma queda em 7 aberturas) | servidor (a API também cai; tudo volta 5 min depois)"""
import contextlib, io, os, sys, tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
os.fsync = lambda _fd: None  # velocidade
sys.path.insert(0, os.environ["PP_DIR"])
import ponta_a_ponta as pp
from src import renovacao, session_store
rv, ab = pp.rv, pp.ab
LOG, MODO, PARTE = sys.argv[1:4]; I, N = map(int, PARTE.split("/"))
LINHAS = [x for x in next(Path(os.environ["PP_PASTA"]).glob(LOG + "*.log")).read_text(encoding="utf-8", errors="replace").splitlines()
          if not x.startswith("renovador rc=")]
class Queda(BaseException): pass
class Proc(pp.Processo):
    def __init__(self, linhas): super().__init__(linhas, False)
    def poll(self): raise Queda()
class T(pp.Transporte):
    n, perder = 0, 0
    def __call__(self, url, json=None, **k):
        if url.endswith("/progresso"):
            self.n += 1
            if self.perder and (self.n == self.perder or MODO == "api_fora" and self.n > self.perder): raise ConnectionError()
        return super().__call__(url, json=json, **k)
def cair(ex, sol, t, corte, perder, pasta):
    tr = T(t, None); tr.perder = perder
    dep = rv.Dependencias(api=rv.ApiRenovacao("http://api", "t", post=tr), diretorio=Path(pasta), executor_id="a" * 32,
                          trava_livre=lambda: True, iniciar=lambda a, e: Proc(LINHAS[:corte]), env_base={}, prazo_total_s=60.0)
    try: rv.Renovador(dep).executar(ex, tuple(sol), oferta_tecnica=True)
    except Queda: pass
    else: raise SystemExit("não caiu")
    return dep, tr
class H(ab.AberturaTest):
    corte, cairam, info, conta = 0, 0, None, 0
    def runTest(self): pass
    def sondar(self, t, *a, **k):
        r = super().sondar(t, *a, **k)
        if r.get("acao") == "renovar": self.sol = r["modulos"]
        return r
    def rodar(self, ex, t, dur, corpo):
        if self.cairam and MODO != "todo_dia":
            return super().rodar(ex, t, dur, corpo)
        self.cairam += 1; sol = self.sol
        with tempfile.TemporaryDirectory() as p, contextlib.redirect_stdout(io.StringIO()):
            perder = 0
            if MODO in ("perdido", "api_fora"): perder = self.perder
            dep, tr = cair(ex, sol, t, self.corte, perder, p)
            pub = []
            for x in LINHAS[:self.corte]:
                m = rv._PUBLICACAO.match(rv.limpar_linha(x))
                if m and m[2] == "ok" and m[1] in sol and m[1] not in pub:
                    pub.append(m[1]); self.serie += 1
                    session_store.save_module_cookies(m[1], f"JSESSIONID=f{self.serie}", publicacao_id=f"{self.serie:032x}")
            if MODO == "sem_registro":
                for f in ("atual.json", "executadas"): (Path(p) / f).unlink(missing_ok=True)
            volta = max(tr.t, t) + timedelta(seconds=305 if MODO == "servidor" else 60)
            tr.t = volta; tr.perder = 0; novo = rv.Renovador(dep)
            assert novo.resolver_pendente() and novo.ler_atual() is None
            assert MODO == "sem_registro" or novo.ja_executada(ex)
            if MODO == "sem_registro": volta += timedelta(seconds=130)
        corpo["modulos"] = ab._mods(sol, **{m: ab._OK for m in pub})
        corpo["erro"] = "queda"
        self.info = (len(pub), any(rv.credenciais_na_linha(x) for x in LINHAS[:self.corte]))
        return volta
def contar(corte):
    """Avisos mandados até o corte, com uma API que só responde 200."""
    class Mudo:
        n = 0
        def __call__(self, url, json=None, **k): Mudo.n += url.endswith("/progresso"); return pp.Resposta(200, {})
    Mudo.n = 0
    with tempfile.TemporaryDirectory() as p, contextlib.redirect_stdout(io.StringIO()):
        dep = rv.Dependencias(api=rv.ApiRenovacao("http://api", "t", post=Mudo()), diretorio=Path(p), executor_id="a" * 32,
                              trava_livre=lambda: True, iniciar=lambda a, e: Proc(LINHAS[:corte]), env_base={}, prazo_total_s=60.0)
        try: rv.Renovador(dep).executar("rn-" + "0" * 32, pp.ab.AMBOS)
        except Queda: pass
    return Mudo.n
def relevante(x):
    t = rv.limpar_linha(x)
    return bool(rv.etapa_da_linha(x) or rv.credenciais_na_linha(x) or rv._PUBLICACAO.match(t) or rv._COLETA.match(t) or t.startswith("etapa "))
cortes = sorted({c for i, x in enumerate(LINHAS) if relevante(x) for c in (i, i + 1)} | {0, len(LINHAS)})
if MODO == "perdido": cortes = [c for c in cortes if c and contar(c) > contar(c - 1)]
NOVAS = ("SIAA_RENOVACAO_CLASSIFICACAO_TECNICA", "SIAA_RENOVACAO_TECNICA_UMA_POR_DIA"); ab.NOMES = sorted(set(ab.NOMES) | set(NOVAS))
for corte in cortes[I::N]:
    h = H(); h.corte = corte; h.perder = contar(corte) if MODO == "perdido" else 1 if MODO == "api_fora" else 0; h.setUp()
    try:
        bruto = lambda sol: (440, {"estado": "concluida", "login": "ok", "credenciais_enviadas": True, "modulos": ab._mods(sol, **{m: ab._OK for m in sol})})
        dias = []
        with patch.dict(ab.CENARIOS, {"x": (ab.AMBOS, None, [bruto] * 9, None)}), patch.dict(os.environ, {NOVAS[0]: "1"}):
            for i, d in enumerate((17, 18, 19, 20, 21, 23, 24)[: 7 if MODO == "todo_dia" else 2]):
                h.vivo = dict.fromkeys(ab.AMBOS, False); 
                r = h.manha("x", {**ab.PROPOSTA, **dict.fromkeys(NOVAS, "1")}, dia=d, ate=(9, 0) if i else (12, 0), novo=i == 0)
                dias.append((r["execs"], "".join("-S"[r["pronto"][m] is not None] for m in ab.AMBOS)))
                if i == 0: u = {k: v for k, v in renovacao._ler_execucoes_registradas().items()}; q = min(u.values(), key=lambda e: e["criada_em"])
        ult = rv.limpar_linha(LINHAS[corte - 1])[:46] if corte else "(antes de tudo)"
        import re; ult = re.sub(r"\S*(@|https?:|\d{6,})\S*", "*", ult)
        print(f"{corte}\t{ult}\tcred_saiu={int(h.info[1])}\tcred_api={int(q['credenciais_enviadas'])}\tpub={h.info[0]}\t{q['estado']}/{q['erro']}\t" + " ".join(f"{e}{s}" for e, s in dias), flush=True)
    finally: h.tearDown()
