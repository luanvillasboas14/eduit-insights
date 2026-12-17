# F3 — Benchmark de desempenho (offline)

**Fontes:**

1. **Etapas reais:** os 30 logs `rn-*.log` copiados antes desta rodada, que vão até 16/12 11:50. Ferramenta `etapas_reais.py`, saída em `etapas_reais_resultado.md`.
2. **OCR medido offline:** `bench_ocr.py` nas fixtures sanitizadas, em duas versões: implantada `c67a769` e #93 `4e95ae4`. Três repetições, `--cpus 2`, `--memory 2g`, sem rede. Saída em `bench_ocr_resultado.md`.
3. **Duração total estimada:** `estimar_duracao.py` (Monte Carlo com as etapas reais), saída em `estimativa_duracao_resultado.md`.

**Calibração local × servidor.** No servidor, o OCR do canvas inteiro no login tem mediana de 1,00 s (459 medições dos logs). Localmente, `observar` mede 1,0 s. As medições locais estão, portanto, na mesma escala da produção.

## Onde vai o prazo (etapas reais, por módulo, em s)

| etapa | mediana | p90 | p95 | máx |
|---|---|---|---|---|
| login completo (MFA) | ~85 (até "login concluido") | 120 | 127 | 151 |
| menu | 30,9 | 45,7 | 52,7 | 68,5 |
| limpeza (uma vez) | 19,4 | 33,7 | 53,1 | 83,9 |
| Rede | 16,7 | 22,9 | 27,4 | 47,7 |
| busca | 16,4 | 21,6 | 23,1 | 27,2 |
| cópia | 12,6 | 16,8 | 18,3 | 19,7 |
| início (uma vez) | 8,4 | 11,5 | 12,5 | 31,9 |
| confirmação | 4,2 | 5,9 | 6,9 | 14,8 |
| consulta | 2,3 | 5,3 | 6,9 | 10,5 |

O **menu** é a etapa que mais consome prazo, depois do login: ~62 s nos dois módulos. Depois vêm Rede+busca (~66 s) e cópia (~25 s).

## Custo de OCR por decisão (ms)

| decisão | implantada mediana / p95 | #93 mediana / p95 | chamadas OCR | OCR repetido na mesma imagem |
|---|---|---|---|---|
| menu (1 decisão) | 565 / 643 | 968 / 1586 | 2 → 10 (rótulo a rótulo na árvore) | 0 |
| login `observar` | 1058 / 1793 | 1015 / 1890 | 2 | 0 |
| filtro `_filter_evidence` | 2904 / 3170 | 2807 / 2811 | 3 (16 Mpx) | 0 |
| Rede `ler_lista` | 506 / 596 | 505 / 590 | 1 | 0 |
| aviso `aviso_da_pagina` (#91) | — | 305 / 372 | 1 | 0 |

- **OCR redundante na mesma captura: nenhum.** São 0 repetições por decisão nas duas versões.
- **Maior região:** o filtro faz 3 leituras somando 16 Mpx (2,8 s). É o maior custo de OCR por decisão e a melhor oportunidade de recorte, com ganho de ~1–2 s por módulo (estimativa).
- **#93 no menu:** +0,4 s por decisão, porque lê cada rótulo da árvore separadamente. Com ~5 decisões por módulo, são **+2 a 4 s por execução**, ~1% do total. Juntar os rótulos numa leitura da coluna economizaria isso, mas o ganho não justifica mexer antes da prova.
- **Memória:** RSS ≤ 176 MB por processo de decisão. A CPU do OCR é ~95% do tempo de cada decisão.
- **Inferência (não medida diretamente):** cada módulo tem ~5 decisões de ~1 s de OCR e ~0,3 s de captura, mas o menu dura 31 s. O resto são transições do RDP, esperas de estabilização (0,35 s × releituras) e pausas. **O gargalo do menu é espera de tela, não OCR.**

## Duração total estimada do #93

As etapas reais recebem o delta do OCR do menu e +0,3 s do aviso. A reabertura obedece à reserva do código, `RESERVA_REABERTURA_S = 120`.

| cenário | mediana | p90 | p95 | p99 | P(estouro de 480 s) | reaberturas sem tempo |
|---|---|---|---|---|---|---|
| normal (sessão válida, sem MFA) | 221 | 262 | 277 | 305 | 0% | 0 |
| lento (login completo) | 308 | 362 | 378 | 410 | 0% | 0 |
| adverso, 1 módulo (login completo, etapas no quartil superior, 1 reabertura no 2º módulo) | 420 | 478 | 493 | 521 | **9%** | 0,94 |
| adverso, 2 módulos | 534 | 591 | 605 | 632 | 93% | 1,03 |

- **Observado:** só 3 execuções ponta a ponta com os dois módulos ok têm log completo, com mediana de 191 s e máximo de 316 s. A amostra é pequena, e a incerteza nos cenários adversos é alta.
- **Coerência dos prazos:** prova 480 s; renovador 510 s; API 600 s (atribuição) e 90 s de lease / 120 s sem progresso.
  - **Normal e lento: coerentes.** O p99 de 410 s deixa 70 s de folga.
  - **Adverso:** a reserva de 120 s fica perto do p90 do custo de uma reabertura (~118 s pela soma dos p90). Em ~9% dos casos com uma reabertura, ela começa e não termina antes de 480 s, e a prova para no prazo dela.
  - Na maioria dos casos adversos, a reabertura do segundo módulo **não cabe** (sem_tempo). É um comportamento seguro, porque o módulo fica como indisponível, mas reduz a disponibilidade.
  - **Nenhum prazo foi alterado.** Ajuste possível, sem aumentar prazo: reserva de 140–150 s. Isso troca "começa e não termina" por "não começa", com o mesmo resultado para o módulo e menos tempo gasto.
