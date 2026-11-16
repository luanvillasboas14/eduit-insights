# Renovador do executor — ativação e recuperação

Processo `python -m canvas_remote.renovador`, filho do supervisor (`sessao_virtual.sh`). Puxa trabalho da
session-api de produção (`https://siaa-session-prod.6tqx2r.easypanel.host`, a mesma URL permitida da publicação) e,
só quando ela responde `renovar`, roda `python -m canvas_remote.prova_sessao 480` com `SIAA_SESSION_PUBLISH=1` e
`SIAA_SESSION_URL` de produção **apenas no processo filho**. Contrato: `docs/CONTRATO-RENOVACAO-SIAA.md` da
session-api (seção "Executor").

## Duas chaves (as duas desligadas por padrão)

1. Executor: `SIAA_RENOVACAO=1` no Environment do serviço `siaa-executor-linux`. Sem ela o renovador não sobe
   (o log do supervisor mostra `renovador=desligado`).
2. API: `config.ativa=true` na página "Conexão SIAA" (ou "Renovar agora", que é manual).

## Pré-requisitos

- `/var/lib/siaa-executor-linux/segredos/session_token` (root, 600, uma linha) — o mesmo token da session-api de
  produção. Sem ele o renovador sai com `recusa token ausente em session_token`.
- Segredos `senha` e `totp`, `SIAA_AVD_URL` e `SIAA_LOGIN_ACCOUNT` como para a prova manual.
- session-api com as rotas `/renovacao/executor/*` implantadas.

## Ativar

1. Environment do serviço: acrescentar `SIAA_RENOVACAO=1` (não mexer em `SIAA_SESSION_PUBLISH`, que continua 0).
2. Um Deploy do serviço. No log do contêiner: `renovador=iniciado pid=…`.
3. `/estado/renovador.log` mostra `renovador ativo executor=<8 hex>`; a página da API passa a mostrar
   `executor.visto_em` atualizado a cada ~30 s.
4. Ligar `ativa` na página quando quiser renovação automática.

## Desligar

- Rápido, sem deploy: desativar (ou suspender) na página da API. O renovador continua sondando, mas não recebe
  trabalho. Uma execução em andamento segue até concluir no prazo.
- Completo: remover `SIAA_RENOVACAO` do Environment e fazer Deploy.

## Onde olhar

- `/estado/renovador.log`: linhas `renovador …` (só ids `rn-…`, estados, códigos HTTP e tipos de exceção).
- `/estado/renovacao/<execucao_id>.log`: saída da prova (já sanitizada; nunca enviada à API). Guarda as 30 últimas.
- `/estado/renovacao/atual.json`: execução aberta (`execucao_id`, `pid`, `inicio`, `fase`; com `fase=concluindo`,
  também o resultado ainda não entregue). Ausente = nada pendente.
- `/estado/renovacao/executor_id`: id estável deste executor (não apagar sem motivo).
- `/estado/renovacao/executadas`: últimos 200 ids já iniciados aqui; uma reentrega da mesma atribuição pela API é
  ignorada (nunca roda duas vezes).
- Prazos: prova 480 s, prazo duro local 510 s desde o `renovar` (depois encerramento ordenado de até 14 s e o
  `concluir`); a API interrompe sozinha com atribuição + 600 s, 90 s sem o primeiro progresso ou 120 s sem heartbeat
  (o renovador manda a cada 20 s).

## Recuperação

- **Contêiner reiniciado no meio de uma execução:** ao subir, o renovador encontra `atual.json` aberto, NÃO repete a
  prova e informa `interrompida` (`reinicio_executor`). O episódio fica bloqueado na API até "Liberar nova tentativa".
  Antes de liberar, conferir o log da execução: se houve `acao senha`/`acao totp`, olhar o estado da tela remota (MFA
  pendente) antes de nova tentativa.
- **API fora do ar (rede, 5xx, 503 `estado_ilegivel`, 401):** o renovador não pega trabalho novo. Com `atual.json` pendente ele reenvia só a mensagem final
  (`interrompida` ou o `concluir` guardado), nunca a prova nem POST de publicação, até a API responder.
- **API recusa a mensagem final (409 `execucao_encerrada`/`execucao_nao_atribuida`, 404, 400):** o renovador registra
  `recusado_pela_api` e limpa o `atual.json`; vale o estado que a API já registrou.
- **API encerrou a execução enquanto a prova roda (`progresso` com 409 `execucao_encerrada` ou 404):** sem
  credencial enviada, o renovador interrompe a prova (SIGINT, SIGTERM, SIGKILL só no PID dela) e relata `cancelada`
  como relato tardio; com credencial já enviada, deixa a prova concluir e relata o resultado. Nunca roda de novo.
- **Prova anterior ainda viva (mesmo contêiner):** com `atual.json` aberto e `prova.lock` ocupada, o renovador espera
  a trava soltar antes de informar qualquer coisa.
- **Limpeza manual de `atual.json`:** só se a execução já estiver encerrada na API (página mostra estado final). Apagar
  o arquivo faz o renovador voltar a sondar sem informar nada.
- **Prova manual:** continua igual (`docker exec … python -m canvas_remote.prova_sessao 480`). Ela segura
  `prova.lock`; enquanto isso o renovador sonda com `trava_livre=false` e a API não atribui nada. Se a API atribuir no
  mesmo instante, a prova do renovador para com `parado prova ja ativa` e a execução vira `cancelada`.
