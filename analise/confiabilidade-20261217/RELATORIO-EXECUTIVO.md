# Relatório executivo — rodada de confiabilidade (madrugada de 17/12/2026)

## Resumo de uma página

**O que foi feito.** Nove frentes, todas **offline ou somente leitura**, com:

- nenhum deploy ou merge, nenhuma prova ao vivo e nenhuma alteração em produção;
- nenhuma requisição ao SIAA e nenhuma interação com o Windows App;
- nenhum PR existente modificado; o observador de 72 h foi preservado.

Ferramentas e relatórios estão na branch `analise/confiabilidade-20261217`, a infraestrutura de testes na branch `infra/testes-linux`.

**Conclusões principais.**

1. **O candidato #93 é seguro nas evidências disponíveis.** Banco histórico: 57 avaliações em 52 capturas reais. Robustez: 875 variações sintéticas. Resultado: **0 cliques em elemento errado e 0 aceitações indevidas**. Das 8 falhas históricas de código com captura compatível, o #93 reproduz **0** e a versão implantada, **3**.
2. **O que limita a disponibilidade hoje é a espera humana, não o código.** Só uma espera de ~7 h por episódio explica a disponibilidade medida (32,9% Acadêmico / 3,8% Financeiro em 16/12). Com #93 + #92 funcionando (sucesso automático ≥ 0,8) e resposta humana ≤ 60 min, o modelo estima **~97,4% / ~98,8%**.
3. **Teto da arquitetura atual:** Acadêmico **~98,8%** (IC90% 98,5–99,1), Financeiro **~99,5%**, mesmo com 100% de sucesso automático. **99,5% para o Acadêmico é inalcançável** sem menos quedas, o que depende da instituição, ou detecção mais rápida, o que muda a agenda.
4. **O Acadêmico cai ~2× mais que o Financeiro:** 36 contra 17 quedas; trecho vivo mediano de 4,0 h contra 14,9 h; 24/36 quedas entre 10 e 19 h. Só 10/36 quedas coincidem com o Financeiro, o que reforça a renovação **seletiva por módulo** (#92). A latência dos pings **não prevê** quedas (teste fora da amostra, nenhuma AUC com IC excluindo 0,5).
5. **Três defeitos novos, todos de risco baixo a médio e nenhum de clique errado:**
   - A1: N1 repetido entre execuções (#92);
   - C1: falha de gravação com o filho vivo (renovador implantado);
   - R1: limiar absoluto da árvore do menu (#88/#93), que para com fundo não branco.

**Recomendação para hoje:**

1. Prova supervisionada do #93 (roteiro no PR, publicação 0).
2. Se aprovada, deploy do executor.
3. Alerta de "episódio aberto > 30 min" e resposta humana rápida: maior ganho isolado depois do #93.
4. #92 só com A1 e A2 corrigidos.

## Achados por severidade

| sev. | id | onde | achado | evidência | estado |
|---|---|---|---|---|---|
| média | A1 | #92 (proposta) | o bloqueio "um N1 por evidência" e `sem_progresso_autenticado` só valem dentro de uma execução; a mesma queda pode receber nova autenticação completa na execução seguinte | F5: 1.945/5.000 sequências (1.230 depois de `sem_progresso_autenticado`) | correção proposta: a API persiste as chaves; o pedido traz `n1_ja_tentados` |
| média-baixa | C1 | renovador implantado (#86/#93) | `gravar_atual` falha depois do `Popen` → exceção escapa, filho sem leitor de saída, nenhum relato, executor preso em "aguardando prova anterior" | F5 parte C, código real | correção proposta (pós-prova): não deixar a gravação impedir o leitor |
| baixa | R1 | #88/#93 `menu_arvore._FUNDO=215` | fundo escurecido, comprimido ou com faixa sobreposta → "árvore incerta (linhas coladas)" → para | F2: 0/32 em 4 variações; **43/43 capturas reais ok** | melhoria candidata (limiar relativo ao fundo); não aplicada antes da prova |
| baixa | A2 | #92 | alvo também listado como saudável some sem registro | F5: 95/95 pedidos contraditórios | registrar `pedido_contraditorio` |
| baixa | P1 | executor | reserva de reabertura de 120 s ≈ p90 do custo de uma reabertura; em cenário adverso, ~9% das reaberturas começam e não terminam antes de 480 s | F3 (Monte Carlo com etapas reais) | opção sem aumentar prazo: reserva de 140–150 s |
| info | R4/R5 | login (senha) | com a tela carregando, o ponto do campo sai do campo, mas `decide` espera (sem botão Entrar); o centro do campo fica a ~4 px da borda superior | F2 | nenhuma ação |
| info | T1 | testes | no Linux, 14 de 1.070 falhavam por ambiente: fonte do Windows, árvore somente leitura, zumbis sem init, `xclip` | F8 | `infra/testes-linux`: restam 5 legítimos de ambiente (2 `powershell`, 2 glifos da Arial, 1 OCR do Windows); nenhuma asserção enfraquecida |

## Evidências reproduzíveis

Todas estão na branch `analise/confiabilidade-20261217`; os comandos ficam em cada relatório.

| frente | ferramenta | saída |
|---|---|---|
| F1 banco de regressão | `catalogar.py`, `regressao_offline.py`, `comparar_regressao.py` | `F1-banco-regressao.md`, `regressao_resultado.md` |
| F2 robustez | `robustez_visual.py`, `matriz_robustez.py` | `F2-robustez-visual.md`, `robustez_matriz.md` |
| F3 desempenho | `etapas_reais.py`, `bench_ocr.py`, `resumo_bench.py`, `estimar_duracao.py` | `F3-benchmark.md` + 3 saídas |
| F4 módulos | `analise_modulos.py` | `F4-academico-financeiro.md`, `F4-resultado.md` |
| F5 adversarial | `adversarial_92.py` (sementes 0..4999) | `F5-adversarial-92.md`, `F5-resultado.md` |
| F6 orçamento | `orcamento_indisponibilidade.py` | `F6-orcamento.md`, `F6-resultado.md` |
| F7 arquitetura | — | `F7-arquitetura-contingencia.md` |
| F8 testes | `linux/testes/` (branch `infra/testes-linux`) | `F8-ambiente-testes.md` |

**Não publicado:** imagens, capturas, cookies, ViewState, tokens, logs brutos e dados de aluno. O banco de capturas fica só na pasta local privada da sessão.

## Cobertura de testes

- **Menu, recusa e Rede:** 57 decisões históricas reais, nas duas versões.
- **Robustez:** 875 variações sintéticas em 6 componentes.
- **#92:** 5.000 sequências aleatórias da máquina + 5.000 do sistema simulado + 1 cenário do renovador real.
- **Suíte do #93 em Linux:** 1.070 testes, 1.065 ok ou com skip específico; 5 dependem de ambiente Windows (F8).
- **Não coberto:**
  - multi-etapas do menu com transições reais: só os testes reconstruídos do #88;
  - login ponta a ponta: exige prova ao vivo;
  - p real de sucesso do #93/#92.

## Riscos remanescentes

1. **p de sucesso do #93/#92 não medido.** Toda a F6 depende disso. A prova supervisionada é o próximo dado.
2. **Teto institucional:** quedas do Acadêmico (~9,8/semana) e sessão máxima de ~8 h.
3. **Executor e host únicos** (F7): sem reserva e sem cópia periódica do volume fora do host.
4. **Episódio `ep-8e3b6db2667b` continua bloqueado** (leitura final às 02:53Z): precisa de ação humana na abertura da agenda.

## Ganho estimado por melhoria (Acadêmico; base #93 sem seletiva = 91,3%)

| melhoria | disponibilidade esperada |
|---|---|
| sucesso automático 0,8 (#93 + #92) | 96,7% |
| resposta humana 30 min | 95,4% |
| sucesso 0,8 + humano 30 min | 97,8% |
| sucesso 0,95 + humano 30 + falhas descorrelacionadas | 98,7% |
| + coleta 20% mais curta + ping 2–3 min (**hipotético**) | 99,1% |
| teto atual (100% automático) | 98,8% |

## Ordem recomendada de implantação

1. **#93** (executor): prova supervisionada com publicação 0, depois deploy. Hashes e roteiro no PR.
2. **Alertas operacionais** (F7 §7): episódio aberto > 30 min, executor sem sondagem, prova viva > 10 min, disco.
3. **Correção C1** no renovador, com teste da parte C da F5.
4. **#92 com A1/A2**: a API persiste as chaves de N1 e há bloqueio humano depois de `sem_progresso_autenticado`. Prova supervisionada.
5. **R1** (limiar relativo no menu) e **P1** (reserva de reabertura): só com nova rodada de regressão (F1/F2).
6. **Pedido institucional** (F7 §11): o único caminho para mais de 99% no Acadêmico.

## O que precisa de autorização

- Prova supervisionada e deploy do #93 (executor).
- Liberar/Renovar o episódio bloqueado `ep-8e3b6db2667b`.
- Qualquer mudança de agenda ou intervalo de ping (M4 é hipotética).
- Deploy de alertas novos e das correções C1/A1/A2/R1/P1.
- Contato institucional.

## O que pode ser descartado

- **Política preditiva por latência:** sem poder preditivo (F4).
- **Otimizar OCR por desempenho:** o OCR não é o gargalo (F3); o #93 custa +2–4 s por execução, ~1%.
- **Reduzir o intervalo de ping isoladamente:** +0,3 p.p. sem outras melhorias (F6).
- **Tratar as fragilidades R2/R3** (DevTools estreito, brilho): sem ocorrência real e com falha segura.
