#!/bin/bash
# Só leitura. Tudo precisa sair OK antes de pedir a implantação.
cd "$(dirname "$0")"; . ./comum.sh; f=0; ok() { if eval "$2"; then echo "OK    $1"; else echo "FALHA $1"; f=1; fi; }
ok "código implantado é $BASE" '[ "$(cod rev-parse --short=7 HEAD)" = $BASE ]'
for s in $SV; do ok "$s no ar" '[ "$(docker inspect -f "{{.State.Running}}" $PJ-$s-1)" = true ]'; done
st=$(/root/renov.py status); echo "$st" | head -1
ok "sem execução" 'echo "$st" | grep -q "execucao_atual=None"'
ok "sem episódio" 'echo "$st" | grep -q "episodio=None"'
ok "disco com 5 GB" '[ "$(df --output=avail -BG / | tail -1 | tr -dc 0-9)" -ge 5 ]'
h=$(TZ=America/Sao_Paulo date +%H%M); d=$(TZ=America/Sao_Paulo date +%u)
ok "fora da agenda e longe das 07:30" '[ $d = 7 ] || [ "$h" -ge 2352 ] || [ "$h" -lt 0600 ]'
exit $f
