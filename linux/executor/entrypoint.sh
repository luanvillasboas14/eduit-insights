#!/bin/sh
set -eu
cd /app/mfa_totp_test
export PYTHONPATH=/app/mfa_totp_test:/app
export SIAA_STATE_DIR="${SIAA_STATE_DIR:-/estado}"
export SIAA_PROFILE_DIR="${SIAA_PROFILE_DIR:-/perfil}"
export SIAA_SECRET_DIR="${SIAA_SECRET_DIR:-/segredos}"
export DISPLAY="${DISPLAY:-:99}"
export SIAA_SESSION_PUBLISH="${SIAA_SESSION_PUBLISH:-0}"
exec python -m canvas_remote.trava_executor -- sh /app/linux/executor/sessao_virtual.sh
