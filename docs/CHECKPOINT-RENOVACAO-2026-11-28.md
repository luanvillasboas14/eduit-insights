# Checkpoint — renovação automática (28/11–05/12/2026)

## 30/12 (10:45, Brasília) — incidente do executor apagado e #132 em produção

**Estado:** API `main` 9e577a0, sem alteração. Executor `feat/executor-linux` `cd510af` (merge do #132, conteúdo idêntico a `ca20978`), no ar desde 10:26:03. As quatro opções do #135 ligadas; C e F desligadas; publicação 0 no serviço.

**Incidente**
- 29/12 20:13:58: a camada do provedor pediu o desligamento do servidor, que voltou às 20:14:54. O executor, com `restart: "no"`, ficou parado.
- 23:00: a limpeza diária do EasyPanel apagou o contêiner e a imagem. Volumes, segredos e configuração não foram afetados.
- 30/12 07:30: os dois módulos em HTTP 302, sem executor para renovar.
- 09:32: executor recriado em `194b072`, com autorização. Renovação automática em 5 min, uma execução, dois módulos publicados. Pings 200 às 09:38 e 09:44.
- Origem do pedido de desligamento: depende do provedor.

**Implantação do #132**
- Antes: sem renovação em andamento e sem consulta de aluno nos 3 min anteriores; imagem em arquivo conferida; caminho de volta validado sem aplicar.
- Um deploy. Só o contêiner do executor mudou. `unless-stopped`; `keep=true` no contêiner e na rede; mesmos volumes, permissões e bibliotecas.
- 15 min: 17 leituras, nenhum reinício, cerca de 530 MiB. Pings 200 nos dois módulos às 10:29, 10:35 e 10:41. Nenhum login.

**Recuperação** (em `/var/lib/siaa-retencao`, com SHA-256; tag no Docker não resiste às limpezas)
- `imagem-194b072-20261230`: versão anterior. `imagem-cd510af-20261230`: versão atual.
- `pre-recriacao-20261230`: volumes com o executor parado. `pre-132-20261230`: volumes e configuração antes do #132.
- Passos de volta: `linux/executor/IMPLANTACAO-132.md`, no `feat/executor-linux`.

**Sem comprovação real:** volta após reinício do servidor, passagem pela limpeza das 23h e renovação completa com o #132. Os dois primeiros foram ensaiados em Docker isolado.

**Próximo passo:** em 31/12, conferir que o contêiner (iniciado em 30/12 13:26:03Z) passou das 23h e que a renovação das 07:30 terminou. Copiar os dados das aberturas em 31/12 e 4/01.

## 29/12 — abertura de 28/12 conferida e auditoria das sessões concluída

- **Abertura de 28/12:** renovação das 07:30 concluída na primeira execução, os dois módulos de volta às 07:35:54. O SIAA mostrou "módulo indisponível" uma vez e o executor reabriu sozinho.
- **Auditoria:** `CICLO-DE-VIDA-SESSOES-2026-12-27.md`. Sem teto de 8 h; lote e horário das 18 h sem relação com as quedas; sinal de causa comum aos dois módulos.
- **Próximo passo:** copiar os dados em 31/12 e 4/01. Produção sem alteração.

## 27/12 (tarde) — trabalho offline, produção intocada

- **#132** (rascunho, `31ff87d`): atualizado sobre o #135. Simulação de 630 quedas sem nenhuma duplicidade. Corrigida uma lacuna: com a API fora durante o login, a credencial não era registrada.
- **Indicadores:** `ops/indicadores_aberturas.py`; linha de base em `ops/aberturas-antes-do-135.md`. **Copiar os dados em 31/12 e 4/01**, antes de a produção descartar.
- **Riscos de janeiro, por prioridade:** reinício automático, aviso fora do painel, queda diurna da sessão. Ver `CONFIABILIDADE-ABERTURAS-2026-12-27.md`.
- **Próximo passo:** ler o relatório do observador em 28/12, depois das 08:45. Só então decidir o #132.

## 27/12 (12:45, Brasília) — API #134 e executor #135 em produção

- **API:** `main` 9e577a0. **Executor:** `feat/executor-linux` 194b072, com reconexão, confirmação lenta, classificação técnica e OCR com uma thread. C e F desligadas; #132 fora.
- **Renovação:** ligada, versão 91. Abertura de segunda, 28/12, às 07:30, habilitada, sem depender de computador ligado.
- **Observador:** `siaa-observador.timer`, 07:25 a 08:45 de 28/12; relatório em `/var/lib/siaa-retencao/abertura-20261228/relatorio.md`.
- **Sem comprovação real:** clique em Reconectar, confirmação lenta e uma renovação completa pelo renovador novo.
- **Risco aberto:** se o servidor reiniciar, o executor não volta sozinho.
- **Próximo passo:** ler o relatório da abertura. Detalhes e volta em `IMPLANTACAO-EXECUTOR-JANEIRO-2026-12-27.md`.

## 15/12 (19:40) — #82 implantado no executor; Acadêmico e Financeiro recuperados

Ponto retomável. **Atualizado em 15/12/2026 19:40 UTC.** API sem alteração (`main`). Executor no merge `e3955801b8d7f199d3be9b8fc9b9c4473184f2ed`.

### Implantação
- Autorizado só o SHA `d4ef9ce80450c9d7cee5a994c979293b2b02f7cd`. A prova com publicação 0 foi feita de uma cópia isolada (18:30–18:37Z, rc 0, Acadêmico e Financeiro 200) e não foi repetida.
- Merge `e395580`, com pais `6bb4a03` e `d4ef9ce`. A árvore `dccb3c15` é idêntica à do candidato.
- **Backup:** `/var/lib/siaa-retencao/pre-exec-82-20261215` contém:
  - a imagem `sha256:88e0c2dd…`, com a tag `siaa-executor-linux:pre-82-20261215`, em `executor.tar.gz`;
  - montagens, flags, configuração do host, `compose.yml`, hashes de `/app` e o estado da renovação;
  - `SHA256SUMS`.
- **Renovação:** suspensa em v72 antes do merge, com execução, `atual.json` e trava livres. Retomada em v73 depois da conferência, com as funções iguais.
- **Deploy único** pela API do Easypanel às 18:56:19Z. A chamada estourou o tempo e não foi repetida. Imagem nova `sha256:a8f2e521…`, contêiner iniciado às 18:58:47Z.
- **Conferências:**
  - 40/40 arquivos de `/app` iguais ao merge. Mudaram `canvas_actions`, `login_actions`, `rede_limpa`, `renovador`, `windows_app_estado` (novo) e `siaa_login_states`.
  - Montagens e flags iguais. `SIAA_EVIDENCIA_TELA` ausente (desligada).
  - CDP Chrome/158; Xvfb, Chrome e renovador iniciados.
- **Windows App após a troca:** catálogo estável, aba carregada havia 54 s, numa leitura somente do DOM local e com a trava segura.

### PRs incorporados pelo #82 (não mesclar de novo)
- #75 (`3794106`), #76 (`ad89c07`), #78 (`3c848f3`), #80 (`dc09330`) e #81 (`7526f58`) estão todos contidos em `feat/executor-linux`.
- O GitHub marcou #75, #78 e #80 como mesclados. #76 e #81 foram fechados como incorporados.
- Continuam separados (API, não implantados): #70 → #77 → #79.

### Recuperação (concluída)
- A sessão livre foi confirmada pelo usuário. Antes do pedido: sem execução, sem `atual.json`, trava livre. O pedido foi feito uma única vez, sem Liberar.
- Execução `rn-79415fbf4decff7e2e40cc0fff731533`: "Renovar agora" com os alvos `["academico","financeiro"]`, criada às 19:24:30Z. Rodou de 19:24:59 a 19:30:33Z e terminou **concluida/completo**.
- **Windows App:** o estado inicial passou de `carregando` para `sessao_ativa` (estável). Login concluído aos 73 s, sem retomada e sem parada.
- **Acadêmico e Financeiro:** coleta ok, HTTP 200, sessão validada e publicação ok.
- **Pings seguintes:** 19:33:22Z e 19:38:30Z deram 200 e `disponivel` nos dois módulos (dois consecutivos).
- **Episódio** `ep-3a95e32a6eb41c28` encerrado às 19:30:33Z. Sem episódio aberto e estado `concluida`.
- **Alertas:** o incidente `renovacao:3a95e32a6eb4` foi recuperado às 19:30:56Z, e não há incidentes abertos.

### Observação de 72 h
- Unidade `siaa-observacao-72h` (systemd, sem rede, escrita só no diretório de saída), de 2026-12-15T18:58:47Z a 2026-12-18T18:58:47Z.
- Saída em `/var/lib/siaa-retencao/observacao-72h-20261215`.
- Registra:
  - disponibilidade por tempo dentro da agenda;
  - sessões e recuperações;
  - renovações automáticas e manuais por módulo, deduplicadas por id;
  - estados iniciais do Windows App, canvas, retomadas e indefinidos;
  - releituras;
  - falhas por classe;
  - orçamento, bloqueios e alertas.

## 07/12 (17:20) — Validação #63 + #64; prova integrada parou em `buscar ausente`

Ponto retomável. **Atualizado em 07/12/2026 17:20 UTC.** Produção igual (API `786a601`, executor `0a92dfc`).
Sem merge e sem deploy.

### Heads
- #63 `71686576b7ce561aa29a01bd00e937ccd68029de`
- #64 `3eeeab207fad825e7ccff574308ad6322d991018` (inclui o #63; acrescenta a parada diante de aba ambígua)

### Revisão e testes
- A reabertura usa a mesma `prova.lock` e o mesmo `deadline` da coleta.
- Não envolve login nem credencial e não cria execução.
- 83 testes focados OK (Acadêmico e Financeiro).

### Prova p64 (publicação 0, sessão livre confirmada pelo usuário)
- Parou em `academico_busca` com `buscar ausente`. O formulário estava com aluno carregado ("Limpar" sem "Buscar").
- Login não exercitado; o Financeiro não foi exercitado. O aviso não apareceu.
- A reabertura ficou validada só pelos testes e pelo experimento anterior.
- Não repetida. Retida em `/var/lib/siaa-retencao/prova-64-20261207`.
- Hipótese: a consulta funcional por HTTP com o mesmo JSESSIONID carregou o aluno no formulário.

### Risco em produção
- O mesmo caminho existe no `0a92dfc`: a próxima coleta do Acadêmico pode parar em `buscar ausente`.
- Recomendado tratar isso em PR separado antes do deploy do #63/#64.
- Roteiro do deploy único: comentário no #64.

## 07/12 (16:40) — Acadêmico renovado (`rn-06c7b5cf`); recuperação limitada em PR (#64)

Ponto retomável. **Atualizado em 07/12/2026 16:40 UTC.** Sem Liberar. Agenda, flags e política inalteradas.
Produção igual (API `786a601`, executor `0a92dfc`).

### Renovar agora (autorizado, único, só Acadêmico)
- Antes do pedido: sem execução, `prova.lock` livre, alvos de "Renovar agora" exatamente `["academico"]`.
- `rn-06c7b5cf` (16:24:06–16:25:55): login não exercitado (SIAA já autenticado).
- Buscar com 2 XHRs; sonda 200; consulta `found=sim loaded=sim login=nao`; publicação ok; estado `concluida`.
- Pings: Acadêmico 200 às 16:26:43 e às 16:31:59; Financeiro 200 nos dois.
- Episódio `ep-b8c4b6cf834af6f0` encerrado às 16:25:46. Orçamento preservado (1 execução); o Acadêmico ficou
  resolvido e desbloqueado.
- Alerta "Renovação SIAA bloqueada — Acadêmico" recuperado às 16:26:12. Só essa execução foi criada.

### PR #64 (`fix/reabertura-modulo-indisponivel`, head `1ed7cb5`, base #63)
- Fecha e reabre a aba do módulo uma vez, só diante do aviso reconhecido e com 120 s de prazo restante.
- Aviso de novo → para.
- Sem logoff, sem login e sem execução extra.
- 76 testes direcionados OK. Não mesclado, não implantado; depende do #63.

### Abertos sem merge
- #61, #63 e #64. Inscrições continua manual.

## 07/12 (15:55) — Acadêmico com "Funcionalidade indisponível"; diagnóstico #63 e ciclo único controlado

Ponto retomável. **Atualizado em 07/12/2026 15:55 UTC.** Sem Liberar, pedido manual, merge ou deploy. Agenda, flags
e política inalteradas. Produção igual à de 05/12 (API `786a601`, executor `0a92dfc`).

### Incidente `rn-385482d9` (14:28:56–14:30:24), retido em `/var/lib/siaa-retencao/incidente-20261207-1428`
- A coleta parou em `academico_busca` com `quantidade_1`: uma única XHR de 1,1 kB.
- A página mostrava "Funcionalidade indisponível no momento. Ao persistir, realizar o logoff e logon no SIAA."
- O keepalive do Acadêmico dava 302 desde 14:28:44; o Financeiro e o portal estavam vivos.
- O episódio `ep-b8c4b6cf834af6f0` está bloqueado no Acadêmico (`falha_execucao`).

### PR #63 (`diag/modulo-indisponivel`, head `7168657`, base `feat/executor-linux`): só diagnóstico
- Na parada do Buscar, a página é classificada como `modulo_indisponivel`, `sessao_expirada` ou `sem_aviso`.
- A quantidade de requisições fica registrada só como observação.
- `etapa_interrompida` passa a sair também na sessão expirada (`rn-dd1c339b`).
- 120 testes direcionados OK. Não mesclado, não implantado.

### Ciclo único controlado (15:49–15:51), retido em `/var/lib/siaa-retencao/ciclo-acad-20261207`
- Fechou só a aba Consulta Acadêmica, reabriu pelo menu, limpou a Rede e fez um Buscar.
- O aviso sumiu; vieram 2 XHRs 200; sonda 200 `provavel_vivo_200_jsf`; consulta `found=sim loaded=sim login=nao`.
- **Nada publicado**: a session-api continua com o cookie antigo do Acadêmico, em pausa.
- O Financeiro seguiu com 200 no keepalive às 15:53:28.
- Sem logoff, login nem MFA.
- Hipóteses em aberto:
  - se reabrir resolve sempre;
  - qual é a causa do aviso;
  - qual seria o efeito do logoff sobre o Financeiro.

### Pendências
- O episódio do Acadêmico continua bloqueado. A renovação ou o Liberar dependem de decisão do usuário.
- A recuperação automática limitada (uma reabertura por execução, sem logoff) não está implementada.
- #61 e #63 abertos, sem merge.

## 05/12 (20:52) — #62 implantado na API; episódio de 02/12 encerrado e alerta recuperado

Ponto retomável. **Atualizado em 05/12/2026 20:52 UTC.** Sem Liberar, sem renovação forçada e sem mudar agenda, flags
ou política.

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `786a601` (merge do #62; árvore `44dff94` = head `e0ca63839c75784cb7da45855d27442ec9e8b9eb`), no ar desde 20:46:41 UTC |
| API anterior | `7ed4869` (#55); imagens marcadas `:pre-api-62-20261205` |
| Executor | `0a92dfc` (#60), inalterado |
| Renovação | ativa, não suspensa, v60 (suspensa na v59 só durante o deploy); `renovacao_inscricoes=False` |

### Causa (comprovada e reproduzida com cópia do estado real)
- O episódio `ep-c1738514542bc86c` (02/12) gravava Acadêmico, Financeiro e Inscrições. Inscrições estava bloqueada
  (`nao_executado`) e teve a renovação automática desligada.
- O fechamento exigia todos os módulos gravados resolvidos, inclusive o desligado; o episódio nunca fechava.
- Sem módulo ativo pendente, o status chegava ao teste de orçamento (3/3): `bloqueada / orcamento_esgotado`.
  Não havia bloqueio global (`bloqueado=False`).
- "Renovar agora" voltava para todos os ativos quando nenhum ativo estava pendente.
- O alerta contava o bloqueio do módulo desligado.

### Correção (#62)
- Fechamento pelos módulos **ativos** presentes no episódio (episódio só com módulo desligado continua aberto).
- `episodio_encerrado` guarda `modulos_estado` e `orcamento` como estavam; o módulo desligado não resolvido fica em
  `fora_do_escopo`. Versão anterior ignora a chave.
- Alerta ignora bloqueio de módulo desligado.
- 7 testes novos (5 falham no código anterior); suíte da API 625 OK.

### Implantação (20:45–20:47 UTC)
- Head conferido; conteúdo reproduzido no servidor igual ao do commit (só CRLF da cópia Windows).
- Backup em `/var/lib/siaa-retencao/pre-api-62-20261205`: IDs das 4 imagens (tags `:pre-api-62-20261205`),
  montagens, flags, config v58, `renovacao_estado.json`, `alertas_estado.json`, `renovacao_execucoes.jsonl` (169 linhas),
  agenda e disponibilidade, com SHA256SUMS.
- Renovação suspensa (v59); `prova.lock` livre, sem `atual.json`, sem execução.
- Merge com `--match-head-commit`; sem build automático; um único deploy pela API do Easypanel (HTTP 200).
- Conferido: `renovacao.py` e `alertas.py` com o sha256 do merge nos 4 contêineres; montagens e flags iguais ao
  backup; `/health` ok; configuração restaurada (v60).

### Resultado
- Episódio encerrado às 20:46:54 (primeiro status depois do deploy). Resumo: orçamento 3/3 (`coleta_302=1`,
  `ultima_falha=coleta_falhou`); Acadêmico resolvido (2 tentativas), Financeiro resolvido (1), **Inscrições
  `resolvido=False`, bloqueada `nao_executado`**, em `fora_do_escopo`.
- Alerta "Renovação SIAA falhou" (aberto 02/12 20:39) recuperado às 20:46:42, no primeiro ciclo depois do deploy;
  nenhum aberto às 20:50:42.
- Pings 20:51:04: Acadêmico e Financeiro 200 `disponivel`; Inscrições 302 (manual).
- Status 20:51: `monitorando / sem_evidencia`, sem episódio, `automatica=[]`, `liberar=[]`.
- Execuções registradas: 169 antes e depois; nenhuma criada pela implantação.
- Sem episódio, "Renovar agora" oferece os módulos ativos (comportamento sem episódio, inalterado).

## 05/12 (20:30) — #60 implantado; "Renovar agora" do Acadêmico concluído e publicado

Ponto retomável. **Atualizado em 05/12/2026 20:30 UTC.** Sem Liberar e sem mudar agenda, flags ou política.

### Em produção agora
| Componente | Versão |
|---|---|
| Executor | `feat/executor-linux` `0a92dfc` (merge do #60; árvore `c42db75` = head `8c725258da570818651ef44e74e739c361522bcd`), imagem `9a54382a`, no ar desde 20:17:07 UTC |
| Executor anterior | `a590402` (#59), imagem `8d454f6e` (backup em `/var/lib/siaa-retencao/pre-exec-60-20261205`) |
| Renovação | ativa, não suspensa, v58 (suspensa na v57 só durante o deploy); `renovacao_inscricoes=False` |
| Inscrições | manual (renovação automática desligada pela API do Easypanel em 05/12) |
| #61 (diagnóstico da inicialização remota) | aberto, sem merge e sem deploy |

### O que o #60 muda
- Antes do Buscar: um Limpar na Rede e lista vazia confirmada em duas capturas.
- Um único Buscar; as requisições novas precisam de caminho esperado, tipo XHR, status 200 e posição estável em duas
  capturas. Quantidade validada por módulo: **Acadêmico 2, Financeiro 1** (as duas comprovadas em prova real).
- Escolha determinística (primeira de cima), reconferida antes da cópia. Tamanho da resposta não é critério; o atalho
  "200 já visível" saiu. Fora do comportamento validado, para com recorte sanitizado da lista da Rede.

### Provas com publicação 0 (contêiner, candidato em `/tmp/candidato-60`)
- **p60** (`8d37c80`): tela preta depois de Entrar; parada no limite de 20 s de estado desconhecido. A sessão abriu
  depois (fato); a duração não foi medida. Diagnóstico separado no #61. Prazo não alterado.
- **p60b** (`8d37c80`): Acadêmico parou com `trafego_concorrente` — um Buscar gera 2 XHRs (já previsto no HANDOFF §18).
- **p60c** (`8c72525`, 13:45:35–13:48:19 UTC, rc 0, 164 s, login não necessário): os dois módulos com limpeza
  confirmada, um Buscar, requisição nova (Acadêmico 1 de 2, Financeiro 1 de 1), cópia, cookie 200 autenticado e
  consulta 200 sem login. Evidências em `/var/lib/siaa-retencao/prova-60c-20261205`.
- Suíte completa na imagem do executor: 810 testes, as mesmas 10 falhas preexistentes; nenhuma nova.

### Implantação (20:12–20:17 UTC)
- Backup: imagem `8d454f6e` salva, montagens, flags, config v56, `renovacao_estado.json` e `alertas_estado.json`,
  com SHA256SUMS.
- Renovação suspensa (v57); sem execução, `prova.lock` livre, sem `atual.json`.
- Merge com `--match-head-commit`; um único deploy pela API do Easypanel (a resposta do cliente expirou em 60 s, mas o
  build já estava em andamento; não houve segundo disparo).
- Conferido: 6 arquivos do executor com o sha256 do merge; montagens e flags iguais ao backup; CDP ok (Chrome 158);
  renovador ativo; configuração restaurada (v58).

### "Renovar agora" do Acadêmico
- Antes: alvos exatamente `["academico"]`; Acadêmico `sessao_expirada` desde 19:44:28; sem execução.
- `rn-a9c51d2a` (20:18:03 pedido, 20:18:11–20:20:51): `concluida`, resultado `completo`. Login completo (7 ações),
  limpeza confirmada, 2 XHRs com a 1ª escolhida, coleta 200, aluno encontrado e carregado (4 iframes),
  **publicação 200**, validação autenticada. Primeira execução do #60 em produção.
- Ping depois da publicação: 20:26:59 Acadêmico 200 `disponivel` (o de 20:20:26 foi `pausa`, durante a execução).
  Financeiro 200 nos dois. O segundo ciclo não foi aguardado (encerrado pelo titular depois do primeiro).
- Inscrições `sessao_expirada` (manual, esperado).

### Pendências observadas
- O episódio `ep-c1738514542bc86c` continua `bloqueada / orcamento_esgotado` mesmo com Acadêmico e Financeiro
  `resolvido`; os alvos de "Renovar agora" passaram a `["academico","financeiro"]`. Nada enviado; sem Liberar.
- O alerta "Renovação SIAA falhou" de 02/12 20:39 continua aberto em `alertas_estado.json`.
- Às 13:36 rodou uma renovação automática (`rn-04907965`, código anterior) com sucesso, antes das provas.

## 02/12 (16:45) — Renovação manual dos três concluída; episódio e alerta fechados

Ponto retomável. **Atualizado em 02/12/2026 16:45 UTC.** Produção sem mudança desde a seção abaixo: executor
`acd46fc` (#58), API `7ed4869` e renovação v52 ativa. Sem deploy novo, sem Liberar e sem mudar agenda, flags ou política.

- **Antes do envio:**
  - o titular confirmou que a sessão remota estava livre;
  - `prova.lock` livre, sem `atual.json` e sem execução;
  - os três módulos expirados (15:48:52);
  - alvos de "Renovar agora" exatamente os três.
- **Pedido único `rn-3bb13282`** (16:27:49–16:33:49 UTC): `concluida`, resultado `completo`.

  | Módulo | Coleta e consulta | Publicação |
  |---|---|---|
  | Acadêmico | coleta 200; aluno encontrado e carregado, 4 iframes | 200 |
  | Financeiro | coleta 200; consulta 200 (0 vencidos, 0 a vencer, 30 pagos) | 200, vínculo `sonda_da_publicacao` |
  | Inscrições | limpeza confirmada; 1 requisição nova confirmada (**#58 validado em produção**); coleta 200; consulta `ping_ok` 200 | 200, vínculo `sonda_da_publicacao` |

  - Login local e remoto completos (7 ações remotas).
  - Os três com sessão validada.
- **Fechamento:**
  - episódio `ep-1985ec87216c2dbc` encerrado; status `concluida/renovacao_ok`;
  - alerta "Renovação SIAA falhou" recuperado às 16:34:07.
- **Pings depois da renovação:** 16:37:28 e 16:43:02, os três com 200 e `disponivel`, com rotação (Inscrições rotacionou
  no segundo ciclo).
- **Falha anterior (`rn-280df26f`, "Desconectado"):** a hipótese do deploy recente continua sem prova. Não houve
  desconexão com o pedido enviado 13 min depois do deploy e com a sessão confirmada livre.
- **Proposta de episódios** (módulo bloqueado não trava os demais): apresentada, **não implementada**.


## 02/12 (16:20) — #58 implantado; "Renovar agora" dos três parou em "Desconectado" do Windows App

Ponto retomável. **Atualizado em 02/12/2026 16:20 UTC.**

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `7ed4869` (#55), inalterada |
| Executor | `feat/executor-linux` `acd46fc` (merge do #58; árvore `1b74131` = head `0e82e2695da93324bdfc58beea0f552ebc78c2fe`), imagem `ba688be1`, no ar desde 16:14:19 UTC |
| Renovação | ativa, não suspensa, v52 (suspensa na v51 só durante o deploy) |
| Agenda, flags, política, painel, consumidor, #38 | inalterados |

### Implantação do #58
- **Antes do merge:**
  - head conferido;
  - backup em `/var/lib/siaa-retencao/pre-exec-58-20261202`: imagem `1880f31c` salva, montagens, flags, config v50,
    `renovacao_estado.json` e `alertas_estado.json`, com SHA256SUMS;
  - renovação suspensa (v51), sem execução, executor livre, `prova.lock` livre e sem `atual.json`.
- **Merge e deploy:**
  - merge com `--match-head-commit`;
  - um único Deploy no Easypanel.
- **Conferido depois:**
  - 5 arquivos do executor com o mesmo sha256 do merge (`rede_limpa`, `collect_flow`, `renovador`, `prova_sessao`,
    `network_panel`);
  - montagens e flags iguais ao backup (`SIAA_RENOVACAO=1`, `SIAA_SESSION_PUBLISH=0`);
  - CDP ok (Chrome 158), renovador ativo;
  - configuração restaurada.

### Pedido manual `rn-280df26f` (Acadêmico, Financeiro e Inscrições)
- **Antes do envio:**
  - os três expirados (302 às 15:48:52);
  - alvos de "Renovar agora" exatamente os três;
  - sem execução.
- **Envio:** a primeira tentativa foi recusada pela API com 400 (`pedido_id` exige 32 hex sem hífens) e **não criou
  pedido**. O único pedido criado saiu em seguida.
- **Execução** (16:15:23–16:15:48, `falhou`/`login_falhou`):
  - Conectar e "Entrar no recurso" (senha do recurso) foram feitos;
  - em seguida o canvas mostrou **"Desconectado — Sua sessão foi desconectada"** e a execução parou
    (`parado desconectado`), antes do Office 365 e de qualquer credencial remota;
  - nenhuma coleta e nenhuma publicação;
  - `publicacao_id` sem mudança.
- **Estado agora:**
  - episódio `ep-1985ec87216c2dbc` com os três módulos bloqueados (`falha_login`);
  - estado `bloqueada/revisar_e_liberar`;
  - alerta "Renovação SIAA falhou" aberto.
  - Nada foi repetido e Liberar não foi usado.
- **Diagnósticos** em `/var/lib/siaa-retencao/incidente-renov-20261202-1615`: log da execução, `renovador.log` e a
  captura da parada (`20261202T161547Z-703-login-decisao.png`, que mostra só o aviso do Windows App).
- **Hipótese não comprovada:** o pedido saiu cerca de 1 min depois do deploy. O contêiner antigo encerrou o navegador
  que mantinha a conexão remota aberta pelas provas (16:00–16:06), e o host remoto pode ter desconectado a conexão
  nova enquanto encerrava a anterior. Depois do #57, o pedido saiu 10 min após o deploy e o login completo passou.
  Também é possível que a sessão remota estivesse em uso por outra pessoa. Falta confirmar.
- **Não verificado:** o #58 em produção (a execução não chegou à Rede).


## 02/12 — #58 (nome da linha pela posição) pronto em PR; Acadêmico e Financeiro parados por orçamento

Ponto retomável. **Atualizado em 02/12/2026 16:10 UTC.** Produção inalterada desde 01/12 17:38 (API `7ed4869`,
executor `e863fdf`, renovação v50 ativa). Sem merge, deploy, Liberar ou pedido manual nesta rodada.

### #58 — luanvillasboas14/eduit-insights#58 (`fix/inscricoes-nome-icone`, head `0e82e2695da93324bdfc58beea0f552ebc78c2fe`)
- **Causa da parada de `rn-e037399b`:**
  - o OCR leu o ícone de documento como `QO`, e o nome ficou `qowsvcon01jsf`;
  - a única linha nova tinha 200 e documento, mas foi recusada como `nome_nao_exato`.
- **Correção:**
  - o ícone é separado pela **posição** na coluna Nome: fronteira em 16 px; ícone em x 1453–1467 e texto em 1473;
  - nada é removido pelo texto, e a comparação continua exata com `wsvcon01.jsf`;
  - uma leitura ambígua é recusada com `nome_ambiguo`;
  - requisição nova única, documento e 200 continuam exigidos.
- **Captura real da falha** guardada como fixture: `rede_inscricoes_icone_qo.png`, só o DevTools.
- **Segunda reprodução:** a linha selecionada da captura acumulada também lia `QO`. O teste antigo registrava a recusa
  como esperada e foi ajustado.
- **Testes:**
  - suíte completa com as mesmas 3 falhas e 9 erros da base `e863fdf` (759 testes), nenhuma nova;
  - os dois arquivos da Rede: 54 testes OK.
- **Provas com publicação 0, código 0:**
  - Inscrições isolada (15:59–16:03, login completo): uma linha nova `ok`, coleta 200 e consulta 200;
  - Acadêmico seguido de Inscrições (16:03–16:06, sessão já válida, sem novo login): Acadêmico 200 e aluno
    carregado; Inscrições com limpeza de 1 linha, linha nova `ok` e coleta e consulta 200.

### Por que Acadêmico e Financeiro não renovaram hoje (fato, código implantado)
- **Bloqueio:** `_elegivel_automatica` → `(False, "orcamento_esgotado")`.
  - Nenhum dos dois tem bloqueio próprio. Os dois estão `repetir=True`, com evidência fresca de `sessao_expirada`.
  - Numa simulação em memória com saldo 1, o resultado seria `aguardando_executor` com alvos `[academico, financeiro]`.
- **Orçamento:** é **por episódio**, e não por dia nem por módulo. O episódio `ep-1985ec87216c2dbc` (desde 30/11
  19:34) gastou 3 de 3:
  - `rn-8dea7652` (30/11 19:34, Acadêmico + Inscrições);
  - `rn-4ce04875` (30/11 19:50, Inscrições);
  - `rn-29bf270d` (01/12 10:30, Acadêmico + Financeiro, **bem-sucedida**).
  - As manuais (`rn-2b99d321` e `rn-e037399b`) não contam.
- **Por que o episódio não fecha:** Inscrições está bloqueado (`falha_execucao`). Com isso, as reexpirações usam o
  saldo do mesmo episódio:
  - Acadêmico em 01/12 18:56: 302 às 18:17, 200 às 18:44 e 18:49 (resolvido às 18:49:55) e 302 de novo às 18:56;
  - Financeiro em 02/12 10:30, cerca de 24 h depois do login de 01/12 10:34.
- **Status exibido:** `bloqueada/episodio_bloqueado/revisar_e_liberar`, com `aguardando_repeticao` = Acadêmico e
  Financeiro, mas saldo 0 e próxima tentativa nula. O keepalive mostra os três em "pausa" (espaçamento).
- **Saída:**
  - "Liberar", que dá orçamento novo; os alvos incluem os três;
  - ou um pedido manual, que não consome orçamento;
  - ou o episódio fechar quando Inscrições se recuperar (depende do #58 implantado).
  - Nada disso foi feito.
- **Observação de desenho, ainda não decidida:** um módulo travado mantém o episódio aberto e consome o orçamento
  dos outros, inclusive com execuções bem-sucedidas.


## 01/12 (tarde) — #57 implantado; pedido de Inscrições não enviado (alvos incluem Acadêmico)

Ponto retomável. **Atualizado em 01/12/2026 17:45 UTC.**

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `7ed4869` (#55), inalterada |
| Executor | `feat/executor-linux` `e863fdf` (#57, árvore `42722b0` = head `04316e78d558c9a032518729ae896fbb2de61e05`), imagem `1880f31c`, deploy 17:38 UTC; 23 arquivos iguais ao merge; montagens e flags iguais; CDP ok |
| Renovação | ativa, não suspensa (suspensa 17:3x–17:39 para o deploy), versão 50 |
| Agenda, política, painel, consumidor, #38 | inalterados |

### #57
- **Limpeza:** confirmação por leituras, até 5, com duas "vazia" seguidas. Antes era uma janela de 6 s, onde
  só cabiam duas leituras de 2,8–6,9 s cada.
- **Registro:** sanitizado, por leitura.
- **Botão Limpar:** só na barra da Rede identificada (âncora "Manter log") e com um único par gravação + Limpar.
  O link vermelho "(sair)" da página do SIAA tinha virado um segundo "botão de gravação" (prova das 15:58).
- **Prova final** (16:34–16:36, publicação 0) ok: limpeza, uma requisição nova, cópia, validação JSF `ping_ok`.
- **Interferência nas provas das 15:37 e 15:54:** a sessão remota estava em uso pelo titular (janela do Portal de
  Polos em primeiro plano). Fechei a janela com a autorização dele.

### Pedido manual — não enviado
- **Depois do deploy:** alvos de "Renovar agora" = `["academico", "inscricoes"]`, não só Inscrições.
- **Acadêmico:** reexpirou às 15:41:59 UTC e deu 302 às 16:40:03. Desde então está adiado pelo espaçamento
  ("pausa"), com `repetir=True`, e o episódio está bloqueado por Inscrições (`falha_execucao`).
- **Causa da reexpiração do Acadêmico:** não investigada. Houve reconexões e logins remotos das provas entre
  15:37 e 15:59, mas sem relação comprovada.
- Inscrições continua expirada e bloqueada. Não usei Liberar.

### Pedido manual Acadêmico + Inscrições (`rn-e037399b`, 17:48:50–17:53:06 UTC)
- **Antes do envio:** alvos exatamente `["academico", "inscricoes"]`, sem execução, trava livre. Pedido único
  enviado; Financeiro ficou fora.
- **Login:** completo, 7 ações.
- **Acadêmico:**
  - coleta 75 s, HTTP 200, consulta ok, publicado às 17:51:36 (`1cdca975`);
  - keepalive 17:52:49 e 17:59:57 com 200 (o segundo com rotação);
  - **resolvido 17:53:07**.
- **Inscrições:** limpeza confirmada (duas leituras pelo indicador), vazia antes do menu (rodapé), menu e
  formulário ok. Depois, exatamente **uma** linha nova, com 200 e tipo documento, mas `nome_nao_exato` nas seis
  leituras; parou em `inscricoes_abertura`. Nada copiado ou publicado.
  - **Causa:** lida na tela depois, sem clique. O ícone de documento foi lido como `QO`, e o nome ficou
    `qowsvcon01jsf`; a regra só descarta um "o"/"0" inicial.
- **Agora:** episódio bloqueado por Inscrições (`falha_execucao`); alerta "Renovação SIAA falhou" aberto.
- **Diagnósticos:** `/var/lib/siaa-retencao/incidente-renov-20261201-1748`. Sem repetição, sem Liberar.
- **Correção proposta (não feita, exige mudar código):** descartar o token do ícone (curto, à esquerda e separado
  do nome), mantendo a comparação exata `wsvcon01.jsf`.

### Backups
- Executor: `/var/lib/siaa-retencao/pre-exec-57-20261201` (imagem `00b5ad93`, tag `siaa-executor-linux:pre-57-20261201`).

## 01/12 — #56 implantado; recuperação manual de Inscrições falhou na limpeza da Rede

Ponto retomável. **Atualizado em 01/12/2026 15:15 UTC.**

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `7ed4869` (#55), inalterada |
| Executor `siaa-executor-linux` | `feat/executor-linux` `9a98a77` (#56, árvore `efddf8d` = head `f4d93a60a2a0f18401d45be03576b54b9113e936`), imagem `00b5ad93`, deploy 14:58 UTC; 23 arquivos `canvas_remote` iguais ao merge; montagens e flags iguais; CDP ok |
| Renovação | ativa, não suspensa (suspensa 14:54–14:59 para o deploy), versão 48 |
| Agenda, política de tentativas, painel, consumidor, #38 | inalterados |

### Antes (30/11 19:21–19:51 e 01/12)
- `rn-8dea7652` e `rn-4ce04875`: o Edge remoto está com "Manter log" marcado. Com várias linhas
  `wsvcon01.jsf` na Rede, `primeira_lista` copiou a mais antiga, e a validação deu 302. Inscrições ficou
  bloqueada por `orcamento_esgotado`.
- A queda da sessão publicada às 19:24 (302 às 19:34) é um problema distinto, **sem causa comprovada**.
- **#56:** Rede limpa (indicador ou rodapé "0 / N"), uma única requisição nova (nome exato, documento,
  200), reconferida na cópia, e impressão digital do cookie.
  - Prova 2 (30/11 21:02, publicação 0) ok: `jsessionid_sha256=8ae2897c58d1`, diferente da sessão
    que caiu.
- **01/12:** Acadêmico e Financeiro renovaram às 07:30 BRT. O Acadêmico teve um 302 passageiro às 14:06
  UTC (mesmo arquivo de cookie voltou a 200 às 14:13) e foi reconciliado sozinho às 14:21:56.

### Recuperação manual (pedido único `rn-2b99d321`, 15:00:01–15:02:26 UTC)
- **Antes do pedido:** alvos `["inscricoes"]`, sem execução ativa, Inscrições bloqueada e expirada.
  O pedido foi enviado com confirmação só de Inscrições.
- **Login:** completo, com 7 ações (o deploy reiniciou o Chrome). Rede aberta e filtro confirmado.
- **Parada:** `inscricoes_limpeza`, `limpeza_malsucedida`, com `linhas_antes=0`. Dentro da janela de 6 s,
  as leituras não deram duas vezes seguidas "vazia".
- **Sem publicação:** nenhum `POST /session/*`. Episódio `ep-1985ec87` bloqueado por `falha_execucao`;
  alerta "Renovação SIAA falhou" aberto. Não houve repetição nem Liberar.
- **Diagnóstico** (`/var/lib/siaa-retencao/incidente-insc-20261201-1500`), lido depois, sem clique:
  - lista vazia com o indicador; quatro leituras seguidas deram "vazia";
  - o tooltip "Limpar log de rede - Ctrl+L" confirma que o clique foi no botão certo;
  - o código não registra o estado de cada leitura intermediária, então **qual leitura falhou não está
    comprovado**.

### Backups
- Executor: `/var/lib/siaa-retencao/pre-exec-56-20261201` (imagem `6479e4ac`, tag
  `siaa-executor-linux:pre-56-20261201`, montagens, flags, config).

### Pendências
1. Registrar o estado de cada leitura da limpeza (sanitizado) e decidir a janela de confirmação com
   evidência, antes de nova tentativa.
2. Inscrições segue bloqueada. A recuperação depende de nova autorização.
3. 302 passageiros (Inscrições 30/11 16:20 e 18:24; Acadêmico 01/12 14:06) com o mesmo arquivo de
   cookie: causa não investigada.

## 30/11 (tarde) — Falha de Inscrições 16:20 UTC, #54 e #55, reconciliação implantada

Ponto retomável. **Atualizado em 30/11/2026 19:05 UTC.**

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `7ed4869` (#55, árvore `78048e1` = head `4a7f4e9`), deploy 18:19 UTC; hashes de `src` iguais a `main` em session-api, keepalive e alertas |
| Executor `siaa-executor-linux` | `feat/executor-linux` `0ce40ec` (#54, árvore `8a55e62` = head `cb882a8ca2279ee6373f64b0f1a2910be2b9364e`), imagem `6479e4ac`, deploy 18:52 UTC; 22 arquivos `canvas_remote` iguais ao merge |
| Painel / consumidor / #38 | inalterados |
| Configurações | `SIAA_RENOVACAO_INSCRICOES=1`, `SIAA_RENOVACAO_REPETICAO=1`, `SIAA_KEEPALIVE_ESPACAMENTO=1` (inalteradas) |
| Renovação | ativa, não suspensa (suspensa 18:18–18:20 e 18:51–18:53 para os deploys), versão 46; sem episódio |
| Agenda | versão 4, inalterada |

### Falha `rn-133e0333` (16:20:52–16:21:19 UTC, só Inscrições) — causa comprovada
- O SIAA já estava autenticado (0 ações), e a recuperação das 15:02 tinha deixado a aba e o item de Inscrições abertos.
- `open_rede` deduzia o módulo pelo filtro: `wsvcon01.jsf` virava "financeiro", e a tela foi recusada como
  "tela academica" antes de qualquer clique. Observado sem clique: `identified=inscricoes highlight=inscricoes`.
- A execução das 07:30 só passou por essa etapa porque a tela deixada era a do Financeiro.
- O renovador relatava `login_remoto` para uma falha de coleta.
- Artefatos em `/var/lib/siaa-retencao/incidente-inscricoes-20261130-1620`.

### PR #54 (executor) — implantado
- Mudanças:
  - módulo explícito em `open_rede`; Inscrições pode partir de qualquer um dos três módulos reconhecidos;
  - releitura estrita do campo do filtro (psm 7, 4x/2x, nome exato, outro filtro ou ambiguidade anulam);
  - etapa real `coleta:<etapa>` no log local (a API recebe `desconhecida`).
- Prova 1 (17:14): passou da tela, parou na confirmação do filtro. O OCR leu `wsveon01`; o recorte mostra `wsvcon01.jsf` correto.
- Prova 2 (18:00–18:02, `cb882a8ca2279ee6373f64b0f1a2910be2b9364e`, publicação 0): ponta a ponta ok,
  `releitura=wsvcon01jsf`, `ping_ok`, 114,7 s, sem publicar.
- Suíte: 705 testes, mesmas 9 falhas/erros pré-existentes da base.
- A primeira autorização trazia `…8cb2279…`, erro de transcrição meu no relatório. A implantação foi feita após a
  confirmação de `cb882a8ca2279ee6373f64b0f1a2910be2b9364e`. Antes do merge, conferi que o código desse SHA
  é idêntico ao da prova 2 (no contêiner) e ao da suíte final, sem commits posteriores.
- Deploy único às 18:52 UTC, com renovação suspensa, sem execução e com a trava livre:
  - volumes de perfil e estado e `/segredos` (somente leitura) preservados;
  - flags iguais (`SIAA_RENOVACAO=1`, `SIAA_SESSION_PUBLISH=0`);
  - CDP ok, renovador ativo `7b990515`.
- Configuração restaurada às 18:53. Keepalive 18:59:39: três módulos 200, `ping_ok`. Alertas abertos: 0.

### PR #55 (API) — implantado
- Os commits por compare-and-set devolvem o hash gravado. O keepalive registra, por sonda, a versão testada e a persistida.
- A renovação encadeia as sondas: a persistida é a atual, e a segunda sonda testou a persistida pela primeira.
- Antes, com o `TS01` rotacionando a cada 200, a reconciliação nunca fechava episódio.
- Suíte da API com as três flags em 1: 618 OK. Os testes de reconciliação exercitam a política ligada
  (`repeticao_ativa()` verdadeiro em 154 consultas, 26 reconciliações, 4 fechamentos).

### Observado depois do deploy (só leitura, `observacao.log` no backup)
- 18:24:15: Inscrições 302 (ping com sinal de login, confirmado por GET), o mesmo padrão das 16:20. Os
  outros dois módulos deram 200.
- 18:31:53: 200 com rotação; testou `f38882e5` e gravou `fdc857d1` (= atual). A cadeia começa.
- 18:39:23: 200 com rotação; testou `fdc857d1` (= a gravada pela primeira) e gravou `842ec502` (= atual).
- **18:39:53: episódio `ep-9d4eb5a4` encerrado automaticamente**, sem execução, sem Liberar e sem alterar o
  orçamento. Alerta `c74b48c3` recuperado ("normalizado às 15:40 BRT, aberto às 13:21 BRT").

### Backups e rollback
- API: `/var/lib/siaa-retencao/pre-api-55-20261130` (estado, config, imagens; tags `:pre-55-20261130`).
- Executor: `/var/lib/siaa-retencao/pre-exec-54-20261130` (imagem `6bca69dc`, tag `siaa-executor-linux:pre-54-20261130`, montagens e flags).

### Pendências
1. Observar a próxima execução real do executor com o #54. A renovação automática só roda quando um módulo expira e
   a tela pode partir da aba de Inscrições.
2. **302 passageiro de Inscrições** (16:20 e 18:24): nos dois casos, a mesma sessão volta ao 200 cerca de
   8 min depois, sem republicação. Acadêmico e Financeiro deram 200 nos mesmos ciclos. **Causa não
   investigada.** Houve uso do navegador remoto antes (15:02 e 18:00–18:02), mas sem relação comprovada.
3. O histórico rotula o adiamento por espaçamento como `pausa_indisponibilidade` (cosmético).
4. Itens do painel (lock_timeout, healthcheck) continuam abertos.

## 30/11 — Falha de Inscrições na execução das 07:30, correções e recuperação

Ponto retomável. **Atualizado em 30/11/2026 15:10 UTC.**

### Em produção agora
| Componente | Versão |
|---|---|
| API `eduit_insights` | `main` `ca13e99` (#53, árvore `1a4da8a`), deploy 14:43 UTC |
| Executor `siaa-executor-linux` | `feat/executor-linux` `d7e409e` (#52, árvore `45d3e3f`), imagem `6bca69dc`, deploy 14:47 UTC |
| Painel | inalterado (`144e280`) |
| Configurações | `SIAA_RENOVACAO_INSCRICOES=1`, `SIAA_RENOVACAO_REPETICAO=1`, `SIAA_KEEPALIVE_ESPACAMENTO=1` (inalteradas) |
| Renovação | ativa, não suspensa, versão 42 (restaurada 14:58); sem episódio |
| Agenda | versão 4 (seg–sáb 07:30–23:51 BRT), inalterada |

### Execução `rn-b9190142` (30/11 07:30 BRT) — fatos
- Os três módulos vencidos às 10:30:09 UTC; renovação automática dos três; login 76 s; Acadêmico e
  Financeiro coletados e publicados. Inscrições parou em `inscricoes_menu` (33,4 s): `fatos captura 73
  formulario=nao aba=ausente destaque=inscricoes … motivo=formulario ausente`.
- A captura do instante da recusa (gravada então na pasta do código, preservada em
  `/var/lib/siaa-retencao/rn-b9190142-20261130`) mostra só a aba "Início": a consulta não tinha aberto
  8 s depois do clique no item.
- **Causa: não comprovada.** Não dá para distinguir lentidão de clique sem efeito.
- Bloqueio sem repetição: conforme a política (`coleta_falhou` só repete com HTTP 302).
- Inscrições bloqueada sondada a cada 5–8 min (17 pings 302): o espaçamento só valia para os automáticos.

### Correções implantadas
- **#53 (API):** espaçamento também para Inscrições renovável. Efeito observado: ping 14:48:45 (302)
  agendou a próxima sonda para +15 min; ciclo 14:53:51 adiou Inscrições sem tocar o SIAA, com
  Acadêmico e Financeiro sondados normalmente.
- **#52 (executor):** Inscrições espera até 20 s pelo formulário (relendo, sem novo clique); recusa grava
  recorte sanitizado em `/estado/diagnostics/paradas`. Prova controlada dos três módulos (publicação 0,
  12:38 UTC) aprovada em 286 s — confirma o fluxo, não a causa.
- Política de repetição de `coleta_falhou` **não alterada**.

### Recuperação (pedido único "Renovar agora", 14:58:46 UTC)
- Estado relido antes: Inscrições expirada e bloqueada, sem execução, `alvos.renovar_agora=['inscricoes']`.
- `rn-3dea932a` (manual, só Inscrições): 188,9 s; login 7 ações (90,7 s); menu 36,8 s; coleta 84,8 s;
  `ping_ok`; publicação ok (recibo consistente, origem `publicacao`); validação JSF imediata `ping_ok`.
- Keepalive 15:06:32: três módulos 200; Inscrições `ping_ok` modo JSF; ritmo normal restaurado; episódio
  encerrado; alertas zerados. Acadêmico e Financeiro não incluídos.

### Backups
- API: `/var/lib/siaa-retencao/pre-api-53-20261130-esp` (tags `:pre-53-20261130-esp`).
- Executor: `/var/lib/siaa-retencao/pre-exec-52-20261130-esp` (`siaa-executor-linux:pre-52-20261130-esp`).

### Pendências
1. Observar a próxima renovação automática com os três módulos (07:30 BRT): se Inscrições recusar de novo,
   a captura sanitizada agora fica em `paradas`.
2. Histórico rotula o adiamento por espaçamento como `pausa_indisponibilidade` (cosmético).
3. Itens da revisão de estabilidade do painel (lock_timeout, healthcheck) continuam abertos.

## 29/11 — Inscrições: publicação validada e automação ativada

Ponto retomável. **Atualizado em 29/11/2026 15:10 UTC.**

### Em produção agora

| Componente | Versão | Observação |
|---|---|---|
| API `eduit_insights` | `main` `755fd6f` (#50); recriada 15:07 UTC para a configuração | `SIAA_RENOVACAO_INSCRICOES=1` (session-api, keepalive, alertas); repetição=1, espaçamento=1 |
| Executor `siaa-executor-linux` | `feat/executor-linux` `606eace` (#51), imagem `137e10e9` | renovador ativo; publicação só no processo filho |
| Painel | imagem `cfa478ac` = `master` `144e280` (#165, contém o #167) | saudável desde 12:46; **sem novo deploy** |
| Renovação | ativa, não suspensa, versão 40 (restaurada 15:08) | sem execução, sem episódio, trava livre |
| Agenda | versão 2, seg–sáb 07:30–23:51 BRT | domingo: fechada; não alterada |

Valores efetivos lidos pelo próprio código: session-api e keepalive com `inscricoes=True`,
`modulos_ativos=(academico, financeiro, inscricoes)`, repetição e espaçamento `True`; alertas com
`inscricoes=True` e repetição `True` (espaçamento não é repassado aos alertas, como antes). Status:
`funcoes.renovacao_inscricoes=true`; `alvos.renovar_agora` inclui Inscrições.

### Inscrições
- **Publicação validada agora** (prova única com publicação ligada, 15:03–15:05 UTC, código
  implantado do executor, `prova.lock` da própria prova, renovação suspensa): login completo 93,9 s
  (7 ações remotas), coleta 66,8 s (Rede 18,8; recarga 4,5; menu 31,1; confirmação 2,8; abertura 1,8;
  cópia 7,8), `ping_ok`, `publicacao inscricoes ok http=200 vinculo=sonda_da_publicacao`; total 169,9 s.
  Recibo: `publicacao_id` novo, versão consistente, origem `sonda` (a sonda síncrona da API rotacionou).
  **Validação JSF imediata** do cookie publicado, sem gravar: GET + ping `ping_ok`, HTTP 200,
  `formParametros`. Acadêmico e Financeiro intocados.
- **Pendente:** confirmação pelo **próximo keepalive agendado (segunda 30/11 07:30 BRT, 10:30 UTC)**
  e renovação automática de Inscrições por **expiração natural** (ainda não observada).
- Serviço consumidor (`banco_inscricao`) não usa esta sessão (usa cURL próprio do `svrel28.jsf`).

### Incidente do painel (#167) — causa **não comprovada**
- 03:21 UTC: deploy automático do #167 (imagem `24d99180`); o web parou logo após "Suporte
  Comercial: logins sem cadastro" (porta interna e domínio sem resposta). 03:26: reinício único só do
  web → mesmo ponto. 03:32: rollback de web e worker para `04c99eca` → 200. Logs em
  `/var/lib/siaa-retencao/painel-167-regressao-20261129` (root, 0700).
- **Fatos:** a parada foi dentro das ~20 etapas de DDL de `app.py` (as subidas saudáveis passam nelas
  em ~0,2 s); em ambiente isolado (rede interna, Postgres descartável, web+worker juntos) a imagem
  `24d99180` responde em 3 s; desde 12:46 a imagem `144e280`, que contém o #167 (hashes iguais), está
  saudável.
- **Correção (29/11 15:35):** a frase anterior "Postgres sem registro entre 03:15 e 03:40" foi checada no
  Postgres local errado (`banco_banco`); o banco do painel é o `dcz_sync`, em outro servidor. Não há
  log desse banco nesta investigação. Nele: `lock_timeout=0`, `statement_timeout=0`,
  `idle_in_transaction_session_timeout=0`, `log_lock_waits=off` (uma espera por trava na subida não
  tem limite nem deixa log). O worker faz `import app` e executa as mesmas 39 alterações de tabela que
  o web, ao mesmo tempo; os serviços atualizam com `start-first`, sem healthcheck.
- **Hipótese (não confirmada):** espera por trava/conexão no banco de produção durante o DDL de
  subida. Sem log que a confirme, não é causa. Menor correção proposta: `SET lock_timeout` nas
  conexões de inicialização + healthcheck `/login` no serviço web (com `FailureAction: rollback`).
- Reversão mfpi1209/dcz-crm-sync#168 **fechada sem merge** (o #167 permanece em produção).

### Backups e rollback
- API: `/var/lib/siaa-retencao/pre-insc-api-20261129-insc` (imagens `:pre-insc-20261129-insc` + estado).
- Executor: `/var/lib/siaa-retencao/pre-insc-exec-20261129-insc` (`siaa-executor-linux:pre-insc-20261129-insc`).
- Painel: `painel-rollback:banco_painel_{eduit,worker}-pre-167` (`04c99eca`).
- Desligar Inscrições: remover/zerar `SIAA_RENOVACAO_INSCRICOES` no ambiente do Compose e recriar
  (estado gravado continua legível nos dois sentidos).

### Pendências
1. **Segunda 30/11 07:30 BRT:** primeiro keepalive — confirmar os três módulos (Inscrições com a sessão
   publicada às 15:05).
2. Observar a primeira renovação automática de Inscrições por expiração natural.
3. Próxima subida do painel: observar; considerar ligar o log de espera por trava no Postgres.
4. Linha do renovador 29/11 08:00 UTC `sondar falha=ReadTimeout` (isolada; observar).
5. #38 separado; PRs de documentação #42, #35 e este (#48) abertos.

## Implantação de #49 + #166 (28/11/2026, 22:37–22:43 UTC)

| Etapa | Resultado |
|---|---|
| Pré-condições | SHAs conferidos (`62c73299…` e `d871f464…`); config antes: ativa, não suspensa, versão 34; suspensa às 22:37 (versão 35); sem execução, trava livre, sem `atual.json` |
| API #49 | merge `95d4702` (árvore = `62c7329`); um deploy do Compose `eduit_insights` às 22:38:19 |
| Conferência API | hashes de `src/` = `main`; `/health` ok; `funcoes` = `{repeticao_automatica: true, espacamento_pings: true}`; keepalive true/true, alertas repetição true (espaçamento não é repassado aos alertas, como no #47); volume `cookies` montado; agenda versão 2 inalterada; históricos 5049/95 linhas preservados |
| Painel #166 | merge `1706cb0`; workflow `Deploy EasyPanel` 46197714306 sucesso; contêineres `painel_eduit`/`painel_worker` recriados 22:41:22 (imagem `04c99eca`) |
| Conferência painel | `conexao_siaa.js`, `routes/conexao_siaa.py` e o template iguais a `master`; JS servido com `no-cache` e com `csRnFuncoesKv`; rota real `/api/conexao-siaa/renovacao/status`: admin 200 com `funcoes` true/true, comercial e sem sessão 403 |
| Restauração | 22:42:01: ativa, não suspensa (versão 36: o contador sobe a cada gravação) |
| Próximo keepalive | 22:42:48: Acadêmico 200, Financeiro 200; sem espaçamento; alertas sem incidente; status `monitorando`, sem episódio |

- Inscrições seguiam `302 sessao_expirada` antes da implantação (22:35) e depois (22:42); não
  foram alteradas.
- **Conferência visual pendente:** não havia sessão autenticada no painel (o navegador caiu em
  `/login`).
- Validação pré-implantação: session-api real → rota do painel → JS real em 10 cenários
  (saudável, tentativa agendada, bloqueio, recuperação parcial, API `1f26756` e `f75da78`).

### Rollback desta implantação

- API: `/var/lib/siaa-retencao/pre-api-49-20261128` (imagens session-api `6ba32b93`, keepalive
  `7fabf4e9`, alertas `1ecdeb3c`, insights-api `6be9adac`, tags `:pre-api-49-20261128`, `docker
  save` + estado + SHA256SUMS). Reverter o merge `95d4702` em `main` **e** fazer um deploy. O #49
  não grava estado novo (só leitura das flags).
- Painel: tags `painel-rollback:banco_painel_eduit-pre-166` e `…worker-pre-166` (imagem
  `2cfbe720`, de `1073651`). Reverter o merge `1706cb0` em `master` dispara o deploy anterior.

## Implantação anterior por etapas (28/11/2026, até 22:05 UTC)

| Componente | Versão | Implantado (UTC) |
|---|---|---|
| API `eduit_insights` | `main` `1f26756` (#43, #45, #46, #47); imagens session-api/keepalive/alertas recriadas a cada ativação, insights-api `6be9adac` | 21:31 (código), 21:50 e 21:55 (flags) |
| Executor `siaa-executor-linux` | `feat/executor-linux` `d9f7200` (#44); imagem `e2f946ba` | 21:44 |
| Painel `painel_eduit`/`painel_worker` | `master` `1073651` (dcz-crm-sync#164), deploy pelo workflow | 21:47 |
| `SIAA_KEEPALIVE_ESPACAMENTO` | `1` em session-api e keepalive | 21:50 |
| `SIAA_RENOVACAO_REPETICAO` | `1` em session-api, keepalive e alertas | 21:55 |
| Configuração da renovação | ativa, não suspensa (versão 34; mesmos valores de antes) | — |

As flags ficam nas variáveis do Compose no Easypanel (`.env` do projeto, junto com o
`SIAA_SESSION_TOKEN`, preservado). Cada recriação foi feita com a renovação suspensa, sem execução
ativa e com a trava livre; a configuração anterior foi restaurada depois de cada etapa.

### Verificações feitas (sem forçar expiração, falha, login, renovação manual ou Liberar)

- Hashes do código em produção iguais a `main`/`feat/executor-linux`; árvore de `main` igual ao
  conjunto testado (`14defce`).
- Valores efetivos lidos pelo próprio código em cada serviço (`repeticao_ativa`, `ativo`).
- `/health`, `GET /renovacao/status` (também pela rota do painel), agenda inalterada, volumes
  `cookies`/`perfil`/`estado` montados, `/segredos` somente leitura, executor sondando a API nova.
- Keepalive depois de cada etapa: 200 nos dois módulos (21:35, 21:47, 21:54, 22:01); sem
  espaçamento registrado (nenhum módulo expirado/bloqueado).
- Alertas sem incidente; painel servindo o JS novo (`csRnVisaoModulos`) e a rota da renovação.

### Ainda depende de execução natural (não comprovado só pela implantação)

- Relato do executor com `evidencia` (classe + etapa + credencial) aceito pela API.
- Visão por módulo, orçamento, próxima tentativa/verificação e confirmação de recuperação no
  painel (só aparecem com episódio aberto); conferência visual da tela exige login no painel.
- Repetição automática (espera de 5/15 min, conferência, orçamento de 3) e espaçamento dos pings
  de módulo bloqueado/aguardando.
- Alertas por transição (abrir só com ação manual; não abrir durante a espera).
- Estabilidade das renovações automáticas nas próximas janelas da agenda.

### Backups e rollback

- API: `/var/lib/siaa-retencao/pre-api-43-47-20261128/` (imagens dos 4 serviços com tag
  `banco_eduit_insights-<serviço>:pre-api-43-47-20261128`, estado e SHA256SUMS).
- Executor: `/var/lib/siaa-retencao/pre-exec44-20261128/` (imagem com tag
  `siaa-executor-linux:pre-exec44-20261128`, estado e SHA256SUMS).
- Desligar a política: trocar `SIAA_RENOVACAO_REPETICAO=1` por `0` (ou remover a linha) nas
  variáveis do Compose e fazer deploy; idem `SIAA_KEEPALIVE_ESPACAMENTO`. Efeito na próxima
  transação; o estado continua legível.
- Voltar o binário da API: se houver classes novas ou `orcamento_esgotado` gravados, rodar antes
  `python -m src.renovacao_rebaixar --aplicar` com a API nova no ar; depois retaguear as imagens
  de backup e `docker compose up -d --no-build --force-recreate`; reverter os merges em `main`.
  Nunca restaurar o backup antigo do estado.
- Executor: retaguear a imagem de backup e `compose up --no-build`; reverter o merge #44.
- Painel: reverter o merge em `master` (o workflow reimplanta).

## Antes da implantação (registro de 28/11, até 21:30 UTC)

| Componente | Versão |
|---|---|
| Executor `siaa-executor-linux` | `feat/executor-linux` `b8b11c3` (#39, #40, #41); imagem `376ea0c3` |
| API `eduit_insights` (session-api + keepalive) | `main` `f75da78` (#36) |
| Política de repetição | inexistente em produção (1 tentativa automática por módulo) |

## PRs abertos desta sequência

| PR | Repositório / base | Branch | Head | Depende de |
|---|---|---|---|---|
| #43 API: contrato + política (desligada) | eduit-insights / `main` | `feat/renovacao-repeticao-contrato` | `a5fc9c9` | — |
| #44 Executor: classes + evidência | eduit-insights / `feat/executor-linux` | `feat/executor-classificacao-login` | `971dba4` | #43 implantado antes |
| #45 Keepalive: pings espaçados (desligado) | eduit-insights / branch do #43 | `feat/keepalive-espacamento-modulo` | `ebe6755` | #43 |
| #46 API: visão por módulo + alertas | eduit-insights / branch do #45 | `feat/renovacao-visao-modulos` | `b7c743e` + este checkpoint | #45 |
| [mfpi1209/dcz-crm-sync#164](https://github.com/mfpi1209/dcz-crm-sync/pull/164) painel | dcz-crm-sync / `master` | `feat/conexao-siaa-visao-modulos` | `74623b4c687c98611f8788c21a3454538c0295a6` | compatível com API antiga |
| [#47](https://github.com/luanvillasboas14/eduit-insights/pull/47) Compose: flags repassadas (padrão 0) | eduit-insights / `main` | `chore/compose-flags-renovacao` | `b5abb8db51313b15d9ca3a8538636ee88fab312e` | — (independente) |
| #42 docs (recuperação #41) | eduit-insights / `feat/executor-linux` | `docs/recuperacao-pr41-20261127` | `c6367fd` | — |
| #38 (separado, não mexer) | — | — | — | — |

## Produção observada (28/11, só leitura)

- Sem mudança de versão: executor `b8b11c3`, API `f75da78`, nenhuma flag nova nos contêineres.
- Renovações depois do #41: `rn-6ad69bf0` (27/11 23:41, manual, ok), `rn-8a31c3da` (28/11 10:30,
  automática, ok) e `rn-3b15eeb0` (28/11 21:04, automática, só Financeiro, ok).
- A sessão renovada às 10:34 UTC respondeu 200 nos dois módulos até 20:56 UTC (mais de 10 h): o
  "teto de ~8 h" não se confirmou neste dia (era inferência).
- **Financeiro 28/11 (fatos):**
  - 20:56:16 UTC ping JSF 200 (`ping_ok`).
  - 21:03:41 UTC 302, `login_confirmado_get` (sessão expirada confirmada por GET), sem rotação
    (versão sondada = a do ping anterior). Acadêmico 200 no mesmo ciclo e em todos os seguintes.
  - Renovação automática `rn-3b15eeb0` só do Financeiro: 21:04:03–21:06:57 UTC; login concluído
    (a janela já estava maximizada: só espera, sem clique), `financeiro_menu` ok, coleta 200,
    consulta 200 sem login, publicação ok, sessão validada; episódio encerrado às 21:06:57.
  - 21:10:18 UTC 200 (`visao_aberta`, GET inicial) com a versão publicada (`publicacao_id` novo).
  - Classificação: **recuperação por renovação** (houve 302 confirmado, execução e publicação
    nova antes do 200), não indisponibilidade temporária (não houve 5xx/rede nem 200 na mesma
    versão). Causa da expiração do Financeiro: **sem evidência** (o Acadêmico, da mesma
    renovação de 10:34, continuou válido).

## Testes (último resultado)

- #43: 562 OK (legado 430 + política 132).
- #44 (contêiner da imagem implantada): 648 executados, 627 aprovados; falhas/erros idênticos à
  base (606/625); integrações com #43 `a5fc9c9` e com a API antiga `f75da78` aprovadas (locais).
- #45: 573 OK, com e sem `SIAA_KEEPALIVE_ESPACAMENTO=1`.
- PR 4 API: 582 OK; integração com o painel novo (11 testes) OK.
- PR 4 painel: 38 testes Python + 5 harnesses JS OK (inclui confirmações de Renovar agora/Liberar).

## Revisão conjunta #43–#45

- **Conferência antes da tentativa.** A API (#43) só atribui a repetição com uma sonda de sessão
  expirada **posterior** a `orcamento.proxima_em`. O keepalive (#45) não pinga o módulo até
  `proxima_em` e, nessa hora, volta ao ritmo normal: a primeira sonda depois dela é a conferência.
  A tentativa sai no ciclo seguinte (até 5–8 min depois de `proxima_em`). Requisito:
  `SIAA_RENOVACAO_REPETICAO=1` também no keepalive; sem ela o módulo cai na escada de 15 min e a
  conferência pode atrasar até 15 min (não pula etapa). Agenda fechada adia.
- **Retomada dos pings após publicação.**
  - Publicação pela execução: módulo resolvido → ritmo normal.
  - Semeadura manual (hash novo): #45 devolve o ritmo normal até a sessão publicada aparecer
    expirada; com a política, a confirmação exige duas sondas autenticadas e sai em ~2 ciclos.
  - **Lacuna encontrada e corrigida no PR 4 (API):** o espaçamento por 503 isolado (#43) não era
    zerado por publicação. Agora `save_module_cookies` sem `expected` (publicação) limpa esse
    espaçamento; a rotação do keepalive (com `expected`) não limpa.

## Pendências

1. Revisão humana e merge de #43 → #45 → PR 4 API (empilhados) e #44; painel independente.
2. Casos reais ainda não observados: senha/código recusados, conta bloqueada, desafio expirado
   (só testes sintéticos). Conferir as frases quando aparecerem (capturas por parada preservadas).
3. Testes preexistentes falhando no executor (`test_canvas_login_actions` 6 erros,
   `test_probe_origin`, `test_prova_producao` 2, `test_ciclo_vida_executor` 1) — fora do escopo.
4. Estabilidade automática: observar as próximas janelas da agenda.
5. #38 segue separado.

## Bloqueios para a ativação

- Resolvido por #47: o Compose não repassava as flags (o keepalive não tinha `environment`).
- Pilha #43 → #45 → #46 com bases em ramos: mesclar #43 em `main` e retargetar #45/#46 (um só deploy
  da API no fim).
- O merge do painel (#164) em `master` **implanta** automaticamente.
- `eduit-insights` sem CI nos PRs: resultados de teste são os locais/contêiner registrados.

## Ordem de implantação e ativação

1. **API** com #43 + #45 + #46 + #47 (flags em 0). Conferir status, agenda, suspensão,
   `concluir` do executor atual aceito. Efeitos imediatos: espaçamento por 503 isolado; visão por
   módulo no status; alertas iguais aos de hoje (política desligada).
2. **Executor #44.** Conferir relato com `evidencia` aceito.
3. **Painel** (mfpi1209/dcz-crm-sync#164) — compatível também com a API antiga. Atenção: o merge em
   `master` desse repositório **dispara deploy automático** (workflow `deploy-easypanel.yml`); o PR
   em si só roda verificações (o job de deploy não roda em `pull_request`).
4. **Observação** com tudo desligado: classificação e evidência contra falhas reais.
5. **Ligar** `SIAA_KEEPALIVE_ESPACAMENTO=1` no keepalive.
6. **Ativar por último** `SIAA_RENOVACAO_REPETICAO=1` na session-api **e** no keepalive.

Rollback: desligar as flags (efeito na próxima transação). Voltar o binário da API exige antes
`python -m src.renovacao_rebaixar --aplicar` se houver classes novas ou `orcamento_esgotado`
gravados; nunca restaurar backup antigo do estado.

## Rodada noturna 16→17/12 (estabilização; sem deploy, sem merge, sem prova)

**Estado em 17/12 01:17Z (só leitura):**
- Acadêmico disponível desde a publicação de 16/12 20:59:32Z, cerca de 4 h 15 min, com todos os pings 200.
- Financeiro em pausa, após 302.
- Episódio `ep-8e3b6db2667b0a0b` bloqueado, 3/3.
- Observador de 72 h vivo (PID 1216088), sem alteração.

### Descobertas comprovadas

1. **Reaproveitamento:** das 19 execuções que reaproveitaram o portal, só 1 tem sessão expirada comprovada (probe 302, rn-943c004f).
   - 7 pararam em falhas de interface ou cópia já corrigidas (#54, #56, #60, #68, #86).
   - 6 são indeterminadas e 5 publicaram.
   - A premissa da v1 (P_REUSO 2/19, toda falha tratada como 302) estava errada.
2. **"formulário ausente" depois do menu:** as duas ocorrências recentes (rn-58fdeaab, Acadêmico; rn-9beb54ba, Financeiro) eram o aviso do SIAA "Funcionalidade indisponível no momento".
   - A etapa do menu não reconhecia o aviso; só o Buscar reconhecia.
   - rn-643e1b9e era carregamento lento, já tratado pelo #59.
3. **Horário:** 28 das 30 quedas do Acadêmico ocorreram entre 10:00 e 19:00 BRT, que concentram 61% das horas vivas.
   - Das 19:00 às 23:51 foram 2 quedas em 62,8 h vivas.
   - No contraste pré-definido (expediente 07:30–17:00 contra o resto) não há significância: razão de taxas 1,45, p = 0,36.

### Hipóteses restantes (não comprovadas)

- A concentração das 10h às 19h vem de carga ou política do SIAA/APM, e não da idade da sessão. Ainda não está separado.
- A reautenticação seletiva (N0 → N1) traria +7 a +15 p.p. no Acadêmico sobre o reaproveitamento cego, com cerca de 30% menos autenticações que "sempre autenticar". **Simulação hipotética.**
- O aviso "Funcionalidade indisponível" persistente indica que a sessão do módulo morreu e o portal não; o texto do SIAA pede "logoff e logon".

### Correções e propostas preparadas (todas em rascunho, nada implantado)

| PR | Branch @ SHA | Conteúdo | Testes |
|---|---|---|---|
| #91 | `fix/menu-aviso-indisponivel` @ `f66a6b6` (base #88) | Aviso depois do menu vira `modulo_indisponivel` e entra na reabertura única existente | 50 + 48 + 13 OK em contêiner sem rede, com Tesseract real sobre os recortes reais |
| #92 | `proposta/recuperacao-seletiva` @ `bd90266` (base feat/executor-linux) | Máquina de estados N0/N1, só decisão, sem ações reais | 18 OK |
| — | `analise/renovacao-politicas-20261216` @ `1b8156c` | Simulação v2 + `reaproveitamento_reclassificado.tsv` | 20 repetições × 28 dias |
| #90 | `candidato/api-87-89` @ `a38d952` (inalterado) | Revisão final OK e roteiro de implantação (não executado) | 170 OK (rodada anterior) |
| #88, #83, #84 | inalterados | — | — |

### Ordem recomendada de implantação (cada passo exige aval explícito)

1. **#90** (só observação: classificação de quedas e texto do alerta). Risco baixo, rollback trivial. Nit: proteger o import no `__init__` do worker.
2. **#88 + #91** juntos no executor, com prova supervisionada única, publicação 0.
3. **#83** (orçamento por módulo, atrás da flag), depois de ver o #87 classificar algumas quedas.
4. **#92**: só depois de a API enviar motivo e evidência ao executor e de uma prova supervisionada do N1.

### Riscos e contingências

- **#91:** o OCR lê o aviso numa página que não é a do módulo. Contido porque o efeito é só a reabertura única já existente (um ciclo, sem credencial). Rollback: imagem anterior do executor.
- **#90:** falha de import derruba o keepalive na subida. Detecção: nenhum ciclo em 10 min. Contingência: redeploy da imagem fotografada.
- **Seletiva (#92):** mais autenticações automáticas por semana (cerca de 15–21, contra cerca de 12 hoje). Isso exige que o teto de 24 h do #83 esteja ativo antes.

### Próximos passos para 99% de disponibilidade

1. Implantar a observação (#90) e medir a causa de cada queda por 1 a 2 semanas.
2. Eliminar as falhas de interface remanescentes (#88/#91) e acompanhar o Financeiro, que tem 1/5 de sucesso desde o #82.
3. Separar horário de idade da sessão (modelo de riscos com os eventos de publicação, offline).
4. Se o horário se confirmar: renovação preventiva antes das 10:00 (exige decisão de política).
5. Seletiva N0/N1 com o teto de 24 h.

Pelas simulações, 99% não é alcançável só pela política: com p = 95%, o máximo foi cerca de 96%. O ganho restante depende de reduzir a taxa de queda, ou seja, a causa no SIAA, ou o tempo até o humano.

## Resumo executivo para 17/12 (preparado na noite de 16→17/12; nada implantado)

**Estado (17/12 01:35Z, só leitura):**
- Acadêmico disponível desde a publicação manual de 16/12 20:59:32Z: **4 h 34 min**, com todos os pings 200.
- Financeiro em queda aberta desde 15/12 20:23Z (pausa).
- Episódio `ep-8e3b6db2667b0a0b` bloqueado em 3/3.

**Observador de 72 h** (PID 1216088, vivo; parcial de 01:00Z):
- Disponibilidade na agenda: Acadêmico 32,9%, Financeiro 3,8%.
- Automáticas: Acadêmico 0/1 e Financeiro 0/2. Manuais: Acadêmico 3/3 e Financeiro 1/3.
- Nenhum retorno ao fluxo antigo.

**PRs prontos (rascunho, sem merge):**

| PR | Branch | SHA | Conteúdo | Testes |
|---|---|---|---|---|
| #90 | `candidato/api-87-89` | `8c50175` | #87 + #89 + degradação segura do diagnóstico | 188 OK |
| #93 | `candidato/executor-88-91` | `4e95ae4` (base `c67a769` implantada) | #88 + #91; arquivos do #86 iguais byte a byte | 13 nesta árvore; 111 na mesma árvore pelo #91 |
| #91 | `fix/menu-aviso-indisponivel` | `f66a6b6` | aviso "Funcionalidade indisponível" depois do menu | (no #93) |
| #92 | `proposta/recuperacao-seletiva` | ver PR | máquina de estados N0/N1, só decisão | 18 OK |
| análise | `analise/renovacao-politicas-20261216` | `a378b6e` | simulação v3, quedas × idade × horário | — |

**Resultado das revisões:**
1. **#90:** uma falha de importação ou construção do diagnóstico agora degrada para um rastreador inerte. O evento é validado sem depender do módulo. O registro traz só a etapa e o tipo da exceção. As decisões do keepalive ficam idênticas com e sem o diagnóstico (teste de equivalência).
2. **Simulação:**
   - A v2 lia o estado real (`not vivo[m]`). A v3 separa estado, evidência e decisão e mede FP e FN.
   - Das "5 sondas 302", 4 copiaram uma linha antiga da Rede (#56/#60): o estado delas é desconhecido. Só 1 expiração está comprovada.
   - As conclusões se mantêm. A seletiva fica igual ou acima de "sempre autenticar", com cerca de 15–24 autenticações automáticas por semana contra 27–28.
3. **Quedas por horário, com a idade da sessão controlada:**
   - 28 de 30 quedas ocorreram em 10–19 h (p = 0,0001).
   - O executor em curso não está associado às quedas (0 de 30). A associação aparente era causalidade invertida.
   - **14 de 14** sessões vivas no fechamento da agenda morreram durante a pausa.
   - A causa não está comprovada, e a amostra é pequena e agrupada.

**Ordem recomendada:**
1. Implantar o #90 (só observação).
2. Fazer a prova integrada do #93 com publicação 0 e, se aprovada, implantar o executor.
3. Ativar o #83 (orçamento por módulo).
4. Decidir sobre a pausa da agenda, já que toda sessão morre nela.
5. #92, depois de a API enviar a evidência ao executor.

**Pendências que exigem sua autorização:**
- Merge e deploy do #90.
- Prova integrada do #93 (roteiro no PR) e o deploy dele.
- Merge do #83 e ativação da flag.
- Qualquer mudança na agenda (pausa noturna).
- Liberar ou renovar o Financeiro, que segue sem sessão desde 15/12.

## Implantação do #90 na API (17/12/2026, madrugada)

Autorização do usuário: **exclusivamente** merge e deploy do #90 na API, SHA `8c50175ce2cc9e6ae6a8794f7877ac3f2e07dde9`. Executor, #93, #83, #84 e #92 ficaram intocados.

| Hora (UTC) | Passo | Resultado |
|---|---|---|
| 01:41 | Pré-condições | Head do #90 = `8c50175` (completo acima). Base implantada `da2627f59718611de73529f5bf3fc2b828437d05`, igual à `main` e ancestral do #90. Contêineres de pé desde 16/12 15:30, rc 0. Acadêmico 200 (01:38:16), Financeiro em pausa. Sem `execucao_atual`, sem `atual.json`, `prova.lock` livre, nenhuma prova em curso. |
| 01:41 | Backup `/var/lib/siaa-retencao/pre-api-90-20261217/` (700/600) | Imagens `:pre-90` dos 4 contêineres; `inspect` sem valores de env; compose e override (só cópia); `code-HEAD` `da2627f`; montagens e flags; tar do volume `cookies`; cópias de `renovacao_estado`, `alertas_estado`, `conexao_agenda` e `conexao_status`; `SHA256SUMS`. |
| 01:41:36 | Renovação suspensa | config v77 → v78, sem execução atual. |
| 01:42 | Merge único (`--match-head-commit 8c50175`) | `main` = `4b59f7c5e511a3fedd1acc203d2f47d88ac4c95d`, pais `da2627f` e `8c50175`. Árvore `dfce2ff`, idêntica à testada (188 testes). |
| 01:42:12 | Deploy único do serviço `eduit_insights` (API do Easypanel por túnel temporário) | Checkout do servidor em `4b59f7c`. session-api, keepalive, insights-api e alertas reiniciados 01:42:32–33, rc 0. |
| 01:42:44 | Verificação | Hashes de `session_keepalive.py` (7a88bd8b…), `conexao.py` (8fd7785b…), `classificacao_quedas.py` (b4e44237…) e `alertas.py` (fd5531c5…) **iguais** no commit, no checkout e nos contêineres session-api, keepalive e alertas. Montagens e flags iguais ao backup. `/health` ok. Keepalive com o mesmo comando (`--interval 180 --modo jsf`). |
| 01:42:32 | Alerta existente | `renovacao:8e3b6db2667b`: **mesma ocorrência** (`4bd6fe59879fcdd28c9e`). Texto atualizado para a condição atual (3 de 3, Financeiro), `motivo_inicial` preservado, `atualizado_em` 01:42:32Z. **Sem novo envio.** |
| 01:45:36 | Primeiro ciclo do keepalive na versão nova | Acadêmico 200 `disponivel`, Financeiro `adiado` (pausa), Inscrições 302 com `get_marca=caminho`. Intervalo de 7 min 20 s desde o ping anterior, dentro do espaçamento normal. `.classificacao_quedas.json` criado (modo 600, 245 bytes), o que prova o rastreador real e não o inerte. Nenhum erro no log, nenhum aviso `diagnostico_quedas`. Os 3000 eventos antigos seguem legíveis. |
| 01:46:41 | Renovação retomada | config v79: `ativa=true`, `suspensa=false`, igual à anterior. Episódio segue bloqueado (estado anterior, não mexido). |
| 01:46 | Observador de 72 h | Ativo (PID 1216088). Intervenção anotada em `NOTA.txt`. Efeito: cerca de 5 min de suspensão da renovação, com o episódio já bloqueado, e um ping de 7 min 20 s dentro do espaçamento. |

**Rollback, se necessário:**
1. `git revert -m 1 4b59f7c` em `main` e um deploy do `eduit_insights`.
2. Alternativa imediata: subir as imagens `banco_eduit_insights-*:pre-90`.

O arquivo `.classificacao_quedas.json` pode ficar: a versão anterior o ignora. Os eventos novos continuam legíveis porque as chaves são aditivas. O alerta volta a fixar o texto inicial.

**Não feito (fora da autorização):** deploy do executor, #93, Renovar, Liberar, logout, Windows App, agenda, frequência e política.

## Rodada de confiabilidade (madrugada 17/12; só offline e leitura; nada implantado)

**Regras cumpridas:** nenhum deploy, merge, prova, Renovar, Liberar ou logout; nenhum Windows App e nenhuma requisição ao SIAA; nenhum PR alterado (#83, #84, #88, #90–#93); observador de 72 h preservado.

**Leitura final da produção (17/12 02:53Z, somente leitura):**

- config v79 ativa e não suspensa;
- episódio `ep-8e3b6db2667b` **bloqueado**, sem execução atual e sem `atual.json`;
- contêineres de pé;
- observador ativo (PID 1216088, até 18/12 18:58:47Z);
- disco em 64%.

**Branches novas (sem PR):**

- `analise/confiabilidade-20261217`: ferramentas e relatórios F1–F9. O resumo está em `analise/confiabilidade-20261217/RELATORIO-EXECUTIVO.md`.
- `infra/testes-linux` (a partir do #93): imagem de testes Linux com as versões do executor e a fonte portável nos geradores sintéticos.

| frente | resultado-chave |
|---|---|
| F1 regressão histórica | 57 decisões em 52 capturas reais; 0 cliques errados nas duas versões; o #93 reproduz 0 das 8 falhas de código e a implantada, 3 |
| F2 robustez | 875 variações; 0 perigosas. R1: árvore do menu para com fundo não branco (falha segura; 43/43 reais ok) |
| F3 desempenho | menu (~31 s/módulo) e login (~85 s) dominam o tempo; OCR sem leitura redundante; #93 +2–4 s; reserva de reabertura de 120 s ≈ p90 da reabertura |
| F4 módulos | Acadêmico: 36 quedas, mediana de 4,0 h; Financeiro: 17, mediana de 14,9 h; 10/36 simultâneas; latência não prevê queda |
| F5 #92 adversarial | 7 propriedades ok. A1: N1 repete entre execuções. A2: pedido contraditório. C1: renovador com falha de gravação e filho vivo |
| F6 orçamento | teto: Acadêmico ~98,8%, Financeiro ~99,5%; com #93+#92 (p ≥ 0,8) e humano ≤ 60 min: ~97,4% / ~98,8%; hoje domina a espera humana (~7 h por episódio, inferido) |
| F7 arquitetura | diagrama, SPOFs, recuperação, rollback, lacunas de alerta, indicadores, painel proposto |
| F8 testes | suíte do #93 em Linux: 1.070 testes; 5 dependem do Windows (2 `powershell`, 2 glifos da Arial, 1 OCR do Windows); fonte portável, `xclip`, `--init` e cópia gravável em `infra/testes-linux` |

**Ordem recomendada:**

1. Prova supervisionada e deploy do #93.
2. Alertas de episódio aberto > 30 min e de executor/prova presos.
3. Correção C1.
4. #92 com A1 e A2.
5. R1 e P1, com nova regressão.
6. Pedido institucional.

**Precisa de aval:** todos os itens acima, mais Liberar/Renovar do episódio bloqueado.

## Recuperação e implantação do #93 no executor (17/12/2026, manhã)

Autorizações do usuário:
- uma prova supervisionada do #93, SHA `4e95ae4c68186656d9cab5e299e9af75d606fb0b`, com publicação 0;
- se a prova passasse nos dois módulos, merge e deploy único do #93;
- depois de todas as verificações, um único "Renovar agora" com `["academico","financeiro"]`.

Ficaram de fora: Liberar, logout, #83, #84, #88/#91 separados e #92. Keepalive, agenda, frequência e limites de autenticação não foram alterados.

### Fase 1 — Verificação (somente leitura, 11:33Z)
- **Módulos:**
  - Acadêmico `expirada`. Último 200 em 02:49:59Z (23:49:59 BRT); a sequência de 55 pings informada pelo usuário não foi recontada.
  - Financeiro `expirada`, em pausa de indisponibilidade.
- **Por que não houve renovação:**
  - O episódio `ep-8e3b6db2667b` estava **bloqueado** desde 15/12 20:16Z (`falha_execucao`, Financeiro bloqueado).
  - O orçamento estava esgotado: 3 de 3 execuções, `ultima_falha=coleta_falhou`.
  - No Acadêmico, `repetir=true` e `reexpirado_em=10:30:04Z`. Mesmo assim, com o episódio bloqueado não há execução automática.
- **Diagnóstico bruto às 07:30 BRT (10:30:04Z), primeiro ciclo da agenda (`origem=reabertura`):**
  - **Acadêmico:**
    - `classe=sessao_expirada`, `motivo=login_confirmado_get`, HTTP 302;
    - o GET e o ping JSF deram o mesmo resultado: `destino=siaa_outro`, `familia=acesso_negado`, `marca=caminho`, `caminho=mesmo_modulo`, JSESSIONID `alterado`, afinidade `nao_recebido`;
    - `queda_sinal=acesso_negado`, `queda_s=null`;
    - `.classificacao_quedas.json` registrou a queda com `origem=sonda`.
  - **Financeiro:** o GET inicial deu 302 com o mesmo diagnóstico.
- **Fato:** a sessão viveu até o fechamento da janela (23:51 BRT) e amanheceu expirada. A queda aconteceu na madrugada, sem pings, e o momento exato não é observável.
- **Lacuna registrada:** o JSON exportado pelo painel não traz os campos novos do diagnóstico (#85/#90: `get_*`, `ping_*`, `queda_*`). O arquivo `conexao_eventos.jsonl` traz. A correção da exportação fica para depois.

### Fase 2 — Prova do #93 (11:39:03–11:45:25Z, rc 0)
- **Pré-condições:**
  - O app implantado era idêntico a `c67a769` (104 `.py`).
  - O candidato só altera `collect_flow.py` (`925afb4f…`) e cria `menu_arvore.py` (`60141524…`), além dos testes.
  - Sem `execucao_atual` nem `atual.json`, `prova.lock` livre, só o renovador ativo, `SIAA_SESSION_PUBLISH=0`, observador ativo.
- **Execução:** cópia isolada em `/tmp/cand-93` dentro do executor, com `prova_sessao 480 --modulos academico,financeiro` e publicação 0. A cópia foi removida no fim.
- **Autenticação nova:**
  - local: senha e TOTP;
  - recurso: senha e Entrar;
  - remoto: senha e TOTP.

  O SIAA ficou autenticado em t = 122 s, com 6 ações.
- **Árvore do menu:**
  - Acadêmico com tudo recolhido: a decisão foi `abrir_cabecalho:grupo_recolhido`.
  - Financeiro com o Acadêmico e as Consultas dele abertos: a árvore leu 10 itens, e a abertura deu certo. É o caso que parou o `rn-f8180c08` em 16/12.
- **Divisores da Rede:**
  - Acadêmico: 8 em todas as leituras, 2 sem rótulo.
  - Financeiro: 7 na primeira leitura e 8 nas seguintes.
  - `releitura_celulas` foi exercitada uma vez por módulo (`sem_200`).
- **Resultado:**
  - Acadêmico: consulta encontrada e carregada, HTTP 200, 4 iframes.
  - Financeiro: HTTP 200, sem login, 0 vencidos, 1 a vencer, 30 pagos.
- **Tempo:** total de 380 s (login 122 s e coleta 258 s).
  - Menu: 37,4 s no Acadêmico e 35,5 s no Financeiro.
  - Recuperações: aviso "restaurar" fechado e Rede limpa nos dois módulos.
  - Nenhum clique sem efeito.
- **Preservação:** `/var/lib/siaa-retencao/prova-93-20261217/`, com `SHA256SUMS`.

### Fase 3 — Implantação (horários em UTC)

| Hora | Passo | Resultado |
|---|---|---|
| 11:46 | Backup `/var/lib/siaa-retencao/pre-exec-93-20261217/` | Imagem `188f394a` marcada `siaa-executor-linux:pre-93-20261217` e salva em `executor.tar.gz` (826 MB, `gzip -t` ok). Também: montagens, flags, hostconfig, hashes, `compose.yml`, `code-HEAD` (`c67a769`), estados da renovação, dos alertas e da conexão, `SHA256SUMS`. |
| 11:48:38 | Renovação suspensa | v79 → v80, trava livre, sem `atual.json`. |
| 11:48:50 | Merge do #93 com `--match-head-commit 4e95ae4` | `feat/executor-linux` = `e1bce468324f7966f8eca2cfc17ef5736dd06265` (pais `c67a769` e `4e95ae4`). Árvore `1ba7df4`, **idêntica à testada**. |
| 11:48:59 | Deploy único (`deployService`, por túnel temporário) | O cliente esgotou o tempo, como no #82 e no #86; o deploy **não foi repetido**. Contêiner novo às 11:51:25Z, imagem `fcf6414f`, RestartCount 0, checkout em `e1bce46`. Túnel fechado. |
| 11:51–11:52 | Verificações | 0 divergências entre o contêiner e o merge (41 arquivos). Em relação ao backup, só `collect_flow.py` mudou e `menu_arvore.py` é novo. Montagens, flags e hostconfig iguais. CDP Chrome/158; Xvfb, websockify, renovador e `sessao_virtual.sh` em execução. Uma aba do Windows App. Única porta publicada: 6080, presa a 127.0.0.1. |
| 11:52:24 | Renovação retomada | v81 (`ativa=true`, `suspensa=false`), igual à v79. |

### Fase 4 — Recuperação `rn-efd5a9c4`
- **Pedido:** 11:52:36Z, "Renovar agora" manual com alvos `["academico","financeiro"]`, HTTP 201. Executada de 11:52:59Z a 11:59:25Z.
- **Resultado:** `concluida` / `completo`, `login=ok`, com **autenticação nova**.
  - Remoto: senha às 11:54:07Z e TOTP às 11:54:32Z. Desta vez também passou pelo método alternativo.
  - SIAA autenticado em t = 97 s, com 7 ações.
- **Acadêmico:**
  - Rede com 7 e depois 8 divisores;
  - coleta 200, consulta 200 com 4 iframes;
  - **publicação ok**, sessão validada.
- **Financeiro:**
  - menu aberto pela árvore com o Acadêmico já aberto;
  - Rede com 8 divisores;
  - coleta 200, consulta 200;
  - **publicação ok** (`vinculo=sonda_da_publicacao`), sessão validada.
- **Episódio `ep-8e3b6db2667b`:** **encerrado**, com estado `concluida` e sem episódio aberto.
- **Alerta:** "Renovação SIAA bloqueada" (`4bd6fe59…`) **recuperado** às 11:59:40Z. Nenhum incidente aberto.
- **Pings:** dois HTTP 200 seguidos em cada módulo, às 11:59:55Z (`visao_aberta`) e às 12:05:05Z (`ping_ok`). `conexao/status`: os dois `valida`.
- **Preservação:** `/var/lib/siaa-retencao/recuperacao-20261217-rn-efd5a9c4/` (log, `renovador.log`, estados, `SHA256SUMS`). O observador de 72 h segue ativo (PID 1216088), com a intervenção anotada em `NOTA.txt`.

### Rollback
1. Revert do merge `e1bce46` em `feat/executor-linux` e um deploy único do executor.
2. Alternativa imediata: `docker load` de `pre-exec-93-20261217/executor.tar.gz` (imagem `siaa-executor-linux:pre-93-20261217`).

### Pendências (sem autorização)
- Corrigir a exportação JSON do painel para incluir os campos do diagnóstico.
- Correção C1 do renovador; alertas de episódio aberto e de executor preso; #92 com A1/A2.

## Frentes offline em horário comercial (17/12/2026, depois da recuperação do #93)

Produção preservada como estava depois da recuperação. Nesta rodada não houve:

- merge, deploy ou prova ao vivo;
- "Renovar agora" ou "Liberar";
- uso do Windows App ou requisição ao SIAA;
- mudança de frequência, agenda ou política.

O #83 continua congelado e o observador de 72 h foi preservado. O Docker local foi usado só para testes, com `--network none`, e desligado depois.

### PRs em rascunho (sem merge)

| PR | Base | O quê | Testes |
|---|---|---|---|
| luanvillasboas14/eduit-insights#94 | `feat/executor-linux` | C1: falha de gravação ou de supervisão depois do início da prova não prende o executor: encerra só o PID, conclui, reenvia o relato guardado em memória e não repete a execução. | 15 novos, 13 falham no antigo. Linux: 217 OK nos módulos do renovador. Na suíte completa, 1 falha e 8 erros, todos de ambiente e idênticos na base `e1bce46`. |
| luanvillasboas14/eduit-insights#95 | `main` | Exportação formato 2: orçamento e saldo, elegibilidade por módulo com motivo, coletor remoto, versões (commit e impressão do código), última publicação válida, quedas e retornos com a origem da recuperação. | 16 novos; suíte 711 com 7 pulados. |
| mfpi1209/dcz-crm-sync#299 | `master` | A lista branca do painel passa os campos #85/#90 (causa da lacuna) e as seções do formato 2. Backend antigo: `null`. | 4 novos; 86 OK; integração com a API real OK. |
| luanvillasboas14/eduit-insights#96 | `main` | Alertas escalonados, desligados por padrão: módulo 15 min de agenda, episódio 30 min com subida para crítico no orçamento esgotado, recorrência 60 min, execução pendente e acima do prazo, suspensão longa e recuperação confirmada. | 24 novos com transporte simulado; suíte 719 OK. |
| luanvillasboas14/eduit-insights#97 | `proposta/recuperacao-seletiva` (#92) | A1: um N1 por queda entre execuções (reserva gravada antes da credencial; reinício, reentrega e falha de persistência fecham). A2: pedido contraditório registrado. | 18 novos; 5.000 sequências aleatórias, 0 casos de duas credenciais (eram 1.945). |
| luanvillasboas14/eduit-insights#98 | `main` | Indicadores reutilizáveis por módulo a partir de uma implantação e relatório da 1ª hora pós-#93. | 3 novos. |

### Leitura única do estado (12:51:56Z)

- Renovação: `ativa`, não suspensa, v81, `monitorando`. Sem execução nem episódio aberto.
- Acadêmico e Financeiro: `disponivel` 200 às 12:49:23Z. Inscrições: `sessao_expirada`, módulo manual, como antes.
- Alertas: nenhum aberto. O último recuperado é o bloqueio de 15/12, recuperado às 11:59:40Z.
- Contêineres:
  - o executor subiu há cerca de 1 h (#93);
  - session-api, keepalive, alertas e insights-api subiram há 11 h (#90).
- Observador `siaa-observacao-72h`: ativo, PID 1216088.
- Executor: o renovador está ativo; a última execução é `rn-efd5a9c4` (concluída, rc 0); não há `atual.json`.

### Indicadores pós-#93 (11:51:25Z–12:51:56Z)

- **Fato**: os dois módulos entraram caídos, numa queda herdada da versão anterior. Voltaram às 11:59:55Z pela renovação manual autorizada.
- **Fato**: desde então, 52 min sem expiração, com 8 sondas por módulo todas disponíveis.
- **Fato**: disponibilidade em agenda de 85,2% no período, por causa dos 9 min finais da queda herdada.
- **Fato**: 1 autenticação e 2 intervenções humanas (a retomada v81 e o "Renovar agora").
- **Lacuna**: ainda não há dados para medir duração de sessão nem recuperação espontânea sob o #93. Regerar com o mesmo `--desde` depois do horário comercial (`ops/indicadores-pos-93-20261217.md` no #98).

### Pendências

- Revisão e merge dos rascunhos acima, e deploy de cada um, só com autorização.
- O #95 e o #299 se complementam e devem ser implantados juntos: primeiro a API, depois o painel.
- O #96 só tem efeito com `SIAA_ALERTAS_ESCALONADOS=1`.

## Leitura de 13:11Z e segunda rodada offline (17/12/2026, tarde)

Nada em produção mudou: sem deploy, merge, prova, Renovar agora, Liberar, logout ou Windows App. O observador não foi tocado.

### Leitura única (13:11:23Z)

- **Sessões:** Acadêmico e Financeiro sem queda desde a publicação das 11:59:25Z (1 h 12 min). Foram 11 pings por módulo, todos 200 `disponivel`, com intervalos de 310–478 s e sem oscilação.
- **Renovação:** `monitorando`, v81, sem episódio e sem execução.
- **Elegibilidade simulada sobre cópia:**
  - expiração individual → renova só o módulo caído;
  - expiração simultânea → renova os dois;
  - à noite → `janela_fechada`.
- **Observador:**
  - 504 pings, 0 duplicatas, 0 faltas em relação ao histórico;
  - execuções sem repetição desde a correção de 16/12;
  - **não copia os campos do #90**, que ficam só em `conexao_eventos.jsonl`, com retenção de cerca de 11 dias.

### Atualizações dos PRs

- **#95 `ee1f18a`:** regressões em que a elegibilidade exportada é igual à decisão do `sondar` real (antes do episódio, janela fechada, suspensa, bloqueado). O código já usava as regras da API; a divergência vinha do relógio da simulação.
- **#96 `b867305`:**
  - `execucao_pendente` coberta pelo `executor` sem sinal não notifica e fica em `cobertos`;
  - modo `SIAA_ALERTAS_ESCALONADOS=observar`, só no log;
  - 727 testes OK.
- **#99 (novo):** candidato #92 + #97 sobre `e1bce46` (com o #93). 38 testes, guarda de desligamento e `PERSISTENCIA-N1-API.md`.
- **#94 `484c0b1`:** matriz offline contra a API mostrou que nenhum desfecho depois de credencial gera nova atribuição em 6 h. A coleta 302 com login ok repete 1x pela política existente.
- **#98 `2350856`:** `ops/relatorio_final_72h.py`, relatório final offline com corte no #93.

### Tabela consolidada dos PRs pendentes

| PR | O que é | Base / depende de | Riscos | Testes | Implantação |
|---|---|---|---|---|---|
| #98 | Indicadores e relatório final das 72 h | main; nenhum | Nenhum em produção (só ops/) | 9 OK | 1º: merge a qualquer hora; rodar o relatório depois de 18/12 18:58Z |
| #94 | C1: falha de disco ou supervisão não prende o executor | `feat/executor-linux` (com #93) | A prova é encerrada quando a supervisão falha ou o executor desliga, e o resultado fica `incerta`. Precisa de aceite. | Renovador OK; matriz contra a API: 0 segundas autenticações | 2º: depois da janela de observação, com prova supervisionada (publicação 0) e a 1ª renovação real acompanhada |
| #95 | Exportação de diagnóstico formato 2 | main; usa funções privadas de `renovacao` | Acoplamento às funções `_*` da API; um teste quebra se elas mudarem | 50 OK (diagnóstico) | 3º: API; definir `EDUIT_API_COMMIT`; uma exportação real conferida sem ids |
| dcz-crm-sync#299 | Painel: aceita os campos novos | master do painel; aproveita o #95 | Com a API antiga, os campos chegam nulos | Do painel | 3º-b: logo depois do #95 |
| #96 | Alertas escalonados + mesma causa + modo observação | main; complementa o #95 (mesmo `alertas.py`, sem conflito) | Ligado, pode gerar ruído; o painel ainda não mostra `nivel` nem `cobertos` | 727 OK | 4º: implantar desligado, depois `observar` por 24 h comparando com os estados reais, e só então `1` |
| #99 | Candidato recuperação seletiva (#92 + #97) | `feat/executor-linux`; depende de uma rota de reserva que ainda não existe na API | Ligá-lo sem a persistência permitiria N1 repetido após reinício | 38 OK + guarda | Não implantar. Primeiro a API de reserva (`PERSISTENCIA-N1-API.md`), depois prova supervisionada |
| #92 / #97 | Proposta e correção (base antiga) | Superados pelo #99 para integração | — | — | Fechar quando o #99 for aceito |
| #83 | Candidato API de 15/12 | — | Congelado | — | Não mexer |

- **Conflitos:** os merges simulados entre #94, #95, #96, #98, #99 e #299 não deram conflito.
- **Ordem:** #98 → #94 → #95 + #299 → #96 (desligado, depois `observar`) → #99 (só com a API de reserva).
- **Janela:** nenhuma implantação antes de 18/12 18:58Z, para preservar a observação.

### Pendências

1. Aval para o comportamento do #94 na falha de supervisão.
2. Decidir quando passar o #96 a `observar`.
3. Especificar e implementar a rota de reserva N1 na API (pré-requisito do #99).
4. Depois de 18/12 18:58Z: copiar os arquivos e rodar `ops/relatorio_final_72h.py`.

## Decisão sobre o #94 (17/12/2026, tarde)

- **Aceite técnico** das correções do #94 (`9738015`), incluindo o encerramento da prova quando a supervisão falha.
- Situações validadas offline:
  - credencial sem linha processada;
  - filho que não morre;
  - reinício com relato só na memória;
  - Acadêmico publicado com falha no Financeiro.
- Resultado da validação: 13 testes novos; 73 testes do renovador OK; verificador contra a API OK.
- **Implantação condicionada** a uma prova supervisionada (publicação 0), depois do fim da observação de 72 h (18/12 18:58Z). Sem merge nem deploy até lá.
- **Leitura de 13:57:16Z:**
  - Acadêmico e Financeiro sem queda desde 11:59:25Z, com 18 pings 200 cada;
  - sem expiração, sem episódio e sem renovação automática;
  - nenhum alerta aberto;
  - observador ativo.
- Rodada encerrada sem outras intervenções.

## Estabilização: prontidão, prioridade do Acadêmico e indicadores (17/12/2026, fim da tarde)

**Contexto:**
- A janela de necessidade é 08:30–22:30 BRT. O Acadêmico é crítico e o Financeiro é secundário.
- A investigação do JSESSIONID do 302 segue pendente. O #100 está congelado.
- Sem merge, deploy, prova, renovação, Liberar ou mudança em produção.

### Estado da produção (leitura de 17:03Z; janela desde 08:30 BRT = 11:30Z)

| | Acadêmico | Financeiro |
|---|---|---|
| Disponibilidade na janela (11:30–17:03Z, 333 min) | ~91 % (indisponível até a publicação manual das 11:59:25Z) | ~89–90 % (mesmo início, mais a queda das 15:51Z) |
| Pronto às 08:30 | não (episódio de 15/12 bloqueado até a manual `rn-efd5a9c4`) | não |
| Sessões | uma, desde 11:59:25Z, ativa (5 h+), 47 pings 200 | 11:59:25→~15:45–15:51Z (3 h 46–52 min, 35 pings 200); desde 15:55Z, ativa (11 pings 200) |
| Expirações na janela | 0 | 1 (15:51:09Z, acesso negado) |
| Recuperações automáticas | — | `rn-75f24e8d`: detecção → publicação validada ~3 min 50 s; → confirmação pelo próximo ping 7 min 31 s |

- **Manual de abertura** (`rn-efd5a9c4`): criada às 11:52:36Z, publicada às 11:59:25Z e confirmada às 11:59:55Z.
- **Orçamento:** sem episódio aberto. O último (`ep-dccc4dc6`) usou 1 de 3.
- **Alertas:** nenhum aberto.

### PRs novos em rascunho

| PR | O que é | Base | Testes |
|---|---|---|---|
| #101 | Prontidão matinal 07:50/08:00/08:20 (um incidente por dia, nível crescente; Financeiro sozinho no máximo atenção) | empilhado sobre o #96 | 742 OK (15 novos) |
| #102 | P1, prioridade do Acadêmico no orçamento: sem o Acadêmico, no máximo 1 automática por episódio e nunca a última unidade | main | 704 OK (9 novos) |
| #98 (atualizado `974fb7d`) | Seção 6 do relatório: janela 08:30–22:30 por módulo, prontidão e recuperação sem intervenção humana | main | 713 OK |

- **#101:** inclui um ajuste no #96, que passa a ler o status dos módulos no modo `observar` (antes, `modulo_indisponivel` não era avaliado nesse modo). Na integração com o #96:
  - causa já alertada (executor, keepalive, renovação, suspensa) não gera aviso duplicado;
  - `modulo_indisponivel` espera a prontidão até as 08:30 e depois fica coberto por ela.
- **#102, simulação com o histórico (35 episódios):**
  - 2 automáticas seriam recusadas, e as duas tinham falhado;
  - nenhuma recuperação do Financeiro perdida;
  - orçamento esgotado em 3 episódios em vez de 5;
  - **0 recuperações a mais do Acadêmico**, porque nos 2 episódios com saldo preservado ele estava bloqueado por falha própria.
  - O ganho depende do #93 e do #94. O #83 permitiria logins a mais em 4 episódios; a P1 só restringe.

### Dependências e ordem recomendada (cada passo exige aval; nada antes de 18/12 18:58Z)

1. **#98** (só ops/): rodar o relatório final das 72 h, incluindo a seção 6.
2. **#94**: prova supervisionada (publicação 0) e a 1ª renovação real acompanhada.
3. **#95 + dcz-crm-sync#299**: exportação e painel.
4. **#96 e #101 juntos, desligados.** Depois, `SIAA_ALERTAS_ESCALONADOS=observar` e `SIAA_PRONTIDAO=observar` por 2 manhãs (07:30–08:30) e 1 dia inteiro. Comparar com os estados reais. Só então ligar (`1`).
5. **#102 desligado.** Ligar `SIAA_RENOVACAO_PRIORIDADE_ACADEMICO=1` só depois de 1–2 semanas de êxito medido das automáticas pós-#93/#94, pelo indicador "recuperação sem intervenção humana" do #98.
6. **#99**: só com a API de reserva N1.
7. **#100**: congelado; **#83**: não mexer.

**Conflitos:**
- o #101 depende do #96 (mesmo `alertas.py`);
- o #102 toca `renovacao.py` e `alertas.py` (dicionário de motivos), sem sobreposição com as linhas do #95/#96. Rebase simples, se preciso.

## Revisão do #101 e leitura final do dia (17/12/2026, 17:27Z)

### Dois defeitos do #101 reproduzidos e corrigidos (`8bf4d3c`)

**1. Falha antiga mantinha o alerta aberto.**
- **Cenário:** a automática das 07:30 falha e uma manual recupera os módulos antes das 08:20.
- **Defeito:** a prontidão seguia aberta e escalava a crítico às 08:20, com os módulos já válidos.
- **Correção:**
  - qualquer execução posterior, inclusive manual, supera a falha;
  - a falha só conta enquanto algum módulo lido não estiver válido.
- **Resultado:** um único aviso de recuperação, sem reabertura.

**2. Status ausente, incompleto ou ilegível.**
- **Defeito:** um módulo ausente do status fechava o incidente, o que gerava uma recuperação falsa.
- **Correção:**
  - um estado fora de `ESTADOS_MODULO`, ou ausente, passa a ser "sem leitura": não conta como saudável nem como queda;
  - o incidente só fecha com os dois módulos lidos.
- **Resultado:** com a leitura de volta e válida, o incidente fecha normalmente.

**Testes:** 7 novos, determinísticos. Antes da correção, 5 deles falhavam. A suíte inteira passou (749 testes OK).

### Leitura única (17:27:45Z), desde a recuperação de 08:59 BRT (publicação 11:59:25Z, 328 min)

| | Acadêmico | Financeiro |
|---|---|---|
| Pings desde a recuperação | 50 × 200 | 49 × 200 + 1 × 302 (15:51:09Z) |
| Disponibilidade desde a recuperação | **100 %** | **98,8 %** da detecção à publicação validada (3,8 min); 97,7 % até a confirmação (7,5 min); 95,9 % no pior caso, desde o último ping 200 (13,3 min) |
| Indisponibilidade herdada da madrugada (08:30–08:59 BRT) | 29,4 min | 29,4 min |
| Disponibilidade na janela inteira até agora (08:30 BRT →, 358 min) | 91,8 % | 90,7 % |

**Origem da indisponibilidade herdada:**
- as duas sessões da véspera morreram durante a noite: o primeiro ping do dia, às 10:30:04Z, já deu sessão expirada;
- o episódio de 15/12 estava bloqueado, então a abertura não teve automática;
- a recuperação foi a manual `rn-efd5a9c4`.

**Estado no momento da leitura:**
- sem episódio aberto e sem execução em curso;
- renovação ativa e não suspensa;
- nenhum alerta aberto;
- observador `siaa-observacao-72h` ativo (PID 1216088).

Rodada encerrada: sem deploy, merge, interação com o SIAA ou mudança em produção.

## Incidente da abertura de 18/12/2026 (texto destacado na tela remota)

Detalhes, reproduções, fases 3 a 7 e frente nova: `ops/incidente-20261218-destaque.md`, no PR da correção.

### Linha do tempo (UTC)

| Hora | Fato |
|---|---|
| 10:30:08 | Os dois módulos expirados; episódio `ep-4a39a1f0…` aberto |
| 10:30:09–10:34:10 | Automática `rn-5b4d0346`: login completo ok. Acadêmico parou em `academico_busca` (`nome_nao_exato`, texto da Rede todo selecionado). Financeiro não executado. Episódio bloqueado com 1 de 3 |
| 11:30:26 | Evidências preservadas em `/var/lib/siaa-retencao/incidente-20261218-113026Z/` |
| 11:35:29 | Manual autorizada `rn-16fbe511`: portal reaproveitado (0 ações), parada em `academico_menu` (`item de consulta ausente`, nó "Consulta Acadêmica" destacado desde as 07:30). Não repetida |
| ~11:50 | noVNC autorizado, sob a trava: a seleção da Rede foi removida (1 clique); recolher e reabrir o menu não tirou o destaque |
| ~12:00 | Botão Início (1 clique autorizado): 1 requisição; a aba e o destaque continuaram. Parado sem renovar |

### Comprovado

- **SIAA disponível:** pings 302 sem 503, e consultas do Buscar com 200.
- **Duas causas distintas**, as duas de texto claro sobre azul:
  - Rede: seleção de texto do documento do DevTools;
  - menu: nó selecionado da árvore.
- **Reprodução na imagem implantada:**
  - Rede selecionada dá `nome_nao_exato`; desselecionada dá `ok`;
  - menu com a folha destacada lida como "consulta" dá `item de consulta ausente`.
- **Política:** `coleta_falhou` sem HTTP 302 não é repetível na política implantada, no #83 nem no #102. O bloqueio do Financeiro (`nao_executado`) é conservador.

### Hipótese

`Control+A` com o foco fora do campo do filtro selecionou o documento do DevTools. O filtro já tinha o mesmo texto, então a releitura passou.

### PR em rascunho

- #103 (`fix/leitura-destaque`, base `feat/executor-linux`, SHA `56eff35`): leitura de folha destacada no menu e uma desseleção por espera na Rede.
  - Antes do clique, uma captura nova confirma a seleção e o bloco branco.
  - Depois da desseleção, a espera ganha 25 s uma única vez, dentro do prazo global.
  - Variantes contraditórias no menu deixam a linha ilegível.
- 14 testes com capturas reais, rodados na imagem implantada. Os testes centrais falham sem a correção.
- Suíte completa na imagem: candidato com 1078 testes, base com 1064. As mesmas 10 falhas de ambiente nas duas, nenhuma nova.

### Prova isolada do #103 (13:19:17–13:26:07Z, rc 0, publicação 0)

- **Autorização:** do usuário, uma única prova, sem normalizar a tela.
- **Pré-condições:** sem `execucao_atual` e sem `atual.json`, `prova.lock` livre, `SIAA_SESSION_PUBLISH=0`, observador ativo. Cópia isolada em `/tmp/cand-103`, com hashes iguais aos do PR; removida no fim.
- **Estado inicial (residual):**
  - sessão do Windows App ativa e portal autenticado (login em 0 ações, 14 s);
  - menu recolhido, nó "Consulta Acadêmica" destacado;
  - aba de consulta acadêmica antiga aberta, DevTools aberto sem seleção.
- **Acadêmico:**
  - a primeira abertura pelo menu recolhido chegou ao módulo, mas a requisição foi redirecionada (`modulo_indisponivel`);
  - a recuperação existente voltou ao Início;
  - a segunda abertura leu a árvore com a folha destacada (`2:consulta_academica:folha*`) e decidiu `clicar_filho`;
  - Rede: `sem_200` com `releitura_celulas` e depois `ok` em 2 leituras;
  - consulta encontrada e carregada, HTTP 200, 4 iframes.
- **Financeiro:** menu em 50,2 s, Rede `ok` em 2 leituras; HTTP 200, sem login, 0 vencidos, 1 a vencer, 30 pagos.
- **Coletas:** os dois com HTTP 200, `provavel_vivo_200_jsf`. Nenhuma publicação.
- **Tempo:** 410 s, dentro do limite de 480 s.
- **Caminhos da correção exercitados ao vivo:**
  - leitura da folha destacada no menu: **sim**, na segunda abertura do Acadêmico;
  - rejeição de variantes contraditórias: não (nenhuma linha ilegível);
  - desseleção na Rede: não (a seleção não se repetiu); o cancelamento antes do clique também não.
- **Preservação:** `/var/lib/siaa-retencao/prova-103-20261218/`, com `SHA256SUMS`.

### Indicadores de 17/12 (08:30–22:30)

| | Acadêmico | Financeiro |
|---|---|---|
| Disponibilidade | 94,2 % | 95,5 % |
| Sem a herdada (29,9 min) | 97,7 % | 99,1 % |
| Outras perdas | 503 das 19:27 BRT: 12,4 min (voltou sozinho); automática das 21:23 BRT: 6,4 min | automática das 12:51 BRT: 7,5 min |

### Implantação do #103 e recuperação (horários em UTC)

| Hora | Passo | Resultado |
|---|---|---|
| 13:30–13:33 | Backup `/var/lib/siaa-retencao/pre-exec-103-20261218/` | Imagem `fcf6414f` marcada `siaa-executor-linux:pre-103-20261218` e salva em `executor.tar.gz` (`gzip -t` ok). Também: montagens, hostconfig, nomes das variáveis, flags, hashes de 119 `.py`, `compose.yml`, estados da renovação, alertas e conexão, `SHA256SUMS`. |
| 13:35:01 | Renovação suspensa | v81 → v82. Sem `execucao_atual`, sem `atual.json`, trava livre, nenhuma prova em execução. |
| 13:35 | Merge do #103 com `--match-head-commit 56eff35` | `feat/executor-linux` = `9039eae` (pais `e1bce46` e `56eff35`). Árvore `31705fa`, **idêntica à testada**. |
| 13:35:29 | Deploy único (`deployService`, por túnel temporário) | O cliente esgotou o tempo, como antes; **não repetido**. Contêiner novo às 13:37:54Z, imagem `313671c5`, RestartCount 0, checkout em `9039eae`. Túnel fechado. |
| 13:38–13:40 | Verificações | 120 `.py` sem divergência em relação ao checkout do merge. Em relação ao backup, só `collect_flow.py`, `rede_limpa.py` e `menu_arvore.py` mudaram, e o teste novo foi incluído. Montagens e binds iguais (só a ordem mudou); nomes das variáveis e flags iguais (`SIAA_RENOVACAO=1`, publicação 0). Única porta publicada: 6080, em 127.0.0.1. CDP Chrome/158, Xvfb, VNC, websockify, renovador e `sessao_virtual.sh` ativos; uma aba do Windows App. |
| 13:40:17 | Renovação retomada | v83 (`ativa=true`, `suspensa=false`), igual à v81. |
| 13:40:28 | Renovar agora único `rn-a505dae2`, `[academico, financeiro]`, HTTP 201 | `concluida` / `completo`. Detalhes abaixo. |

- **Login:** autenticação nova com TOTP remoto; login concluído em t = 100,6 s.
- **Acadêmico:**
  - menu de 50,6 s, com a árvore lendo a folha destacada (`consulta_academica:folha*`);
  - coleta 200, consulta 200 com 4 iframes, **publicação ok**.
- **Financeiro:** coleta 200; consulta 200 com 0 vencidos, 1 a vencer e 30 pagos; **publicação ok** (`vinculo=sonda_da_publicacao`).
- **Coleta total:** 437 s.
- **Desseleção na Rede:** não foi exercitada (a seleção não ocorreu).
- **Episódio `ep-4a39a1f07a3d`:** encerrado. O alerta "Renovação SIAA bloqueada" foi recuperado às 13:49:06Z; nenhum incidente aberto.
- **Pings:** 200 nos dois módulos às 13:48:44Z (`visao_aberta`) e às 13:56:15Z (`ping_ok`). Inscrições continua 302, fora da renovação, como antes.
- **Preservação:** `/var/lib/siaa-retencao/recuperacao-20261218-rn-a505dae2/` (log, `renovador.log`, estados, pings, `SHA256SUMS`). Intervenções anotadas em `observacao-72h-20261215/NOTA.txt`; o observador continua ativo (PID 1216088).

### Rollback do #103

1. Revert do merge `9039eae` em `feat/executor-linux` e um deploy único do executor.
2. Alternativa imediata: `docker load` de `pre-exec-103-20261218/executor.tar.gz` (imagem `siaa-executor-linux:pre-103-20261218`).

### Estado ao encerrar

- Acadêmico e Financeiro com sessão publicada e pings 200.
- Sem episódio e sem alerta aberto. Renovação ativa (v83), agenda, política e keepalive inalterados.
- Executor no #103 (`9039eae`, imagem `313671c5`). Observador de 72 h ativo.

## Rodada offline de confiabilidade (18/12/2026, tarde; nada implantado)

Relatório completo: `docs/CONFIABILIDADE-EXECUTOR-2026-12-18.md`. Produção igual: executor `9039eae`, renovação
ativa, agenda, política e keepalive sem mudança. Nenhuma prova, nenhum Renovar agora, nenhum Liberar.

**Resultado:** nas listas inteiras da Rede, o #103 empata com Tesseract+Paddle (9/10 válidas aceitas, 0/30 inválidas).
Trocar o motor não se justifica agora. R3 entraria em 11 de 46 falhas do histórico e R4 em 2.

| Branch (PR em rascunho) | Conteúdo | Base |
|---|---|---|
| `feat/metricas-ocr` | tempo por componente e etapa | `feat/executor-linux` |
| `feat/repeticao-visual-sem-login` | R4 na API | `main` |
| `feat/recuperacao-tecnica` | R3, módulos independentes, coleta sem login | `feat/executor-linux` |
| `feat/camada-visual` | leitura centralizada de menu e Rede | `feat/executor-linux` |
| `analise/base-visual-ocr` | base rotulada, comparação e simulador | `feat/camada-visual` |

**Concluído em 18/12, à tarde:**
- **Imagem do executor:** 70 suítes e 1.131 testes com #104, #106 e #107 juntos, sem regressão. As 23 falhas locais vêm do
  Tesseract 5.4. Dois desses testes também dependiam da velocidade da máquina (corrigidos no #109).
- **R4:** 13 de 13 cenários com API e renovador reais e SIAA simulado. **R3:** 4 de 4 sobre captura real. Nada no Windows App.
- **16 falhas de login ou prazo:** todas anteriores ao #82. Depois dele, 13 logins certos em 13. Continua aberto só o Edge
  remoto em branco (`rn-f1dc7cff`).
- **72 h:** relatório definitivo na seção 9. A abertura do dia concentrou 72 % do tempo perdido do Acadêmico.
- **PRs novos, em rascunho:** #109 (teste) e #110 (`SIAA_OCR_UMA_THREAD`, desligada).

**Regra operacional sugerida:** esperar pelo menos 5 min após reiniciar o executor antes de renovar.

**Pendente (cada item exige autorização):** merges, implantação desligada, prova assistida do R3 e decisão sobre a espera do
Edge em branco.

## Autonomia operacional (18/12/2026, noite; nada implantado)

Relatório: [`AUTONOMIA-OPERACIONAL-2026-12-18.md`](AUTONOMIA-OPERACIONAL-2026-12-18.md).

- Achado: em 13 de 28 aberturas o sistema nem tentou às 07:30, por episódio herdado bloqueado.
- Rascunhos novos, desligados: #113 (reavaliação na abertura), #114 (repetição técnica no dia), #115 (segunda leitura
  da Rede). Integração: #116 (API, com #102) e #117 (executor: #94, #109 a #112 e #115).
- Recomendação: primeiro só a API (#116), depois o executor (#117) em deploy próprio.
- O #114 torna o R4 (#105) desnecessário: não ligar os dois.
- Pendente: suíte do executor na imagem; prova supervisionada do portal autenticado com módulo expirado.

## #116 em produção e três opções ativas (18/12/2026, horários de Brasília)

- **17:56**, deploy do #116 (SHA validado `6e363172`, merge `9ed4a4c8`), só na API, com as opções desligadas.
- **20:56**, ativação com um deploy do mesmo código: `SIAA_RENOVACAO_ABERTURA=1`, `SIAA_RENOVACAO_REPETICAO_TECNICA=1` e
  `SIAA_RENOVACAO_PRIORIDADE_ACADEMICO=1`, efetivas em session-api, keepalive e alertas. `SIAA_RENOVACAO_REPETICAO=1` já valia;
  demais variáveis, agenda e executor sem mudança. Renovação suspensa por menos de 1 min e religada.
- Sem episódio nem execução no momento da ativação; Acadêmico e Financeiro disponíveis no ciclo das 21:00.
- **Sábado 19/12:** a API reconhece a abertura às 07:30. É o primeiro uso real da política; até aqui ela só foi testada offline.
- **Voltar atrás:** retirar as três linhas no Easypanel e fazer um deploy, ou subir as imagens `:pre-ativacao-116` (mesmo
  código, opções pela configuração) ou `:pre-116` (código anterior). Backup em `pre-ativacao-116-20261218`.
- **#117 (executor):** rascunho, `2c904d2e`, suíte na imagem sem falha nova contra a versão implantada. Não implantado.

## Rodada autônoma de janeiro (26 e 27/12/2026; nada implantado)

Relatório: [`RODADA-JANEIRO-2026-12-26.md`](RODADA-JANEIRO-2026-12-26.md).

- **Prova do #125:** não executada, porque o servidor ficou inacessível (SSH e session-api) da noite até o fim da
  janela.
- **Defeito encontrado e corrigido em rascunho:** com o #125, uma reconexão que falha bloqueava também o dia
  seguinte. Correção: #126 (API) e #127 (executor), `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA` desligada. Recusa e
  incerteza continuam bloqueando, com 7 sequências testadas.
- **Integrações definitivas, rascunho:** executor #128 `343cf6d`, API #129 `22ea516`. Suítes completas sem falha nova
  contra a base implantada.
- **Medido:** com pouca CPU, o Tesseract em paralelo deixa a leitura da Rede 2,7 vezes mais lenta. O #110 resolve, e
  fica para depois das sete aberturas.
- **Próximo passo:** prova supervisionada do executor integrado, depois o plano da §9 do relatório.


## Validação final de janeiro (27/12/2026; nada implantado)

Relatório: [`VALIDACAO-JANEIRO-2026-12-27.md`](VALIDACAO-JANEIRO-2026-12-27.md).

- **Servidor:** queda real de 26/12 ~22:51 a 27/12 07:50, sem OOM nem desligamento limpo. **O executor ficou parado** e
  precisa ser religado antes da próxima abertura.
- **Prova do #128:** não executada (executor parado). Pacote validado e pronto.
- **#130 (executor) e #131 (API), rascunho:** corrigem repetição indevida de credencial, possível também no código implantado.
- **#110:** 0 decisões diferentes em 2.484 leituras; ganho grande com 1 ou 2 CPUs, nenhum com 4.

## Autonomia e plano definitivo (27/12/2026)

Relatório: [`AUTONOMIA-JANEIRO-2026-12-27.md`](AUTONOMIA-JANEIRO-2026-12-27.md).

- **Executor religado** às 08:17 com um `docker start` autorizado; estável, sem login.
- **#132:** volta sozinho após reboot ou queda. **#133:** queda durante o login espera uma pessoa; históricos com `fsync`. **#134:** limite
  opcional da desconexão persistente. Todos rascunhos.
- **Dependência:** ligar a classificação técnica na API antes do executor novo.
- **Prova #128 + #130:** pacote e roteiro prontos, com a recomendação de incluir o #110.
- **Revisão da tarde:** progresso remoto com evidência local corrigido em #130, #131, #133 e #134; o pacote da prova passou a `18842ad`
  (§4.1 do relatório).
- **Prova única executada:** `rc=0`, 282 s, dois módulos com HTTP 200, publicação 0. [Relatório](PROVA-CANDIDATO-JANEIRO-2026-12-27.md). Próximo passo: a API.

- **API de janeiro implantada em 27/12** (`9e577a0`): [relatório, acompanhamento e critérios de volta](IMPLANTACAO-API-JANEIRO-2026-12-27.md). Executor: pacote #135, não implantado.
