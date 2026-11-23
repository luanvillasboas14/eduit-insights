# Alertas operacionais da conexão SIAA

Serviço `alertas` (`python -m src.alertas`), no mesmo Compose da API. Lê só o que já existe no
volume `cookies`; não consulta o SIAA e não grava nos arquivos da API, do keepalive ou do executor
(grava apenas `alertas_estado.json`).

## O que alerta

| Incidente | Condição (fonte) | Abre | Recupera |
|---|---|---|---|
| Renovação | última execução final `falhou`/`incerta`/`interrompida` **com o episódio ainda aberto**, ou episódio/módulo bloqueado (`renovacao_estado.json`, `renovacao_execucoes.jsonl`) | 1 mensagem por episódio | quando o episódio fecha e não há bloqueio |
| Executor/renovador | `executor.visto_em` mais velho que `SIAA_ALERTA_EXECUTOR_MAX_S` (180 s; o renovador sonda a cada ~30 s, com a agenda aberta ou fechada) | 1 mensagem | sinal volta |
| Keepalive | `worker.visto_em` mais velho que `SIAA_ALERTA_KEEPALIVE_MAX_S` (300 s = `VISTO_MAX_S`; gravado a cada tick, inclusive fora da agenda) | 1 mensagem | sinal volta |
| Estado ilegível | `renovacao_estado.json` ilegível | 1 mensagem | leitura volta |

Agenda fechada não é falha: com os sinais vivos, nada é enviado; as mensagens dizem se a agenda está
aberta ou fechada. Um heartbeat parado com a agenda fechada é serviço parado (os dois sinais
continuam fora da agenda).

Deduplicação: incidente com chave própria; uma mensagem na abertura e uma na recuperação. Nova falha
no mesmo episódio não repete. Falha de envio não marca como avisado (reenvio no ciclo seguinte, sem
duplicar). Incidente que some antes de ser avisado é descartado.

Mensagens sem cookie, token, cURL, ViewState, CPF ou ids internos (só estados, módulos, motivos e
horários em BRT).

## Transporte

- `SIAA_ALERTAS_MODO=registro` (padrão): só imprime no log do serviço. Nada sai do servidor.
- `SIAA_ALERTAS_MODO=webhook` + `SIAA_ALERTAS_WEBHOOK_URL`: POST JSON
  `{"evento": "alerta"|"recuperado", "tipo", "texto", "em", "incidente"}` (ex.: webhook do n8n que
  repassa ao WhatsApp). Sem URL, continua em registro.

## Ativar (depois de confirmar destinatário e canal)

1. Criar o fluxo de destino (ex.: n8n: Webhook → Evolution API "enviar texto" para o grupo/número
   confirmado) e testar o fluxo isoladamente.
2. No EasyPanel (Compose `eduit_insights`), definir `SIAA_ALERTAS_MODO=webhook` e
   `SIAA_ALERTAS_WEBHOOK_URL`, e implantar. Conferir no log: `[alertas] modo=webhook ...`.
3. Para desligar: `SIAA_ALERTAS_MODO=registro` (ou remover a URL) e implantar.
