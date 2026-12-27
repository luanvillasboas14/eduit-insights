#!/bin/sh
# Todas as condições da prova. Sai com erro na primeira que falhar. Só leitura.
. "$(dirname "$0")/comum.sh"; nao(){ echo "RECUSADO: $1"; exit 1; }
case $IMG in sha256:$IMG_ESPERADA*) ;; *) nao "imagem do executor mudou";; esac
[ "$(docker inspect -f '{{.State.Running}}' $C)" = true ] || nao "executor parado"
[ -s $R/SHA256SUMS.antes ] || nao "sem backup"
D=$(TZ=America/Sao_Paulo date +%u); H=$(TZ=America/Sao_Paulo date +%H%M | sed 's/^0*//'); H=${H:-0}
[ "$D" = 7 ] || [ "$H" -lt 645 ] || nao "dentro da agenda, ou a menos de 45 min da abertura"
[ "$D" = 7 ] || [ "$H" -ge 5 ] || nao "aguarde 00:05"
docker exec $C sh -c "test -e /estado/$N.log -o -e /estado/$N.rc" && nao "prova ja executada"
docker exec $C test -e /estado/renovacao/atual.json && nao "renovacao pendente no executor"
docker exec $C python -c "import fcntl,os; f=os.open('/estado/prova.lock',os.O_RDWR); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)" 2>/dev/null || nao "trava da prova ocupada"
docker exec $A python -c "import json,sys; d=json.load(open('/app/cookies/renovacao_estado.json')); sys.exit(d['execucao_atual'] is not None)" || nao "execucao em andamento na API"
docker exec $C python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:9222/json/version',timeout=5)" 2>/dev/null || nao "CDP nao responde"
[ "$(docker exec $C sh -c 'echo ${SIAA_SESSION_PUBLISH:-0}${SIAA_SESSION_URL:-}')" = 0 ] || nao "publicacao ou URL no servico"
awk '{exit $1>3}' /proc/loadavg || nao "carga alta"; [ "$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)" -gt 3000 ] || nao "pouca memoria"
echo PRECHECK_OK
