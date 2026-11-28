# Renovação: contrato novo e política de repetição (PR 1)

## Estado

- **Contrato:** ativo ao implantar a API. As classes novas de erro e o campo `evidencia` passam a
  ser aceitos; com o executor atual nada muda.
- **Política de repetição:** **desligada por padrão**. Liga só com `SIAA_RENOVACAO_REPETICAO=1`
  na session-api, depois que o executor enviar classificação e evidência (PR 2).
- **503 isolado:** ativo ao implantar a API/keepalive (ver abaixo).

## Contrato (`POST /renovacao/executor/<id>/concluir`)

Classes novas em `erro`: `tela_desconhecida`, `desafio_expirado`, `transacao_invalida`,
`credencial_rejeitada`, `conta_bloqueada`, `codigo_rejeitado`, `solicitacao_negada`.

Campo opcional `evidencia`:

| Campo | Valores | Ausente |
|---|---|---|
| `credencial_na_etapa` | `nao`, `sim`, `desconhecido` | `desconhecido` |
| `relogio_verificado` | booleano | não comprovado |
| `codigo_novo` | booleano | não comprovado |

Com a política desligada, as classes novas bloqueiam como hoje: `credencial_rejeitada`,
`conta_bloqueada`, `codigo_rejeitado` e `solicitacao_negada` pedem intervenção humana; as demais,
revisão e liberação. Erros antigos e genéricos (`login_falhou`, `desconhecido`,
`saida_inesperada`…) **nunca** viram transitórios.

## Política (só com `SIAA_RENOVACAO_REPETICAO=1`)

- **Orçamento:** até **3 execuções automáticas por episódio**. Um episódio é um contexto de
  login compartilhado: Acadêmico e Financeiro entram na mesma execução e contam uma vez. Módulo
  que entra depois no episódio não cria orçamento novo.
- **Esperas:** 5 min depois do fim da 1ª execução e 15 min depois da 2ª. Antes de repetir, exige
  uma sonda de sessão expirada **posterior** à hora prevista (conferência).
- **Elegíveis** (todas exigem `evidencia.credencial_na_etapa == "nao"`): `tela_desconhecida`,
  `desafio_expirado`, `transacao_invalida`, `canvas_indisponivel`, `navegador_falhou`. Se houve
  envio de credencial, ou se isso é desconhecido, bloqueia para análise.
- **Coleta 302 depois de login ok:** no máximo **1** repetição, dentro do teto geral; repete só o
  módulo pendente.
- **TOTP (`codigo_rejeitado`):** limite de 1, mas **desativado** (`TOTP_REPETICAO_HABILITADA =
  False`) até existir verificação confiável do relógio e de código novo.
- **Nunca repetem:** recusa explícita (senha, código, solicitação negada), conta bloqueada, conta
  divergente, MFA herdado/ambíguo, política inesperada, resultado incerto, interrupção e erros
  genéricos.
- **Orçamento esgotado:** bloqueio `orcamento_esgotado` → revisão e liberação.
- **Recuperação parcial:** módulo publicado e validado fica resolvido; só os pendentes repetem.
- **Reexpiração dentro do episódio:** usa o saldo restante (sem orçamento novo). Depois de
  recuperação confirmada e episódio encerrado, uma nova expiração abre outro episódio.
- **Publicação incerta:** nunca repete por falta de uma linha de log. Reconcilia com a versão
  persistida e sonda autenticada: duas sondas 200 de ciclos distintos na mesma versão gravada
  resolvem o módulo.
- **Recuperação sem execução (mesmo hash ou não):** um 200 autenticado suspende a renovação do
  módulo (`confirmando_recuperacao`); só uma segunda sonda autenticada, de ciclo posterior e na
  mesma versão, fecha. Uma expiração no meio desfaz a suspensão. Hash novo indica troca de sessão,
  mas não é exigido.
- **Liberar:** autorização auditada de orçamento novo (`orcamento.liberacoes`: quando, versão,
  módulos, execuções antes, última falha). Não marca a sessão como recuperada; só evidência
  validada encerra a indisponibilidade.
- **Persistência:** orçamento, espera e contadores ficam no episódio gravado. Reinício, ping ou
  virada do dia não reiniciam nada; agenda fechada e suspensão só adiam. A trava global e a
  atribuição atômica do `sondar` continuam valendo.

## Indisponibilidade isolada (keepalive)

Resposta HTTP de falha (ex.: 503) de **um** módulo não abre a pausa global quando outro módulo
automático respondeu autenticado (200) nos últimos 15 min. Falha de rede (sem resposta HTTP)
continua abrindo a pausa como antes (5, 15, 30 e 45 min). Sem prova de saúde do outro módulo,
pausa.

## Diferenças esperadas com a política ligada

Os testes antigos descrevem o comportamento com a política desligada e passam assim. Ligada, 10
deles divergem por mudanças intencionais: reexpiração usa o saldo (em vez de exigir ação humana),
episódio só fecha com confirmação (em vez de um único 200) e módulo saudável de um episódio
bloqueado volta a tentar dentro do orçamento.

## Ordem de implantação e ativação

1. **API (este PR), política desligada.** Conferir `GET /renovacao/status`, a agenda, a
   suspensão e um `concluir` do executor atual aceito. Efeito imediato só no 503 isolado.
2. **Executor (PR 2):** classificação fina e `evidencia.credencial_na_etapa`. Implantar só
   depois da API (a API antiga recusa as classes novas com 400).
3. **Observação:** acompanhar falhas reais com a política desligada e conferir que a
   classificação e a evidência batem com as capturas preservadas.
4. **Ativação:** `SIAA_RENOVACAO_REPETICAO=1` na session-api (autorização própria).
   Desativação: remover a variável; a próxima transação volta a uma tentativa, com o estado
   compatível.
5. **Keepalive (PR 3):** espaçamento de pings por módulo expirado/bloqueado.
6. **Painel e alertas (PR 4):** próxima tentativa, orçamento, ação manual.

Rollback da API: imagem anterior. Verificado com a validação da versão anterior:

- estado gravado com a política desligada e só erros antigos: **legível** (campos novos são
  ignorados);
- estado com uma classe nova em `ultima_execucao.erro` ou com bloqueio `orcamento_esgotado`:
  **ilegível** para a versão anterior (falha fechada: renovação automática bloqueada até o reparo
  pelo painel).

Por isso o rollback da API deve acontecer antes do executor do PR 2 relatar classes novas e antes
da ativação; depois disso, reverter também o executor e reparar o estado pelo painel.
