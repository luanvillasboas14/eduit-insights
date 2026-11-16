# Contrato — status, histórico, agenda e pausa manual da conexão SIAA

Contrato entre a session-api (`eduit-ead/eduit-insights`, `src/session_service.py`) e o painel
(`mfpi1209/dcz-crm-sync`, página "Conexão SIAA" na pasta TI). Aditivo: nenhuma rota existente muda.

Regras gerais
- Todas as rotas exigem o mesmo token das rotas atuais (`Authorization: Bearer <SIAA_SESSION_TOKEN>`;
  sem token → 401).
- Nenhuma resposta contém cookie, ViewState, token, cabeçalho, cURL, URL com parâmetros de sessão,
  mensagem de exceção ou dado de aluno. Só estados, classes, motivos de lista fixa, horários e números.
- Horários em ISO 8601 com fuso (UTC, `...Z`); o painel exibe em America/Sao_Paulo.
- Leitura de status/histórico **nunca** consulta o SIAA: lê o que o keepalive registrou.

## GET /conexao/status

```json
{
  "gerado_em": "2026-11-16T18:00:00Z",
  "worker": {
    "visto_em": "2026-11-16T17:59:50Z",      // último sinal de vida do keepalive (null se nunca)
    "iniciado_em": "2026-11-16T17:51:56Z",
    "modo": "jsf",                            // modo configurado no worker: "get" | "jsf"
    "intervalo_s": 180                        // intervalo efetivo (agenda.intervalo_s ou o do comando)
  },
  "agenda": {
    "ativa": false,                           // false = sem janela: mantém sempre (comportamento atual)
    "dias": [0,1,2,3,4],                      // 0=segunda … 6=domingo
    "inicio": "07:00", "fim": "22:00",        // HH:MM; fim < inicio = atravessa meia-noite
    "fuso": "America/Sao_Paulo",              // fixo
    "intervalo_s": null,                      // null = usa o do comando; senão 60..1800
    "versao": 3,
    "atualizada_em": "…Z",
    "aberta_agora": true,                     // sempre true quando ativa=false
    "proxima_mudanca": "…Z"                   // próxima abertura/fechamento (null se ativa=false)
  },
  "pausa_manual": {"ativa": false, "desde": null, "motivo": null, "versao": 1},
  "disponibilidade": {"estado": "disponivel", "motivo": ""},   // o mesmo de /availability
  "modulos": {
    "academico": {
      "estado": "valida",       // valida | expirada | indisponivel | inconclusiva | fora_da_agenda
                                // | pausa_manual | pausa_indisponibilidade | desatualizada | sem_dados
      "ultima_confirmacao": "…Z",   // último resultado classe=disponivel (null se nenhum)
      "ultima_verificacao": "…Z",   // última requisição efetiva ao SIAA pelo keepalive
      "proxima_execucao": "…Z",     // null quando pausado/fora da agenda (ver agenda.proxima_mudanca)
      "modo_usado": "jsf",          // "get" | "jsf" | "get_fallback" (JSF configurado, ciclo feito por GET:
                                    //  GET inicial / formulário ausente / revalidação após visão expirada)
      "precisa_renovacao": false,   // true se o último resultado foi sessao_expirada
      "ultimo_resultado": {
        "em": "…Z", "classe": "disponivel", "motivo": "ping_ok", "etapa": "ping",
        "modo": "jsf", "status_http": 200, "duracao_ms": 412, "origem": "agendada"
      }
    },
    "financeiro": { "...": "mesma forma" }
  },
  "fora_da_agenda": [            // texto fixo documentando chamadas que NÃO obedecem à agenda
    "publicacao_sonda_sincrona", "teste_manual_session_api", "consulta_manual_painel", "jobs_do_painel"
  ]
}
```

Precedência do `estado` por módulo: `pausa_manual` > `fora_da_agenda` > `desatualizada` (o worker deveria
ter verificado e não verificou: `agora - ultima_verificacao > 2*intervalo_s + 60 s`, ou `worker.visto_em`
mais velho que `intervalo_s + 120 s`) > `pausa_indisponibilidade` (disponibilidade em pausa por SIAA fora)
> derivado do último resultado: `disponivel`→`valida`, `sessao_expirada`→`expirada`,
`indisponivel_siaa`→`indisponivel`, `inconclusivo`/`visao_expirada`/`http_403`/`falha`→`inconclusiva`;
sem nenhum resultado → `sem_dados`. "Serviço no ar" ou "cookie armazenado" nunca viram `valida`.

## GET /conexao/historico?modulo=academico&limite=50&antes=<ISO>

`limite` 1..200 (padrão 50); `antes` opcional para paginar (exclusivo). Mais recentes primeiro.

```json
{"itens": [
  {"em": "…Z", "modulo": "academico", "classe": "disponivel", "motivo": "ping_ok", "etapa": "ping",
   "modo": "jsf", "status_http": 200, "duracao_ms": 412, "origem": "agendada"}
 ], "proximo_antes": "…Z" }
```

`origem`: `agendada` | `reabertura` (primeira verificação ao reabrir a janela) | `inicio` (primeiro ciclo
após o worker subir). Eventos sem requisição também entram, com `classe` `fora_da_agenda`,
`pausa_manual` ou `adiado` só na **mudança** de estado (não a cada tick). `modulo` ausente = ambos.

## GET /conexao/agenda  →  `{"agenda": {…como acima, sem aberta_agora/proxima_mudanca…}}`

## PUT /conexao/agenda

Corpo: `{"ativa": bool, "dias": [int], "inicio": "HH:MM", "fim": "HH:MM", "intervalo_s": int|null,
"versao": int}`. Validação (400 com `{"error": "<campo>: <motivo>"}`): dias distintos em 0..6; com
`ativa=true` exige ≥1 dia e `inicio`≠`fim`; HH:MM 00:00..23:59; `intervalo_s` null ou 60..1800.
`versao` deve ser a atual (409 `{"error": "versao", "atual": n}` se outra pessoa alterou). Resposta 200
com a agenda nova (`versao`+1). Persistido em arquivo no volume `cookies`, gravação atômica sob trava.

## POST /conexao/pausa-manual

Corpo: `{"ativa": bool, "motivo": "texto até 200 chars (opcional)", "versao": int}` → 200 com o
estado novo; 409 em conflito de versão. Pausa manual suspende GETs e pings periódicos; não apaga
cookies, não encerra sessão, não muda `/availability`.

## Comportamento do keepalive

- Lê agenda e pausa a cada tick (≤10 s), sem reiniciar; mudança vale a partir do tick seguinte (um ciclo
  em andamento termina).
- Agenda inativa: comportamento atual (sempre). Agenda ativa e fechada, ou pausa manual: nenhuma
  requisição ao SIAA; cookies e visão ficam como estão.
- Ao reabrir (fechada→aberta, ou fim da pausa manual): uma verificação imediata (`origem: reabertura`);
  se expirada, `precisa_renovacao=true`. Sem login automático.
- O teto do intervalo é o da agenda (`intervalo_s`) ou o do comando.

## Ajustes (backend, 2026-11-16)

Esclarecimentos da implementação; nenhuma forma acima foi removida ou renomeada.

- **Versão inicial**: sem arquivo, `agenda.versao` e `pausa_manual.versao` valem `0` (o primeiro PUT/POST
  envia `versao: 0`). `atualizada_em` é `null` até a primeira gravação.
- **Respostas de escrita**: `PUT /conexao/agenda` → `{"agenda": {…}}` (mesma forma do GET, mais
  `aberta_agora` e `proxima_mudanca`). `POST /conexao/pausa-manual` → `{"pausa_manual": {…}}`.
- **PUT parcial**: só `ativa` e `versao` são obrigatórios; `dias` ausente = `[]`, `inicio`/`fim`/`intervalo_s`
  ausentes = `null` (é PUT: substitui tudo). Com `ativa=false`, `inicio`/`fim` podem ser `null` ou HH:MM.
  Corpo que não é objeto JSON → 400 `{"error": "corpo: …"}`. `dias` volta ordenado.
- **`intervalo_s` da agenda vale mesmo com `ativa=false`** (`null` mantém o do comando). `ativa` só liga a janela.
- **Arquivo ilegível** (agenda ou pausa corrompida): tratado como inativo (o keepalive não para) e sinalizado
  com `"ilegivel": true` no objeto `agenda`/`pausa_manual` do status e do GET. O próximo PUT/POST aceita
  qualquer `versao` e repara o arquivo com `versao` enviada + 1.
- **`desatualizada`**: a regra "`ultima_verificacao` velha" só é cobrada quando o worker já se viu com a
  janela aberta e a disponibilidade **não** está em `pausa` (a pausa por indisponibilidade adia sondas por
  desenho, até 45 min); a referência é a mais recente entre `ultima_verificacao` e o instante em que o worker
  passou a ativo. Sem nenhum sinal do worker (`visto_em=null`): `sem_dados` se o módulo não tem resultado,
  `desatualizada` se tem. `pausa_indisponibilidade` = disponibilidade com `estado="pausa"` (qualquer motivo
  controlado: `indisponivel_siaa`, `inconclusivo`, `http_403`).
- **`fora_da_agenda`/`pausa_manual` no status** são calculados da configuração gravada no instante da
  leitura (o worker aplica no tick seguinte, ≤10 s).
- **`origem`**: worker que sobe com a janela fechada e depois a vê abrir registra `reabertura` (não `inicio`).
  Eventos sem requisição (`fora_da_agenda`, `pausa_manual`) têm `origem: null`; `adiado` leva a origem do ciclo.
  Os eventos sem requisição têm `etapa`, `status_http` e `duracao_ms` nulos, e são gravados um por módulo.
- **Motivos sem requisição**: `fora_da_agenda` → `janela_fechada`; `pausa_manual` → `pausa_manual` (o texto
  livre da pausa só aparece em `pausa_manual.motivo`); `adiado` → `pausa_indisponibilidade` ou
  `disponibilidade_desconhecida`. No modo GET o motivo de sucesso é `get_ok`; nas falhas, a própria classe.
  `ultimo_resultado.modo` = `modo_usado` (`get` | `jsf` | `get_fallback`).
- **Histórico**: `em` dos eventos tem milissegundos (`…:00.123Z`). Como os dois módulos de um ciclo têm o
  mesmo `em`, uma página pode ter mais que `limite` itens: empates no horário de corte entram todos, para o
  cursor exclusivo `antes` não pular nenhum. `limite` fora de 1..200, `modulo` desconhecido ou `antes` sem
  fuso → 400. Guarda os últimos ~3000 eventos.
- **Status extra** (aditivo): `worker` traz só os quatro campos acima; o arquivo do worker guarda também
  `avisos` (`agenda_ilegivel`, `pausa_ilegivel`), exposto como `ilegivel` nos objetos correspondentes.
