"""F6 — Orçamento de indisponibilidade por meta, decomposição por episódio e simulação de melhorias.

uso: python orcamento_indisponibilidade.py > F6-resultado.md
HIPOTÉTICO onde indicado. Os parâmetros medidos vêm de F3/F4 (registros existentes); os não medidos
(probabilidade de sucesso automático, tempo de resposta humana) variam em faixas, sem presumir que as
estratégias propostas funcionem sempre.
"""
import math
import random
import statistics

AGENDA_MIN_SEMANA = 6 * ((23 * 60 + 51) - (7 * 60 + 30))  # seg–sáb 07:30–23:51 = 5886 min
DIAS_AGENDA_OBS = 22  # dias de agenda de 21/11 a 16/12 inclusive (seg–sáb)
QUEDAS = {"academico": 36, "financeiro": 17}  # F4 (disponível -> expirada, só na agenda)
INDISP_EXTERNA = {"academico": 8, "financeiro": 1}  # 5xx/0 (F4)
METAS = (0.95, 0.97, 0.98, 0.99, 0.995)
rnd = random.Random(20261217)


def residual_ping(a=5, b=8):
    """Atraso médio da detecção: tempo residual até o próximo ping, intervalo ~ U(a, b) min."""
    m = (a + b) / 2
    e2 = (a * a + a * b + b * b) / 3
    return e2 / (2 * m)


# Componentes de um episódio (min). Medidos: detecção (agenda 5–8 min), partida (sondagem 30 s),
# execução (F3: etapas reais de UM módulo; login curto ou completo), publicação/validação (consulta + probe).
COMP_OK = {
    "deteccao": residual_ping(),
    "espera_politica": 0.0,          # 1ª execução sai na sondagem seguinte (contrato)
    "partida": 0.25 + 0.1,           # sondagem 30 s (média 15 s) + início do navegador
    "autenticacao": 0.1,             # sessão válida (N0) — completo: 1.4
    "coleta": (8.4 + 19.4 + 30.9 + 4.2 + 16.7 + 16.4 + 12.6) / 60,  # início+limpeza+um módulo (F3, medianas)
    "publicacao_validacao": (2.3 + 1.0) / 60,
}
AUTH_COMPLETA = 85 / 60
ESPERAS_REPETICAO = (5, 15)  # min, depois da 1ª e da 2ª execução (política atual: 3 por episódio)


def episodio(p_ok, humano_min, rho, intervalo=(5, 8), auth_completa_frac=0.5, coleta_fator=1.0):
    """Duração esperada de um episódio (min) e decomposição. rho: correlação das falhas no mesmo episódio
    (0 = tentativas independentes; 1 = se a 1ª falha, todas falham)."""
    det = residual_ping(*intervalo)
    exec_ok = (COMP_OK["partida"] + COMP_OK["autenticacao"] + auth_completa_frac * AUTH_COMPLETA
               + COMP_OK["coleta"] * coleta_fator + COMP_OK["publicacao_validacao"])
    exec_falha = exec_ok  # uma tentativa que falha consome ~ o mesmo tempo
    # probabilidade de sucesso na 2ª/3ª, dado falha anterior
    p2 = p_ok * (1 - rho)
    probs = [p_ok, (1 - p_ok) * p2, (1 - p_ok) * (1 - p2) * p2]
    falha_total = 1 - sum(probs)
    dur = {"deteccao": det, "execucao": 0.0, "espera_politica": 0.0, "humano": 0.0}
    acum_exec, acum_espera = 0.0, 0.0
    for k, pk in enumerate(probs):
        acum_exec += exec_falha if k else exec_ok
        dur["execucao"] += pk * acum_exec
        dur["espera_politica"] += pk * acum_espera
        if k < 2:
            acum_espera += ESPERAS_REPETICAO[k]
    # três falhas: bloqueio até a pessoa (na agenda) + uma execução assistida
    dur["execucao"] += falha_total * (3 * exec_falha + exec_ok)
    dur["espera_politica"] += falha_total * sum(ESPERAS_REPETICAO)
    dur["humano"] += falha_total * humano_min
    return dur, falha_total


def disponibilidade(lmb_semana, dur, externa_min_semana):
    perda = lmb_semana * sum(dur.values()) + externa_min_semana
    return 1 - perda / AGENDA_MIN_SEMANA, perda


def lambda_semana(m, amostra=False):
    k = QUEDAS[m]
    if amostra:  # posterior Gamma(k+1/2, dias) (Jeffreys) para a taxa diária
        k = rnd.gammavariate(k + 0.5, 1.0)
    return k / DIAS_AGENDA_OBS * 6


def externa(m):
    return INDISP_EXTERNA[m] / DIAS_AGENDA_OBS * 6 * residual_ping()


print("# F6 — Orçamento de indisponibilidade (agenda real: seg–sáb 07:30–23:51, 98,1 h/semana)\n")
print("## Orçamento por meta\n\n| meta | min/semana | min por dia de agenda | por queda do Acadêmico (~%.1f/sem) | por queda do Financeiro (~%.1f/sem) |"
      % (lambda_semana("academico"), lambda_semana("financeiro")))
print("|---|---|---|---|---|")
for a in METAS:
    b = (1 - a) * AGENDA_MIN_SEMANA
    print(f"| {a:.1%} | {b:.0f} | {b/6:.1f} | {b/lambda_semana('academico'):.1f} min | {b/lambda_semana('financeiro'):.1f} min |")

print("\n## Decomposição de um episódio (min, esperado)\n")
print("| cenário | detecção | execução (partida+autenticação+coleta+publicação) | espera da política | humano | total | sem recuperação automática |")
print("|---|---|---|---|---|---|---|")
CEN = {
    "histórico (2/19 publicaram; humano 120 min)": dict(p_ok=0.11, humano_min=120, rho=0.7),
    "#93 + #86, sem seletiva (p=0,5; humano 120)": dict(p_ok=0.5, humano_min=120, rho=0.5),
    "#93 + seletiva #92 (p=0,8; humano 60)": dict(p_ok=0.8, humano_min=60, rho=0.5),
    "otimista (p=0,95; humano 30)": dict(p_ok=0.95, humano_min=30, rho=0.3),
    "teto: tudo automático (p=1)": dict(p_ok=1.0, humano_min=0, rho=0),
}
for nome, kw in CEN.items():
    d, f = episodio(**kw)
    print(f"| {nome} | {d['deteccao']:.1f} | {d['execucao']:.1f} | {d['espera_politica']:.1f} | {d['humano']:.1f} | {sum(d.values()):.1f} | {f:.1%} |")

print("\n## Disponibilidade esperada por módulo (IC90% pela incerteza da taxa de quedas)\n")
print("| cenário | Acadêmico | IC90% | Financeiro | IC90% |\n|---|---|---|---|---|")
for nome, kw in CEN.items():
    d, _ = episodio(**kw)
    cel = []
    for m in ("academico", "financeiro"):
        a, _p = disponibilidade(lambda_semana(m), d, externa(m))
        xs = sorted(disponibilidade(lambda_semana(m, True), d, externa(m))[0] for _ in range(4000))
        cel += [f"{a:.2%}", f"{xs[200]:.2%}–{xs[3800]:.2%}"]
    print(f"| {nome} | " + " | ".join(cel) + " |")

print("\n## Melhorias isoladas e combinadas (Acadêmico, a partir de '#93 + #86, sem seletiva')\n")
base = dict(p_ok=0.5, humano_min=120, rho=0.5)
MELH = {
    "nenhuma": {},
    "M1 sucesso automático 0,8 (seletiva #92 + #93)": dict(p_ok=0.8),
    "M2 sucesso automático 0,95": dict(p_ok=0.95),
    "M3 resposta humana 30 min (alerta + re-semear em 1 passo)": dict(humano_min=30),
    "M4 detecção: ping 2–3 min (HIPOTÉTICO; mudaria a agenda — não autorizado)": dict(intervalo=(2, 3)),
    "M5 coleta 20% mais curta (menu/limpeza)": dict(coleta_fator=0.8),
    "M6 falhas menos correlacionadas (rho 0,2: 2ª tentativa por outro caminho)": dict(rho=0.2),
    "M1+M3": dict(p_ok=0.8, humano_min=30),
    "M1+M3+M6": dict(p_ok=0.8, humano_min=30, rho=0.2),
    "M2+M3+M6": dict(p_ok=0.95, humano_min=30, rho=0.2),
    "M2+M3+M6+M5": dict(p_ok=0.95, humano_min=30, rho=0.2, coleta_fator=0.8),
    "M2+M3+M6+M5+M4": dict(p_ok=0.95, humano_min=30, rho=0.2, coleta_fator=0.8, intervalo=(2, 3)),
    "M2+M3+M6+M5+M4, metade das quedas (HIPOTÉTICO: sessão institucional mais longa)": dict(p_ok=0.95, humano_min=30, rho=0.2, coleta_fator=0.8, intervalo=(2, 3), _lmb=0.5),
}
print("| melhoria | min/episódio | Acadêmico esperado | atinge (esperado) |\n|---|---|---|---|")
for nome, kw in MELH.items():
    kw = dict(base, **kw)
    fator = kw.pop("_lmb", 1.0)
    d, _ = episodio(**kw)
    a, _p = disponibilidade(lambda_semana("academico") * fator, d, externa("academico"))
    atinge = [f"{m:.1%}" for m in METAS if a >= m]
    print(f"| {nome} | {sum(d.values()):.1f} | {a:.2%} | {', '.join(atinge) or 'nenhuma'} |")

print("\n## Limite da arquitetura atual (detecção por ping de 5–8 min, uma execução por vez)\n")
for m in ("academico", "financeiro"):
    d, _ = episodio(p_ok=1.0, humano_min=0, rho=0)
    xs = sorted(disponibilidade(lambda_semana(m, True), d, externa(m))[0] for _ in range(4000))
    print(f"- {m}: com 100% de sucesso automático, {disponibilidade(lambda_semana(m), d, externa(m))[0]:.2%} "
          f"(IC90% {xs[200]:.2%}–{xs[3800]:.2%}); episódio mínimo {sum(d.values()):.1f} min, dos quais {d['deteccao']:.1f} de detecção.")
