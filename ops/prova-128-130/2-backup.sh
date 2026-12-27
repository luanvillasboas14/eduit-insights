#!/bin/sh
# Evidências do estado anterior. Só lê a produção; grava em $R (modo 700).
set -eu; . "$(dirname "$0")/comum.sh"; umask 077; mkdir -p $R
for f in renovacao_estado.json renovacao_execucoes.jsonl alertas_estado.json disponibilidade.json conexao_status.json; do docker exec $A cat /app/cookies/$f > $R/antes-$f; done
docker exec $C sh -c 'ls -la /estado /estado/renovacao; cat /estado/executor.pids' > $R/antes-executor.txt
docker exec $A sh -c 'cd /app/cookies; for m in academico financeiro; do stat -c "%n %s %Y" $m.txt; sha256sum $m.txt; done' > $R/antes-cookies-hash.txt
docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}}' $C > $R/antes-conteiner.txt; (cd $R; sha256sum antes-* > SHA256SUMS.antes); ls $R
