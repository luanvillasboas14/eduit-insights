# Espaçamento dos pings por módulo (PR 3)

Desligado por padrão. Liga com `SIAA_KEEPALIVE_ESPACAMENTO=1` **no worker do keepalive**. Depende
do estado da renovação do PR #43 (episódio, orçamento) e do espaçamento por indisponibilidade
(503) que já veio nele.

## Regras (por módulo, antes de cada ping)

| Situação do módulo na renovação | Ping |
|---|---|
| Sem episódio, resolvido, aguardando a 1ª tentativa ou confirmando recuperação | ritmo normal da agenda (5–8 min) |
| Política ativa, aguardando repetição (`orcamento.proxima_em` no futuro) | não sonda até `proxima_em`; nessa hora sonda (conferência antes da tentativa) |
| Bloqueado, orçamento esgotado ou tentativa consumida sem política | sonda e espera 15, depois 30, depois 60 min (teto) |
| Publicação nova (hash do cookie diferente) | ritmo normal na hora, mantido até um ping posterior mostrar a sessão publicada expirada |

- O módulo saudável nunca é espaçado por causa do outro.
- Indisponibilidade continua com as regras do #43 (espaçamento por módulo em 503 isolado; pausa
  global com falha compartilhada ou de rede).
- Nenhum login é disparado por espaçamento: só se pula o ping.
- Falha segura: estado da renovação ilegível ou qualquer erro de leitura = ping normal.
- Arquivo `cookies/pings_modulo.json`: só degrau, próxima sonda, hash e instante da publicação
  (sem cookie).

## Configuração

- `SIAA_KEEPALIVE_ESPACAMENTO=1` no serviço do keepalive.
- Com a política de repetição ligada, `SIAA_RENOVACAO_REPETICAO=1` precisa estar **também** no
  keepalive (além da session-api); sem ela, o módulo aguardando repetição é tratado como bloqueado
  (pings de 15 min) e a conferência pode atrasar.

## Ordem

API (#43, política desligada) → executor (#44) → este keepalive (flag desligada) → painel e alertas
(PR 4) → observação → ligar o espaçamento → ativar a política, por último.
