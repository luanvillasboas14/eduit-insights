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
5. **O maior ganho provável não é visual.** Todas as 52 falhas terminaram esperando uma pessoa. O próximo passo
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

## 9. Observação de 72 h (prévia)

A observação termina às 15:58 BRT de 18/12. A prévia foi feita em cópias dos dados até 13:41 BRT.

| Janela 08:30–22:30 | Acadêmico | Financeiro |
|---|---|---|
| 16/12 (antes do #93) | 51,0 % | 0 % |
| 17/12 (#93) | 94,2 % | 95,5 % |
| 18/12, parcial (#93 até 10:37, depois #103) | 55,2 % | 57,5 % |
| Pronto às 08:30 | 0 de 3 dias | 0 de 3 dias |

Depois do #103 (10:37 BRT): Acadêmico com uma queda às 12:33, recuperada sozinha em 7,5 min. Financeiro sem queda.
São ~3 h de dados: não sustentam comparação com o período anterior.

## 10. Riscos e limites

- **Tesseract local 5.4; servidor 5.3.** 23 casos de teste de leitura falham nesta máquina também no código
  implantado, sem alteração. As branches precisam rodar na imagem do executor antes de qualquer merge.
- O #103 foi desenvolvido sobre parte destas capturas, o que favorece a linha de base.
- A validação da Rede é pequena: 21 células claras e 6 selecionadas.
- As duas leituras do Paddle vêm do mesmo modelo; não são independentes.
- R3, R4 e independência nunca rodaram na tela real.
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
