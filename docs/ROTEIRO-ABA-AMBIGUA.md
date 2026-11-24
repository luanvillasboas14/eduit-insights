# Roteiro — validação ao vivo e rollback do PR #38 (aba ambígua → requisição nova)

**Não executado.** Para revisão. A causa do 302 de 24/11 continua **hipótese** (requisição preexistente com
cookie anterior ao login); este roteiro só verifica o comportamento novo.

## Pré-condições (antes de qualquer implantação)
1. Head do PR conferido e base `feat/executor-linux` sem mudanças novas (se houver, revisar antes).
2. Renovações suspensas (`POST /renovacao/suspensao`), sem execução ativa, sem `atual.json`, trava
   `prova.lock` livre.
3. Backup da imagem atual do executor com `docker save` + sha256 em `/var/lib/siaa-retencao/<pasta>/` e
   contêiner de retenção parado (Exited).
4. Agenda, retries, publicação (`SIAA_SESSION_PUBLISH=0` no serviço) e Inscrições inalterados.

## Implantação (quando autorizada)
1. Merge com `--match-head-commit` e **um** Deploy do Compose `siaa-executor-linux` (confirmar o disparo pela
   recriação do contêiner antes de qualquer novo clique).
2. Conferir: hash de `collect_flow.py` e `network_panel.py` igual à branch; supervisor, Xvfb, Chrome/CDP local,
   renovador sondando; volumes `executor_perfil`/`executor_estado`; `/segredos` somente leitura;
   `SIAA_RENOVACAO=1`, `SIAA_SESSION_PUBLISH=0`. **Não fechar o Chrome** (`restart=no`).
3. Retomar renovações e confirmar estado coerente com a agenda.

## Validação ao vivo (só por execução natural ou prova autorizada)
Sem login, ping, renovação ou publicação forçados. Na primeira renovação natural depois do deploy, ler no log
da execução (`/estado/renovacao/rn-*.log`, só linhas não sensíveis):

| Situação | Esperado no log | Resultado esperado |
|---|---|---|
| Aba confirmada | `confirmacao … destaque=<modulo>` | fluxo de antes (pode haver `requisicao 200 ja visivel`); coleta e sonda 200 |
| Aba ambígua, nova encontrada | `destaque=ausente`; `aba_ambigua … resultado=ok`; `requisicao nova <modulo>`; `captura … linha linha_nova` | coleta e sonda 200; publicação ok |
| Aba ambígua sem evidência | `aba_ambigua … resultado=<motivo>` ou `linha_nova=<motivo>`; `etapa_interrompida … requisicao nova sem evidencia …` | coleta parada **sem cópia**; nada publicado do módulo; episódio bloqueia como antes |

Critérios:
- **Validado:** um caso ambíguo real com `resultado=ok` e sonda 200 (isso também reforça a hipótese do 302).
- **Seguro, não validado:** caso ambíguo parado sem cópia — conferir o motivo e decidir (recuperação pela ação
  manual da correção A, sem repetir).
- **Falha do PR:** qualquer cópia no caminho ambíguo sem `linha linha_nova` na mesma execução, ou publicação de
  cookie que a sonda não validou (não deve ocorrer: `validate_curl` e a sonda seguem obrigatórios).
- Diagnóstico deve conter só contagens, motivos e coordenadas: conferir ausência de cookie, cURL, token, CPF.

## Rollback
1. Suspender renovações; confirmar sem execução ativa e trava livre.
2. Reverter o merge na `feat/executor-linux` e **um** Deploy do `siaa-executor-linux`; ou recriar o serviço com a
   imagem retida (`gunzip -c <arquivo> | docker load` se ela não existir mais; conferir sha256 antes).
3. Conferir hash de `collect_flow.py` igual ao da versão anterior, processos, CDP e variáveis; retomar
   renovações. Não fechar o Chrome.
4. O rollback não mexe na API nem no painel (correção A continua valendo para a recuperação manual).
