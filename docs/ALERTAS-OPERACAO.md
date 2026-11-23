# Alertas operacionais da conexão SIAA

Serviço `alertas` (`python -m src.alertas`), no mesmo Compose da API. Lê só o que já existe no
volume `cookies`; não consulta o SIAA, não dispara renovação e não grava nos arquivos da API, do
keepalive ou do executor (grava apenas `alertas_estado.json`).

Destino: **Avisos do painel** (mesma tabela, visibilidade, leitura e popup dos avisos manuais). O
painel puxa `GET /alertas` da session-api (token) a cada 60 s e cria/atualiza os avisos (ver
`siaa_avisos.py` no repositório do painel). Nada sai do servidor da API: sem WhatsApp, e-mail,
Slack ou n8n.

## O que vira incidente

| Incidente | Condição (fonte) | Abre | Recupera |
|---|---|---|---|
| Renovação falhou/incerta/interrompida | última execução final com esse estado **no episódio ainda aberto** (`renovacao_estado.json`, `renovacao_execucoes.jsonl`) | 1 por ocorrência | episódio fecha ou execução seguinte do episódio conclui |
| Renovação bloqueada | episódio/módulo bloqueado | 1 por ocorrência | desbloqueio ("Liberar") e sem falha |
| Executor/renovador sem sinal | `executor.visto_em` mais velho que `SIAA_ALERTA_EXECUTOR_MAX_S` (180 s; o renovador sonda a cada ~30 s, com a agenda aberta ou fechada) | 1 por queda | sinal volta |
| Keepalive sem sinal | `worker.visto_em` mais velho que `SIAA_ALERTA_KEEPALIVE_MAX_S` (300 s; gravado a cada tick, inclusive fora da agenda) | 1 por queda | sinal volta |
| Estado da renovação ilegível | `renovacao_estado.json` ilegível (a renovação automática fica bloqueada) | 1 | leitura volta |
| Status do keepalive ilegível | `conexao_status.json` ilegível ou ausente | 1 | leitura volta |

Agenda fechada não é falha: com os sinais vivos, nada abre. O motivo diz se a agenda está aberta,
fechada ou ilegível. Heartbeat parado com a agenda fechada é serviço parado (os dois sinais continuam
fora da agenda).

Cada incidente traz `titulo`, `modulo`, `motivo` (códigos da renovação traduzidos, ex.:
`prazo_excedido` -> "a renovação passou do prazo") e horários em Brasília. Sem cookie, token, cURL,
ViewState, CPF ou dados de alunos.

## Identidade, deduplicação e recuperação

- Cada ocorrência tem um id (`ocorrencia` = `sha256(tipo | referência | "alerta")[:20]`). A
  referência vem dos dados quando existe (o `visto_em` parado; o início do episódio); sem identidade
  nos dados (arquivo ilegível, heartbeat sem registro), é a 1ª detecção, guardada no incidente.
- Mesma referência de uma ocorrência já recuperada (nova falha no mesmo episódio depois de
  normalizar) recebe sufixo: é outra ocorrência, com outro id.
- O painel cria **um aviso por ocorrência** (chave primária na tabela de vínculo + trava no banco):
  polling, reinício do painel ou da API não duplicam.
- **Recuperação é explícita**: ao normalizar, o incidente sai de `abertos` e entra em `recuperados`
  (últimos `RECUPERADOS_MAX` = 50). O painel nunca deduz recuperação da ausência.
- **Fonte ilegível não encerra incidente**: só fecha quando a fonte foi lida e a condição sumiu.
- `alertas_estado.json` corrompido: recriado; ocorrências com referência dos dados voltam com o mesmo
  id (o painel não duplica); nada é dado como recuperado.

## `GET /alertas` (session-api, token)

```json
{"ok": true, "existe": true, "avaliado_em": "...Z", "intervalo_s": 60,
 "abertos": [{"ocorrencia", "tipo", "titulo", "modulo", "motivo", "aberto_em"}],
 "recuperados": [{"ocorrencia", "tipo", "titulo", "modulo", "aberto_em", "recuperado_em"}]}
```

Arquivo ausente: `existe=false` e listas vazias. Ilegível: HTTP 503 sem listas (o painel não abre
nem fecha nada).

## Limitações

- **O serviço não detecta a própria queda nem a queda total do host**: sem o processo (ou sem o
  servidor), nada avalia. O painel mostra `avaliado_em` em Conexão SIAA, o que deixa visível uma
  avaliação parada; um alerta automático disso exigiria um monitor fora deste Compose.
- A queda do Compose inteiro (`eduit_insights`) derruba também os alertas: mesmo caso acima.
- Granularidade: avaliação a cada `SIAA_ALERTAS_INTERVALO_S` (60 s), e o painel sincroniza a cada
  60 s. Uma queda mais curta que o limite do heartbeat não vira incidente; um incidente que abre e
  fecha entre duas sincronizações fica só no registro da Conexão SIAA, sem aviso.
- Perda do `alertas_estado.json` durante uma ocorrência sem referência nos dados gera id novo (um
  aviso a mais nesse caso raro); depois de recuperar, perder a lista `recuperados` antes de o painel
  lê-la deixa o aviso como aberto (a Conexão SIAA marca "a API não lista mais este incidente").
- Se o estado se perder (ou passar de 50 recuperações) e uma nova falha repetir o id de uma ocorrência
  já recuperada, o painel trata como reabertura (`aberto_em` posterior à recuperação) e cria um aviso
  novo (geração seguinte do vínculo).
- Com o renovador desligado (`SIAA_RENOVACAO` diferente de 1), o executor não dá sinal e o incidente
  "executor sem sinal" abre: é o comportamento esperado.
- A leitura usa as mesmas travas da API (`ler_estado`/`ler_agenda`), por instantes.
