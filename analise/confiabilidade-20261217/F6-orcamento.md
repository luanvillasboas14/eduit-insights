# F6 — Orçamento de indisponibilidade

*Números atualizados com a leitura final de 17/12 02:53 UTC; as tabelas completas estão em `F6-resultado.md`. As diferenças para a versão anterior ficam abaixo de 0,3 p.p.*

**Ferramenta:** `orcamento_indisponibilidade.py`. As tabelas completas estão em `F6-resultado.md`.

- **Agenda real:** segunda a sábado, das 07:30 às 23:51, ou 5.886 min (98,1 h) por semana.
- **Quedas medidas (F4):** Acadêmico ~9,8/semana (36 em 22 dias de agenda); Financeiro ~4,9/semana.

## Orçamento por meta

| meta | min/semana | por queda do Acadêmico | por queda do Financeiro |
|---|---|---|---|
| 95% | 294 | 30,0 min | 63,5 min |
| 97% | 177 | 18,0 min | 38,1 min |
| 98% | 118 | 12,0 min | 25,4 min |
| 99% | 59 | **6,0 min** | 12,7 min |
| 99,5% | 29 | **3,0 min** | 6,3 min |

## Decomposição de um episódio

**Medido:**

- detecção: residual do ping de 5–8 min, **3,3 min** em média;
- partida: sondagem de 30 s + navegador, ~0,35 min;
- coleta de um módulo com início e limpeza: **1,8 min** (medianas da F3);
- publicação e validação: ~0,05 min;
- autenticação completa: +1,4 min, quando necessária.

**Política atual:** até 3 execuções por episódio, com esperas de 5 e 15 min entre elas. Depois disso, bloqueio até uma pessoa agir.

**Não medido (varia em faixas):**

- sucesso automático por tentativa (p);
- correlação entre tentativas do mesmo episódio (ρ);
- tempo de resposta humana.

| cenário | total por episódio | sem recuperação automática | Acadêmico (IC90%) | Financeiro (IC90%) |
|---|---|---|---|---|
| #93+#86 sem seletiva (p 0,5; humano 120 min) | 51,7 min | 28% | 91,3% (88,5–93,4) | 95,9% (94,0–97,3) |
| #93 + seletiva #92 (p 0,8; humano 60 min) | 14,6 min | 7% | 97,4% (96,7–98,0) | 98,8% (98,3–99,2) |
| otimista (p 0,95; humano 30 min) | 7,2 min | 0,6% | 98,7% (98,3–99,0) | 99,4% (99,1–99,6) |
| teto: tudo automático | 6,3 min | 0% | **98,8% (98,5–99,1)** | **99,5% (99,3–99,7)** |

**Calibração (inferência).** Com p = 0,11, que é o histórico de 2/19, o modelo dá 77,6% / 89%. O medido em 16/12 foi 32,9% / 3,8%. A diferença só fecha com uma espera humana efetiva de **~7 h por episódio**: bloqueios que atravessam a noite e o Financeiro sem renovação por dias. **O termo dominante hoje é o humano, não o técnico.**

## Melhorias (Acadêmico, a partir de #93+#86 sem seletiva = 91,1%)

| melhoria | isolada | combinada |
|---|---|---|
| M1 sucesso automático 0,8 (#92 + #93) | 96,7% | M1+M3: 97,8% |
| M2 sucesso automático 0,95 | 98,4% | M2+M3+M6: 98,7% |
| M3 resposta humana 30 min (alerta + re-semeadura em 1 passo) | 95,4% | M1+M3+M6: 98,2% |
| M4 ping 2–3 min (**hipotético**: muda a agenda, não autorizado) | 91,4% | M2+M3+M5+M6+M4: **99,1%** |
| M5 coleta 20% mais curta | 91,2% | — |
| M6 falhas menos correlacionadas (2ª tentativa por outro caminho) | 93,4% | — |
| metade das quedas (**hipotético**: sessão institucional mais longa) | — | tudo + metade: 99,5% |

## Limite da arquitetura atual (ping de 5–8 min, uma execução por vez)

- **Acadêmico ≈ 98,8% (IC90% 98,5–99,1%)**, mesmo com 100% de sucesso automático. Cada queda custa no mínimo ~6,3 min, dos quais 3,3 são só de detecção.
  - **99% é limítrofe**: exigiria praticamente zero falha automática e mais detecção rápida.
  - **99,5% é inalcançável para o Acadêmico** sem reduzir a taxa de quedas, o que depende da instituição, ou o intervalo de detecção, o que muda a agenda.
- **Financeiro ≈ 99,5% (IC90% 99,2–99,7%).**
- **Metas realistas com as propostas atuais:**
  - **97–98%** para o Acadêmico, com #92+#93 funcionando (p ≥ 0,8) e resposta humana ≤ 60 min;
  - **~99%** para o Financeiro.

## Incertezas e premissas

- **Probabilidade de sucesso:** p não foi medida para #93/#92. Só há a prova de 16/12 e o histórico. Não se presume que a seletiva funcione sempre: ela entra com p de 0,5 a 0,95.
- **Quedas transitórias:** 11/30 voltaram a 200 sem publicação e aqui contam como episódio inteiro. Isso é pessimista para o Acadêmico.
- **Execuções concorrentes:** com uma execução por vez, as quedas simultâneas (10/35) somam ~3 min ao segundo módulo. Isso não foi modelado e é pequeno.
