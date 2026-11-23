# Implantação 2026-11-23 — Incidentes SIAA nos Avisos do painel

Registro da entrega autorizada em 23/11/2026. Horários em UTC (BRT = UTC−3).

## Versões implantadas

| Componente | PR | Head revisado | Merge | Imagem em produção |
|---|---|---|---|---|
| API (`eduit_insights`: session-api, keepalive, insights-api, **alertas** novo) | luanvillasboas14/eduit-insights#33 | `3c4e192` | `13f5449` (main) | session-api `65ddd85f54b2`, keepalive `4bc0667fe464`, insights-api `fb4de5e8ecf1`, alertas `768e5609754b` |
| Painel (`painel_eduit`) | mfpi1209/dcz-crm-sync#141 | `f19b776` | `9962385` (master) | `ghcr.io/mfpi1209/dcz-crm-sync` `cc6823366cc4` |

- API: um único Deploy do Compose (fonte EasyPanel `eduit-ead/eduit-insights`, `main` = `13f5449`) às ~16:31.
  Hash de `src/alertas.py`, `src/session_service.py` e `src/session_keepalive.py` nos contêineres = `main`.
- Painel: merge → workflow `deploy-easypanel.yml` (run 45217801003, sucesso). Hash de `siaa_avisos.py`,
  `routes/avisos.py`, `routes/conexao_siaa.py`, `static/js/utils.js`, `static/js/conexao_siaa.js`,
  `helpers.py` no contêiner = `master`.
- Ativação: `SIAA_AVISOS_INCIDENTES=1` adicionada na aba Environment do app `painel_eduit` no EasyPanel
  (nenhuma outra variável alterada; 37 → 38 variáveis) + Deploy da mesma imagem, às ~16:39.

## Destinatários

Exclusivos, fixos em `siaa_avisos.DESTINATARIOS`: `fabio@eduit.com.br` e `marcelo@eduit.com.br`. Ambos
encontrados em `app_users` com `role=admin` (acessam a Conexão SIAA). Nenhuma permissão foi alterada.

## O que foi validado

- **Preparação:** PRs `MERGEABLE/CLEAN`, bases sem mudanças desde a criação das branches. Renovações
  suspensas (config v10 → v11) sem execução ativa nem `atual.json`; retomadas depois do deploy da API
  (v12, situação "monitorando", coerente com a agenda aberta).
- **API:** quatro serviços no ar; `/health` ok; `/alertas` 401 sem token e 200 com token (0 abertos);
  monitor `alertas` avaliando a cada 60 s (`avaliado_em` avançando); agenda com o mesmo hash
  (`4fe476b864e3eb66`: Seg–Sáb 07:30–23:51, aleatório 5–8 min, versão 2); heartbeats do keepalive e do
  executor frescos; `renovacao_execucoes.jsonl` (41 linhas), `keepalive_history.tsv` e arquivos de
  sessão preservados.
- **Painel, geração desligada:** tabela `siaa_incidente_aviso` criada (PK `ocorrencia, geracao`) e vazia;
  2 destinatários encontrados, nenhum ausente; `utils.js` com polling servido; os 15 avisos manuais
  ativos voltam com `siaa_estado = None`; `/api/avisos/nao-lidos` responde (401 sem login); nenhum aviso
  criado (26 no total, último de 13/11); sem erros no log.
- **Painel, geração ligada:** job `executar_job` registrado e executado com sucesso (16:40:33 UTC),
  `/alertas` lido sem erro, 0 incidentes abertos, 0 vínculos, 0 avisos criados.
- Testes antes do merge: API 400; painel 27 (13 de integração em Postgres isolado); harness do popup
  com 17 cenários; revisão independente sem bloqueadores (achados médios corrigidos).

## Pendente de validação

- **Aviso e popup de incidente real não foram observados.** Não havia incidente aberto e não se provocou
  falha. A primeira comprovação ocorre no primeiro incidente real: conferir o aviso (só para os dois
  destinatários), o popup durante o uso, a leitura individual e a reescrita na recuperação.
- O popup no navegador não foi aberto com usuário logado; a validação foi do código servido e dos testes.
- Implantação e integração saudáveis **não equivalem** a popup de incidente real comprovado.

## Backups (`docker save`) das imagens anteriores

Pasta: `/var/lib/siaa-retencao/pre-avisos-siaa-20261123/` (criada às 16:29 UTC, antes do deploy).

| Arquivo | Conteúdo | Tamanho | sha256 |
|---|---|---|---|
| `api.tar.gz` | `banco_eduit_insights-{keepalive,insights-api,session-api}:pre-avisos-siaa` | 51 297 278 B | `70109561c46ebf7d027b4298b1e2d18bf83d5c64e277c77e0d8c797f55e56be8` |
| `painel.tar.gz` | `ghcr.io/mfpi1209/dcz-crm-sync:pre-avisos-siaa` | 70 917 666 B | `3b5a641cb7945bea00c0254be7e30d5b8e694ff5a7aade853f4ff681b9bd6589` |
| `IDS.txt` | IDs das imagens e digest do painel | 495 B | `647f3f54481ffd4178721acc61f47160cecfb8754f0fa20810ce256c5ce6b3a0` |

IDs das imagens salvas: keepalive `efaf5ff1b718…`, insights-api `b0a3081b0a78…`, session-api
`48ed7b977e22…`, painel `960a10153384…` (`ghcr.io/mfpi1209/dcz-crm-sync@sha256:190c035b87f5…`).

Além dos arquivos, há quatro contêineres parados (`Exited`, sem rede, entrypoint `true`) que mantêm as
imagens no Docker: `siaa-retencao-pre-avisos-{keepalive,insights-api,session-api,painel}`.

**Limpezas automáticas identificadas no host** (verificado em 23/11): `docker image prune -af --filter
until=24h` (00:35 diário) e `docker builder prune -f` (dom 03:58) atuam só no Docker, não em arquivos;
`systemd-tmpfiles-clean` só expira `/var/lib/systemd/pstore` e `/var/lib/systemd/coredump`; cron
diário/semanal e logrotate não referenciam `/var/lib`. **Os arquivos da pasta acima não entram em
nenhuma dessas limpezas.** Não há rotina no host que remova contêineres parados.

### Restauração

1. Conferir integridade: `cd /var/lib/siaa-retencao/pre-avisos-siaa-20261123 && sha256sum -c` contra a
   tabela acima, e `gzip -t api.tar.gz painel.tar.gz`.
2. Carregar (só se a imagem não existir mais no Docker): `gunzip -c api.tar.gz | docker load` e/ou
   `gunzip -c painel.tar.gz | docker load`. As tags `:pre-avisos-siaa` voltam.
3. API: o Compose do EasyPanel builda do repositório; o caminho preferido é reverter o merge `13f5449` na
   `main` e fazer Deploy. Para voltar exatamente às imagens salvas sem rebuild:
   `docker tag banco_eduit_insights-<serviço>:pre-avisos-siaa banco_eduit_insights-<serviço>:latest` e
   recriar os contêineres do Compose sem build (suspender renovações antes; o serviço `alertas` não
   existia nessa versão e deve ser parado).
4. Painel: reverter o merge `9962385` na `master` (o workflow reconstrói e implanta), ou apontar o app
   `painel_eduit` para a imagem `ghcr.io/mfpi1209/dcz-crm-sync:pre-avisos-siaa` e Deploy.
5. Desligar só a geração, sem rollback de código: remover `SIAA_AVISOS_INCIDENTES` no Environment do
   `painel_eduit` e Deploy. Avisos já criados podem ser desativados em Avisos › Gerenciar.

Remover a retenção, quando decidido: `docker rm siaa-retencao-pre-avisos-<nome>` (sem `-f`/`-v`, nunca
prune) e apagar a pasta. Não remover sem decisão explícita.

## Retenção anterior não encontrada

Em 23/11 ~16:27 UTC, antes desta implantação, o contêiner `siaa-retencao-pre-herdado-menu` e a imagem de
rollback do executor `5de17305…` (`:pre-herdado-menu`) não existiam mais no servidor. O Docker não tinha
eventos de remoção disponíveis e não há rotina no host que remova contêineres parados. **Causa
desconhecida.** Sem o contêiner, a imagem fica sujeita ao `image prune` diário, o que explica a ausência da
imagem, mas não a do contêiner. Por isso esta retenção também foi gravada em arquivo.

## Fora desta entrega

- #27 (diagnóstico da seletiva) e #24 (âncora do filtro da Rede, exige reteste na base atual) seguem
  pendentes, em implantações próprias.
- Nenhum login, renovação manual ou publicação de sessão; executor, agenda e retries não alterados.

---

# Implantação 2026-11-23 (17:30–17:45 UTC) — #27 e #24

Autorizada pelo usuário, nessa ordem, em deploys separados. Sem login, ping, renovação ou publicação
forçados; agenda, retries, avisos e episódios inalterados.

## #27 — diagnóstico da renovação seletiva (API)

- Head `01df1c6` → merge `427aed5` (`main`); a fonte do EasyPanel (`eduit-ead/eduit-insights` main)
  apontava para o mesmo commit. Um Deploy do Compose `eduit_insights` às 17:33:34 (4 serviços recriados).
- Hash de `src/diagnostico.py` (`679b12c8c1`), `alertas.py`, `session_service.py` e `session_keepalive.py`
  igual à `main` nos 4 contêineres.
- `/health` 200; `/alertas` 200 (0 abertos, `avaliado_em` avançando); agenda com o mesmo hash
  (`4fe476b864e3eb66`); heartbeats frescos; `renovacao_execucoes.jsonl` (41), `keepalive_history.tsv` e
  arquivos de sessão preservados.
- Exportação real (`GET /conexao/diagnostico`, últimas 24 h): renovação do dia com `situacao` por módulo
  e `motivo_situacao`; sem termos sensíveis. Em cópia somente leitura (7 dias), as 13 renovações saíram
  com os campos preenchidos, inclusive as da versão anterior.
- Renovações: suspensas (v12 → v13) antes, retomadas (v14) depois — "monitorando".

## #24 — filtro da Rede com âncora (executor)

- Head `dd58127` → merge `c1a0741` (`feat/executor-linux`, fonte do EasyPanel `luanvillasboas14/eduit-insights`,
  `linux/executor/compose.yml`). Um Deploy do Compose `siaa-executor-linux`; contêiner recriado às 17:40:58.
- `collect_flow.py` `dbacb35311` → `f23af79337` (igual à branch). 17 variáveis, com `SIAA_RENOVACAO=1` e
  `SIAA_SESSION_PUBLISH=0`; volumes `executor_perfil` e `executor_estado` preservados; `/segredos` somente
  leitura com os mesmos 4 arquivos; `restart=no`; única porta publicada 6080 em 127.0.0.1.
- Processos: supervisor da sessão virtual, Xvfb, x11vnc, Chrome (CDP local ok, Chrome/158), renovador
  iniciado e sondando (`executor.visto_em` fresco).
- Renovações: suspensas (v14 → v15) com trava da prova livre e sem `atual.json`; retomadas (v16) —
  "monitorando".

## Backups (`docker save`)

| Pasta | Arquivo | sha256 |
|---|---|---|
| `/var/lib/siaa-retencao/pre-diag27-20261123/` | `api.tar.gz` (4 imagens `banco_eduit_insights-*:pre-diag27`) | `a267f299764588e0d3e5454c56e6b898c0cee09e3e940f3481ed230b7f0be2c6` |
| idem | `IDS.txt` | `5bc04be40d8622c2e16bb3a346c5d58a72b699a8fe9ba5575464ab443a39c8cb` |
| `/var/lib/siaa-retencao/pre-filtro24-20261123/` | `executor.tar.gz` (`banco_siaa-executor-linux-executor:pre-filtro24`, imagem `3ed4fbce6d32…`) | `b227b7700dcfb7013956252ea0d05b60a200cd4c12660d6147a10fbd190999bc` |
| idem | `IDS.txt` | `f28327aa9316be6566a25b8bf26f54d327ac801fbfa08af975e4876b8ecc8e16` |

Contêineres de retenção (Exited): `siaa-retencao-pre-diag27-{keepalive,insights-api,session-api,alertas}`
e `siaa-retencao-pre-filtro24-executor`. Os backups de `pre-avisos-siaa-20261123` continuam preservados.

## Rollback

- Conferir: `sha256sum` contra a tabela e `gzip -t`. Carregar só se a imagem não existir mais:
  `gunzip -c <arquivo> | docker load`.
- #27: reverter o merge `427aed5` na `main` e Deploy do `eduit_insights`, ou recriar os serviços com as
  imagens `:pre-diag27` (suspender renovações antes).
- #24: suspender renovações, confirmar trava da prova livre, reverter o merge `c1a0741` na
  `feat/executor-linux` e Deploy do `siaa-executor-linux`; ou recriar com
  `banco_siaa-executor-linux-executor:pre-filtro24`. Não fechar o Chrome (`restart=no`).

## Acompanhamento

- Ciclo agendado do keepalive às 17:51:02 UTC (6 min 46 s após o anterior, dentro de 5–8 min): acadêmico e
  financeiro 200/`disponivel`; inscrições `sessao_expirada` (módulo manual, esperado).
- 17:51:23: `/health` e `/alertas` 200 (0 abertos), renovação "monitorando" (v16), sem execução nem episódio,
  executor com sinal de 13 s, agenda e sessões preservadas.

## Pendente

- **Correção do filtro não validada ao vivo.** Só uma execução natural que passe pela etapa da Rede
  confirma (`financeiro_rede` concluída; se a âncora for usada, "rede ancorada na captura do clique" nas
  recuperações). Não houve renovação natural durante o acompanhamento.
- Limite conhecido (hipótese): se a perda do rótulo "Rede" persistir nas etapas de busca/cópia, a parada
  só muda de etapa.
