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
    "financeiro": { "...": "mesma forma" },
    "inscricoes": { "...": "mesma forma; estados extras nao_configurada | atualizacao_manual" }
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


## Módulo manual `inscricoes` (Consulta de inscrições, 2026-11-18)

- Página permitida (única): `https://siaa.cruzeirodosul.edu.br/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf`.
- Atualização só manual: `POST /session/inscricoes` (Salvar) e `POST /session/inscricoes/test` (Testar) com
  `{"curl": "<Copy as cURL (bash)>"}` (aceita também `cookie` com o mesmo texto). O cURL é interpretado como dado
  (`src/sessao_inscricoes.py`), nunca executado. Exige HTTPS, host e caminho exatos (só `;jsessionid=` é tolerado
  no caminho), cookies em ASCII visível com `JSESSIONID`. Regra de parsing para nome repetido: fica a primeira
  ocorrência e as demais são descartadas — o header não informa o caminho de cada cookie, então a regra
  não comprova qual valor o SIAA usa; quem confirma é o Testar, e se a validação falhar nenhum outro
  valor é tentado automaticamente (copiar um cURL novo). `semear_sessao.py` e `/siaa-session/update` recusam o módulo. Só o header Cookie é usado e gravado; URL, método, corpo (busca por CPF)
  e demais headers são descartados. Erro: 400 `{"ok": false, "error": "<mensagem>", "codigo": "<rótulo>"}`.
- Testar: GET da página + um ping AJAX `execute=@none`/`render=@none`; não grava cookie, visão nem
  disponibilidade. Resposta: `{module, alive, status, classe, etapa, motivo, formulario?, formularios_encontrados?}`.
- Salvar: grava sob a mesma trava/CAS das publicações (`publicacao_id` opcional, recibo `publicacao` igual ao dos
  outros módulos) e faz a sonda síncrona no modo JSF (GET inicial guarda formulário e ViewState). Não chama
  `liberar_sonda`.
- Formulário: o único formulário POST com ViewState cuja action é a página permitida; entre vários, o
  `formParametros`; senão `formulario_ambiguo` (validar ao vivo pelo Testar).
- Keepalive: só toca o módulo depois de configurado (arquivo `cookies/inscricoes.txt` não vazio); sempre no modo
  JSF; obedece agenda e pausa manual; na pausa de disponibilidade só fica `adiado` quando o motivo é
  `indisponivel_siaa` (SIAA fora do ar) — pausa por `http_403`/`inconclusivo` é do cookie de
  acadêmico/financeiro e não segura o módulo manual. **Nunca** grava a disponibilidade global
  (`disponibilidade.json`) nem pega a reserva da sonda. Falha dele não pausa nem expira
  acadêmico/financeiro e não muda `/availability`.
- `GET /conexao/status`: `modulos.inscricoes.estado` = `nao_configurada` sem sessão cadastrada (sem sondar);
  `atualizacao_manual` quando o último resultado foi sessão expirada; `sem_dados` enquanto a sessão gravada
  for mais nova que a última verificação (o resultado anterior era da sessão antiga); `modo_usado` é sempre
  `jsf`/`get_fallback`, mesmo com o worker em modo `get`; demais estados como os outros módulos.
  `precisa_renovacao` é sempre `false`. Histórico (`modulo=inscricoes`) e exportação de diagnóstico incluem o módulo.
- Renovação automática: por padrão `renovacao.MODULOS` continua `academico`, `financeiro`, e Inscrições não entra
  no gatilho, no fluxo nem no critério de sucesso.

### Renovação automática de Inscrições (`SIAA_RENOVACAO_INSCRICOES`, desligada por padrão)

- Liga com `SIAA_RENOVACAO_INSCRICOES=1` em session-api, keepalive e alertas (o Compose repassa, padrão `0`).
  Inscrições só entra na renovação com a configuração ligada **e** sessão já cadastrada
  (`session_store.modulos_renovacao()` / `renovacao.modulos_ativos()`, lidos a cada chamada).
- Com ela ligada:
  - o keepalive grava a evidência da sonda de Inscrições (hash da versão, início do ciclo), como nos outros;
    `precisa_renovacao` volta a valer e a sessão expirada aparece `expirada` (não `atualizacao_manual`);
  - Inscrições entra no gatilho, no episódio, nos alvos, nas tentativas e na visão por módulo, com a mesma
    renovação seletiva: só o módulo expirado é pedido; falha dele bloqueia só ele;
  - etapa nova de progresso `coleta_inscricoes` (entre `coleta_financeiro` e `publicacao`);
  - `concluir` aceita `modulos.inscricoes`; o executor publica por `POST /session/inscricoes` com o cURL do
    **GET de abertura** de `wsvcon01.jsf` (sem corpo: sem CPF, sem ViewState), o mesmo caminho do Salvar manual
    (trava, CAS, sonda JSF síncrona, recibo `publicacao`).
- Continua igual: pausa e disponibilidade do módulo manual (falha de Inscrições não pausa nem expira
  acadêmico/financeiro), espaçamento de pings só para os automáticos, card manual do painel (Testar/Salvar).
- Estado gravado é validado contra os módulos possíveis: execução antiga com dois módulos continua legível
  ao ligar, e episódio/execução com Inscrições continua legível ao desligar (a execução usa a própria lista
  `modulos_solicitados`).
- Ordem: executor com suporte a Inscrições implantado **antes** de ligar a configuração (executor antigo
  recusa `inscricoes` em `modulos`).
