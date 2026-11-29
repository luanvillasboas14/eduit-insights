# Checkpoint — renovação automática (28–29/11/2026)

Ponto retomável. **Atualizado em 29/11/2026 14:35 UTC.**

## 29/11 — Inscrições: implantação parcial, incidente do painel e pendências

### Em produção agora

| Componente | Versão | Observação |
|---|---|---|
| API `eduit_insights` | `main` `755fd6f` (#50, árvore `ee40565`), deploy 03:16 UTC | `SIAA_RENOVACAO_INSCRICOES=0` (session-api, keepalive, alertas); repetição=1, espaçamento=1 mantidos |
| Executor `siaa-executor-linux` | `feat/executor-linux` `606eace` (#51, árvore `a85a59e`), imagem `137e10e9`, deploy 03:19 | renovador ativo; serviço com publicação 0 |
| Painel | imagem `cfa478ac` = `master` `144e280` (#165, mesclado por terceiro às 12:44; **contém o #167**) | responde 200 (domínio e porta interna) desde 12:46 |
| Renovação | ativa, não suspensa, versão 38 (restaurada 03:37) | sem execução, sem episódio, trava livre |
| Agenda | versão 2, seg–sáb 07:30–23:51 BRT | domingo: fechada; não alterada |

### Inscrições
- Sessão recuperada manualmente em 29/11 01:36 UTC (Testar VIVO + Salvar, GET de abertura sem CPF);
  keepalive 01:39 `ping_ok` modo JSF.
- Prova controlada do #51 com publicação 0 **aprovada** (03:01 UTC, 70,9 s, `ping_ok`), após duas
  correções (filtro `wsvcon01.jsf`, leitura do rótulo azul "Vestibular") e o rótulo de etapa.
- **Pausado:** prova única com publicação ligada e ativação de `SIAA_RENOVACAO_INSCRICOES`.
- Publicação pelo cURL mínimo ainda **não exercitada ao vivo**; renovação por expiração natural pendente.
- Serviço consumidor (`banco_inscricao`) não usa esta sessão (usa cURL próprio do `svrel28.jsf`).

### Incidente do painel (#167)
- 03:21 UTC: deploy automático do #167 (imagem `24d99180`); o web terminou "Suporte Comercial" e
  parou de responder (porta interna e domínio). 03:26: reinício único só do web → mesmo ponto.
- 03:32: rollback de web e worker para `04c99eca` (`1706cb0`) → 200. Logs em
  `/var/lib/siaa-retencao/painel-167-regressao-20261129` (root, 0700).
- Investigação: nas duas subidas travadas, web e worker pararam logo após "logins sem cadastro"
  (as saudáveis seguem em ~0,2 s pelas ~20 etapas de DDL de `app.py`). Em ambiente isolado (rede
  interna, Postgres descartável, web+worker juntos) a imagem `24d99180` responde em 3 s, como a de
  rollback. Desde 12:46 a imagem `144e280`, que contém o #167 (hashes iguais), está saudável.
  Postgres sem log entre 03:15 e 03:40 (sem log de trava). **Conclusão:** o código do #167 não
  reproduz; causa provável = espera por trava/conexão no banco durante o DDL de subida — **hipótese
  sem prova**.
- PR de reversão preparado em rascunho, sem merge: mfpi1209/dcz-crm-sync#168.

### Backups e rollback
- API: `/var/lib/siaa-retencao/pre-insc-api-20261129-insc` (imagens `:pre-insc-20261129-insc` + estado).
- Executor: `/var/lib/siaa-retencao/pre-insc-exec-20261129-insc` (`siaa-executor-linux:pre-insc-20261129-insc`).
- Painel: `painel-rollback:banco_painel_{eduit,worker}-pre-167` (`04c99eca`).

### Pendências
1. **Próximo keepalive: segunda 30/11 07:30 BRT (10:30 UTC)** — confirmar a validade atual dos cookies
   (último keepalive 29/11 02:49:52 UTC, os três com 200).
2. Decidir sobre #168 (reversão) diante da investigação; se o #167 ficar, observar a próxima subida do
   painel (e, se possível, ligar log de espera por trava no Postgres).
3. Prova única com publicação ligada de Inscrições; só depois ativar `SIAA_RENOVACAO_INSCRICOES=1`.
4. Renovação automática de Inscrições por expiração natural (depois da ativação).
5. Linha do `renovador` 08:00 UTC `sondar falha=ReadTimeout` (isolada; observar).
6. #38 segue separado; PRs de documentação #42, #35 e este (#48) abertos.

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
