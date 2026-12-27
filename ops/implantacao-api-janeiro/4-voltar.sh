#!/bin/bash
# Volta às imagens anteriores. Exige --aplicar. Suspender a renovação antes; retomar depois de conferir.
set -e; cd "$(dirname "$0")"; . ./comum.sh
st=$(/root/renov.py status | head -1); echo "$st"
echo "$st" | grep -q "execucao_atual=None" || { echo "há execução em andamento: esperar"; exit 1; }
for s in $SV; do docker image inspect $PJ-$s:$TAG >/dev/null; [ "$(docker image inspect -f '{{.Id}}' $PJ-$s:$TAG)" = "$(awk -v s=$s '$1==s{print $2}' $R/imagens.txt)" ]; done; echo IMAGENS_OK
docker exec $A python -m src.renovacao_rebaixar
[ "$1" = --aplicar ] || { echo "simulação: nada mudou"; exit 0; }
echo "$st" | grep -q "suspensa=True" || { echo "suspender antes: /root/renov.py suspender"; exit 1; }
docker exec $A python -m src.renovacao_rebaixar --aplicar
for s in $SV; do docker tag $PJ-$s:$TAG $PJ-$s:latest; done
cd $CODE; docker compose -p $PJ -f docker-compose.yml -f docker-compose.override.yml up -d --no-build $SV
for s in $SV; do [ "$(img $s)" = "$(awk -v s=$s '$1==s{print $2}' $R/imagens.txt)" ]; done; echo VOLTA_OK
