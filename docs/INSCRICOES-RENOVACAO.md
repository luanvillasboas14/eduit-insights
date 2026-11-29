# Renovação automática de Inscrições — evidências e roteiro

Desligada por padrão (`SIAA_RENOVACAO_INSCRICOES`). O fluxo manual (card "Consulta de inscrições"
do painel, Testar/Salvar) continua igual. Contrato: `CONTRATO-CONEXAO-SIAA.md`, seção
"Renovação automática de Inscrições".

## Evidências (29/11/2026, sanitizadas: sem cookie, ViewState, CPF ou nome)

Prova na sessão remota do executor, com `prova.lock` segura no mesmo processo que operou a tela.

- Caminho: Vestibular → Consultas → Consulta De Candidatos Por Cpf.
- **Abertura (requisição usada):** `index.jsp?token=…` 302 (passagem do portal) e
  `GET /siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf` 200, tipo documento, ~10,7 kB, iniciador
  do próprio módulo. Sem corpo: não leva CPF, nome nem ViewState. A página abre com a mensagem
  "Não foram encontradas inscrições para o vestibular/candidato informado."
- **Quadro reaproveitado:** depois de aberta uma vez, fechar a aba e reabrir pelo menu **não** gera
  GET novo (o portal reaproveita o quadro). Recarregar o portal (`home.jsf`) antes de abrir o item
  gera.
- **Consulta com CPF de teste (referência, não usada na automação):** digitar os 11 dígitos gerou
  **uma** requisição `POST wsvcon01.jsf` xhr 200 (~5,2 kB), `source`/`execute` = `formParametros:cpf`,
  evento `keyup`, `render` = nome + `formDados`, semestre lido do campo (`anoSemVest_input`). O nome
  enviado é o que estava no campo naquele instante (não é processado: `execute` só o CPF). Resposta:
  `partial-response` com 3 `<update id=…>`, `form#formDados` com `formDados:dataTableDados`, linhas
  `data-ri`, 1 ViewState, sem `error`/`redirect`.
- **Recuperação manual (29/11 01:36 UTC):** cURL do GET de abertura → `POST /session/inscricoes/test`
  VIVO (GET + ping `execute=@none`, `ping_ok`, formulário `formParametros`) → `POST /session/inscricoes`
  gravada, vínculo `publicacao`, sonda síncrona `visao_aberta`. Keepalive seguinte (01:39:50): etapa
  `ping`, motivo `ping_ok`, modo `jsf`. Acadêmico e Financeiro sem alteração.
- **Consumidor:** o serviço de inscrição (`banco_inscricao`) **não** usa hoje esta sessão. A
  conferência do orquestrador usa um cURL próprio do `svrel28.jsf` colado no painel dele; o cliente
  que leria a session-api (`siaa-vestibular.js`, módulo padrão `vestibular`) só aparece num script de
  prova (`api-only-poc.js`) e o contêiner não tem `SIAA_SESSION_URL`/`SIAA_SESSION_TOKEN`.

## Validação: HTTP 200 sozinho não basta

| Situação | Sinal |
|---|---|
| Sessão válida | GET 200 com formulário POST + ViewState **e** ping JSF com `partial-response` e ViewState novo |
| Sessão expirada | redirecionamento/marcas de login no GET, ou `redirect`/login no ping |
| Visão expirada | `ViewExpiredException` no ping (não é falta de login) |
| Erro JSF | `<error-name>` no ping |
| Resultado / nenhum candidato (consulta com CPF) | linhas `data-ri` em `formDados` / mensagem de lista vazia |

## Roteiro de implantação (nada mesclado, implantado ou ativado)

1. **API** (`main`): merge e um deploy do Compose `eduit_insights`, com a renovação suspensa, sem
   execução e com a trava livre. Configuração nova ausente = `0` (comportamento de hoje).
   Conferir: `/health`, `funcoes.renovacao_inscricoes=false`, Inscrições `valida`/`atualizacao_manual`
   como antes, Acadêmico e Financeiro iguais, agenda e históricos preservados.
2. **Executor** (`feat/executor-linux`): merge e deploy do Compose `siaa-executor-linux`, como nas
   implantações anteriores (sem execução, trava livre, volumes de perfil e estado preservados,
   imagem anterior guardada para rollback). Sem a configuração ligada, a API nunca pede Inscrições:
   o executor novo se comporta como o atual.
3. **Painel** (`master`): o merge dispara o deploy automático.
4. **Prova controlada** (publicação 0): `python -m canvas_remote.prova_sessao 480 --modulos inscricoes`
   com `SIAA_SESSION_PUBLISH=0`, com autorização. Conferir: Rede aberta antes, portal recarregado,
   GET de abertura copiado, validação JSF `ping_ok`, nenhuma publicação.
5. **Ativar** `SIAA_RENOVACAO_INSCRICOES=1` no `.env` do Compose `eduit_insights` (session-api,
   keepalive, alertas) e recriar com as mesmas precauções. Depois, observar a próxima expiração
   natural de Inscrições.

Rollback: desligar a configuração (efeito no próximo ciclo; o estado gravado continua legível nos
dois sentidos). Código: reverter os merges e fazer deploy.
