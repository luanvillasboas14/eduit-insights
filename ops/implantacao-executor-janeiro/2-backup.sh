#!/bin/bash
# Marca a imagem atual e copia configuração e estado da renovação. Perfil e estado ficam nos volumes.
set -e; cd "$(dirname "$0")"; . ./comum.sh; [ ! -e $R ] || { echo "já existe: $R"; exit 1; }; mkdir -m 700 $R
i=$(docker inspect -f '{{.Image}}' $C); docker tag $i $IMG:$TAG; echo $i > $R/imagem.txt; vers $i > $R/versoes.txt
install -m 600 $CODE/linux/executor/.env $R/env.bak 2>/dev/null || install -m 600 $CODE/.env $R/env.bak
docker cp $C:/estado/renovacao $R/ >/dev/null; docker inspect -f '{{range .Mounts}}{{.Name}}:{{.Source}}:{{.Destination}} {{end}}' $C > $R/volumes.txt
(cd $R; find . -type f ! -name SHA256SUMS | xargs sha256sum > SHA256SUMS; sha256sum -c --quiet SHA256SUMS); echo "BACKUP_OK $R"
