"""Simulação HIPOTÉTICA v2 (revisão de 16-17/12/2026; não é previsão).

Mudanças em relação à v1 (revisão independente das premissas):
  * P_REUSO fixo (2/19) removido. As 19 execuções que reaproveitaram o portal foram reclassificadas
    por módulo e por versão: 5 publicaram; 7 pararam por defeitos de interface ou cópia JÁ
    CORRIGIDOS depois (#54, #56, #60, #68, #86); 1 teve sessão expirada comprovada (probe 302,
    rn-943c004f); 6 são indeterminadas (pararam antes do probe sem sinal conclusivo). Excluídas as
    corrigidas, a chance de o módulo estar VIVO no reaproveitamento fica entre 5/12 (todas as
    indeterminadas expiradas) e 11/12 (nenhuma) -> parâmetro q_vivo em {0.42, 0.67, 0.92}.
  * Módulo vivo no reaproveitamento: coleta com a mesma taxa sqrt(p) do login completo (falha =
    interface). Módulo expirado: 30% chega ao probe (302, repete 1x) e 70% para na interface
    antes do probe (indeterminada -> bloqueia), proporção 1:6 observada (arredondada para cima).
  * Estratégias de reautenticação: "cego" (hoje), "seletiva" (N0 reentrada sem credencial; se o
    probe der 302 -> N1 login completo na MESMA execução, uma vez; se parar indeterminado com o
    módulo pedido por 302, a próxima tentativa do episódio vai direto ao N1) e "sempre" (toda
    execução começa encerrando o portal e autenticando). Nenhum limite muda: o N1 acontece dentro
    da execução já atribuída e conta como autenticação efetiva.

---- descrição da v1 (premissas comuns) ----

Cenários de política (nenhum altera limites em produção):
  A  política atual implantada: 3 execuções automáticas por episódio, compartilhadas;
  B  A com saldo independente por módulo (3 desde o último sucesso do módulo), sem outros tetos;
  C  #83 completo: saldo por módulo + teto de falhas de login (3) e de interface (3) por episódio +
     bloqueio "sem_progresso" (mesma tela sem credencial) com 1 recuperação após 60 min +
     teto global de 6 execuções automáticas atribuídas em 24 h (devolvidas se nenhuma credencial saiu);
  D  C sem o teto global de 24 h (isola o efeito do teto).
Comum a todos (proteções existentes): episódio único por login compartilhado, esperas de 5 e 15 min
entre execuções do episódio, falha de login com credencial enviada bloqueia, coleta 302 repete
1 vez por episódio, falha de interface sem credencial repete dentro do saldo, só na agenda.

Modelo (premissas explícitas, todas hipotéticas salvo onde indicado):
  * durações de sessão por módulo sorteadas das durações observadas (publicação -> primeiro 302),
    histórico de 03/12 a 16/12/2026: Acadêmico 16 valores, Financeiro 5 valores [fato];
  * detecção da expiração no próximo ping (0-8 min) e só com a agenda aberta;
  * uma execução renova todos os módulos pendentes elegíveis com um login compartilhado (5 min);
  * portal remoto continua autenticado por U(90, 360) min depois de um login completo [hipótese];
    nesse intervalo o executor REAPROVEITA a sessão (sem credencial) e cada módulo só é recuperado
    com 2/19 de chance (automáticas sem credencial que publicaram, 30/11-15/12) [fato histórico];
  * com login completo: etapa compartilhada ok com sqrt(p); falha metade antes da credencial
    (interface, repetível) e metade depois (autenticação, bloqueia); coleta de cada módulo ok com
    sqrt(p); falha de coleta 30% 302 (repete 1x) e 70% bloqueio;
  * humano: "Renovar agora" dos módulos bloqueados ou presos sem automática, H horas de agenda
    depois; mesma mecânica da execução; não conta nos saldos automáticos; sem Liberar.
Cenários de falha: "independente"; "correlacionada" (dias com 30% de chance de uma janela de 2 h
em que toda execução falha na mesma tela antes da credencial); "persistente" (coleta do Financeiro
com 1/5 de sucesso, o observado desde o #82, independentemente de p).
"""
import math, random, statistics, sys

DUR = {
    "academico": [1468.3, 241.7, 41.8, 11.4, 56.7, 304.7, 756.2, 208.2, 246.1, 97.1, 2652.9, 34.0, 15.0,
                  166.0, 45.9, 167.8],
    "financeiro": [1710.1, 443.8, 1212.8, 840.1, 53.3],
}
MODS = ("academico", "financeiro")
DIAS = 28
AG_INI, AG_FIM = 7 * 60 + 30, 23 * 60 + 51
EXEC_MIN = 5
PROBE_SE_EXPIRADO = 0.3


def na_agenda(t):
    d, m = divmod(t, 1440)
    return d % 7 <= 5 and AG_INI <= m <= AG_FIM


class Sim:
    def __init__(self, pol, p, falha, humano_h, seed, estrategia="cego", q_vivo=0.67):
        self.pol, self.falha, self.h, self.est, self.qv = pol, falha, humano_h, estrategia, q_vivo

        self.r = random.Random(seed)
        self.pl = self.pc = math.sqrt(p)
        self.T = DIAS * 1440
        # janelas de falha correlacionada (mesma tela, antes da credencial)
        self.janelas = []
        if falha == "correlacionada":
            for d in range(DIAS):
                if d % 7 <= 5 and self.r.random() < 0.3:
                    ini = d * 1440 + self.r.randint(AG_INI, AG_FIM - 120)
                    self.janelas.append((ini, ini + 120))
        self.st = {m: "ok" for m in MODS}
        self.valido = {m: AG_INI + self.r.choice(DUR[m]) for m in MODS}
        self.detecta = {m: None for m in MODS}
        self.mod_exec = {m: 0 for m in MODS}
        self.motivo = {m: None for m in MODS}
        self.sp = {m: dict(tela=None, em=None, rec=0) for m in MODS}
        self.ep = None
        self.portal_ate = -1
        self.glob = []                     # C: atribuições automáticas na janela de 24 h
        self.prox = 0
        self.humano_em = None
        self.c = dict(n1=0, atribuidas=0, auth_auto=0, auth_manual=0, sem_cred=0, reuso=0, intervencoes=0,
                      bloqueios=0, ag={m: 0 for m in MODS}, ok={m: 0 for m in MODS})
        self.auths, self.atrib = [], []

    def coleta_ok(self, m):
        pc = 0.2 if (self.falha == "persistente" and m == "financeiro") else self.pc
        return self.r.random() < pc

    def novo_ep(self, t):
        self.ep = dict(exec=0, c302=0, falhas_login=0, falhas_interface=0)
        for m in MODS:
            self.sp[m] = dict(tela=None, em=None, rec=0)

    def bloquear(self, m, motivo, t):
        if self.st[m] != "bloqueado":
            self.c["bloqueios"] += 1
        self.st[m], self.motivo[m] = "bloqueado", motivo
        if motivo == "sem_progresso":
            self.sp[m]["em"] = t

    def executar(self, t, alvos, manual):
        """Devolve True se alguma credencial saiu."""
        r = self.r
        em_janela = any(a <= t < b for a, b in self.janelas)
        if em_janela:
            etapa = "interface"
        elif self.est != "sempre" and t < self.portal_ate:
            etapa = "reuso"
        else:
            etapa = "login"
        cred = False
        if etapa == "reuso":
            self.c["reuso"] += 1
            # Sessão do módulo no portal reaproveitado: viva com q_vivo (o pedido nasceu de um 302).
            vivo = {m: r.random() < self.qv for m in alvos}
            chega_probe = {m: r.random() < PROBE_SE_EXPIRADO for m in alvos}
            col_n0 = {m: self.coleta_ok(m) for m in alvos}
            if self.est == "seletiva":
                # N0 sem credencial. Gatilho do N1 (uma vez, na mesma execução): probe 302, ou parada
                # antes do probe que não prova sessão viva (metade das falhas de interface com sessão
                # viva também é indistinguível). Módulo publicado no N0 não é refeito.
                gatilho, pendentes = False, []
                for m in alvos:
                    if not vivo[m]:
                        gatilho = True; pendentes.append(m)
                    elif not col_n0[m]:
                        if r.random() < 0.5:
                            gatilho = True
                        pendentes.append(m)
                for m in alvos:
                    if vivo[m] and col_n0[m]:
                        self.st[m] = "ok"; self.valido[m] = t + EXEC_MIN + r.choice(DUR[m]); self.mod_exec[m] = 0
                        self.motivo[m] = None
                if gatilho:
                    self.c["n1"] += 1
                    etapa = "login"
                    alvos = pendentes
                else:
                    vivo = {m: True for m in alvos}
                    alvos = pendentes
        if etapa == "login":
            if r.random() < self.pl:
                cred = True
                self.portal_ate = t + r.uniform(90, 360)
            elif r.random() < 0.5:
                etapa = "interface"
            else:
                cred = True
                etapa = "auth_falhou"
        if not cred:
            self.c["sem_cred"] += 1
        if cred:
            self.c["auth_manual" if manual else "auth_auto"] += 1
            self.auths.append(t)
        c302_usado = False
        for m in alvos:
            if etapa == "interface":
                # mesma tela, sem credencial: repetível; C/D contam no teto e detectam "sem progresso"
                if self.pol in ("C", "D") and not manual:
                    if self.sp[m]["tela"] == "x":
                        self.bloquear(m, "sem_progresso", t)
                        continue
                    self.sp[m]["tela"] = "x"
                if manual:
                    self.bloquear(m, "falha_execucao", t)
                else:
                    self.st[m] = "pendente"
                continue
            if self.pol in ("C", "D"):
                self.sp[m]["tela"] = None
            if etapa == "auth_falhou":
                self.bloquear(m, "falha_login", t)
                continue
            if etapa == "reuso" and not vivo[m]:
                if chega_probe[m]:
                    ok, e302 = False, True
                else:
                    # parada de interface indeterminada antes do probe: bloqueia (como hoje)
                    self.bloquear(m, "falha_execucao", t)
                    continue
            elif etapa == "reuso":
                ok = col_n0[m]
                e302 = None
            else:
                ok = self.coleta_ok(m)
                e302 = None
            if ok:
                self.st[m] = "ok"
                self.valido[m] = t + EXEC_MIN + r.choice(DUR[m])
                self.mod_exec[m] = 0
                self.motivo[m] = None
                continue
            if e302 is None:
                e302 = r.random() < 0.3
            if e302 and not manual and self.ep is not None and (self.ep["c302"] < 1 or c302_usado):
                if not c302_usado:
                    self.ep["c302"] += 1
                    c302_usado = True
                self.st[m] = "pendente"
            else:
                self.bloquear(m, "falha_execucao", t)
        if self.ep is not None and not manual and self.pol in ("C", "D"):
            if etapa == "auth_falhou":
                self.ep["falhas_login"] += 1
            elif etapa == "interface":
                self.ep["falhas_interface"] += 1
        return cred

    def elegiveis(self, t):
        pend = [m for m in MODS if self.st[m] == "pendente"]
        if not pend or self.ep is None:
            return []
        if self.pol == "A":
            return pend if self.ep["exec"] < 3 else []
        pend = [m for m in pend if self.mod_exec[m] < 3]
        if self.pol in ("C", "D"):
            if self.ep["falhas_login"] >= 3 or self.ep["falhas_interface"] >= 3:
                return []
            if self.pol == "C":
                self.glob = [x for x in self.glob if t - x < 1440]
                if len(self.glob) >= 6:
                    return []
        return pend

    def rodar(self):
        exec_fim = None
        alvos = manual = None
        for t in range(AG_INI, self.T):
            ag = na_agenda(t)
            for m in MODS:
                if self.st[m] == "ok" and t >= self.valido[m]:
                    self.st[m] = "expirado"
                    self.detecta[m] = t + self.r.uniform(0, 8)
                if self.st[m] == "expirado" and ag and t >= self.detecta[m]:
                    self.st[m] = "pendente"
                    if self.ep is None:
                        self.novo_ep(t)
                if ag:
                    self.c["ag"][m] += 1
                    self.c["ok"][m] += self.st[m] == "ok"
            if exec_fim is not None:
                if t < exec_fim:
                    continue
                cred = self.executar(t, alvos, manual)
                if self.pol == "C" and not manual and not cred and self.glob:
                    self.glob.pop()          # devolve a atribuição sem credencial
                if not manual and self.ep is not None:
                    self.prox = t + (5 if self.ep["exec"] <= 1 else 15)
                exec_fim = None
            if self.ep is not None and all(self.st[m] == "ok" for m in MODS):
                self.ep = None
            if not ag:
                continue
            # recuperação única do "sem progresso" (C/D)
            for m in MODS:
                sp = self.sp[m]
                if (self.st[m] == "bloqueado" and self.motivo[m] == "sem_progresso" and sp["rec"] < 1
                        and t - sp["em"] >= 60):
                    sp["rec"] += 1
                    sp["tela"] = "x"
                    self.st[m], self.motivo[m] = "pendente", None
            if t >= self.prox:
                el = self.elegiveis(t)
                if el:
                    self.c["atribuidas"] += 1
                    self.atrib.append(t)
                    self.ep["exec"] += 1
                    for m in el:
                        self.mod_exec[m] += 1
                    if self.pol == "C":
                        self.glob.append(t)
                    exec_fim, alvos, manual = t + EXEC_MIN, el, False
                    continue
            presos = [m for m in MODS if self.st[m] == "bloqueado" or
                      (self.st[m] == "pendente" and t >= self.prox and not self.elegiveis(t))]
            if presos and self.humano_em is None:
                self.humano_em = t + self.h * 60
            if not presos:
                self.humano_em = None
            if self.humano_em is not None and t >= self.humano_em and presos:
                self.c["intervencoes"] += 1
                self.humano_em = None
                exec_fim, alvos, manual = t + EXEC_MIN, presos, True
        return self


def pico(ts):
    best = 0
    j = 0
    for i in range(len(ts)):
        while ts[i] - ts[j] >= 1440:
            j += 1
        best = max(best, i - j + 1)
    return best


def medir(pol, p, falha, h, n, estrategia="cego", q_vivo=0.67):
    rs = [Sim(pol, p, falha, h, s, estrategia, q_vivo).rodar() for s in range(n)]
    sem = DIAS / 7
    m = lambda f: statistics.mean(f(x) for x in rs)
    return dict(
        disp_a=m(lambda x: x.c["ok"]["academico"] / x.c["ag"]["academico"]) * 100,
        disp_f=m(lambda x: x.c["ok"]["financeiro"] / x.c["ag"]["financeiro"]) * 100,
        ind_a=m(lambda x: (x.c["ag"]["academico"] - x.c["ok"]["academico"]) / 60 / sem),
        ind_f=m(lambda x: (x.c["ag"]["financeiro"] - x.c["ok"]["financeiro"]) / 60 / sem),
        **{k: m(lambda x, k=k: x.c[k] / sem) for k in
           ("n1", "atribuidas", "auth_auto", "auth_manual", "sem_cred", "reuso", "intervencoes", "bloqueios")},
        pico_auth=max(pico(x.auths) for x in rs), pico_atrib=max(pico(x.atrib) for x in rs))


CAB = ("| p | política | disp. A | disp. F | indisp. A h/sem | indisp. F h/sem | atribuídas/sem | auth auto/sem "
       "| auth manual/sem | sem credencial/sem | reaproveitamento/sem | intervenções/sem | bloqueios/sem "
       "| pico auth 24 h | pico atribuídas 24 h | N1 na execução/sem |")


def linha(p, pol, r):
    return (f"| {int(p*100)}% | {pol} | {r['disp_a']:.1f}% | {r['disp_f']:.1f}% | {r['ind_a']:.1f} | {r['ind_f']:.1f} "
            f"| {r['atribuidas']:.1f} | {r['auth_auto']:.1f} | {r['auth_manual']:.1f} | {r['sem_cred']:.1f} "
            f"| {r['reuso']:.1f} | {r['intervencoes']:.1f} | {r['bloqueios']:.1f} | {r['pico_auth']} | {r['pico_atrib']} | {r['n1']:.1f} |")


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    h = 2
    for qv in (0.42, 0.67, 0.92):
        print(f"\n### q_vivo = {qv} (falha independente) — humano em {h} h, {n} repetições de {DIAS} dias\n")
        print(CAB)
        print("|" + "---|" * 16)
        for p in (0.5, 0.7, 0.85, 0.95):
            for est in ("cego", "seletiva", "sempre"):
                for pol in ("A", "C"):
                    print(linha(p, f"{pol} {est}", medir(pol, p, "independente", h, n, est, qv)), flush=True)
    for falha in ("correlacionada", "persistente"):
        print(f"\n### Falha {falha}, q_vivo = 0.67 — humano em {h} h\n")
        print(CAB)
        print("|" + "---|" * 16)
        for p in (0.7, 0.95):
            for est in ("cego", "seletiva", "sempre"):
                for pol in ("A", "C"):
                    print(linha(p, f"{pol} {est}", medir(pol, p, falha, h, n, est, 0.67)), flush=True)
