#!/bin/bash
# Constrói o candidato com outro nome, sem trocar o serviço, e compara as versões com as de hoje.
# Uso: 3-ensaiar-imagem.sh <SHA aprovado>. O cache desta construção é o que o deploy reaproveita.
set -e; cd "$(dirname "$0")"; . ./comum.sh; sha=${1:?SHA}; D=$(mktemp -d); trap 'rm -rf $D' EXIT
git -c safe.directory=$CODE -C $CODE fetch -q origin; git -c safe.directory=$CODE -C $CODE archive $sha | tar -xf - -C $D
nice -n 15 docker build -q -f $D/linux/executor/Dockerfile -t $IMG:ensaio $D
diff $R/versoes.txt <(vers $IMG:ensaio) && echo "VERSOES_IGUAIS" || { echo "PARAR: versões diferentes; não implantar sem avaliar"; exit 1; }
docker run --rm --network none -i --entrypoint sh $IMG:ensaio -c 'cd /app && sha256sum -c --quiet -' < manifesto-executor.txt && echo CODIGO_OK
