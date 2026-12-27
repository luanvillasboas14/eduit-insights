# Implantação da API de janeiro: implantada em 27/12/2026

Resultado: [`docs/IMPLANTACAO-API-JANEIRO-2026-12-27.md`](../../docs/IMPLANTACAO-API-JANEIRO-2026-12-27.md). O roteiro abaixo fica como registro.

Candidato: `990ea19` (#134), que já contém #129, #131 e #133 e parte direto da `main` em produção (`9ed4a4c`). Árvore `0b561586`.
Mudam quatro arquivos de `src` e o `docker-compose.yml`; Dockerfile e dependências são os mesmos. O executor não muda.

## Comprovado antes

- Suíte da API em 990ea19: 835 testes, nenhuma falha (1 pulado).
- Em contêiner isolado, com a imagem de produção e cópia do estado real: o código novo lê o estado, atende um executor sem os campos novos e, com a execução no meio ou no fim, o código antigo lê o que o novo gravou.
- Seis módulos importam. Ensaiados no servidor: precheck, backup e simulação da volta. O deploy e a volta real não foram executados.
- Não comprovado: a construção da imagem no Easypanel e o comportamento em abertura real.

## Ordem

Janela: domingo, ou entre 23:52 e 06:00, sem execução. A publicação das sessões e a consulta do painel falham por alguns segundos na troca.

1. `1-precheck.sh`: tudo OK.
2. `2-backup.sh`: imagens com a marca `pre-janeiro` e estado copiado.
3. `/root/renov.py suspender`.
4. Mudar a base do #134 para `main` e fazer o merge com o head conferido (`--match-head-commit`). Conferir que a árvore da `main` é `0b561586`.
5. No Easypanel, serviço `eduit_insights`, Environment, acrescentar:
   `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1` e `SIAA_RENOVACAO_TECNICA_UMA_POR_DIA=1`. Não mexer nas outras.
6. Um deploy de `eduit_insights`.
7. `3-conferir.sh 1`: tudo OK.
8. `/root/renov.py retomar`.
9. Na próxima abertura: dois pings com HTTP 200 e uma renovação normal. Só então o executor.

## Voltar

`/root/renov.py suspender`; `4-voltar.sh` simula; `4-voltar.sh --aplicar` volta; `/root/renov.py retomar`.
Depois, reverter o merge na `main`, para o próximo deploy não trazer o código de volta. Só desligar as opções: pôr `0` nas duas e um deploy.

As opções novas só mudam a decisão depois de uma falha. A classificação técnica só terá efeito completo com o executor novo.
