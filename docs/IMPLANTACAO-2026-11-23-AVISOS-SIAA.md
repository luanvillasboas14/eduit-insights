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
