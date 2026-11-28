# Checkpoint — renovação automática (28/11/2026)

Ponto retomável. Nada mesclado, implantado ou ativado nesta sequência.

## Em produção (inalterado)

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
