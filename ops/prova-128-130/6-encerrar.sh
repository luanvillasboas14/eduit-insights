#!/bin/sh
# Evidências e volta ao estado anterior. Só depois de a prova terminar; não mata nada.
set -eu; . "$(dirname "$0")/comum.sh"; umask 077
docker exec $C test -e /estado/$N.rc || { echo "prova ainda rodando"; exit 1; }
for x in log rc fim; do docker cp $C:/estado/$N.$x $R/ >/dev/null; done; docker exec $C cp -r /estado/diagnostics /tmp/diag-$N 2>/dev/null && docker cp $C:/tmp/diag-$N $R/diagnostics >/dev/null || true
docker exec $C sh -c "rm -rf /tmp/candidato /tmp/diag-$N"
docker exec $A sh -c 'cd /app/cookies; for m in academico financeiro; do sha256sum $m.txt; done' > $R/depois-cookies-hash.txt
docker inspect -f '{{.Id}} {{.Image}} {{.State.StartedAt}} {{.RestartCount}}' $C | cmp - $R/antes-conteiner.txt && echo CONTEINER_IGUAL
docker exec $C python -c "import urllib.request as u; print('cdp',u.urlopen('http://127.0.0.1:9222/json/version',timeout=5).status)"; (cd $R; find . -type f ! -name SHA256SUMS | sort | xargs sha256sum > SHA256SUMS)
