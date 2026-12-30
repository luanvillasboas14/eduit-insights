"""Simulador de capacidade da fila do SIAA 360. Eventos discretos, sem rede, sem esperar o relógio.

python simulador.py calibrar | rajada | fluxo | prioridade | sensibilidade
Durações medidas no SIAA real em 28 e 29/12/2026 (só leitura, pela outra frente):
- Busca por empresa (modo "347"), cinco pessoas: (Acadêmico, Financeiro) em segundos, do registro busca_ms e financeiro_ms;
- Busca global, oito pessoas: totais de "só global" e "conferência". A divisão da busca global por módulo é ESTIMADA: 1,3 s de Acadêmico
  na busca global e o resto na Tesouraria; a conferência nas empresas é Acadêmico.
"""
import heapq, itertools, random, statistics as st, sys
import politica_fila as pf
from politica_fila import P1, P2, P3, P4, Config

V347 = [(3.1, 9.8), (2.5, 6.3), (2.8, 6.6), (2.8, 8.3), (2.5, 3.9)]
GLOBAL = [25.5, 7.8, 8.7, 14.0, 8.9, 5.6, 7.1, 11.4]
CONFER = [28.2, 11.9, 13.8, 18.3, 13.7, 8.2, 9.1, 15.3]
CADASTRO, DISC, LOTE = (2.1, 3.1), (2.1, 4.9), (1.1, 1.3)

def pessoa(modo, i):
    """[(módulo, segundos, passo)]. Mesmo passo = pode andar junto, se houver via."""
    if modo == "347": a, f = V347[i % 5]; return [("acad", a, 0), ("fin", f, 1)]
    g, c = GLOBAL[i % 8], CONFER[i % 8]
    if modo == "global": return [("acad", 1.3, 0), ("fin", g - 1.3, 1)]
    return [("acad", 1.3, 0), ("fin", g - 1.3, 1), ("acad", c - g, 1)]

class Sim:
    """``fila``: "atual" copia a ordem da fila do painel (sobe um nível por minuto); "nova" usa politica_fila.escolher.
    ``freio``: quanto cada leitura simultânea a mais atrasa as outras (0,15 = 15 %). Ninguém mediu o valor real."""
    def __init__(self, cfg, fila="nova", freio=0.0, cede=0.4):
        self.cfg, self.fila, self.freio, self.cede = cfg, fila, freio, cede
        self.t, self.ev, self.n, self.espera, self.exec, self.socorro, self.inicios = 0.0, [], itertools.count(), [], [], {}, []
        self.ops, self.ocup, self.pico = [], 0.0, 0
    def em(self, quando, f): heapq.heappush(self.ev, (quando, next(self.n), f))
    def pedir(self, classe, segs, rotulo, fim=lambda op: None, sessao=None):
        op = {"rotulo": rotulo, "classe": classe, "pedido": self.t, "inicio": None, "debito": None, "fim": None, "segs": list(segs), "aoFim": fim, "sessao": sessao}
        self.ops.append(op); self._passo(op, 0); return op
    def _passo(self, op, k):
        s = [x for x in op["segs"] if x[2] == k]
        if not s:
            op["fim"] = self.t; op["aoFim"](op); return
        if not self.cfg.por_modulo:  # a sessão inteira fica com a consulta: um bloco só
            s = [("*", sum(x[1] for x in op["segs"]), 0)]; op["segs"] = s
        op["faltam"] = len(s)
        for m, d, _ in s:  # dentro da consulta, a continuação vale pela hora do pedido, não pela do passo
            self.espera.append({"id": next(self.n), "classe": op["classe"], "criada": op["pedido"], "modulo": m, "sessao": op["sessao"], "dur": d, "op": op, "passo": k})
        self._andar()
    def _escolha(self):
        if self.fila == "nova":
            return pf.escolher(self.espera, self.exec, self.t, self.cfg, socorros=self.socorro, inicios=self.inicios)
        nivel = {0: 0, 1: 0, 2: 1, 3: 1, 4: 2}
        ordem = sorted(self.espera, key=lambda x: (max(0, nivel[x["classe"]] - int((self.t - x["criada"]) // 60)), x["criada"], x["id"]))
        for p in ordem:
            for s in ([p["sessao"]] if p["sessao"] else self.cfg.sessoes):
                if not any(pf.choca(self.cfg, {"sessao": s, "modulo": p["modulo"]}, x) for x in self.exec): return p, s, False
        return None
    def _andar(self):
        while True:
            e = self._escolha()
            if not e: return
            p, s, soc = e; self.espera.remove(p); self.inicios = [x for x in self.inicios if self.t - x[0] < 60] + [(self.t, s)]
            if soc: self.socorro[p["classe"]] = self.t
            op = p["op"]; op["sessao"] = s; op["inicio"] = self.t if op["inicio"] is None else op["inicio"]
            x = {**p, "sessao": s}; self.exec.append(x); self.pico = max(self.pico, len(self.exec))
            d = p["dur"] * (1 + self.freio * (len(self.exec) - 1)); self.ocup += d
            k = op.setdefault("lentidao", {}); k[p["passo"]] = max(k.get(p["passo"], 0), d - p["dur"])
            self.em(self.t + d, lambda x=x: self._acabou(x))
    def _acabou(self, x):
        self.exec.remove(x); op = x["op"]; op["faltam"] -= 1
        if x["modulo"] in ("fin", "*"): op["debito"] = self.t
        if op["faltam"] == 0: self._passo(op, x["passo"] + 1) if x["modulo"] != "*" else self._passo(op, 99)
        self.em(self.t + self.cede / 2, self._andar)  # quem espera confere a cada 0,4 s: em média 0,2 s de vão
    def rodar(self, ate=1e9, teto=0):
        while self.ev and self.ev[0][0] <= ate and not (teto and len(self.espera) > teto):
            self.t, _, f = heapq.heappop(self.ev); f()
        return self

p95 = lambda v: sorted(v)[max(0, -(-95 * len(v) // 100) - 1)] if v else 0
n1 = lambda x: f"{x:.1f}".replace(".", ",")

def cfg(nome):
    q = int(nome[0]); return Config(sessoes=tuple(f"s{i}" for i in range(q)), por_modulo="modulos" in nome)
ARQ = (("1 sessão, 1 por vez (hoje)", "1"), ("1 sessão, Acad. e Fin. juntos", "1 modulos"), ("2 sessões", "2"), ("2 sessões, por módulo", "2 modulos"), ("3 sessões", "3"), ("4 sessões", "4"))

def usuarios(s, n, modo, rnd, acomp=True):
    r = []
    def um(u):
        def depois(op):
            if not acomp: return
            s.pedir(P1 if s.fila == "nova" else P2, [("acad", rnd.uniform(*CADASTRO), 0)], "cadastro")
            if u % 2 == 0: s.em(s.t + 5, lambda: s.pedir(P1 if s.fila == "nova" else P2, [("acad", rnd.uniform(*DISC), 0)], "disciplinas"))
        r.append(s.pedir(P1, pessoa(modo, u), "pessoa", depois))
    for u in range(n): um(u)
    return r
def lote_um_por_vez(s, rnd, ate):
    """O lote de hoje: um aluno por turno, e pede o próximo quando termina."""
    def prox(op=None):
        if s.t < ate: s.em(s.t + .3, lambda: s.pedir(P4, [("acad", rnd.uniform(*LOTE), 0)], "lote", prox))
    prox()
def linha(ops):
    e = [o["inicio"] - o["pedido"] for o in ops]; f = [o["fim"] - o["pedido"] for o in ops]
    return st.mean(e), p95(e), st.mean(f), p95(f)

def calibrar():
    """Mesma carga e mesmas durações do simulador anterior (código real da fila): 28/12."""
    antes = {2: (6.6, 13.1), 5: (22.3, 42.9), 10: (46.7, 92.2), 20: (96.7, 180.9)}
    print("| Usuários no mesmo instante | Espera média: anterior / este | P95: anterior / este |\n|---|---|---|")
    for n, (m, p) in antes.items():
        s = Sim(cfg("1"), "atual"); r = usuarios(s, n, "347", random.Random(7)); s.rodar(); a, b, _, _ = linha(r)
        print(f"| {n} | {n1(m)} / {n1(a)} s | {n1(p)} / {n1(b)} s |")

def rajada(modo="conferencia"):
    print(f"Todos clicam no mesmo instante, cada um com um aluno. Consulta no modo {modo}. Segundos.\n")
    print("| Arquitetura | " + " | ".join(f"{n} usuários: resultado médio / P95" for n in (2, 5, 10, 20, 50, 100)) + " |\n|" + "---|" * 7)
    for nome, a in ARQ:
        o = []
        for n in (2, 5, 10, 20, 50, 100):
            s = Sim(cfg(a)); r = usuarios(s, n, modo, random.Random(7)); s.rodar(); x = linha(r); o.append(f"{x[2]:.0f} / {x[3]:.0f}")
        print(f"| {nome} | " + " | ".join(o) + " |")

def chegada(arq, por_hora, modo, horas=6, fila="nova", freio=0.0, reuso=0.0, com_lote=False, campanha=0, semente=1, teto=0):
    rnd = random.Random(semente); s = Sim(cfg(arq), fila, freio); r, t, T = [], 0.0, horas * 3600; k = itertools.count(rnd.randrange(8))
    def chega():
        if rnd.random() < reuso: return
        i = rnd.randrange(8); u = next(k)
        def depois(op):
            s.pedir(P1 if fila == "nova" else P2, [("acad", rnd.uniform(*CADASTRO), 0)], "cadastro")
            if u % 2 == 0: s.em(s.t + 5, lambda: s.pedir(P1 if fila == "nova" else P2, [("acad", rnd.uniform(*DISC), 0)], "disciplinas"))
        r.append(s.pedir(P1, pessoa(modo, i), "pessoa", depois))
    while True:
        t += rnd.expovariate(por_hora / 3600)
        if t > T: break
        s.em(t, chega)
    if com_lote: lote_um_por_vez(s, rnd, T)
    if campanha:  # P3: a campanha inteira entra na fila na primeira hora
        s.em(1800, lambda: [s.pedir(P3, pessoa(modo, i), "campanha") for i in range(campanha)])
    s.rodar(T, teto); return s, [o for o in r if o["inicio"] is not None], r
def atraso(o):
    """Tempo a mais do que a própria consulta levaria sozinha: soma as esperas de todos os passos. A lentidão do SIAA não conta."""
    return o["fim"] - o["pedido"] - sum(max(x[1] for x in o["segs"] if x[2] == k) for k in {x[2] for x in o["segs"]}) - sum(o["lentidao"].values())
def capacidade(arq, modo, freio=0.0, reuso=0.0, alvo=10.0):
    """Maior ritmo de consultas por hora com P95 de atraso até ``alvo`` segundos, em 3 sorteios de 6 h."""
    def ok(q):
        e = []
        for z in (1, 2, 3):
            sim, r, todos = chegada(arq, q, modo, freio=freio, reuso=reuso, semente=z, teto=60)  # 60 esperando: já não dá conta
            if len(sim.espera) > 60 or sum(o["fim"] is None for o in todos) > 8: return False
            e += [atraso(o) for o in r if o["fim"] is not None]
        return not e or p95(e) <= alvo
    a, b = 5, 1600
    while b - a > 5:
        m = (a + b) // 2; a, b = (m, b) if ok(m) else (a, m)
    return a
def fluxo(qual=None):
    print("Consultas por hora com P95 de atraso até 10 s (e até 30 s). Chegadas ao acaso, 6 h, 3 sorteios, com cadastro e metade com disciplinas.\n")
    print("| Arquitetura | Busca por empresa (sem presencial) | Conferência (padrão da busca global) | Só global |\n|---|---|---|---|")
    for nome, a in ARQ if qual is None else [ARQ[int(qual)]]:
        print(f"| {nome} | " + " | ".join(f"{capacidade(a, m)} ({capacidade(a, m, alvo=30)})" for m in ("347", "conferencia", "global")) + " |", flush=True)
def prioridade():
    print("30 consultas de atendimento por hora, conferência, 1 sessão. Campanha: 300 alunos entram de uma vez. 6 h.\n")
    print("| Cenário | Fila | Espera média do atendimento | P95 | Máxima | Campanha ou lote feitos |\n|---|---|---|---|---|---|")
    for nome, k in (("sem lote", {}), ("lote de hoje, um por vez", {"com_lote": True}), ("campanha com 12 na fila", {"campanha": 12}), ("campanha com 60 na fila", {"campanha": 60}), ("campanha com 300 na fila", {"campanha": 300})):
        for a in ("1",) if not k else ("1", "2"):
            for f in ("atual", "nova"):
                s, r, _ = chegada(a, 30, "conferencia", fila=f, **k); e = [atraso(o) for o in r if o["fim"] is not None]
                print(f"| {nome}, {'1 sessão' if a == '1' else '2 sessões'} | {f} | {n1(st.mean(e))} s | {n1(p95(e))} s | {n1(max(e))} s | {sum(o['fim'] is not None for o in s.ops if o['rotulo'] in ('lote', 'campanha')) or '–'} |")
def sensibilidade(qual=None):
    print("Consultas por hora com P95 de atraso até 10 s, conferência.\n\n| Arquitetura | SIAA sem perda | Cada leitura junta atrasa 15 % | 30 % | 50 % | Sem perda, 30 % reaproveitadas |\n|---|---|---|---|---|---|")
    for nome, a in ARQ if qual is None else [ARQ[int(qual)]]:
        print(f"| {nome} | " + " | ".join(str(capacidade(a, "conferencia", freio=f)) for f in (0, .15, .3, .5)) + f" | {capacidade(a, 'conferencia', reuso=.3)} |", flush=True)
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); {f.__name__: f for f in (calibrar, rajada, fluxo, prioridade, sensibilidade)}[sys.argv[1]](*sys.argv[2:])
