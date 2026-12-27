#!/bin/bash
# Marca as imagens atuais e copia o estado (sem os cookies). Não muda nada em execução.
set -e; cd "$(dirname "$0")"; . ./comum.sh; [ ! -e $R ] || { echo "backup já existe: $R"; exit 1; }
mkdir -m 700 $R
for s in $SV; do docker tag "$(img $s)" $PJ-$s:$TAG; echo "$s $(img $s)" >> $R/imagens.txt; done
for a in renovacao_estado.json renovacao_execucoes.jsonl conexao_agenda.json conexao_status.json disponibilidade.json; do docker cp $A:/app/cookies/$a $R/ >/dev/null; done
docker exec $A sh -c 'cd /app/cookies; sha256sum academico.txt financeiro.txt' > $R/hash-sessoes.txt
for s in session-api keepalive alertas; do echo "== $s"; docker exec $PJ-$s-1 env | grep -E '^SIAA_(RENOVACAO|KEEPALIVE|ALERTA)' | sort; done > $R/opcoes.txt
(cd $R; sha256sum * > SHA256SUMS; sha256sum -c --quiet SHA256SUMS); echo "BACKUP_OK $R"
