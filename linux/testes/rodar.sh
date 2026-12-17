#!/bin/sh
# Roda a suíte offline numa CÓPIA gravável do checkout: os testes gravam diagnósticos e perfis
# temporários dentro da árvore. O checkout do host fica montado somente leitura em /src.
# uso: docker run --rm --init --network none --cpus 4 -v "$PWD":/src:ro eduit-testes-executor:local sh /src/linux/testes/rodar.sh [args do unittest]
set -eu
cp -r /src/. /app/
cd /app/mfa_totp_test
if [ "$#" -eq 0 ]; then
  set -- discover -s . -p "test_*.py"
fi
exec python -m unittest "$@"
