#!/bin/bash
# Depois do deploy. 3-conferir.sh <0|1>: valor esperado das duas opções novas.
cd "$(dirname "$0")"; . ./comum.sh; q=${1:?0 ou 1}; f=0; ok() { if eval "$2"; then echo "OK    $1"; else echo "FALHA $1"; f=1; fi; }
for s in $SV; do
  ok "$s no ar, sem reinício" '[ "$(docker inspect -f "{{.State.Running}} {{.RestartCount}}" $PJ-$s-1)" = "true 0" ]'
  ok "$s com o código do candidato" 'docker exec -i $PJ-$s-1 sh -c "cd /app && sha256sum -c --quiet -" < manifesto-api-990ea19.txt'
done
for s in session-api keepalive alertas; do
  e=$(docker exec $PJ-$s-1 env)
  for v in CLASSIFICACAO_TECNICA TECNICA_UMA_POR_DIA; do ok "$s $v=$q" 'echo "$e" | grep -qx "SIAA_RENOVACAO_$v=$q"'; done
  for v in PRAZOS_C EXTENSAO_VM; do ok "$s $v desligada" 'echo "$e" | grep -qx "SIAA_RENOVACAO_$v=0"'; done
  ok "$s opções antigas iguais" '[ "$(echo "$e" | grep -E "^SIAA_(RENOVACAO|KEEPALIVE|ALERTA)" | grep -vE "CLASSIFICACAO_TECNICA|UMA_POR_DIA|PRAZOS_C|EXTENSAO_VM" | sort)" = "$(sed -n "/^== $s$/,/^==/p" $R/opcoes.txt | grep -v ^== | grep -vE "CLASSIFICACAO_TECNICA|UMA_POR_DIA|PRAZOS_C|EXTENSAO_VM")" ]'
done
ok "/health" 'docker exec $A python -c "import urllib.request as u;u.urlopen(\"http://127.0.0.1:5056/health\",timeout=5)"'
ok "agenda igual" 'docker exec $A cat /app/cookies/conexao_agenda.json | cmp -s - $R/conexao_agenda.json'
docker exec $A sh -c 'cd /app/cookies; sha256sum academico.txt financeiro.txt' | cmp -s - $R/hash-sessoes.txt && echo "OK    sessões iguais" || echo "AVISO sessões diferentes (normal se houve ping ou renovação)"
/root/renov.py status
ok "sem erro no registro" '! for s in session-api keepalive alertas; do docker logs $PJ-$s-1 2>&1; done | grep -q "Traceback"'
exit $f
