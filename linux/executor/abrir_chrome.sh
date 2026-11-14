#!/bin/sh
# Abre o Chromium com CDP em 127.0.0.1.
#   abrir_chrome.sh             uso avulso (ex.: prova_sessao): se o CDP já responde, sai com 0.
#   abrir_chrome.sh --exclusivo uso do supervisor (sessao_virtual.sh): CDP já respondendo sem
#                               dono conhecido é recusa, e o Chromium é filho direto (PID certo).
# Só no modo --exclusivo grava $ESTADO/chrome.pid e $ESTADO/dono_perfil ("host-pid", igual ao
# SingletonLock do Chromium): são do supervisor. O uso avulso não os toca, para não desalinhar
# o PID que o supervisor acompanha nem forjar o registro que serve de prova de dono do perfil.
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
. "$DIR/lib_sessao.sh"

EXCLUSIVO=0
[ "${1:-}" = "--exclusivo" ] && EXCLUSIVO=1
PORT=$CDP_PORT
PERFIL=$PERFIL_DIR
export DISPLAY="${DISPLAY:-:99}"
mkdir -p "$PERFIL" "$ESTADO"

if cdp_responde; then
  if [ "$EXCLUSIVO" = 1 ]; then
    echo "recusa: o CDP ja responde na porta $PORT sem dono conhecido; nada foi iniciado"
    exit 1
  fi
  echo "navegador ja ativo"
  exit 0
fi

perfil_livre "$PERFIL" || exit 1

CHROME=${SIAA_CHROME_BIN:-}
if [ -z "$CHROME" ]; then
  CHROME=$(python -c "import glob; bases=('/ms-playwright','/root/.cache/ms-playwright'); achados=[];
[achados.extend(glob.glob(base+'/chromium-*/chrome-linux64/chrome')+glob.glob(base+'/chromium-*/chrome-linux/chrome')) for base in bases]; print(achados[0] if achados else '')")
fi
if [ -z "$CHROME" ]; then
  echo "navegador ausente"
  exit 1
fi


if [ "$EXCLUSIVO" = 0 ] && command -v setsid >/dev/null 2>&1; then
  # Uso avulso: o Chromium sobrevive ao script. setsid só faz fork se este processo for líder
  # de grupo; por isso o PID é conferido abaixo antes de ser gravado.
  LANCADOR="setsid"
else
  LANCADOR=""
fi
# shellcheck disable=SC2086
iniciar_filho "$ESTADO/chrome.log" $LANCADOR "$CHROME" \
  --remote-debugging-port="$PORT" \
  --remote-debugging-address=127.0.0.1 \
  --user-data-dir="$PERFIL" \
  --window-size=1920,1080 \
  --window-position=0,0 \
  --no-first-run \
  --no-default-browser-check \
  --disable-dev-shm-usage \
  --no-sandbox \
  "https://windows.cloud.microsoft/"
PID=$FILHO_PID
if [ "$EXCLUSIVO" = 1 ]; then
  # Gravado já: se o supervisor for interrompido durante a espera, ele sabe quem encerrar.
  # Sem gravar não há como encerrar de forma ordenada: nesse caso o filho é desfeito aqui.
  rm -f "$ESTADO/dono_perfil"
  if ! { echo "$PID" >"$ESTADO/chrome.pid.tmp" && mv "$ESTADO/chrome.pid.tmp" "$ESTADO/chrome.pid" && echo "$(meu_host)-$PID" >"$ESTADO/dono_perfil"; }; then
    echo "falha: nao foi possivel gravar chrome.pid/dono_perfil em $ESTADO; desfazendo o Chromium pid $PID"
    parar_processo "$PID" "$CHROME_GRACE" "Chromium"
    rm -f "$ESTADO/chrome.pid" "$ESTADO/dono_perfil"
    exit 1
  fi
fi

tentativa=0
while [ "$tentativa" -lt 40 ]; do
  if ! pid_vivo "$PID"; then
    echo "falha: o Chromium (pid $PID) encerrou antes do CDP responder"
    tail -n 5 "$ESTADO/chrome.log" 2>/dev/null
    exit 1
  fi
  if cdp_responde; then
    if ! processo_e "$PID" chrome; then
      echo "falha: o pid $PID nao e um Chromium (o lancador pode ter feito fork)"
      [ "$EXCLUSIVO" = 1 ] && rm -f "$ESTADO/chrome.pid" "$ESTADO/dono_perfil"
      exit 1
    fi
    if ! chrome_no_display "$PID" "$DISPLAY"; then
      echo "falha: o Chromium pid $PID nao usa o DISPLAY $DISPLAY"
      exit 1
    fi
    echo "cdp=sim"
    exit 0
  fi
  tentativa=$((tentativa + 1))
  dormir 0.5
done
echo "cdp=nao"
exit 1
