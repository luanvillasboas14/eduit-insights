#!/bin/bash
# Só leitura.
cd "$(dirname "$0")"; . ./comum.sh; f=0; ok() { if eval "$2"; then echo "OK    $1"; else echo "FALHA $1"; f=1; fi; }
ok "código implantado é $BASE" '[ "$(git -c safe.directory=$CODE -C $CODE rev-parse --short=7 HEAD)" = $BASE ]'
ok "executor no ar" '[ "$(docker inspect -f "{{.State.Running}}" $C)" = true ]'
ok "sem execução na API" '/root/renov.py status | head -1 | grep -q "execucao_atual=None"'
ok "trava livre" livre
ok "API com a classificação técnica" 'docker exec banco_eduit_insights-session-api-1 env | grep -qx SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1'
ok "disco com 8 GB" '[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -ge 8 ]'
h=$(TZ=America/Sao_Paulo date +%H%M); d=$(TZ=America/Sao_Paulo date +%u); ok "fora da agenda" '[ $d = 7 ] || [ "$h" -ge 2352 ] || [ "$h" -lt 0600 ]'
exit $f
