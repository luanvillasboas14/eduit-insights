#!/bin/sh
. "$(dirname "$0")/comum.sh"
docker exec $C sh -c "echo rc=\$(cat /estado/$N.rc 2>/dev/null || echo rodando); grep -aE 'parado|login concluido|coleta |consulta |publicacao|persistente|inicializando_vm|reconectar|Traceback|rede_limpa leitura' /estado/$N.log | cut -c1-170 | tail -25"
