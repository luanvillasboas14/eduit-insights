#!/bin/bash
cd "$(dirname "$0")"; . ./comum.sh; f=0; ok() { if eval "$2"; then echo "OK    $1"; else echo "FALHA $1"; f=1; fi; }
ok "no ar, sem reinício" '[ "$(docker inspect -f "{{.State.Running}} {{.RestartCount}}" $C)" = "true 0" ]'
ok "código do candidato" 'docker exec -i $C sh -c "cd /app && sha256sum -c --quiet -" < manifesto-executor.txt'
ok "versões iguais" 'diff -q $R/versoes.txt <(vers $(docker inspect -f "{{.Image}}" $C)) >/dev/null'
e=$(docker exec $C env); for o in $OPS; do ok "$o ligada" 'echo "$e" | grep -qx "SIAA_$o=1"'; done
for o in PRAZOS_C EXTENSAO_VM; do ok "$o desligada" 'echo "$e" | grep -qx "SIAA_RENOVACAO_$o="'; done
ok "publicação 0 no serviço" 'echo "$e" | grep -qx "SIAA_SESSION_PUBLISH=0"'
ok "renovador ligado" 'echo "$e" | grep -qx "SIAA_RENOVACAO=1"'
ok "mesmos volumes" '[ "$(docker inspect -f "{{range .Mounts}}{{.Name}}:{{.Source}}:{{.Destination}} {{end}}" $C | tr " " "\n" | sort)" = "$(tr " " "\n" < $R/volumes.txt | sort)" ]'
ok "navegador responde" 'docker exec $C python -c "import urllib.request as u;u.urlopen(\"http://127.0.0.1:9222/json/version\",timeout=5)"'
ok "trava livre" livre; /root/renov.py status | head -1; exit $f
