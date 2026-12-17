# F6 — Orçamento de indisponibilidade (agenda real: seg–sáb 07:30–23:51, 98,1 h/semana)

## Orçamento por meta

| meta | min/semana | min por dia de agenda | por queda do Acadêmico (~10.0/sem) | por queda do Financeiro (~4.9/sem) |
|---|---|---|---|---|
| 95.0% | 294 | 49.1 | 29.4 min | 60.6 min |
| 97.0% | 177 | 29.4 | 17.7 min | 36.4 min |
| 98.0% | 118 | 19.6 | 11.8 min | 24.2 min |
| 99.0% | 59 | 9.8 | 5.9 min | 12.1 min |
| 99.5% | 29 | 4.9 | 2.9 min | 6.1 min |

## Decomposição de um episódio (min, esperado)

| cenário | detecção | execução (partida+autenticação+coleta+publicação) | espera da política | humano | total | sem recuperação automática |
|---|---|---|---|---|---|---|
| histórico (2/19 publicaram; humano 120 min) | 3.3 | 10.8 | 17.4 | 99.9 | 131.4 | 83.2% |
| #93 + #86, sem seletiva (p=0,5; humano 120) | 3.3 | 6.5 | 8.1 | 33.8 | 51.7 | 28.1% |
| #93 + seletiva #92 (p=0,8; humano 60) | 3.3 | 4.2 | 2.8 | 4.3 | 14.6 | 7.2% |
| otimista (p=0,95; humano 30) | 3.3 | 3.2 | 0.5 | 0.2 | 7.2 | 0.6% |
| teto: tudo automático (p=1) | 3.3 | 3.0 | 0.0 | 0.0 | 6.3 | 0.0% |

## Disponibilidade esperada por módulo (IC90% pela incerteza da taxa de quedas)

| cenário | Acadêmico | IC90% | Financeiro | IC90% |
|---|---|---|---|---|
| histórico (2/19 publicaram; humano 120 min) | 77.55% | 70.76%–83.13% | 89.14% | 84.14%–92.88% |
| #93 + #86, sem seletiva (p=0,5; humano 120) | 91.09% | 88.28%–93.33% | 95.72% | 93.74%–97.16% |
| #93 + seletiva #92 (p=0,8; humano 60) | 97.38% | 96.62%–98.01% | 98.78% | 98.21%–99.18% |
| otimista (p=0,95; humano 30) | 98.65% | 98.27%–98.93% | 99.39% | 99.10%–99.59% |
| teto: tudo automático (p=1) | 98.80% | 98.46%–99.06% | 99.46% | 99.22%–99.65% |

## Melhorias isoladas e combinadas (Acadêmico, a partir de '#93 + #86, sem seletiva')

| melhoria | min/episódio | Acadêmico esperado | atinge (esperado) |
|---|---|---|---|
| nenhuma | 51.7 | 91.09% | nenhuma |
| M1 sucesso automático 0,8 (seletiva #92 + #93) | 19.0 | 96.65% | 95.0% |
| M2 sucesso automático 0,95 | 8.9 | 98.36% | 95.0%, 97.0%, 98.0% |
| M3 resposta humana 30 min (alerta + re-semear em 1 passo) | 26.4 | 95.39% | 95.0% |
| M4 detecção: ping 2–3 min (HIPOTÉTICO; mudaria a agenda — não autorizado) | 49.7 | 91.43% | nenhuma |
| M5 coleta 20% mais curta (menu/limpeza) | 50.9 | 91.22% | nenhuma |
| M6 falhas menos correlacionadas (rho 0,2: 2ª tentativa por outro caminho) | 37.9 | 93.43% | nenhuma |
| M1+M3 | 12.5 | 97.75% | 95.0%, 97.0% |
| M1+M3+M6 | 10.1 | 98.16% | 95.0%, 97.0%, 98.0% |
| M2+M3+M6 | 7.0 | 98.67% | 95.0%, 97.0%, 98.0% |
| M2+M3+M6+M5 | 6.7 | 98.74% | 95.0%, 97.0%, 98.0% |
| M2+M3+M6+M5+M4 | 4.6 | 99.09% | 95.0%, 97.0%, 98.0%, 99.0% |
| M2+M3+M6+M5+M4, metade das quedas (HIPOTÉTICO: sessão institucional mais longa) | 4.6 | 99.48% | 95.0%, 97.0%, 98.0%, 99.0% |

## Limite da arquitetura atual (detecção por ping de 5–8 min, uma execução por vez)

- academico: com 100% de sucesso automático, 98.80% (IC90% 98.46%–99.06%); episódio mínimo 6.3 min, dos quais 3.3 de detecção.
- financeiro: com 100% de sucesso automático, 99.46% (IC90% 99.22%–99.63%); episódio mínimo 6.3 min, dos quais 3.3 de detecção.
