# Contrato — renovação automática das sessões SIAA

Três partes, um contrato. Aditivo: nenhuma rota existente muda (`/session/*`, `/availability`, `/conexao/*`).

- **session-api** (`eduit-ead/eduit-insights`, `main`): decide, guarda o estado e atribui execuções.
- **executor Linux** (`feat/executor-linux`): processo `renovador` que **puxa** trabalho e roda o fluxo da p10
  (`python -m canvas_remote.prova_sessao 480` com publicação habilitada **só no processo filho**).
- **painel** (`mfpi1209/dcz-crm-sync`, página "Conexão SIAA"): mostra e controla (só admin), via repasse com token
  no servidor (mesmo padrão de `routes/conexao_siaa.py`).

## Mecanismo (por que assim)

- Sem Docker socket, sem SSH, sem endpoint que aceite comando. O executor só faz requisições **de saída** HTTPS à
  session-api (o mesmo destino de produção já usado na publicação, `https://siaa-session-prod.6tqx2r.easypanel.host`,
  token em `/segredos/session_token`). A única ação que a API pode atribuir é `renovar` (fluxo fixo).
- Duas chaves de desligamento: (1) `config.ativa=false` na API (padrão); (2) o `renovador` só sobe no contêiner do
  executor com `SIAA_RENOVACAO=1` no Environment (padrão ausente = não sobe).
- Exclusão mútua entre manual e automático: a trava existente `prova.lock` (`trava_executor.prova_exclusiva`), que a
  própria `prova_sessao` adquire. O renovador testa a trava (não bloqueante) antes de pedir trabalho e nunca roda duas.

## Estado persistido (session-api, volume `cookies`)

`renovacao_estado.json` (gravação atômica, trava própria `.renovacao.lock`, `versao` para 409):

```json
{"config": {"ativa": false, "suspensa": false, "versao": 0, "atualizada_em": null},
 "episodio": {"id": "ep-<sha>", "desde": "…Z", "modulos": ["financeiro"], "motivo": "sessao_expirada",
              "tentativas_automaticas": 1, "bloqueado": true, "bloqueio_motivo": "falha_login",
              "liberado_em": null},
 "execucao_atual": null,
 "ultima_renovacao_ok": "…Z" }
```

Execuções em `renovacao_execucoes.jsonl` (uma linha por mudança de estado de execução, sanitizada, limitada).

## Regras de decisão (automática)

Inicia **uma** execução automática só se TODAS valem no instante da atribuição (sob a trava):
1. `config.ativa` e não `config.suspensa`;
2. agenda de `/conexao` aberta agora (`conexao.janela_aberta`) — agenda inativa conta como aberta;
3. sem pausa manual (`conexao_pausa`); disponibilidade não está em `pausa` nem `desconhecido`;
4. algum módulo com último resultado do keepalive `classe=sessao_expirada` (evidência de autenticação: redirect/página de
   login, não 5xx/rede/visão expirada/inconclusivo), **fresco** (`agora - em ≤ 2*intervalo + 60 s`) e observado
   **depois** que a janela abriu (`em ≥ ativo_desde` do worker) — ao reabrir, a verificação do keepalive vem primeiro;
5. o episódio corrente não está bloqueado e ainda tem 0 tentativas automáticas;
6. não há execução `pendente`/`atribuida`/`em_execucao`.
Dois módulos expirados = um episódio, uma execução (o fluxo recupera os dois). Nada por duração presumida (8/12 h).
Episódio: começa na primeira evidência `sessao_expirada` desde o último estado válido dos dois módulos; termina quando o
keepalive registra `disponivel` nos **dois** módulos depois disso (ou depois de uma renovação concluída). Id estável
(derivado do instante da primeira evidência) → reinício não cria episódio novo.

Manual ("Renovar agora"): exige confirmação explícita; ignora `ativa`, `suspensa`, agenda e bloqueio do episódio (é uma
decisão humana), mas respeita: nenhuma execução em andamento, pausa manual (recusa com motivo), disponibilidade
`desconhecido`. Não conta como tentativa automática.

## Execução (ciclo de vida)

`pendente` (manual) → `atribuida` (lease 90 s) → `em_execucao` (heartbeat ≤ 30 s) →
`concluida` | `falhou` | `incerta` | `cancelada` | `interrompida`.
- Prazo: 480 s da prova; a API considera `interrompida` uma execução sem heartbeat por 120 s, ou com
  `agora > inicio + 480 + 120 s`. Executor reiniciado com execução local aberta informa `interrompida`.
- `falhou`, `incerta`, `interrompida` **bloqueiam** o episódio (`bloqueado=true`, motivo fixo) até "Liberar nova
  tentativa". Sem repetição automática. `cancelada` (antes de qualquer envio de credencial; ex.: janela fechou antes de
  começar, trava ocupada, condição não vale mais) não bloqueia nem consome a tentativa.
- Janela fechou durante `em_execucao`: segue até concluir no prazo; a execução registra `janela_fechou_durante=true`.
- Publicação `incerto`/`divergente`/`incompativel` em qualquer módulo → `incerta` (bloqueia). Nunca reenviar POST,
  senha ou TOTP.
- Parada que exige intervenção (MFA herdado ou ambíguo, conta divergente, recusa de autenticação, política
  inesperada) → `falhou` com `proxima_acao="intervencao_humana"`.

## Rotas da session-api (token Bearer; sem token → 401)

### Painel
- `GET /renovacao/status` →
```json
{"gerado_em": "…Z",
 "estado": "desativada|aguardando_agenda|monitorando|em_execucao|concluida|bloqueada|falhou",
 "motivo_estado": "texto curto de lista fixa",
 "config": {"ativa": false, "suspensa": false, "versao": 0, "atualizada_em": null},
 "executor": {"visto_em": "…Z|null", "ocupado": false},
 "episodio": {"id": "…", "desde": "…Z", "modulos": ["financeiro"], "motivo": "sessao_expirada",
              "tentativas_automaticas": 0, "bloqueado": false, "bloqueio_motivo": null} ,
 "execucao_atual": { …execução… } ,
 "ultima_execucao": { …execução… } ,
 "ultima_renovacao_ok": "…Z|null",
 "proxima_acao": "nenhuma|aguardar|revisar_e_liberar|intervencao_humana|renovacao_manual"}
```
  Execução: `{"id": "rn-<hex>", "tipo": "automatica|manual", "estado": "…", "gatilho": {"modulos": [...],
  "motivo": "sessao_expirada|manual"}, "criada_em", "inicio", "fim", "duracao_ms", "ultimo_progresso":
  {"etapa": "…", "em": "…Z"}, "janela_fechou_durante": bool, "login": "ok|falhou|nao_executado",
  "modulos": {"academico": {"coleta": "ok|falhou|nao_executada", "http": int|null,
  "publicacao": "ok|incerto|divergente|incompativel|nao_publicada|nao_executada", "vinculo": str|null,
  "sessao_validada": bool|null}, "financeiro": {…}}, "erro": "motivo de lista fixa|null",
  "proxima_acao": "…"}`. **Publicação confirmada** = `publicacao == "ok"`; **sessão validada** = `sessao_validada`
  (sonda/consulta 200 JSF). São campos distintos.
- `GET /renovacao/execucoes?limite=1..100&antes=<ISO>` → `{"itens": [execução…], "proximo_antes": "…Z|null"}`
  (mais recentes primeiro; mesma semântica de cursor de `/conexao/historico`).
- `PUT /renovacao/config` `{"ativa": bool, "versao": int}` → `{"config": …}`; 409 `{"error":"versao","atual":n}`.
- `POST /renovacao/suspensao` `{"suspensa": bool, "versao": int}` → `{"config": …}`; 409.
- `POST /renovacao/solicitar` `{"pedido_id": "<32 hex>", "confirmacao": "substituir_sessoes"}` → 201
  `{"execucao": …}`; mesmo `pedido_id` de novo → 200 com a mesma execução (idempotente); outra execução ativa → 409
  `{"error":"execucao_ativa"}`; pausa manual → 409 `{"error":"pausa_manual"}`; sem confirmação → 400.
- `POST /renovacao/liberar` `{"episodio_id": "…", "versao": int}` → `{"episodio": …}` (zera bloqueio e tentativas
  daquele episódio; não inicia nada sozinho; 409 se outro episódio/versão).

### Executor (o mesmo token; só campos de lista fixa)
- `POST /renovacao/executor/sondar` `{"executor_id": "<hex>", "trava_livre": true}` → `{"acao": "nenhuma"}` ou
  `{"acao": "renovar", "execucao_id": "rn-…", "prazo_s": 480}` (atribuição atômica; reavalia as regras; com
  `trava_livre=false` nunca atribui). Atualiza `executor.visto_em`.
- `POST /renovacao/executor/<id>/progresso` `{"etapa": "<enum>"}` — enum: `preparacao, navegador, login_local,
  login_remoto, credenciais_enviadas, autenticado, coleta_academico, coleta_financeiro, publicacao, finalizando`.
- `POST /renovacao/executor/<id>/concluir` `{"estado": "concluida|falhou|incerta|cancelada", "login": …,
  "modulos": {…como acima…}, "erro": "<enum>|null", "credenciais_enviadas": bool, "duracao_ms": int}`.
- `POST /renovacao/executor/<id>/interrompida` `{"motivo": "reinicio_executor|prazo_excedido"}`.
Erros do executor (`erro`), lista fixa: `prova_ja_ativa, preparacao_recusada, disponibilidade_bloqueia,
navegador_falhou, login_falhou, mfa_herdado_ou_ambiguo, conta_divergente, autenticacao_recusada,
politica_inesperada, coleta_falhou, publicacao_incerta, prazo_excedido, saida_inesperada, desconhecido`.

Nada nas respostas, no estado, nos eventos ou nos logs contém cookie, ViewState, token, senha, TOTP, cabeçalho, cURL,
URL com parâmetros, mensagem de exceção, RGM ou dado de aluno.

## Painel (mesma página)

Card "Renovação automática" com: estado (rótulos dos estados acima), módulo e motivo do gatilho, tipo
(manual/automática), início, duração, último progresso, resultado por módulo (login, coleta, **publicação confirmada**,
**sessão validada**), última renovação bem-sucedida, erro sanitizado, próxima ação, e histórico de execuções paginado
(mesmo comportamento do histórico corrigido: polling recarrega a 1ª página, preserva "Carregar mais"). Controles (só
admin, com `versao`/`pedido_id` e confirmação): ativar/desativar; "Renovar agora" (confirma envio de credenciais e
substituição das sessões); suspender/retomar novas renovações (não mata a execução em andamento); "Liberar nova
tentativa" (episódio bloqueado). Polling só lê `/renovacao/status` e `/renovacao/execucoes`; nunca dispara nada.

## Ajustes (backend, 2026-11-16)

Esclarecimentos da implementação na session-api (`src/renovacao.py`); nenhuma forma acima foi removida ou renomeada.

- **Versões**: sem arquivo, `config.versao = 0`. `PUT /renovacao/config`, `POST /renovacao/suspensao` e
  `POST /renovacao/liberar` usam **o mesmo** `config.versao` (único contador dos controles do painel) e o incrementam.
  `liberar` responde `{"episodio": …, "config": …}`; 409 `{"error":"episodio","atual":id|null}` (outro episódio),
  `{"error":"versao","atual":n}` ou `{"error":"episodio_nao_bloqueado"}`.
- **Estado ilegível** (`renovacao_estado.json` corrompido ou fora da estrutura): falha fechada. `sondar` → `nenhuma`
  sem gravar; status `estado=bloqueada`, `motivo_estado=estado_ilegivel`, `proxima_acao=intervencao_humana`,
  `config.ilegivel=true`; `solicitar`, `liberar` e rotas do executor `/<id>/…` → 503 `{"error":"estado_ilegivel"}`.
  Só `PUT /renovacao/config` e `POST /renovacao/suspensao` reparam (aceitam qualquer `versao`, gravam `versao`+1),
  recomeçando sem episódio/execução e com **corte de evidência** no instante do reparo (evidência anterior não dispara).
- **Agenda ou pausa de `/conexao` ilegíveis** bloqueiam o automático (`motivo_estado=configuracao_ilegivel`); pausa
  ilegível também recusa o manual (409 `pausa_manual`). (Para o keepalive continuam valendo como inativas.)
- **Evidência**: exige no status do keepalive `estado_worker="ativo"` e `ativo_desde`; `intervalo` = `worker.intervalo_s`
  → `agenda.intervalo_s` → 300. Limite de frescor inclusivo. Também precisa ser ≥ `episodio.desde`.
- **Evidência amarrada à versão do cookie (revisão)**: o keepalive grava, só no arquivo interno
  `conexao_status.json` (chave `sondas`, por módulo), o hash da versão do cookie que o ciclo sondou (lida antes da
  sonda), o início do ciclo e o `em` do resultado. **Nunca** no status público, nos eventos nem no histórico de
  `/conexao/*`, cujo formato não muda. A API só aceita `sessao_expirada` (para abrir/acumular episódio e para
  disparar) se: `sondas[m].em == ultimo_resultado.em`; o hash == hash do conteúdo atual do cookie do módulo
  (`read_module_state`); e o início do ciclo > corte do episódio anterior. Assim, ciclo em voo durante a publicação
  do executor ou durante uma re-semeadura manual não reabre episódio nem dispara depois de Liberar/Ativar/Retomar;
  só a evidência de um ciclo sobre a versão atual conta. Status sem `sondas` (keepalive antigo) não dispara.
- **Relógio**: evidência com `em > agora + 60 s` é recusada (relógio voltou ou keepalive parado).
- **Episódio**: `id = "ep-" + sha256(desde ISO com ms)[:16]`; um segundo módulo expirado entra no mesmo episódio
  (`modulos` acumula). Não termina enquanto houver execução ativa. Ao terminar (dois módulos `disponivel` depois de
  `desde`, ou execução `concluida`) grava um corte; evidência com `em ≤ corte` não abre episódio novo.
- **Bloqueio**: qualquer `falhou`/`incerta`/`interrompida` — inclusive de execução manual — bloqueia o episódio aberto.
  Sem episódio aberto não há o que bloquear: o status mostra `falhou` até os dois módulos voltarem `disponivel` depois
  do fim. `bloqueio_motivo` ∈ `falha_login` (erros de login/MFA/conta/política ou `login=falhou`), `falha_execucao`,
  `resultado_incerto`, `execucao_interrompida`, `cancelamentos_repetidos`.
- **Canceladas automáticas (revisão)**: `cancelada` sem credenciais devolve a tentativa, mas com teto e espera por
  episódio: o episódio guarda `canceladas_automaticas` e `ultima_cancelada_em` (aditivos); nenhuma atribuição
  automática antes de 300 s da última cancelada (`motivo_estado=espera_apos_cancelamento`); na 3ª cancelada o episódio
  bloqueia com `bloqueio_motivo=cancelamentos_repetidos` (status `bloqueada`, `motivo_estado=cancelamentos_repetidos`,
  `proxima_acao=revisar_e_liberar`). Liberar zera os dois campos.
- **Manual**: a suspensão bloqueia só o automático (decisão registrada). Recusa só `desconhecido` na disponibilidade
  (409 `{"error":"disponibilidade_desconhecida"}`, valor novo); `pausa` por indisponibilidade não impede. A pendente é
  reavaliada na sondagem: pausa manual → `cancelada` com `erro=pausa_manual`; disponibilidade desconhecida →
  `cancelada` com `disponibilidade_bloqueia`. Pendente sem executor por 600 s → `cancelada` com `nao_atribuida`.
  `gatilho.modulos` = módulos do episódio aberto ou os dois. Corpo: só `pedido_id` e `confirmacao`.
- **Prazos** (avaliados em toda leitura/sondagem/rota, sem thread): `inicio` = instante da atribuição. `atribuida` sem
  nenhum progresso por 90 s → `interrompida`/`lease_expirado`; `em_execucao` sem progresso por 120 s →
  `interrompida`/`sem_heartbeat`; `agora > inicio + 600 s` → `interrompida`/`prazo_excedido`. Heartbeat = qualquer
  `POST …/progresso` (pode repetir a etapa). `progresso` responde `{"ok": true, "estado": "em_execucao"}`.
- **Erros atribuídos pela API** (aditivos à lista do executor): `nao_atribuida`, `lease_expirado`, `sem_heartbeat`,
  `reinicio_executor` (via `/interrompida`), `pausa_manual`.
- **Janela**: a API não cancela execução já atribuída; "fechou antes de atribuir" = não atribui. Fechou com a execução
  `atribuida`/`em_execucao` → `janela_fechou_durante=true` (registrado no jsonl).
- **Reentrega**: `sondar` do mesmo `executor_id` com a execução ainda `atribuida` (sem progresso) devolve a mesma
  atribuição (resposta anterior perdida) e **reinicia** `inicio` e o lease para o instante da reentrega, para o prazo
  de 600 s da API não vencer antes do prazo local do executor. Outro executor: `nenhuma`.
- **`concluir`**: obrigatórios `estado` e `credenciais_enviadas`; `login` (padrão `nao_executado`), `modulos`
  (módulo ausente = tudo `nao_executada`/`null`), `erro`, `duracao_ms` (0..3600000) opcionais. `http` null ou 100..599;
  `vinculo` null ou `publicacao|sonda_da_publicacao|substituida|indeterminado`. Normalizações: `cancelada` com
  credenciais enviadas (relatadas ou etapa `credenciais_enviadas`) → `incerta`; `cancelada` depois de qualquer
  progresso em etapa ≥ `autenticado` (máximo atingido, não só o último) → `falhou` com `erro=saida_inesperada` (não
  devolve a tentativa e bloqueia); publicação
  `incerto|divergente|incompativel` em qualquer módulo → `incerta` (`erro=publicacao_incerta` se nulo); `concluida`
  sem `login=ok` ou sem `publicacao=ok` nos dois módulos → `incerta`. `proxima_acao` da execução:
  `falhou` com erro de MFA/conta/recusa/política → `intervencao_humana`; demais falhas → `revisar_e_liberar`.
- **Relatos fora de hora**: execução já encerrada → 409 `{"error":"execucao_encerrada","estado":…}` (progresso,
  concluir, interrompida); `concluir` tardio fica em `relato_tardio` sem mudar o estado. Pendente → 409
  `execucao_nao_atribuida`; id desconhecido → 404 `execucao_desconhecida`; id fora de `rn-<32 hex>` → 400.
- **Execução pública** ganha `episodio_id`, `credenciais_enviadas` e `relato_tardio` (aditivos). Campos internos
  (executor, pedido, lease, heartbeat) não saem.
- **Status**: precedência `em_execucao` > `bloqueada` > `falhou` > `desativada` (`config_inativa`|`suspensa`) >
  `aguardando_agenda` (`janela_fechada`) > `concluida` (`renovacao_ok`, por 30 min após o fim, sem episódio) >
  `monitorando`. `motivo_estado` ∈ `execucao_ativa, episodio_bloqueado, ultima_execucao_falhou, config_inativa,
  suspensa, janela_fechada, renovacao_ok, configuracao_ilegivel, pausa_manual, disponibilidade_pausa,
  disponibilidade_desconhecida, sem_evidencia, tentativa_consumida, evidencia_nao_fresca, aguardando_executor,
  estado_ilegivel, cancelamentos_repetidos, espera_apos_cancelamento`. `executor.ocupado` = execução `atribuida`/`em_execucao` ou último `trava_livre=false`.
- **Execuções**: `limite` padrão 20; parâmetro desconhecido (exceto `token`) → 400; ordem por `criada_em` (ms),
  empates no corte entram juntos. O jsonl guarda ~2000 linhas.
- **Erros 400**: `{"error": "<campo>: <motivo>"}`; campo fora da lista fixa → 400.

## Renovação seletiva por módulo (2026-11-19)

Aditivo. Nenhum campo existente muda de nome ou de significado para quem não conhece os novos; estados e
execuções gravados pela versão anterior continuam válidos.

**Episódio** ganha `modulos_estado` (por módulo do episódio):
```json
{"academico": {"tentativas_automaticas": 1, "bloqueado": true, "bloqueio_motivo": "falha_execucao",
               "resolvido": false, "resolvido_em": null, "liberado_em": null},
 "financeiro": {"tentativas_automaticas": 1, "bloqueado": false, "bloqueio_motivo": null,
                "resolvido": true, "resolvido_em": "…Z", "liberado_em": null}}
```
Campos antigos do episódio passam a ser derivados: `modulos` = módulos com evidência no episódio;
`tentativas_automaticas` = máximo; `bloqueado` = algum módulo bloqueado; `bloqueio_motivo` = o do primeiro módulo
bloqueado (ordem acadêmico, financeiro). Episódio antigo sem `modulos_estado` é lido com os valores do episódio em
cada módulo (`resolvido=false`).

**Regras (automática):** alvo = módulos do episódio **não resolvidos, não bloqueados, com 0 tentativas e com
evidência `sessao_expirada` válida e fresca** (mesma amarração ao cookie atual e ao corte). Os demais (saudáveis,
resolvidos, bloqueados ou sem evidência fresca) não entram. Uma execução por vez; dois módulos no alvo = uma execução
com login compartilhado. Cada módulo do alvo consome a sua tentativa. Módulo resolvido **continua resolvido até o
episódio terminar** (sem reabertura no mesmo episódio); se voltar a expirar, a expiração entra num episódio novo
depois que este fechar.

**Execução** ganha `modulos_solicitados` (lista; ausente em execuções antigas = os dois) e `resultado`
(`completo|parcial|falha|cancelada|null` enquanto ativa). Em `modulos[m]` a API acrescenta `situacao`:
`nao_solicitado|ok|falhou|incerto|pendente|nao_executado` e `motivo_situacao` (só com `nao_executado`:
`falha_anterior` = a execução parou num módulo anterior; `falha_antes_da_coleta` = parou antes de qualquer coleta).
`ok` = publicação `ok` e `sessao_validada=true`. Módulo solicitado e não tentado por falha anterior fica bloqueado
por cautela com `bloqueio_motivo=nao_executado`.
- `concluida` só com login `ok` e **todos os solicitados** `ok`. Algum `ok` e outro não → `resultado=parcial`
  (estado `falhou` ou `incerta`, como antes). Módulo não solicitado com publicação diferente de `nao_executada` →
  `incerta`/`publicacao_incerta`; com outra atividade é ignorado (zerado).
- Por módulo solicitado e presente no episódio: `ok` → `resolvido=true` (sem bloqueio); `incerto` →
  `bloqueado` com `resultado_incerto`; demais → `bloqueado` com o motivo da execução (`falha_login`,
  `falha_execucao`, `execucao_interrompida`). Módulos não solicitados não mudam. `cancelada` automática devolve a
  tentativa só dos solicitados (teto e espera continuam por episódio).
- Episódio termina quando todos os seus módulos estão resolvidos (ou pela regra antiga do keepalive).
- **Reexpiração (24/11/2026):** módulo `resolvido` volta a pendente (`resolvido=false`, `reexpirado_em`) só com
  evidência válida (`sessao_expirada` da versão atual do cookie, ciclo depois do corte) registrada **e** com ciclo
  iniciado depois de `resolvido_em`, e nunca com execução em andamento. Não apaga bloqueios e não dá tentativa
  automática (`tentativas_automaticas = max(atual, 1)`): volta só por ação humana ("Renovar agora" ou "Liberar").
- `ultima_renovacao_ok` só com `resultado=completo`.

**Rotas:**
- `sondar` → `{"acao": "renovar", "execucao_id", "prazo_s": 480, "modulos": ["academico"]}` (`modulos` aditivo;
  executor que não o conhece coleta os dois, como antes).
- `liberar` atinge os módulos não resolvidos **bloqueados ou com a tentativa automática já consumida** (ex.:
  reexpirado) e dá **exatamente uma** tentativa a cada um (`tentativas_automaticas=0`, sem bloqueio); resolvidos não
  mudam. Resposta ganha `modulos_liberados`. Sem alvos → 409 `episodio_nao_bloqueado`; com execução em andamento →
  409 `execucao_ativa`.
- `solicitar` (manual) atinge os módulos **não resolvidos** do episódio aberto (inclusive bloqueados e reexpirados,
  decisão humana); sem episódio, os dois. Não consome tentativa automática; com ela ativa, a automática não é criada.
- `liberar` e `solicitar` aceitam `"modulos": [...]` opcional — os alvos **mostrados na confirmação**. Diferente dos
  alvos atuais → 409 `{"error": "alvos_mudaram", "atual": [...]}` e nada muda; lista inválida → 400. Sem o campo
  (cliente antigo), vale o alvo atual: um painel antigo que mostre só os bloqueados libera também um módulo
  reexpirado (uma tentativa) sem tê-lo exibido — por isso o painel novo sempre envia `modulos`.
- `alvos.liberar` é vazio com execução em andamento (a rota responderia 409 `execucao_ativa`). `reexpirado_em` é
  limpo quando o módulo é liberado ou resolvido de novo.
- `GET /renovacao/status` ganha `alvos`: `{"renovar_agora": [...], "liberar": [...], "automatica": [...]}` — o que
  cada controle atingiria agora (`automatica` vazio quando nada é elegível).

**Executor:** a prova recebe `--modulos academico,financeiro` (sem a opção = os dois; prova manual inalterada).
Coleta só os pedidos, publica cada módulo assim que validado (publicação confirmada não é desfeita nem repetida) e
**para na primeira falha** (não segue para o próximo módulo). Prazo global único de 480 s.
