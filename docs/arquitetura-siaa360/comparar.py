"""Compara as arquiteturas em um expediente simulado, usando o protótipo sessoes_prototipo.Gestor. Sem rede, sem esperar o relógio.

python comparar.py [consultas_por_hora]
Medido: duração das consultas (simulador.py), taxa de queda (CICLO-DE-VIDA-SESSOES-2026-12-27.md) e duração da renovação.
Suposto: chegadas ao acaso, 1 min entre a queda e o começo da renovação, queda de uma sessão não derruba a outra (menos onde dito).
"""
import heapq, itertools, math, random, sys
from concurrent.futures import ProcessPoolExecutor
from sessoes_prototipo import Gestor, Recusa, Sessao, MODULOS
from simulador import pessoa, p95

HORAS = 10; H = 3600; NOMES = {"acad": "academico", "fin": "financeiro"}
NORMAL, RUIM = .062, .363                 # quedas do Acadêmico por hora viva: até 30/11 e de 01 a 15/12
FIN, FIN_JUNTO = .018, .24                # Financeiro sozinho, por hora; e chance de cair junto com o Acadêmico (4 de 9 quedas)
ARQ = {  # (sessões: [(conta, servidor)], por módulo, mesma conta)
    "A. Hoje": ([("c1", "s1")], False),
    "B. Acad. e Fin. juntos": ([("c1", "s1")], True),
    "C. Duas sessões, mesma conta": ([("c1", "s1")] * 2, False),
    "D. C + módulos juntos": ([("c1", "s1")] * 2, True),
    "E1. Segunda conta, mesma VPS": ([("c1", "s1"), ("c2", "s1")], False),
    "E1 + módulos juntos": ([("c1", "s1"), ("c2", "s1")], True),
    "E2. Segunda conta, segunda VPS": ([("c1", "s1"), ("c2", "s2")], False),
    "E2 + módulos juntos": ([("c1", "s1"), ("c2", "s2")], True)}
CENARIOS = ("normal", "ruim", "conta", "servidor", "login_derruba", "so_uma")

class Dia:
    def __init__(self, arq, cenario, por_hora, semente):
        ss, self.pm = ARQ[arq]; ss = ss[:1] if cenario == "so_uma" else ss   # a segunda conta ainda não existe
        self.t = 0.0; self.ev, self.n, self.r = [], itertools.count(), random.Random(semente); self.cen = cenario
        self.g = Gestor([Sessao("ab"[i], c, s) for i, (c, s) in enumerate(ss)], lambda: self.t, self.pm, mesma_conta_experimental=True)
        self.fila, self.andando, self.feitas, self.todas, self.descartes, self.sem, self.ultimo, self.pedidas = [], {}, [], [], 0, 0.0, 0.0, set()
        t = 0; k = itertools.count(self.r.randrange(8))
        while (t := t + self.r.expovariate(por_hora / H)) < HORAS * H: self.em(t, lambda: self.chega(next(k)))
        for s in self.g.S:
            for m, taxa in (("academico", RUIM if cenario == "ruim" else NORMAL), ("financeiro", FIN)):
                t = 0
                while (t := t + self.r.expovariate(taxa / H)) < HORAS * H: self.em(t, lambda s=s, m=m: self.cai(s, m, True))
            self.em(0, lambda s=s: self.ping(s))
        if cenario == "conta": self.em(2 * H, self.bloqueia); self.em(3 * H, self.desbloqueia)
        if cenario == "servidor": self.em(2 * H, lambda: self.servidor(True)); self.em(3 * H, lambda: self.servidor(False))
    def em(self, t, f): heapq.heappush(self.ev, (t, next(self.n), f))
    # ---- consultas
    def chega(self, i):
        c = {"em": self.t, "segs": [(NOMES[m], d, p) for m, d, p in pessoa("conferencia", i)], "faltam": 0, "limpo": 0}
        c["limpo"] = sum(max(d for _, d, q in c["segs"] if q == p) for p in {p for *_, p in c["segs"]}) if self.pm else sum(d for _, d, _ in c["segs"])
        self.todas.append(c); self.passo(c, 0)
    def passo(self, c, p):
        partes = [(m, d) for m, d, q in c["segs"] if q == p]
        if not partes: self.feitas.append(self.t - c["em"] - c["limpo"]); return
        if not self.pm: partes = [(MODULOS, c["limpo"])]; p = 9
        c["faltam"] = len(partes); self.fila += [(c["em"], next(self.n), c, p, (m,) if isinstance(m, str) else m, d) for m, d in partes]; self.anda()
    def anda(self):
        self.fila.sort(key=lambda x: x[:2])
        for x in list(self.fila):
            v = self.g.reservar(x[4], "c", 600)
            if not v:
                if not self.pm: break
                continue
            self.fila.remove(x); self.andando[v.id] = (v, x); self.em(self.t + x[5], lambda v=v: self.acaba(v))
    def acaba(self, v):
        if v.id not in self.andando: return
        _, x = self.andando.pop(v.id)
        try: self.g.entregar(v); certo = True
        except Recusa: certo = False
        self.g.liberar(v); c = x[2]
        if not certo: self.descartes += 1; self.fila.append(x)
        else:
            c["faltam"] -= 1
            if not c["faltam"]: self.passo(c, x[3] + 1)
        self.anda()
    def corta(self, nome, m):
        """Quem estava lendo esse módulo recebe tela de login: descarta e volta para a fila com a hora original."""
        for i, (v, x) in list(self.andando.items()):
            if v.sessao == nome and m in v.modulos: del self.andando[i]; self.g.liberar(v); self.fila.append(x); self.descartes += 1
    # ---- sessões
    def ping(self, s):
        if not self.g.S[s].fora: [self.g.confirmar(s, m, self.g.S[s].modulos[m].geracao) for m in MODULOS if self.g.S[s].modulos[m].valida]
        self.em(self.t + 390, lambda: self.ping(s)); self.anda()
    def cai(self, s, m, junto=False):
        x = self.g.S[s].modulos[m]
        if not x.valida or self.g.S[s].fora: return
        self.g.expirou(s, m, x.geracao); self.corta(s, m); self.renova(s, 60)
        if junto and m == "academico" and self.r.random() < FIN_JUNTO: self.cai(s, "financeiro")
        self.anda()
    def renova(self, s, espera=60):
        if s not in self.pedidas: self.pedidas.add(s); self.em(self.t + espera, lambda: self.tenta(s))
    def tenta(self, s):
        self.pedidas.discard(s)
        try: r = self.g.pedir_renovacao(s)
        except Recusa as e:
            if e.motivo != "nada_a_renovar": self.renova(s)
            return
        self.comeca(r)
    def comeca(self, r):
        if not self.g.comecar_renovacao(r): self.em(self.t + 1, lambda: self.comeca(r)); return
        if self.cen == "login_derruba":   # hipótese: entrar de novo com a conta encerra a mesma tela na outra sessão da MESMA conta
            for o in self.g.S.values():
                if o.nome != r.sessao and o.conta == self.g.S[r.sessao].conta: [self.cai(o.nome, m) for m in r.modulos]
        self.em(self.t + min(480, 60 * self.r.lognormvariate(math.log(3.8), .37)), lambda: self.termina(r))
    def termina(self, r):
        try: self.g.concluir_renovacao(r, r.modulos)
        except Recusa: pass
        self.renova(r.sessao); self.anda()
    def bloqueia(self):
        self.g.bloqueadas.add("c1")
        for s in self.g.S.values():
            if s.conta == "c1": [self.cai(s.nome, m) for m in MODULOS]
    def desbloqueia(self): self.g.liberar_conta("c1"); [self.renova(s) for s in self.g.S]
    def servidor(self, fora):
        for s in self.g.S.values():
            if s.servidor == "s1":
                self.g.servidor(s.nome, fora)
                if fora: [self.corta(s.nome, m) for m in MODULOS]
                else: [self.g.confirmar(s.nome, m, s.modulos[m].geracao) for m in MODULOS if s.modulos[m].valida]; self.renova(s.nome)
        self.anda()
    def rodar(self):
        while self.ev and self.ev[0][0] <= HORAS * H:
            pode = [[self.g._serve(s, m) for m in MODULOS] for s in self.g.S.values()]
            inteira = any(all(x) for x in pode) if not self.pm else all(any(x[i] for x in pode) for i in (0, 1))
            t, _, f = heapq.heappop(self.ev); self.sem += 0 if inteira else t - self.t; self.t = t; f()
        # quem ainda espera conta com o atraso que já tem
        return self.feitas + [self.t - c["em"] for x in self.fila for c in [x[2]]], self.sem / 60, self.descartes, sum(map(len, self.g.execucoes.values()))
def uma(a):
    arq, cen, q = a; R = [Dia(arq, cen, q, s).rodar() for s in range(6)]
    e = [x for r in R for x in r[0]]; k = len(R); return p95(e), sum(r[1] for r in R) / k, sum(r[3] for r in R) / k
def main(q=80):
    J = [(a, c, q) for a in ARQ for c in CENARIOS]
    with ProcessPoolExecutor(4) as ex: V = dict(zip(J, ex.map(uma, J)))
    n = lambda s: f"{s:.0f} s" if s < 120 else f"{s / 60:.0f} min"
    print(f"{q} consultas por hora, 10 h, 6 dias sorteados. Atraso P95 / minutos por dia sem consulta completa.\n")
    print("| Arquitetura | Dia normal | Dia instável | Conta principal bloqueada 1 h | Servidor principal fora 1 h | Se um login derruba a outra sessão da conta | Só a primeira sessão existe |\n|" + "---|" * 7)
    for a in ARQ: print(f"| {a} | " + " | ".join(f"{n(V[a, c, q][0])} / {V[a, c, q][1]:.0f} min" for c in CENARIOS) + " |")
    print("\nLogins automáticos por dia, dia normal / instável / se um login derruba a outra: " + "; ".join(f"{a.split('.')[0]} {V[a, 'normal', q][2]:.1f} / {V[a, 'ruim', q][2]:.1f} / {V[a, 'login_derruba', q][2]:.1f}".replace(".", ",") for a in ARQ))
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); main(*map(int, sys.argv[1:]))
