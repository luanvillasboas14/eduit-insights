# Confiabilidade do executor SIAA — rodada offline de 18/12/2026

Referência: versão implantada, com o #103 (`9039eae`, imagem `313671c5`). Nada foi mesclado, implantado ou
executado no Windows App. Todos os protótipos estão **desligados por padrão**.

## Diretriz (dono do projeto, 18/12/2026)

Ordem de prioridade para qualquer mudança no executor:

1. segurança e correção das decisões;
2. taxa de sucesso da renovação completa;
3. recuperação sem intervenção humana;
4. disponibilidade operacional;
5. desempenho e velocidade.

Uma execução mais demorada é aceita quando houver ganho comprovado de confiabilidade. O maior desperdício são
as horas sem sessão depois de uma falha. Janela prioritária: 08:30–22:30 BRT, com agenda a partir das 07:30.
Acadêmico é crítico, Financeiro é secundário e Inscrições fica fora da renovação automática.

## Conclusões

1. **Trocar o motor de OCR não resolveria as falhas que temos gravadas.** Na decisão da lista inteira, o #103
   aceita 9 das 10 listas válidas e nenhuma das 30 inválidas. Tesseract+Paddle dá o mesmo resultado. A única
   recusa é a lista com texto selecionado, que o #103 trata desselecionando e lendo de novo.
2. **O Paddle é o melhor segundo leitor** em célula isolada, sem valor trocado. Custa ~0,9 GB de
   dependências e ~600 MB de memória. Fica como opção para modo de sombra, não para produção agora.
3. **O vocabulário aproximado proposto no relatório anterior é perigoso e foi descartado.** Ele aceitou 25 valores
   errados em 70 células parecidas com o alvo (ex.: `206` e `208` lidos como `200`).
4. **R3 e R4 cobrem pouco do histórico:** R3 entraria em 11 de 46 falhas e R4 em 2 de 46. Para 33 das 46, nada
   desta rodada se aplica: 16 são de login ou prazo, e as outras são 302, filtro da Rede ou causas antigas.
5. **O maior ganho provável não é visual: é a abertura do dia**, que concentrou 72 % do tempo perdido do Acadêmico na
   observação de 72 h. Todas as 52 falhas terminaram esperando uma pessoa. O próximo passo
   com mais efeito é recuperar e avisar mais cedo, começando por medir em sombra o que R3 e R4 fariam.

## 1. Comparação dos motores

Base: 502 amostras reais rotuladas e 70 sintéticas. Críticas (menu, Nome, Status, Tipo): 376 reais e 70
sintéticas. A divisão é por incidente. Cada fração é *decisões certas / total*; recusar o que deve ser recusado conta
como certo.

| Estratégia | Desenv. | Validação | Sintéticas | Valor trocado (dev/val/sint) |
|---|---|---|---|---|
| A — Tesseract do #103, uma célula | 182/210 | 153/166 | 54/70 | 0 / 0 / 0 |
| B — A + vocabulário **aproximado** | 199/210 | 162/166 | 31/70 | 0 / **2** / **25** |
| B — A + vocabulário exato | 182/210 | 153/166 | 54/70 | 0 / 0 / 0 |
| C — Tesseract, preparo novo | 200/210 | 158/166 | 66/70 | 0 / 0 / 0 |
| D — Paddle | 206/210 | 162/166 | 68/70 | 0 / 0 / 0 |
| E — EasyOCR | 163/210 | 138/166 | 63/70 | 0 / 0 / 0 |
| F — Tesseract + Paddle | 210/210 | 164/166 | 70/70 | 0 / 0 / 0 |
| G — Tesseract + EasyOCR | 205/210 | 161/166 | 70/70 | 0 / 0 / 0 |
| H — Paddle + EasyOCR | 206/210 | 162/166 | 68/70 | 0 / 0 / 0 |
| I — os três, 2 leituras iguais | 203/210 | 161/166 | 69/70 | 0 / 0 / 0 |
| **J — Paddle ×2, depois Tesseract; 2 iguais** (protótipo) | 206/210 | 164/166 | 70/70 | 0 / 0 / 0 |

Em F, G e H basta uma leitura reconhecida, desde que nenhuma outra a contradiga. Em I e J são exigidas duas
leituras iguais. Nenhuma estratégia usa voto de maioria nem pontuação de confiança.

**A linha A mede uma célula isolada. Ela não é a taxa de acerto da produção**, que lê o painel inteiro e relê só o
que falta. Por isso a decisão completa foi medida à parte:

| Lista inteira da Rede (20 capturas × 2 módulos) | #103 | Tesseract novo | Paddle + Tesseract |
|---|---|---|---|
| Aceita a lista válida | 9/10 | 9/10 | 9/10 |
| Aceita lista inválida | 0/30 | 0/30 | 0/30 |

- **Menu:** o #103 acertou 274/274 itens, incluindo 23/23 destacados. Continua sendo o leitor principal.
- **Texto selecionado na Rede:** é o ponto mais fraco. Na validação, acertam A 1/6, C 1/6, E 3/6, D e J 4/6.
- **Outros componentes** (títulos, abas, avisos; 126 amostras): A 121, com 3 trocas; C 125, com 0; D 125, com 1;
  E 120, com 6.
- **Só um motor acerta:** 8 casos só o Tesseract, 8 só o Paddle, nenhum só o EasyOCR. **Nenhum acerta:** 2 de 446,
  os dois nomes selecionados de `rn-5b4d0346`.
- **Coordenada:** 28/28 linhas a até 0,5 px do rótulo. Evidência fraca: as caixas rotuladas saíram da mesma geometria
  e foram conferidas a olho.

### Custo (i5-1235U, um motor por vez, 1 núcleo para o Paddle e 1 thread para os demais, 35 células)

| | Início | Mediana | p95 | Memória extra | Dependências |
|---|---|---|---|---|---|
| Tesseract #103, 1 leitura | 0 s | 215 ms | 235 ms | ~5 MB + processo | já na imagem |
| Tesseract, 2 leituras novas | 0 s | 628 ms* | 748 ms* | ~5 MB + processo | já na imagem |
| Paddle | 5,1 s | 43 ms | 87 ms | ~600 MB | 912 MB + 21 MB |
| EasyOCR | 6,1 s | 69 ms | 217 ms | ~420 MB | 1.138 MB + 94 MB |

\* Soma de três leituras, uma a mais que o protótipo. O ambiente do EasyOCR inclui bibliotecas de teste.

Manter o modelo em memória explica a velocidade do Paddle: o Tesseract abre um processo por leitura.

### 249 × 246 [fato]

A rodada anterior tinha 249 campos. Três (0199 a 0201) foram apagados pela sanitização e não têm texto para ler. Os
246 restantes (129 + 117) foram os avaliados.

## 2. Recomendação por componente

| Componente | Recomendação |
|---|---|
| Menu | Manter o #103. Novo leitor só para rótulo não reconhecido. |
| Rede: estrutura | Geometria da tabela (linhas, colunas, seleção), sem OCR. |
| Rede: Nome, Status, Tipo | Manter o #103. Paddle em **sombra** para medir em tela real. |
| Texto selecionado | Desselecionar primeiro (#103). Não aceitar leitura selecionada. |
| Títulos, abas, avisos | Testar o preparo novo do Tesseract: sem dependência nova e sem trocas na base. |
| EasyOCR | Não adotar: nenhum caso exclusivo, o mais pesado e o menos preciso nesta base. |
| Vocabulário | Só comparação exata. Palavra desconhecida continua desconhecida. |

## 3. Auditoria das decisões

- **Nenhuma regra foi afrouxada.** Nome, tipo, 200, quantidade e módulo continuam em `avaliar_requisicoes_buscar`.
- Contradição nunca é desempatada. Se a leitura atual e a nova discordam em valor concreto, a linha é recusada.
- O reaproveitamento de leitura vale só dentro da mesma captura. A confirmação em capturas seguidas não mudou.
- Cópia com texto selecionado: sem prova de que funciona, então não é aceita.
- Correção ao relatório de estratégia: são **92 execuções, 40 concluídas e 52 falhas** (`coleta_falhou` 36,
  `login_falhou` 9, `tela_desconhecida` 6, `prazo_excedido` 1). Houve **6 repetições automáticas** no mesmo
  episódio, ao contrário do que o texto dizia. A estimativa de 75 % foi retirada: multiplicava tentativas que
  não são independentes.

## 4 a 7. Protótipos

| Protótipo | Liga com | Branch |
|---|---|---|
| Camada visual (menu e Rede) | `SIAA_VISAO=sombra\|apoio\|primaria` | `feat/camada-visual` |
| Recuperação R3 e módulos independentes | `SIAA_RECUPERACAO=1` | `feat/recuperacao-tecnica` |
| Coleta sem login, executor (R4) | `SIAA_COLETA_SEM_LOGIN=1` | `feat/recuperacao-tecnica` |
| Coleta sem login, API (R4) | `SIAA_RENOVACAO_SEM_LOGIN=1` + repetição | `feat/repeticao-visual-sem-login` |
| Métricas de tempo | `SIAA_METRICAS_OCR=1` | `feat/metricas-ocr` |

### Níveis de recuperação

| Nível | Entra quando | Limite | Progresso exigido | Sai para |
|---|---|---|---|---|
| R0 outra leitura da mesma captura | leitura ilegível | 4 leituras por célula | 2 iguais, sem contradição | R1 |
| R1 captura nova | R0 ilegível | esperas atuais | captura posterior | R2 |
| R2 correção local | texto selecionado ou aviso | 1 | tela conferida de novo | R3 |
| R3 fechar abas e reabrir o módulo | leitura, carregamento ou navegação; ≥ 150 s | 1 por módulo | estado confirmado em 2 capturas | R5 |
| R4 nova execução só da coleta | leitura de menu ou Rede, portal confirmado | 2 por episódio, espera de 5 e 15 min | falha diferente da anterior | R5 |
| R5 parar | todo o resto | — | — | pessoa |

- **R3 não presume que Início recolha a árvore.** Ele fecha as abas de consulta, confere que nenhuma ficou aberta e
  que o menu tem uma decisão válida. Sem isso, para.
- **R4 nunca faz login.** O executor não abre navegador nem link, confirma o portal em duas capturas e, por segurança
  extra, os cofres de senha e TOTP recusam leitura naquele processo.
- **Financeiro depois de falha do Acadêmico** só em renovação por módulo, com portal confirmado, menu conhecido e
  190 s livres. A publicação já feita não é desfeita e a falha continua sendo relatada.

### Prazo da prova

`rn-a505dae2` levou 472 s: 32 s até começar, 100,6 s de login e ~337 s de coleta. Uma segunda coleta do Acadêmico
custa ~150 s.

| Prazo | Renovação dos dois módulos (~440 s) | + um R3 (~590 s) |
|---|---|---|
| 480 s (atual) | cabe, com ~40 s de folga | não cabe |
| 510 s | cabe, com ~70 s | não cabe |
| 600 s | cabe | no limite, com ~10 s |

**Recomendação:** não mudar agora. Primeiro medir com `SIAA_METRICAS_OCR`. Se R3 for ligado para dois módulos, a
mudança tem de ser conjunta: prova 630 s, executor 660 s e API 750 s (hoje 480, 510 e 600). Aumentar só um deles faz
a API encerrar uma execução viva.

## 8. Simulação do histórico

92 execuções, 52 falhas. Fora 6 de Inscrições: **46 em análise**.

| Tipo de evidência | Resultado |
|---|---|
| **Provado por repetição da captura** | As leituras de Rede de `rn-200c5277`, `rn-299568fd`, `rn-fde25f7e` (a outra captura dessa execução é recusada, e isso está certo) e `rn-2ff2cbf4`, que falharam na época, são aceitas pelo #103. Em `rn-5b4d0346`, a captura selecionada é recusada e a desselecionada é aceita. Os menus de `rn-16fbe511` e `rn-f8180c08` são lidos por inteiro. Vale **só para a etapa que parou**. |
| **Observado** | Desde o #103: 2 execuções, 2 concluídas. Amostra pequena demais para taxa. |
| **Simulado** | R3 entraria em 11/46; R4 em 2/46 (`rn-fde25f7e`, `rn-5b4d0346`); Financeiro seguiria em 2/46 (as duas de 18/12). A chance de essas tentativas darem certo **não é conhecida**. |
| **Impossível determinar** | Publicação e disponibilidade que teriam ocorrido; as falhas sem captura; o incidente de 12/12, que não tem captura. |

**Aberturas das 07:30 com falha:** das sete, a de 30/11 foi só de Inscrições e sai da conta. Restam seis:

| Data | Causa | O que os protótipos mudariam |
|---|---|---|
| 17/11, 20/11, 27/11 | login | nada |
| 26/11, 03/12 | Financeiro, sem registro ou filtro da Rede | nada |
| 18/12 | Acadêmico, texto selecionado | #103 já trata a leitura. R3 caberia, com 240 s livres. R4 poderia começar entre 07:39 e 07:54 |

Em 18/12 a sessão só voltou às 10:48. Estar pronto às 08:30 seria **possível** com R4, mas não está provado.

**Comparação das versões:** nas capturas existentes, OCR otimizado e híbrido empatam com o #103. A recuperação técnica
abre novas tentativas em 11 falhas, e a combinação não aumenta esse número.

## 9. Observação de 72 h (definitiva)

De 15/12 15:58 a 18/12 15:58 BRT: 912 pings, sem duplicados, sem linha ilegível e sem lacuna durante o dia. Disponibilidade é
o tempo com sessão válida dentro da janela.

| Janela 08:30–22:30 | Acadêmico | Financeiro | Espera desde 08:30 |
|---|---|---|---|
| 15/12, só o fim da tarde | 11,1 % | 13,0 % | — |
| 16/12 (antes do #93) | 51,0 % | 0 % | Acadêmico 270 min; Financeiro não voltou |
| 17/12 (#93 desde 08:51) | 94,2 % | 95,5 % | 30 min |
| 18/12 até 15:58 (#103 desde 10:37) | 68,4 % | 70,0 % | 139 min |

| Execuções por versão | Concluídas |
|---|---|
| Antes do #93 | 1 de 6 |
| #93 | 3 de 5 |
| #103 | 2 de 2 |

**O que os dados mostram:**
- **A abertura é o maior problema.** De 16 a 18/12, o Acadêmico ficou ~607 min sem sessão na janela, e ~438 min (72 %) foram
  antes da primeira sessão do dia. Em nenhum dos 3 dias ele estava pronto às 08:30.
- **Durante o dia a recuperação melhorou.** Nas quatro quedas do Acadêmico dentro da janela com retorno registrado, três
  voltaram sem intervenção humana: duas por renovação automática e uma com a mesma sessão. O retorno mediano foi de
  12,4 min.
- **Depois do #103:** uma queda do Acadêmico às 12:33, recuperada sozinha em 7,5 min. O Financeiro não caiu em 5 h 09.
- Desde 17/12 há sinal registrado para cada queda, somando os dois módulos: seis de sessão expirada e uma de SIAA fora do ar.

**Limite:** são dois dias e meio úteis, com três versões diferentes. A melhora coincide com as versões, mas não prova que elas
sejam a única causa.

## 10. Riscos e limites

- **As 23 falhas de teste estão explicadas** (seção 12). Nenhuma é defeito do executor.
- O #103 foi desenvolvido sobre parte destas capturas, o que favorece a linha de base.
- A validação da Rede é pequena: 21 células claras e 6 selecionadas.
- As duas leituras do Paddle vêm do mesmo modelo; não são independentes.
- R3 e R4 foram validados em ambiente controlado (seção 13), **nunca no Windows App**.
- A imagem do executor passaria de 1,96 GB para ~2,9 GB com o Paddle [estimativa].

## 11. Ordem recomendada

Cada passo exige autorização própria. Confirmar o resultado antes do seguinte.

1. **Métricas**, desligadas e depois ligadas. Não mudam decisão.
2. **API do R4**, desligada. Vem antes do executor para o contrato novo já existir.
3. **Recuperação no executor**, desligada; depois uma prova assistida do R3.
4. Ligar **R3**; depois **R4** (executor e então API).
5. **Camada visual em sombra**, só com Tesseract.
6. Paddle só se a sombra mostrar recusas que ele resolveria. Prazo maior só com as métricas em mãos.

#83, #94, #99 e #102 continuam propostas separadas. O #94 corrige um travamento do renovador e pode ir antes de tudo.

## 12. Testes na imagem do executor (Tesseract 5.3)

Contêiner descartável da imagem `313671c5`, sem rede, sem segredos e sem volumes de produção. Foram comparados o código
implantado e as três branches do executor juntas. Os conflitos entre elas são só de linhas vizinhas.

**Resultado:** 70 suítes, 1.131 testes. Passaram direto 64 suítes. As outras 6 têm causa no ambiente de teste ou no
próprio teste, e todas passaram depois de corrigida a condição. **Nenhuma regressão das branches.**

| Suíte | Por que falhou na imagem | Código implantado na imagem | Com a condição corrigida |
|---|---|---|---|
| `test_destaque_20261218` | depende da velocidade | mesma falha | 14/14 na imagem |
| `test_ciclo_vida_executor` | faltava `--init`, que a produção usa | mesma falha | 3/3 na imagem, código implantado |
| `test_canvas_login_actions` | usa a fonte Arial do Windows | mesma falha | 69/69 no Windows |
| `test_probe_origin` | a pasta `lab/` não vai na imagem | mesma falha | 7/7 no Windows |
| `test_prova_producao` | os scripts `.ps1` não vão na imagem | mesma falha | 2/2 no Windows |
| `test_sanitizacao_logon` | montagem somente leitura | passa | 11/11 na imagem |

**Causa das 23 falhas locais:**

| Falhas | Causa | Situação |
|---|---|---|
| 21 | Tesseract 5.4 na máquina local; com o 5.3 da imagem, passam | nada a corrigir no produto |
| 2 (`test_destaque_20261218`) | a mesma, e também falham na imagem porque dependiam da velocidade da máquina | corrigido em `fix/testes-dependentes-de-tempo`: 14 de 14 na imagem |

Os dois testes conferem que o clique é cancelado quando a tela muda. Eles supunham que só caberia uma leitura em 5 s.
Com leitura rápida cabe uma segunda, que confirma a seleção em captura nova e faz um único clique, como previsto. O
cancelamento funcionou nos dois.

## 13. Validação de R3 e R4 em ambiente controlado

**R4 [fato: 13 de 13 cenários]** — a API e o renovador reais conversaram por HTTP local, com relógio virtual. Só a prova
(navegador e SIAA) foi simulada.

| Cenário | Resultado |
|---|---|
| API nova e executor novo | a segunda execução sai após a espera, **sem login**, e conclui |
| Só um dos lados atualizado, ou opção desligada em um deles | bloqueio igual ao de hoje |
| API volta à versão atual no meio | bloqueio igual ao de hoje |
| API reiniciada; resposta perdida e reentregue | uma única execução |
| Executor cai no meio | `interrompida`, sem repetir |
| Mesma falha duas vezes; portal perdido | para e espera uma pessoa |
| Oito sondagens ao mesmo tempo | uma só recebe trabalho |
| Motivos diferentes | no máximo 3 execuções, um único login |

**R3 [fato: 4 de 4]** — sobre a captura real com as duas consultas abertas, com OCR verdadeiro e a tela reagindo aos
cliques. As abas fecham com um clique cada, nenhum clique cai fora do “×” e o estado final é reconhecido. Uma aba que não
responde recebe um clique só e o fluxo para.

**Limites encontrados:**
- A página do Financeiro tem um **botão** “Consulta Acadêmica” na faixa onde o código procura abas. Desabilitado, não é
  lido. Habilitado, o R3 para sem clicar. O fluxo busca com o campo vazio, então o botão fica desabilitado.
- Uma dica flutuante do Windows sobre o menu deixa a árvore “incerta”. R4 espera até 5 leituras; se ela não sumir, para.
- Nenhuma das telas de login testadas foi confundida com o portal autenticado.

## 14. As 16 falhas de login ou prazo

**Antes do #82 (15/12): 16 falhas em 79 execuções. Depois: 13 logins, 13 certos.** A amostra ainda é pequena: com a taxa
antiga, 13 acertos seguidos ocorreriam por acaso em cerca de 5 % das vezes.

| Execução | Causa | Evidência | Correção implantada |
|---|---|---|---|
| `rn-1b029e27` (17/11) | o canvas foi recriado durante a leitura | comprovada | sim |
| `rn-15126860` (20/11) | a sessão local expirou ao conectar | comprovada | sim (#29) |
| `rn-5da0629e` (20/11) | página de login aberta havia ~9 h | comprovada | sim (#28, #30) |
| `rn-a27eeaaf` (26/11) | portal autenticado sem o endereço lido | hipótese | provável (#68) |
| `rn-8905d8fb` (26/11) | janela do Edge pequena | hipótese, captura perdida | provável (#40, #41) |
| `rn-e5d0405a`, `rn-87dafc3e` (27/11) | janela do Edge pequena | comprovada | sim (#40, #41) |
| `rn-ea35641e` (27/11) | regressão do #40 na tela de logon | comprovada | sim (#41) |
| `rn-280df26f` (02/12) | sessão remota desconectada | causa da queda desconhecida | parcial (#80, #81) |
| `rn-51a21e23` (07/12) | portal autenticado sem o endereço lido | forte | sim (#68) |
| `rn-f1dc7cff` (10/12) | Edge remoto em branco por mais de 20 s | comprovada | **não** |
| `rn-f85bf395` (10/12) | Windows App ainda carregando | comprovada | sim (#73) |
| `rn-c42bcd7f` (14/12) | parada na lista de dispositivos | forte | sim (#74) |
| `rn-21f9433a`, `rn-94e52173`, `rn-8c60e3d0` (14/12) | leitura do canvas errado | forte; nunca reproduzida | provável (#78, no #82) |

**Padrão encontrado:** `rn-280df26f`, `rn-f1dc7cff` e `rn-f85bf395` foram pedidas entre 46 e 70 s depois de reiniciar o
executor. Pedidos feitos 2 min 35 s, 10 min e 13 min após o reinício funcionaram. A causa não está provada, mas a regra é
barata: **esperar pelo menos 5 min após um deploy ou reinício antes de renovar.**

**Risco que continua:** a tela desconhecida tem limite de 20 s. Nas últimas execuções o reconhecimento levou até 17,4 s
(`rn-efd5a9c4`). Proposta para decisão: dar espera própria, sem clique e sem credencial, ao Edge em branco, como já existe
para “carregando aplicativo”. Não foi implementada.

## 15. Threads do OCR

O Tesseract usa 4 threads por leitura. Medição na imagem, com a mesma captura e o mesmo texto lido nos dois casos:

| Leitura da lista da Rede | 1 thread | 4 threads (atual) |
|---|---|---|
| Medianas de cada rodada | 2,7 a 3,3 s | 3,0 a 6,9 s |
| Pior caso | 3,4 s | 7,9 s |

- Em produção, a mediana por execução ficou entre 4,4 e 8,4 s na maioria dos casos.
- Com pouca CPU a diferença cresce: a leitura do menu passou de 0,85 s para 28 s no contêiner de baixa prioridade.
- O provedor retém de 11 a 16 % da CPU do servidor das 8h às 17h. **Não** houve correlação entre essa retenção e o tempo
  de leitura (r = 0,02).
- Opção `SIAA_OCR_UMA_THREAD=1`, desligada por padrão, em `perf/ocr-uma-thread`. O ganho em execução real é **estimado**.
