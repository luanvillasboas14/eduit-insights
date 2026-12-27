# Contrato — intervalo aleatório do keepalive e exportação de diagnóstico

Aditivo a `CONTRATO-CONEXAO-SIAA.md` e `CONTRATO-RENOVACAO-SIAA.md`. Nenhum campo existente muda de sentido; sem os
campos novos o comportamento é o atual (intervalo fixo).

## Configuração (na agenda, mesmo arquivo `conexao_agenda.json`, mesma `versao`/409)

`PUT /conexao/agenda` aceita, além dos campos atuais:
- `intervalo_modo`: `"fixo"` (padrão quando ausente) | `"aleatorio"`;
- `intervalo_min_min`, `intervalo_max_min`: inteiros em **minutos**, 1..30, `min ≤ max`; obrigatórios com
  `"aleatorio"`; com `"fixo"` podem ser `null` ou valores guardados (ignorados).
- Modo fixo continua usando `intervalo_s` (60..1800, ou `null` = o do comando).
- A página propõe 5 e 8 nos campos de mínimo e máximo, mas **não muda o modo**: o modo aleatório só passa a valer quando
  um admin seleciona "Aleatório" e salva.

## Agendamento das sondas periódicas (keepalive)

Vale só para as sondas periódicas ao SIAA (GET/ping JSF). Não muda o tick do worker (≤10 s), o `visto_em`, nem os
intervalos do renovador (sondagem 30 s, heartbeat 20 s).

- Ao **concluir** cada ciclo, o worker sorteia **uma vez** o próximo intervalo: fixo → o intervalo fixo; aleatório →
  inteiro uniforme de segundos em `[min*60, max*60]` (fonte de aleatoriedade injetável nos testes). Grava em
  `conexao_status.json` → `worker.agendamento = {"proxima_execucao": ISO, "intervalo_sorteado_s": n, "modo": "...",
  "base": ISO do fim do ciclo, "config_versao": v}`.
- Polling do painel, leituras da API e reinícios **não** sorteiam de novo. Ao reiniciar, o worker relê o agendamento:
  `proxima_execucao` no passado → executa já; no futuro → espera até lá; mais longe do que `agora + máximo permitido`
  (relógio regrediu ou config encurtada) → limita a `agora + máximo permitido` (nunca adia indefinidamente).
- Mudança de configuração durante a espera: não sorteia de novo; se o agendamento atual passar de `agora + novo máximo`,
  é limitado a esse valor. O sorteio novo acontece no fim do próximo ciclo.
- Fora da janela da agenda, pausa manual ou disponibilidade em pausa: nenhuma sonda (como hoje); o agendamento fica
  `null`. Na **reabertura**, verificação imediata (`origem=reabertura`), sem esperar intervalo; o sorteio vem depois.
- Proteções existentes valem: trava de instância única, relógio regressivo (`agora < ultimo_fim` → não esperar o passado),
  exceção no ciclo conta como ciclo feito.

## Status (`GET /conexao/status`) — campos novos

- `worker`: `intervalo_modo`, `intervalo_min_s`, `intervalo_max_s`, `intervalo_sorteado_s`, `proxima_execucao`
  (a agendada de fato; `null` se fechado/pausado). `intervalo_s` continua = intervalo efetivo do último sorteio
  (fixo: o fixo).
- `agenda`: `intervalo_modo`, `intervalo_min_min`, `intervalo_max_min`.
- Módulo `proxima_execucao` = a agendada.
- **`desatualizada`**: não é mais `2*intervalo+60`. Passa a ser: o worker deveria ter verificado e não verificou —
  `agora > proxima_execucao_agendada + 120 s` sem verificação mais nova, ou `visto_em` mais velho que 120 s (worker
  parado). Espera legítima até a próxima execução nunca vira `desatualizada`.
- Renovação automática: a "evidência fresca" passa a usar o **maior intervalo possível** do modo em vigor (fixo:
  o fixo; aleatório: o máximo) no lugar do intervalo fixo: `agora - em ≤ 2*max + 60 s`.

## Exportação de diagnóstico (`GET /conexao/diagnostico?desde=ISO&ate=ISO`, token)

Período padrão: últimas 24 h; máximo 7 dias (400 além disso, `desde ≥ ate`, ou formato inválido). Só lê registros
existentes; nunca consulta o SIAA. Resposta JSON:

```json
{"formato": "conexao-siaa-diagnostico", "versao_formato": 1, "exportado_em": "…Z",
 "periodo": {"desde": "…Z", "ate": "…Z"},
 "agenda": {…config da agenda, sem campos internos…},
 "intervalos": {"modo": "fixo|aleatorio", "fixo_s": 180, "min_s": 300, "max_s": 480,
                "sorteado_s": 412, "proxima_execucao": "…Z|null"},
 "worker": {"visto_em", "iniciado_em", "modo"},
 "pausa_manual": {"ativa", "desde"}, "disponibilidade": {"estado", "motivo"},
 "modulos": {"academico": {estado, ultima_confirmacao, ultima_verificacao, proxima_execucao, modo_usado,
                           precisa_renovacao, ultimo_resultado}, "financeiro": {…}},
 "renovacao": {"config": {ativa, suspensa, versao}, "estado", "motivo_estado", "ultima_renovacao_ok",
               "episodio": {desde, modulos, motivo, tentativas_automaticas, bloqueado, bloqueio_motivo}},
 "sondas": [ {em, modulo, classe, motivo, etapa, modo, status_http, duracao_ms, origem}… ],
 "renovacoes": [ {criada_em, inicio, fim, tipo, estado, gatilho, duracao_ms, login, modulos, erro, janela_fechou_durante}… ],
 "limites": {"max_sondas": 5000, "max_renovacoes": 500, "truncado": false}}
```

Nunca inclui: cookies, ViewState, tokens, cabeçalhos, hash de cookie/versão, `publicacao_id`, JSESSIONID, `executor_id`,
`pedido_id`, ids de execução/episódio, RGM ou dado de aluno, texto livre de motivo da pausa, linhas de log brutas.

## Painel ("Conexão SIAA", só admin)

- Editor da agenda: "Intervalo" com opções **Fixo** (como hoje) e **Aleatório** (mínimo e máximo em minutos, propostos
  5 e 8). Mostra a configuração mín./máx., o **intervalo sorteado** e a **próxima execução agendada**.
- Botão "Exportar diagnóstico (JSON)" com período (6 h, 24 h, 3 dias, 7 dias): rota do painel admin-only que repassa
  `GET /conexao/diagnostico` com lista branca e devolve como arquivo (`Content-Disposition: attachment`).
- Texto: a aleatoriedade só distribui as verificações no tempo; **não** promete evitar detecção nem aumentar a duração da
  sessão.

## Ajustes (backend, 2026-11-16)

Esclarecimentos da implementação; nenhuma forma acima foi removida ou renomeada.

- **Validação**: `intervalo_modo` ausente ou `null` = `"fixo"`; outro valor → 400 `intervalo_modo: fixo ou aleatorio`.
  `intervalo_min_min`/`intervalo_max_min`, quando não `null`, são sempre validados (inteiro 1..30, `min ≤ max`), também
  no modo fixo. PUT sem os campos (painel antigo) grava `fixo` (é PUT: substitui tudo). `GET /conexao/agenda` e o
  objeto `agenda` do status passam a trazer os três campos (`"fixo"`, `null`, `null` no arquivo atual de produção).
- **Modo fixo**: a próxima execução continua sendo `fim do ciclo + intervalo fixo vigente`, recalculada a cada tick
  (mudança de `intervalo_s` vale no tick seguinte, para mais ou para menos, como antes). O agendamento é gravado com
  `modo: "fixo"` e `intervalo_sorteado_s` = o fixo; não há chamada à fonte de aleatoriedade.
- **Reinício**: vale nos dois modos. O agendamento retomado não é sorteado de novo. No modo fixo, um reinício com a
  próxima execução no futuro passa a **esperar** até ela (antes, executava na subida); sem agendamento gravado (arquivo
  de status atual de produção) executa já, como hoje. O primeiro ciclo do processo continua com `origem=inicio`.
- **Relógio regressivo**: `agora < base` do agendamento → executa já (proteção existente: não esperar o passado). O
  limite `agora + máximo permitido` cobre config encurtada e agendamento incoerente; aplicado uma vez, não anda com o
  relógio.
- **Disponibilidade em pausa**: o laço de ciclos continua como hoje (cada ciclo adia sem tocar o SIAA até a sonda da
  própria pausa); o agendamento interno é mantido para isso, mas `worker.proxima_execucao` e o `proxima_execucao` dos
  módulos no status saem `null`.
- **Exceção no ciclo**: conta como ciclo feito e também sorteia (um sorteio), para não repetir a cada tick.
- **Status interno**: além de `worker.agendamento` (com `base` e `config_versao`, ISO com milissegundos), o worker
  grava `intervalo_fixo_s` (só usado pela exportação). Nada disso aparece em `GET /conexao/status`.
- **`desatualizada`** (modo fixo e aleatório, depois de `pausa_manual`/`fora_da_agenda`): (1) `visto_em` mais velho que
  120 s; ou, com o worker ativo e a disponibilidade fora de `pausa`, (2) `agora > agendada + 120 s` e
  `ultima_verificacao < agendada`, ou (3) nenhuma verificação desde `max(ultima_verificacao, ativo_desde)` por mais que
  a maior espera possível (`max(intervalo_max_s, intervalo_sorteado_s)`, e o máximo da agenda no aleatório) + 120 s —
  esta cobre ciclos que só adiaram (disponibilidade desconhecida), em que a agendada anda a cada ciclo. Espera
  legítima até a agendada nunca dispara (1)–(3). Ciclo muito lento (> ~110 s, só com timeouts do SIAA) pode mostrar
  `desatualizada` durante o próprio ciclo, porque `visto_em` só é gravado entre ciclos.
- **Evidência fresca da renovação**: `2*maior_intervalo + 60 s`, com `maior_intervalo` =
  `max(worker.intervalo_max_s, worker.intervalo_sorteado_s, máximo da agenda se aleatório)`; status antigo sem os
  campos novos cai em `worker.intervalo_s` → `agenda.intervalo_s` → 300 (como antes).
- **Exportação**: parâmetros `desde`/`ate` opcionais (ISO com fuso); só `desde` → `ate` = agora; só `ate` → `desde` =
  `ate - 24 h`; exatamente 7 dias é aceito. Erros 400 `{"error": "<campo>: <motivo>"}` (`desde`, `ate`, `periodo`).
  `sondas` = eventos de `conexao_eventos.jsonl` com `em` em `[desde, ate]` (o arquivo guarda ~3000 linhas, então o
  período efetivo pode ser menor que o pedido), em ordem cronológica; ao truncar ficam os **mais recentes**. Motivo ou
  etapa fora do formato `[a-z0-9_]` sai como `outro`. `renovacoes` = última versão de cada execução (registro + estado
  atual) com `criada_em` no período, cronológica, só os campos listados (sem `id`, `episodio_id`, `relato_tardio`,
  `proxima_acao`, `credenciais_enviadas`, campos `_…`). `renovacao` é calculada sobre uma **cópia** do estado (prazos
  vencidos aplicados só na resposta; nada é gravado). `agenda` inclui `aberta_agora`, `proxima_mudanca` e `ilegivel`.
  `disponibilidade.motivo` é sanitizado. `intervalos.fixo_s` = `agenda.intervalo_s` ou o do comando.

### Ajustes do integrador (revisão independente)

- `desatualizada`: `VISTO_MAX_S = 300` e `FOLGA_AGENDADA_S = 300` (antes 120): o `visto_em` não é regravado durante um
  ciclo e um ciclo lento (timeouts do SIAA nos dois módulos) pode passar de 2 min; com 120 s o modo fixo de produção
  acusaria atraso indevido. Prevalece sobre os "120 s" citados acima.
- Ciclo adiado por pausa de disponibilidade conta como ciclo no prazo (`ultimo_adiado_pausa`, só no status interno):
  ao fim de uma pausa longa o módulo não vira `desatualizada` enquanto espera a próxima execução legítima.
- Ao trocar de aleatório para fixo, o intervalo sorteado no modo anterior não alarga a espera máxima nem a janela de
  evidência fresca da renovação (só a configuração do modo em vigor vale).
- Painel: no modo fixo, a proposta 5–8 do formulário não é gravada (mantém o par já salvo ou `null`); a exportação mantém
  `aberta_agora`, `proxima_mudanca` e `ilegivel` da agenda.
- Aceito e registrado: no modo aleatório, durante uma pausa de disponibilidade, a sonda de recuperação só ocorre no ciclo
  agendado (até o máximo configurado, ex.: 8 min com 5–8), e não a cada 180 s como no fixo.
- Reinício no modo fixo: com agendamento gravado no futuro, o worker espera a próxima execução em vez de sondar ao subir
  (retomada do contrato); sem agendamento gravado (arquivo atual de produção), sonda ao subir como hoje.

## Formato 2 (17/12/2026): diagnóstico completo na exportação

Aditivo: nada do formato 1 foi removido ou renomeado. `versao_formato` passa a `2`. As sondas e o `ultimo_resultado`
de cada módulo já levavam os campos do #85/#90 (`ping_*`, `get_*`, `diag_falha`, `queda_sinal`, `retorno`,
`queda_s`); o que os descartava era a lista branca do painel, corrigida no PR do `dcz-crm-sync`.

Seções novas (todas por lista fixa, inteiros ou ISO; ausentes num backend antigo = `null` no painel):

- `renovacao.config.atualizada_em`.
- `renovacao.episodio.idade_s`: segundos desde a abertura do episódio.
- `renovacao.episodio_anterior`: `desde`, `encerrado_em`, `duracao_s`, `modulos_estado` e `orcamento` do último
  episódio encerrado (sem id).
- `renovacao.orcamento`: orçamento efetivo do episódio aberto: `episodio_aberto`, `limite`, `execucoes`, `saldo`
  (`max(0, limite - execucoes)`), `coleta_302`, `totp`, `proxima_em`, `ultima_falha` (rótulo `[a-z0-9_]`) e
  `liberacoes` (quantidade). Sem episódio: o limite inteiro, `saldo = limite`.
- `renovacao.elegibilidade.<modulo>`: `elegivel`, `motivo` e `bloqueio_motivo`. O motivo do módulo vem antes do
  geral: `modulo_inativo`, `sem_queda`, `resolvido`, `bloqueado`, `confirmando_recuperacao`, `tentativa_consumida`;
  depois o motivo geral da elegibilidade automática (`execucao_ativa`, `config_inativa`, `suspensa`,
  `configuracao_ilegivel`, `janela_fechada`, `pausa_manual`, `disponibilidade_pausa`, `disponibilidade_desconhecida`,
  `episodio_bloqueado`, `orcamento_esgotado`, `aguardando_repeticao`, `espera_apos_cancelamento`, …); por fim
  `sem_evidencia_fresca`. Estado ilegível: `estado_ilegivel` em todos.
- `renovacao.coletor_remoto`: `visto_em`, `visto_ha_s`, `trava_livre`, `execucao_em_andamento` (sem o id do executor).
- `versoes`: `api.commit` e `coletor.commit` só de `EDUIT_API_COMMIT`/`EDUIT_COLETOR_COMMIT` (hex 7–40; senão
  `null`). `api.impressao_codigo`: sha256 (16 hex) dos `src/*.py` da API, em ordem de nome, com `\r\n` → `\n`;
  o mesmo cálculo sobre o `git archive` de um commit identifica a versão implantada sem git no contêiner.
- `publicacoes.<modulo>`: `ultima_valida_em` e `ultima_valida_tipo` (última execução com `publicacao=ok` **e**
  `sessao_validada=true`, de todo o registro, não só do período) e `vinculo_atual` (`publicacao`, `sonda`, `manual`)
  do arquivo de sessão. Sem `publicacao_id` nem hash.
- `quedas.<modulo>`: `{"quedas": [{"inicio": {...}, "fim": {...} | null}], "aberta"}`, derivado das sondas do
  período. Uma queda começa na primeira sonda de falha depois de uma `disponivel` e termina na próxima `disponivel`.
  `inicio` repete os campos do diagnóstico da sonda de abertura; `fim` traz `em`, `retorno`, `queda_s`,
  `duracao_observada_s` e `origem_recuperacao`: `renovacao_manual`/`renovacao_automatica` (execução que publicou
  e validou o módulo até 15 min antes), senão `espontanea` (`retorno` = mesma sessão), `publicacao`,
  `intervencao_externa` ou `indeterminada`. Eventos antigos, sem os campos novos, entram com `null`.

Continua fora: ids de execução/episódio/pedido/executor, `publicacao_id`, JSESSIONID, sal e hashes de identidade de
`.classificacao_quedas.json`, cookies, tokens, URLs e textos livres.
