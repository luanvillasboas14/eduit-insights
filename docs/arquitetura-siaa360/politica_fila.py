"""Protótipo da política de fila P0 a P4. Funções puras, sem banco e sem rede; o simulador e os testes usam estas mesmas funções.

Uma "via" é o que pode atender uma operação por vez: (sessão, módulo). Na mesma sessão, dois pedidos nunca dividem um módulo.
Pedido: {"id", "classe" 0..4, "criada", "modulo", "sessao" (None = qualquer), "chave", "naoantes"}. Em execução: idem, com "sessao".

Regras, na ordem:
1. P0 (renovação e manutenção) fecha a sessão dela: nada novo começa ali; quem está no meio termina.
2. Lotes (P3 e P4) só entram se sobrar via livre para o atendimento (``reserva``). Com uma via só, entram quando ninguém de P1 espera.
3. Entre classes, a menor primeiro. Dentro da classe, quem chegou antes.
4. Socorro: P2 a P4 paradas há mais de ``socorro_s`` ganham uma vez a cada ``cota_s``, em rodízio entre as classes. É a única
   exceção à regra 3. A cota é do sistema, não de cada pedido, e respeita a reserva. Garante que cada classe ande, não um prazo.
5. Limite de operações por minuto por sessão, com uma parte guardada para P0 e P1.
"""
from dataclasses import dataclass

P0, P1, P2, P3, P4 = range(5)

@dataclass(frozen=True)
class Config:
    sessoes: tuple = ("principal",)
    por_modulo: bool = False      # False: a sessão inteira é uma via. True: Acadêmico e Financeiro são vias separadas
    reserva: int = 1              # vias de cada módulo que os lotes não ocupam (só vale com 2 ou mais)
    socorro_s: float = 120.0
    cota_s: float = 60.0
    teto_min: int = 0             # operações por minuto por sessão; 0 = sem teto
    fatia_lote: float = 0.7       # P2 a P4 só usam esta parte do teto
    pausar_lotes: bool = False

def choca(cfg, a, b):
    """Dois pedidos que não podem andar juntos. "*" usa os dois módulos."""
    return a["sessao"] == b["sessao"] and (not cfg.por_modulo or a["modulo"] == b["modulo"] or "*" in (a["modulo"], b["modulo"]))

def escolher(espera, executando, agora, cfg, *, socorros=None, inicios=(), fora=()):
    """(pedido, sessão, foi_socorro) que deve começar agora, ou None. ``inicios``: [(instante, sessão)]. ``fora``: sessões caídas.
    ``socorros``: {classe: instante do último}. P0 precisa dizer a sessão."""
    socorros = socorros or {}
    prontos = sorted((p for p in espera if p.get("naoantes", 0) <= agora), key=lambda p: (p["classe"], p["criada"], p["id"]))
    if any(p["classe"] == P0 and p["sessao"] not in cfg.sessoes for p in prontos): raise ValueError("P0 sem sessao valida")
    fechadas = {x["sessao"] for x in [*prontos, *executando] if x["classe"] == P0}
    boas = [s for s in cfg.sessoes if s not in fora]
    carga = lambda s: sum(x["sessao"] == s for x in [*executando, *espera])
    livre = lambda s, m: not any(choca(cfg, {"sessao": s, "modulo": m}, x) for x in executando)

    def vaga(p):
        if p["classe"] == P0: return p["sessao"] if not any(x["sessao"] == p["sessao"] for x in executando) else None
        for s in ([p["sessao"]] if p["sessao"] else sorted(boas, key=carga)):  # a menos carregada, contando os passos que já são dela
            if s not in boas or s in fechadas or not livre(s, p["modulo"]): continue
            if cfg.teto_min and sum(1 for t, z in inicios if z == s and agora - t < 60) >= cfg.teto_min * (1 if p["classe"] == P1 else cfg.fatia_lote): continue
            return s
        return None

    abertas = [s for s in boas if s not in fechadas]
    if agora - max(socorros.values(), default=-1e9) >= cfg.cota_s and not cfg.pausar_lotes:
        velhos = [p for p in prontos if p["classe"] >= P2 and agora - p["criada"] >= cfg.socorro_s]
        for p in sorted(velhos, key=lambda p: (socorros.get(p["classe"], -1e9), p["classe"], p["criada"], p["id"])):
            lotes = sum(1 for x in executando if x["classe"] >= P3)
            if p["classe"] >= P3 and len(abertas) > 1 and lotes >= len(abertas) - cfg.reserva: continue
            s = vaga(p)
            if s: return p, s, True
    p1 = {q["modulo"] for q in prontos if q["classe"] == P1}
    for p in prontos:
        if p["classe"] >= P3:
            if cfg.pausar_lotes: continue
            if len(abertas) > 1 and sum(livre(s, p["modulo"]) for s in abertas) <= cfg.reserva: continue
            if p1 and (not cfg.por_modulo or p["modulo"] == "*" or {p["modulo"], "*"} & p1): continue
        s = vaga(p)
        if s: return p, s, False
    return None

def aproveitar(pedido, vivos, prontos, agora, validade):
    """Consulta igual já em andamento ou recente. A chave leva finalidade, pessoa, matrícula, perfil e seções; nunca só o CPF.

    ``prontos``: [{"chave", "fim", "completa"}]. ``validade``: segundos por finalidade; 0 = sempre ler de novo.
    """
    if pedido.get("novo"): return None
    for x in vivos:
        if x["chave"] == pedido["chave"]: return "andamento", x
    bons = [x for x in prontos if x["chave"] == pedido["chave"] and x["completa"] and agora - x["fim"] <= validade.get(pedido["finalidade"], 0)]
    return ("pronto", max(bons, key=lambda x: x["fim"])) if bons else None

def promover(pedido, classe):
    """Quem chega depois com prioridade maior puxa a leitura que já esperava. Nunca rebaixa."""
    return {**pedido, "classe": min(pedido["classe"], classe)}

def retomar_lote(itens, agora):
    """Depois de um reinício: feitos ficam, os que estavam em execução sem sinal voltam à espera, no máximo 3 vezes."""
    o = []
    for x in itens:
        if x["estado"] == "executando" and x["aluga_ate"] < agora:
            x = {**x, "estado": "falhou" if x["tentativas"] >= 3 else "aguardando"}
        o.append(x)
    return o
