#!/bin/sh
set -eu
cd /app/mfa_totp_test
export PYTHONPATH=/app/mfa_totp_test:/app
export SIAA_STATE_DIR="${SIAA_STATE_DIR:-/estado}"
export SIAA_PROFILE_DIR="${SIAA_PROFILE_DIR:-/perfil}"
export SIAA_SECRET_DIR="${SIAA_SECRET_DIR:-/segredos}"
export DISPLAY="${DISPLAY:-:99}"
export SIAA_SESSION_PUBLISH="${SIAA_SESSION_PUBLISH:-0}"
# Conta adicional sem ativação ou sem prova de que não é a principal: fica dormente. Sem navegador, sem API e
# sem reinícios em série. O executor principal não passa por aqui.
if [ "${SIAA_EXECUTOR_ADICIONAL:-}" = 1 ] || { [ -n "${SIAA_CONTA_ID:-}" ] && [ "$SIAA_CONTA_ID" != principal ]; }; then
  python -m canvas_remote.conta || exec sleep infinity
fi
exec python -m canvas_remote.trava_executor -- sh /app/linux/executor/sessao_virtual.sh
