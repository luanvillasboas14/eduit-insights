#!/bin/bash
# Volta à imagem anterior. Exige --aplicar, renovação suspensa e trava livre. As opções novas são ignoradas pelo código antigo.
set -e; cd "$(dirname "$0")"; . ./comum.sh; i=$(cat $R/imagem.txt)
[ "$(docker image inspect -f '{{.Id}}' $IMG:$TAG)" = "$i" ]; echo IMAGEM_OK
[ "$1" = --aplicar ] || { echo "simulação: nada mudou"; exit 0; }
/root/renov.py status | head -1 | grep "suspensa=True" | grep -q "execucao_atual=None" || { echo "suspender antes e esperar a execução"; exit 1; }
livre || { echo "prova em andamento"; exit 1; }
docker tag $IMG:$TAG $IMG:latest; cd $CODE/linux/executor
docker compose -p $PJ --project-directory $CODE/linux/executor $([ -f $CODE/linux/executor/.env ] && echo --env-file $CODE/linux/executor/.env || echo --env-file $CODE/.env) -f compose.yml -f docker-compose.override.yml up -d --no-build executor
[ "$(docker inspect -f '{{.Image}}' $C)" = "$i" ] && echo VOLTA_OK
