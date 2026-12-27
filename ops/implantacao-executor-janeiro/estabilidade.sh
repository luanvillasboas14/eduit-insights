#!/bin/bash
# 16 min, só leitura, a cada 30 s
C=banco_siaa-executor-linux-executor-1; O=/var/lib/siaa-retencao/pre-exec-janeiro/estabilidade.tsv; : > $O; rm -f ${O%.tsv}.fim
for i in $(seq 28); do
 s=$(docker inspect -f '{{.State.StartedAt}} {{.RestartCount}} {{.State.OOMKilled}}' $C)
 docker top $C -eo pid,args > /tmp/e.top; n(){ grep -cE "$1" /tmp/e.top; }
 cdp=$(docker exec $C python -c 'import urllib.request as u;print(u.urlopen("http://127.0.0.1:9222/json/version",timeout=5).status)' 2>/dev/null || echo falha)
 visto=$(python3 -c "import json,datetime as d;v=json.load(open('/var/lib/docker/volumes/banco_eduit_insights_cookies/_data/renovacao_estado.json'))['executor']['visto_em'];print(int((d.datetime.now(d.timezone.utc)-d.datetime.fromisoformat(v.replace('Z','+00:00'))).total_seconds()))")
 echo -e "$(date -u +%T)\t$s\txvfb=$(n '^ *[0-9]+ +Xvfb')\tvnc=$(n '^ *[0-9]+ +x11vnc')\tws=$(n websockify)\tchrome=$(n 'chrome-linux64/chrome --remote')\trenov=$(n 'canvas_remote.renovador')\tprova=$(n prova_sessao)\tcdp=$cdp\tapi_s=$visto\t$(docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}}' $C)" >> $O
 [ $i -lt 28 ] && sleep 27
done; rm -f /tmp/e.top; date -u +%T > ${O%.tsv}.fim
