# Alertas operacionais da conexão SIAA

Serviço `alertas` (`python -m src.alertas`), no mesmo Compose da API. Lê só o que já existe no
volume `cookies`; não consulta o SIAA e não grava nos arquivos da API, do keepalive ou do executor
(grava apenas `alertas_estado.json`).

## O que alerta

| Incidente | Condição (fonte) | Abre | Recupera |
|---|---|---|---|
| Renovação | última execução final `falhou`/`incerta`/`interrompida` **com o episódio ainda aberto**, ou episódio/módulo bloqueado (`renovacao_estado.json`, `renovacao_execucoes.jsonl`) | 1 mensagem por episódio | quando o episódio fecha e não há bloqueio |
| Executor/renovador | `executor.visto_em` mais velho que `SIAA_ALERTA_EXECUTOR_MAX_S` (180 s; o renovador sonda a cada ~30 s, com a agenda aberta ou fechada) | 1 mensagem por queda | sinal volta |
| Keepalive | `worker.visto_em` mais velho que `SIAA_ALERTA_KEEPALIVE_MAX_S` (300 s = `VISTO_MAX_S`; gravado a cada tick, inclusive fora da agenda) | 1 mensagem por queda | sinal volta |
| Estado ilegível | `renovacao_estado.json` ilegível | 1 mensagem | leitura volta |
| Status ilegível | `conexao_status.json` ilegível ou ausente | 1 mensagem | leitura volta |

Agenda fechada não é falha: com os sinais vivos, nada é enviado; as mensagens dizem se a agenda está
aberta ou fechada. Um heartbeat parado com a agenda fechada é serviço parado (os dois sinais
continuam fora da agenda).

Mensagens sem cookie, token, cURL, ViewState, CPF ou ids internos (só estados, módulos, motivos e
horários em BRT).

## Deduplicação e entrega

- Cada ocorrência tem uma **referência estável tirada dos próprios dados**: o `visto_em` parado (o
  heartbeat não muda durante a queda) ou o início do episódio. O `id_entrega` é
  `sha256(tipo | referência | evento)`: abertura e recuperação têm ids distintos, e a mesma
  abertura tem sempre o mesmo id, mesmo após reinício do serviço ou perda do `alertas_estado.json`.
- Uma mensagem de abertura e uma de recuperação por ocorrência; nova falha no mesmo episódio não repete.
- Só resposta 2xx conta como entregue. **A entrega é "pelo menos uma vez"**: se o destino aceitar o
  POST e a confirmação se perder (timeout), a mesma mensagem é reenviada no ciclo seguinte com o mesmo
  `id_entrega`. O controle local não garante ausência de duplicata: **o destino (n8n) deve
  deduplicar por `id_entrega`** (também enviado no cabeçalho `Idempotency-Key`).
- O estado é gravado logo após cada entrega confirmada; um reinício não reabre nem recupera.
- **Fonte ilegível não encerra incidente**: um incidente só fecha quando a fonte dele foi lida e a
  condição sumiu. Estado dos alertas corrompido: é recriado; as aberturas ativas são reenviadas com o
  mesmo `id_entrega` e nada é dado como recuperado.
- Falha de envio (rede, não-2xx, erro inesperado do transporte) não fecha nem perde incidente: nova
  tentativa no ciclo seguinte. Incidente que some antes de ser avisado é descartado.

## Limitações

- **O serviço não detecta a própria queda nem a queda total do host**: sem o processo (ou sem o
  servidor), nada avalia nem envia. Cobrir isso exige um monitor externo ao host (ex.: verificação
  periódica do `/health` da session-api a partir de outro serviço), fora deste escopo.
- A queda do Compose inteiro (`eduit_insights`) derruba também os alertas: mesmo caso acima.
- Granularidade: avaliação a cada `SIAA_ALERTAS_INTERVALO_S` (60 s); uma queda mais curta que o
  limite do heartbeat não é avisada.

## Transporte

- `SIAA_ALERTAS_MODO=registro` (padrão): só imprime no log do serviço. Nada sai do servidor.
- `SIAA_ALERTAS_MODO=webhook` + `SIAA_ALERTAS_WEBHOOK_URL`: POST JSON
  `{"evento": "alerta"|"recuperado", "tipo", "texto", "em", "id_entrega"}` com cabeçalho
  `Idempotency-Key: <id_entrega>`. Sem URL, continua em registro.

## Ativar o envio (depois de confirmar destinatário e canal)

1. Criar o fluxo de destino com deduplicação por `id_entrega` (ex.: n8n: Webhook → checar id já visto
   → Evolution API "enviar texto" para o grupo/número confirmado) e testá-lo isoladamente.
2. No EasyPanel (Compose `eduit_insights`), definir `SIAA_ALERTAS_MODO=webhook` e
   `SIAA_ALERTAS_WEBHOOK_URL`, e implantar. Conferir no log: `[alertas] modo=webhook ...`.
3. Para desligar: `SIAA_ALERTAS_MODO=registro` (ou remover a URL) e implantar.
