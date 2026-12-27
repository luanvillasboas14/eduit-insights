# Rodada autônoma de confiabilidade para janeiro (26/12/2026, noite; nada implantado)

Legenda: **[C]** comprovado (teste, replay ou medição local), **[S]** estimativa, **[H]** hipótese, **[I]** inconclusivo.

PRs: #126 e #127 (correção), #128 (integração do executor) e #129 (integração da API), todos em rascunho.

Limites respeitados nesta rodada:
- sem merge, deploy, Renovar agora, Liberar ou logout;
- sem consulta real e sem alteração em produção, agenda, painel ou Supabase;
- PRs novos só em rascunho.

## Resumo

1. **Corrigido (rascunho):**
   - Bloqueio indevido entre dias, criado pelo #125 quando a reconexão falha: #126 e #127.
   - Encaminhamento da opção nova no Compose.
2. **Testado [C]:**
   - suítes completas das versões implantadas, das candidatas e das integrações, sem nenhuma falha nova;
   - replay de 22, 23 e 25/12;
   - 7 sequências de incidentes;
   - replay do #119 nas integrações: 18/18;
   - benchmark da leitura da Rede.
3. **Pronto para implantar, depois da prova:** executor `343cf6d` (#128) e API `22ea516` (#129), tudo desligado por
   padrão.
4. **Depende de você:**
   - autorizar a prova supervisionada (a do #125 ficou pendente: servidor fora do ar);
   - os merges e deploys, na ordem da §9;
   - quando ligar cada opção;
   - o #110 (uma thread no OCR) depois das medições.
5. **Configuração recomendada para janeiro:**
   - executor com `SIAA_RECONEXAO_WINDOWS_APP=1`, `SIAA_REDE_CONFIRMACAO_LENTA=1` e
     `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1`;
   - API com `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1`;
   - depois, `SIAA_RENOVACAO_PRAZOS_C=1` nos dois lados.
   - A F e o #106 ficam desligados até haver medição.
   - [S] ~90 % sem pessoa no cenário central; a produção fica em ~77–78 %.
6. **Riscos sem solução:** §10.

## 1. Fase 1: prova supervisionada do #125, pendente

- [C] Desde ~22:55 BRT, o servidor não responde: SSH (22), session-api (5056) e painel (3000) esgotam o tempo. A internet
  local funciona.
- [C] 30 tentativas, de 60 em 60 s, todas sem conexão. Às 23:21 continuava fora, depois do limite da janela autorizada
  (a prova leva ~8 min e precisava terminar antes de ~23:35).
- **A prova não foi executada.** Não houve validação no servidor, envio de pacote nem nenhuma ação.
- Pronto para a próxima janela autorizada (local, fora do repositório): pacote de `5a691db` com `mfa_totp_test` e `src`
  (213 arquivos), manifesto e `validar.sh`.
  - O `validar.sh` importa todos os módulos num contêiner descartável **sem rede** e confere publicação 0 e URL vazia.
- Recomendação: a próxima prova deve usar o **executor integrado** (seção 3), não o `5a691db` sozinho. Sem a correção da
  seção 2, uma reconexão que falha bloqueia também o dia seguinte.

## 2. Fase 2: bloqueio indevido entre dias, corrigido em rascunho (#126 API, #127 executor)

### Defeito [C], reproduzido antes da correção

Com o #125, o "Desconectado" persistente depois do login local concluído, ou seja, senha e TOTP locais enviados **e
aceitos**, segue esta cadeia:
1. O renovador relata `login_falhou` com `credencial_na_etapa=sim` e `etapa=login_local`.
2. A API trata como autenticação em aberto: não repete no dia e **nega a reavaliação da abertura seguinte**.

Na produção, o mesmo incidente (22, 23 e 25/12) vira `saida_inesperada` e é reavaliado no dia seguinte. **Sem a
correção, o #125 piora esse caso.**

### Correção: opção `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA`, desligada nos dois lados

| Situação | Antes | Com a opção |
|---|---|---|
| Autenticação recusada | intervenção | **igual** |
| Autenticação incerta (intenção sem envio, prova incompleta, prazo duro, `incerta`) | bloqueia | **igual** |
| Credencial do recurso ou do remoto já enviada | bloqueia | **igual** |
| Diálogo desconhecido do Windows App | `tela_desconhecida` | **igual** (pode ser tela de autenticação) |
| Login local concluído, depois desconexão antes da senha do recurso | `login_falhou`, bloqueio de 2 dias | `canvas_indisponivel`, mais 1 repetição no dia se a API oferecer |
| Login local concluído, depois canvas indisponível | `canvas_indisponivel` | igual, mais `falha_tecnica` |
| Login local concluído, depois VM inicializando ou conexão parada | `prazo_excedido` | igual, mais `falha_tecnica` |

A classificação técnica exige a prova completa:
- cada intenção local seguida do próprio envio;
- `observado retorno ao windows app` depois do último envio;
- nenhuma linha do recurso ou do remoto.

Os dois níveis:
1. **Só o executor ligado.** Fecha o bloqueio entre dias com a API implantada, porque `canvas_indisponivel` não está em
   `ERROS_LOGIN`.
2. **Os dois ligados.** A atribuição oferece `classificacao_tecnica`, gravada na criação da execução. A evidência ganha
   `autenticacao_local` e `falha_tecnica`. A classe `tecnica_recurso` dá **1** repetição por episódio, dentro do
   orçamento de 3 e das esperas de 300/900 s.

Sem oferta, os campos novos recebem o mesmo 400 da API anterior. Nenhum limite de credencial ou tentativa mudou.

### Testes [C]

- API: `tests/test_classificacao_tecnica.py`, 18 testes, incluindo o Compose. Suíte completa: 754 OK e 7 pulados.
- Executor: `test_classificacao_tecnica_recurso`, 19 testes, com as linhas reais de 25/12.
- Replay cruzado, renovador real com API real, de 22, 23 e 25/12 no dia e na abertura seguinte
  (`ops/replay_classificacao_tecnica_saida.md`):

| Configuração | Erro relatado | Execuções no dia | Execuções na abertura seguinte |
|---|---|---|---|
| Produção | `saida_inesperada` | 1 | 1 |
| #125, API implantada | `login_falhou` | 1 | **0 (bloqueado)** |
| #125 + #127, API implantada | `canvas_indisponivel` | 1 | 1 |
| #125 + #127 + #126 | `canvas_indisponivel` | 2 (Acadêmico pronto 07:49) | 2 |

### Sequências de incidentes (complemento pedido) [C]

`tests/test_classificacao_tecnica_sequencias.py`: 15 testes, API real.

Os achados do Codex se reproduzem: depois de credencial enviada, `saida_inesperada` e `canvas_indisponivel` não bloqueiam;
`login_falhou` e `tela_desconhecida` bloqueiam.

| Sequência | Resultado |
|---|---|
| 1. Recusa ou incerteza, depois falha técnica | continua bloqueado nos dias seguintes. Nem uma evidência técnica completa desfaz |
| 2. Falha técnica, depois reinício do executor | sem credencial: reavalia no dia seguinte; com credencial: bloqueia |
| 3. Sexta, sábado, domingo, segunda | tenta em cada dia de agenda (≤3 no 1º, ≤2 nos reavaliados); domingo nada |
| 4. Aberturas seguidas | três seguidas tentam (2 cada); para no teto existente `MAX_SEM_SUCESSO=5` |
| 5. Acadêmico recuperado, Financeiro bloqueado | Acadêmico publicado e preservado; a abertura seguinte pede só o Financeiro |
| 6. Evidência incompleta | etapa remota: sem repetição; campos pela metade: 400 |
| 7. Rollback com episódio aberto | durante o `concluir`: aceito, sem repetição; depois: a repetição já criada mantém a oferta, sem segunda; a API implantada lê o estado (não ilegível) e não marca pendente |

**Regra central:** a ordem é a de criação. Só uma execução com `login=ok` desfaz o pendente; essa execução só existe
depois de a pessoa liberar.

### Defeito encontrado na revisão [C], corrigido antes de publicar

A opção nova não chegaria aos contêineres: o Compose só encaminha as variáveis listadas, o mesmo defeito já visto no
#120/#122. Encaminhada nos dois Compose, vazia ou 0 por padrão, com teste estrutural.

## 3. Fase 3: integração definitiva

| Lado | Ramo | SHA | Base | Conteúdo |
|---|---|---|---|---|
| Executor | `integracao/janeiro-executor` | `343cf6d` | implantado `9039eae` | #123 `368f8ed` (⊃ #118 `f8da4cd`, #124), #121 `ee7ad58`, #125 `5a691db` (⊃ #115), #127 `bd12aa2` |
| API | `integracao/janeiro-api` | `22ea516` | implantado `9ed4a4c` | #122 `4edee05` (⊃ #120 `58a8a43`), #126 `b672554` |

**Conflitos.** Executor: `renovador.py`, 2 blocos, entre a F e a classificação. Resolvido passando a oferta por todos os
perfis (A, C e C+F) até `resultado_da_prova`, com teste. API: `renovacao.py`, 2 blocos, entre a C/F e a oferta.
Resolvido mantendo as três ofertas independentes. O Compose foi mesclado sem conflito.

**Opções novas, todas vazias ou 0 por padrão:**
- executor: `SIAA_RECONEXAO_WINDOWS_APP`, `SIAA_REDE_CONFIRMACAO_LENTA`, `SIAA_RENOVACAO_PRAZOS_C`,
  `SIAA_RENOVACAO_EXTENSAO_VM`, `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA`;
- API: `SIAA_RENOVACAO_PRAZOS_C`, `SIAA_RENOVACAO_EXTENSAO_VM`, `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA`.

A integração antiga `local/integracao-118-117-c-f` (`d3ed122`) não foi usada.

**Dependências:**
- F só vale sobre a C negociada;
- a repetição técnica do recurso exige `SIAA_RENOVACAO_REPETICAO=1`, que já vale em produção.

**Versões misturadas e rollback [C]**, no replay do #119 sobre as duas integrações:
- 18 de 18 invariantes ok;
- API nova com executor antigo e vice-versa;
- rollback no meio da execução;
- reinício, reentrega, progresso fora de ordem;
- execução fantasma, prova travada, perda de heartbeat, publicação parcial e prazo esgotado.

## 4. Fase 4: suítes completas, local, Docker sem rede

Imagem local construída do Dockerfile do executor (idêntico ao implantado): Tesseract 5.3.0, Playwright 1.65.1.

| Versão | Testes | Resultado |
|---|---|---|
| API implantada `9ed4a4c` | 737 | OK (7 pulados) |
| API com a correção `28fb463` | 754 | OK (7 pulados) |
| API integrada `ff383e6` | 791 | OK (7 pulados) |
| API integrada `22ea516` (+ sequências) | sequências + classificação | OK |
| Executor implantado `9039eae` | 1.078 | 13 falhas de ambiente |
| Executor #125 `5a691db` | 1.190 | **as mesmas 13**, nenhuma nova |
| Executor com a correção `3ef360d` | 1.208 | **as mesmas 13**, nenhuma nova |
| Executor integrado `72e49a3` | 1.255 | as mesmas 13, mais o teste novo do Compose sem o arquivo na cópia; corrigido em `343cf6d` (pulado na imagem, 19 OK) |

As 13 falhas são do ambiente de teste local, não do código:
- 6 por fonte TrueType ausente na imagem;
- 5 por arquivos fora da árvore empacotada (`lab/`, `linux/`, `.ps1`);
- 2 por temporização, que o #109 corrige.

Comparação feita linha a linha com a base.

## 5. Fase 5: OCR

**Sem alteração no OCR do #125.** A base é a validação independente do v5 (21/12), que não foi repetida:
- 0 falso positivo em ~25 mil decisões simuladas;
- variações já medidas: escala, brilho, JPEG, deslocamento, seleção azul, rolagem e animação;
- PaddleOCR sozinho aceitou 5 rótulos alterados como nomes da lista, portanto **não é seguro sozinho**;
- `com_veto` aceita um valor contra uma leitura desconhecida do outro motor;
- a confirmação exige duas capturas **seguidas**;
- o vocabulário fechado é seguro, mas trava se o menu do SIAA mudar.

Para o v5 continua valendo a proposta em sombra, depois em apoio, desligada (#108).

**Novo nesta rodada: lentidão da leitura da Rede [C]**, medida na imagem local do executor (Tesseract 5.3.0):
- `ops/bench_leitura_rede.py`, primeira leitura de `ler_lista` nas 11 capturas reais da Rede;
- 5 capturas legíveis, mais 6 recusadas, todas corretamente.

| CPU do contêiner | Threads do Tesseract | Mediana (legíveis) | Máximo | Mediana (recusadas) |
|---|---|---|---|---|
| 1 | padrão (OpenMP) | 5,13 s | 8,59 s | 2,28 s |
| 1 | `OMP_THREAD_LIMIT=1` | 1,88 s | 2,66 s | 1,06 s |
| 2 | padrão | 2,87 s | 4,23 s | 1,29 s |
| 2 | 1 | 1,64 s | 2,86 s | 1,06 s |

- [C] Com pouca CPU disponível, o paralelismo padrão do Tesseract deixa a leitura **2,7 vezes mais lenta**, por excesso
  de threads.
- [H] É a explicação mais provável das leituras de 20 a 27 s no servidor, que tem mais carga e vários recortes por leitura.
- Essa é exatamente a opção do #110 (`SIAA_OCR_UMA_THREAD`, desligada), que **não** está nas integrações.
- O resultado do texto não muda, porque as mesmas capturas foram lidas e recusadas igualmente nas quatro configurações.
- **Recomendação:** depois das sete aberturas, medir com o #104 (métricas, desligado) e então avaliar o #110 num passo
  próprio. Nada foi mudado nesta rodada.

## 6. Fase 6: independência dos módulos (#106)

Os objetivos já atendidos pela API implantada, cobertos por testes que passam na suíte:
- prioridade do Acadêmico (`SIAA_RENOVACAO_PRIORIDADE_ACADEMICO=1`, ativa desde 18/12);
- execução sem o Acadêmico limitada a 1 por episódio e **nunca na última unidade do orçamento**;
- publicação por módulo: o módulo já publicado é preservado e a repetição pede só o que falta (cenário
  `07_financeiro_falha_depois`).

Falta só a independência **dentro** da execução: o Financeiro seguir depois de uma falha de coleta do Acadêmico, e o
R3 (#106).

Avaliação:
- [C] O #106 sobre a integração conflita em 3 arquivos, um deles `resource_connect.py`, no caminho do login.
- [I] Nenhum incidente histórico local mostra o Financeiro perdido **só** porque o Acadêmico falhou na coleta. A
  repetição técnica (#114) já recupera em ~15 min.
- [S] A simulação dá +0,3 ponto, abaixo da incerteza do modelo.

**Recomendação:** não incluir em janeiro e manter o #106 como rascunho. Reabrir só com medição: falhas de coleta do
Acadêmico com o Financeiro íntegro.

## 7. Fase 7: simulação de janeiro, A a G

`ops/sim_janeiro_ag.py`: 26 dias de agenda, frequências [S] tiradas da auditoria de 26/12. Saída completa em
`ops/sim_janeiro_ag_saida.md`. Cenário central, sem pessoa:

| Cfg | Disp. Acad. | Disp. Fin. | Pronto 08:30 | Intervenções/mês | Min. indisp./dia | Bloqueio para o dia seguinte |
|---|---|---|---|---|---|---|
| A produção | 78,3 % | 76,8 % | 79,5 % | 8,1 | 189 | 1,0 % |
| B #125 | 85,2 % | 79,6 % | 84,4 % | 6,9 | 148 | **3,0 %** |
| C #125 + classificação | 88,4 % | 82,7 % | 85,6 % | 6,6 | 121 | 1,0 % |
| D + prazos C | 89,6 % | 89,6 % | 90,8 % | 4,3 | 87 | 1,0 % |
| E + extensão F | 90,2 % | 90,2 % | 91,4 % | 4,2 | 82 | 1,0 % |
| F + #106 [H] | 90,5 % | 90,5 % | 91,7 % | 4,0 | 80 | 1,0 % |
| **G = E** | 90,2 % | 90,2 % | 91,4 % | 4,2 | 82 | 1,0 % |

- **Desfavorável**, com reconexão em 50 % e muita desconexão: B fica **pior** que a produção no Financeiro (34,8 contra
  42,3 %), e C a G voltam a ficar acima (53 a 74 %).
- **Favorável:** D = E = G, 95,3 %.
- **Autenticações:** 52 a 56 por mês em todas, uma por abertura, uma diurna e as repetições. A classificação acrescenta
  no máximo 1 por episódio.
- **95 / 98 / 99 %:**
  - Sem pessoa, o teto é ~91 %. As causas externas e novas, que esperam uma pessoa por desenho, custam 63 min por dia.
  - Com uma pessoa que resolve em 60 min [H], G chega a 97,6 %.
  - 98 % exige reduzir a queda diurna comum, hoje ~10 min por dia [S], e a resposta humana.
  - 99 % exige resposta em menos de ~30 min e medir as frequências reais.
  - Nada disso depende de mais código desta rodada.

## 8. Fase 8: auditoria preventiva

| Risco | Verificação | Resultado |
|---|---|---|
| Opção que não chega ao contêiner | Compose dos dois lados, comparado com o código | [C] defeito na opção nova, corrigido com teste (§2). C e F já estavam corretas |
| Exceção não tratada | `resultado_da_prova` e o ciclo do renovador, nos 22, 23 e 25/12 | [C] o Traceback da captura oculta continua `saida_inesperada` sem a classificação; com ela, tratado |
| Prazos incompatíveis | A 480/510/600; C 660/720/780; F +240 confirmada | [C] replay #119: o `concluir` sempre chega antes do teto da API |
| Espera infinita / prova travada | prova que ignora SIGINT | [C] SIGTERM aos 960 s, `incerta/prazo_excedido` |
| Trava presa | `prova.lock` (flock, liberado pelo kernel); renovador não a segura | [C] sem mudança; o reinício vira `interrompida/reinicio_executor` |
| Processo órfão | encerramento só no PID da prova; o Chrome do executor é do serviço | [H] sem defeito reproduzido |
| Crescimento de logs e capturas | paradas 200 / 14 dias; `rn-*.log` podados; execuções 2000 linhas; eventos 3000 | [C] limitados. **Exceção:** `cookies/keepalive_history.tsv` sem limite (~160 KB/dia [S]), e `/history` lê o arquivo inteiro. Risco baixo para janeiro; sem PR (não houve falha) |
| Disco, memória | sem acesso ao servidor nesta rodada | [I] verificar na próxima janela (`df`, `docker stats`) |
| Estado residual do navegador | Chrome do executor ativo desde 18/12 | [I] sem evidência de defeito; reinício controlado antes da implantação (≥5 min antes de renovar) |
| Recuperação após reinício do servidor | `atual.json` → `interrompida`, sem reexecutar | [C] replay #119 |
| Código testado ≠ implantado | imagem `313671c5` = `9039eae` (verificado 26/12, antes da queda) | [C] para o executor; as integrações partem exatamente dos SHAs implantados |

## 9. Fase 9: plano de implantação

**Ordem dos PRs** (cada passo só depois do critério do anterior; nada aqui foi feito):

| Passo | O quê | SHA | Opções | Avança se | Para e volta se |
|---|---|---|---|---|---|
| 0 | Prova supervisionada única, fora da janela, do executor integrado com `RECONEXAO=1`, `REDE_CONFIRMACAO_LENTA=1` e `CLASSIFICACAO_TECNICA=1` | `343cf6d` | só no processo da prova, publicação 0 | login + 2 coletas 200, sem parada nova | qualquer parada nova: não repetir; analisar |
| 1 | API integrada com tudo novo desligado | `22ea516` | nenhuma nova | 1 abertura normal, pings 200 | diferença de comportamento → imagem anterior |
| 2 | Executor integrado | `343cf6d` | `RECONEXAO=1`, `REDE_CONFIRMACAO_LENTA=1`, `CLASSIFICACAO_TECNICA=1` | 2 aberturas sem parada nova | parada nova ou `incerta` → imagem `9039eae` |
| 3 | API: classificação técnica | `22ea516` | `CLASSIFICACAO_TECNICA=1` | repetição técnica só onde esperado | repetição em caso protegido → desligar |
| 4 | Prazos C (API, depois executor) | os mesmos | `PRAZOS_C=1` | 2 aberturas, prazo 660 visto no executor | estouro novo → desligar C |
| 5 | Extensão F (API, depois executor) | os mesmos | `EXTENSAO_VM=1` | só depois de medir VM longa em produção | — |

**Rollback:**
- opções: retirar a variável e fazer deploy do mesmo código;
- código: imagens atuais. API `9ed4a4c`; executor `313671c5`/`9039eae`, a preservar com tag antes do passo 1;
- a ordem inversa é sempre segura: desligar a API antes do executor.

Uma execução em andamento mantém o que recebeu; o estado gravado pelas versões novas é lido pelas antigas [C].

**Primeiras sete aberturas:**
1. 1ª abertura: passo 1 já feito na véspera; observar.
2. 2ª: passo 2 feito na véspera, ≥5 min antes de qualquer renovação.
3. 3ª: observar.
4. 4ª: passo 3.
5. 5ª: observar.
6. 6ª: passo 4.
7. 7ª: observar.

Em cada abertura, conferir:
- erro e evidência de cada execução;
- número de autenticações, que não pode passar de 3;
- bloqueios;
- horário em que cada módulo ficou pronto.

Nenhuma mudança em dia com incidente aberto.

**PRs redundantes (não fechados):**
- **#91**: já está no executor implantado.
- **#118, #124 e #115**: contidos no #123 / #125.
- **#121**: só o merge da execução fantasma; o conteúdo já está no #123.
- **#120**: contido no #122.
- **#125, #127, #123, #126, #122**: contidos nas integrações.
- **#117**: integração antiga, superada para janeiro. O #111 (Edge em branco) e o #112 (prontidão) **não** estão nas
  integrações novas.
- **#106**: fora (§6).

## 10. Riscos ainda sem solução

1. **Nada novo foi exercitado no Windows App real** [C]: a prova continua pendente.
2. **Taxa real do Reconectar** [I]: decisiva. Com a classificação, a falha custa no máximo o dia, não dois.
3. **Causas externas** (Office 365 em laço, SIAA fora, módulo vencido, recusa): ~10 % dos dias [S]. Esperam uma pessoa em
   todas as configurações.
4. **Frequência da VM longa** [I]: decide se a F vale a pena.
5. **Edge remoto em branco depois de reinício** (#111): fora das integrações. Mitigação operacional: ≥5 min entre
   reinício e renovação.
6. **Histórico do keepalive sem limite** [S]: baixo para janeiro.
7. **Feriados** não estão na agenda.
