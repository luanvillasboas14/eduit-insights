#!/bin/sh
# Execução ÚNICA. As opções existem só neste processo; o serviço não muda.
set -eu; . "$(dirname "$0")/comum.sh"; sh "$(dirname "$0")/1-validar.sh"; sh "$(dirname "$0")/3-precheck.sh"
docker exec -i $C sh -c 'rm -rf /tmp/candidato && mkdir /tmp/candidato && tar -xf - -C /tmp/candidato' < $P/cand.tar
docker exec -i $C sh -c 'cd /tmp/candidato && sha256sum -c --quiet -' < $P/manifesto.txt
docker exec $C sh -c "set -C; date -u +%FT%TZ > /estado/$N.log"   # noclobber: segunda tentativa falha aqui
docker exec -d -e SIAA_SESSION_PUBLISH=0 -e SIAA_SESSION_URL= -e SIAA_RECONEXAO_WINDOWS_APP=1 -e SIAA_REDE_CONFIRMACAO_LENTA=1 \
  -e SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1 -e SIAA_RENOVACAO_PRAZOS_C= -e SIAA_RENOVACAO_EXTENSAO_VM= -e SIAA_OCR_UMA_THREAD=$UMA_THREAD \
  -e PYTHONPATH=/tmp/candidato/mfa_totp_test:/tmp/candidato -w /tmp/candidato/mfa_totp_test $C \
  sh -c "unset SIAA_SESSION_TOKEN; python -m canvas_remote.prova_sessao 480 --modulos academico,financeiro >> /estado/$N.log 2>&1; echo \$? > /estado/$N.rc; date -u +%FT%TZ > /estado/$N.fim"
echo LANCADA
