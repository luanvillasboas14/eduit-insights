"""Simulação offline de janeiro (26 dias de agenda, seg-sáb), configurações A a G. Só aritmética.

Base: as classes de evento de ``ops/auditoria-janeiro-20261226.md`` (seção 1), tiradas dos históricos
locais. Frequências e taxas de sucesso são ESTIMATIVAS [S]; só as perdas dos dias observados são fato.
Não lê produção nem importa código.

Configurações
  A  produção (9039eae + API #116 com repetição, abertura, técnica e prioridade)
  B  #125 (reconexão + confirmação lenta da Rede)
  C  B + classificação técnica (#126 API + #127 executor), as duas ligadas
  D  C + prazos C (#120/#121)
  E  D + extensão F (#122/#123)
  F  E + módulos independentes (#106)  -- benefício NÃO comprovado [H]
  G  melhor configuração justificável (ver ``melhor``)

Métricas por dia de agenda (médias): disponibilidade 08:30-22:30 por módulo; probabilidade de os dois
estarem prontos às 08:30; intervenções humanas; minutos indisponíveis; autenticações; tempo médio de
recuperação autônoma; risco de bloqueio que atravessa para o dia seguinte. Dois modos: sem pessoa
(autonomia) e com uma pessoa que resolve em ``RESPOSTA_HUMANA`` minutos [H].
"""
from __future__ import annotations

JANELA, DIAS = 840, 26
CONFIGS = "ABCDEFG"

P = {  # (favorável, central, desfavorável)
    "p_descon": (0.05, 0.10, 0.29),      # Desconectado/canvas oculto na abertura (22, 23, 25/12)
    "r_reconecta": (0.95, 0.80, 0.50),   # sucesso do Reconectar automático [I: 1/1 em 23/12, 0/2 em 14/11]
    "r_repete": (0.80, 0.60, 0.30),      # sucesso da repetição técnica no mesmo dia, depois de falhar [H]
    "s_lenta": (0.30, 0.50, 0.70),       # coleta lenta depois de reconexão (Financeiro cortado sem C)
    "p_vm": (0.00, 0.03, 0.10),          # VM longa na abertura [I: nenhum caso automático comprovado]
    "p_rede_lenta": (0.01, 0.03, 0.06),  # leitura da Rede > 20 s (rn-ec45a913)
    "p_estouro": (0.01, 0.03, 0.08),     # prazo total estourado sem desconexão
    "p_externa": (0.05, 0.10, 0.17),     # Office 365 em laço, SIAA fora, módulo vencido, recusa
    "p_nova": (0.02, 0.05, 0.10),        # falha visual ou exceção nova fora das classes acima
    "p_incerta": (0.005, 0.01, 0.02),    # autenticação incerta: bloqueia até uma pessoa (proteção)
    "f_coleta_acad": (0.5, 0.3, 0.1),    # fração das "novas" que são coleta do Acadêmico com o Financeiro bom [H]
    "r_r3": (0.6, 0.4, 0.2),             # R3 do #106 recupera essa coleta na mesma execução [H]
}
VM_CABE = {"A": 0.0, "B": 0.3, "C": 0.3, "D": 0.7, "E": 0.9, "F": 0.9}   # fração das VMs longas que cabem
DIA, MEIO = JANELA, 420     # perda sem pessoa: dia inteiro (abertura) / meio da janela (diurna)
REPETE = 15                 # espera de 5 min + ~7 min de execução + sonda
DIURNA = 10                 # ~1 queda comum por dia, recuperada pela renovação
ABERTURA_FRACAO = 0.5       # parte das externas/novas que acontece na abertura (antes das 08:30) [H]
RESPOSTA_HUMANA = 60        # minutos até uma pessoa resolver, no modo assistido [H]


def dia(cfg: str, v: dict, humano: bool = False) -> dict:
    """Valores esperados de um dia de agenda."""
    base = "E" if cfg == "G" else cfg   # G = E (ver ``melhor``)
    perda_d = min(RESPOSTA_HUMANA, DIA) if humano else DIA
    perda_m = min(RESPOSTA_HUMANA, MEIO) if humano else MEIO
    a = f = DIURNA
    pessoa = 0.0
    auth = 1.0 + 1.0           # abertura + ~1 renovação diurna
    prox = v["p_incerta"]      # risco de atravessar o dia
    nao_pronto = 0.0
    rec = []                   # (probabilidade, minutos) das recuperações autônomas
    pd, r, s, rr = v["p_descon"], v["r_reconecta"], v["s_lenta"], v["r_repete"]
    # 1. Desconectado na abertura.
    if base == "A":
        a += pd * perda_d; f += pd * perda_d; pessoa += pd; nao_pronto += pd
    else:
        falha = pd * (1 - r)
        if base == "B":
            # login_falhou com credencial local: autenticação em aberto, nega também o dia seguinte.
            a += falha * perda_d * (1 if humano else 2); f += falha * perda_d * (1 if humano else 2)
            pessoa += falha; nao_pronto += falha; prox += 0 if humano else falha
        else:
            # Classificação técnica: uma repetição no mesmo dia; se falhar, o dia seguinte é reavaliado.
            auth += falha
            ok = falha * rr
            rec.append((ok, REPETE)); a += ok * REPETE; f += ok * REPETE
            ruim = falha * (1 - rr)
            a += ruim * perda_d; f += ruim * perda_d; pessoa += ruim; nao_pronto += ruim
        if base == "B" or base == "C":
            f += pd * r * s * perda_d; pessoa += pd * r * s; nao_pronto += pd * r * s
    # 2. VM longa.
    pv = v["p_vm"] * (1 - VM_CABE[base])
    a += pv * perda_d; f += pv * perda_d; pessoa += pv; nao_pronto += pv
    # 3. Rede lenta: em A a repetição técnica recupera (15 min); de B em diante a 2a leitura evita.
    if base == "A":
        x = v["p_rede_lenta"] / 2
        a += x * REPETE; f += x * REPETE; auth += v["p_rede_lenta"]; rec.append((v["p_rede_lenta"], REPETE))
    # 4. Estouro do prazo total: sem C, o Financeiro fica para trás.
    pe = v["p_estouro"] * (1.1 if base in ("B", "C") else 1.0)
    if base in ("A", "B", "C"):
        f += pe * perda_m; pessoa += pe
    # 5. Externas e novas: esperam uma pessoa em todas.
    pn = v["p_nova"]
    if base == "F":
        salvo = pn * v["f_coleta_acad"] * v["r_r3"]   # R3 recupera na mesma execução [H]
        pn -= salvo; rec.append((salvo, 5))
    ext = v["p_externa"] + pn
    a += ext * perda_m; f += ext * perda_m; pessoa += ext
    nao_pronto += ext * ABERTURA_FRACAO
    prox_ = prox
    tm = sum(p * m for p, m in rec) / sum(p for p, _ in rec) if sum(p for p, _ in rec) else 0.0
    return {"disp_a": 100 * (1 - min(a, JANELA) / JANELA), "disp_f": 100 * (1 - min(f, JANELA) / JANELA),
            "pronto_0830": 100 * max(0.0, 1 - nao_pronto), "pessoa": pessoa, "min_indisp": (a + f) / 2,
            "auth": auth, "rec_min": tm, "prox": 100 * prox_}


def cenario(i: int) -> dict:
    return {k: t[i] for k, t in P.items()}


def melhor(v: dict) -> str:
    """G: a configuração de maior disponibilidade sem depender de hipótese não medida (#106 fora)."""
    return max("ABCDE", key=lambda c: (round(dia(c, v)["disp_f"] + dia(c, v)["disp_a"], 1), -"ABCDE".index(c)))


def tabela(humano: bool) -> None:
    titulo = "assistido (pessoa resolve em %d min) [H]" % RESPOSTA_HUMANA if humano else "sem pessoa (autonomia)"
    print(f"\n### Modo {titulo}\n")
    print("| Cenário | Cfg | Disp. Acad. % | Disp. Fin. % | Pronto 08:30 % | Intervenções/mês | Min. indisp./dia"
          " | Autenticações/mês | Recup. autônoma (min) | Bloqueio p/ dia seguinte % |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for i, nome in enumerate(("favorável", "central", "desfavorável")):
        v = cenario(i)
        for c in CONFIGS:
            d = dia(c, v, humano)
            print(f"| {nome} | {c}{' (=' + melhor(v) + ')' if c == 'G' else ''} | {d['disp_a']:.1f} | {d['disp_f']:.1f} "
                  f"| {d['pronto_0830']:.1f} | {d['pessoa'] * DIAS:.1f} | {d['min_indisp']:.0f} | {d['auth'] * DIAS:.0f} "
                  f"| {d['rec_min']:.0f} | {d['prox']:.1f} |")


def metas() -> None:
    v = cenario(1)
    print("\n### O que falta para 95 / 98 / 99 % (central, G, média dos dois módulos)\n")
    for humano in (False, True):
        d = dia("G", v, humano)
        perda = d["min_indisp"]
        print(f"- {'assistido' if humano else 'sem pessoa'}: perda {perda:.0f} min/dia ({100 - 100 * perda / JANELA:.1f} %).", end="")
        for alvo in (95, 98, 99):
            teto = (1 - alvo / 100) * JANELA
            print(f" {alvo} %: teto {teto:.0f} min, faltam {max(0, perda - teto):.0f};", end="")
        print()
    ext = (v["p_externa"] + v["p_nova"]) * MEIO
    print(f"- Só externas + novas, sem pessoa: {ext:.0f} min/dia -> teto de {100 - 100 * (ext + DIURNA) / JANELA:.1f} % "
          "mesmo com todo o resto perfeito.")


if __name__ == "__main__":
    print("Simulação de janeiro A-G (estimativas; ver o cabeçalho e o relatório)")
    tabela(False)
    tabela(True)
    metas()
