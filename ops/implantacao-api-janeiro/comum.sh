# Implantação da API de janeiro (#129 + #131 + #133 + #134, SHA 990ea19). Sem segredos.
CAND=990ea19; BASE=9ed4a4c; TAG=pre-janeiro; PJ=banco_eduit_insights; SV="session-api keepalive alertas insights-api"
A=$PJ-session-api-1; CODE=/etc/easypanel/projects/banco/eduit_insights/code; R=/var/lib/siaa-retencao/pre-api-janeiro
cod() { git -c safe.directory=$CODE -C $CODE "$@"; }
img() { docker inspect -f '{{.Image}}' $PJ-$1-1; }
