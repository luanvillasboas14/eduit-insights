#!/bin/sh
set -eu
export DISPLAY="${DISPLAY:-:99}"
mkdir -p /estado /perfil /segredos
Xvfb "$DISPLAY" -screen 0 1920x1080x24 -ac +extension GLX +render -noreset >/estado/xvfb.log 2>&1 &
tela="${DISPLAY#:}"
pronto=0
tentativa=0
while [ "$tentativa" -lt 50 ]; do
  if [ -S "/tmp/.X11-unix/X${tela}" ]; then
    pronto=1
    break
  fi
  tentativa=$((tentativa + 1))
  sleep 0.2
done
if [ "$pronto" -ne 1 ]; then
  echo "tela virtual ausente"
  exit 1
fi
if [ -f /segredos/vnc.pass ]; then
  x11vnc -display "$DISPLAY" -rfbport 5900 -rfbauth /segredos/vnc.pass -forever -shared >/estado/vnc.log 2>&1 &
  echo "inspecao=restrita"
else
  echo "inspecao=sem_vnc"
fi
sh /app/linux/executor/abrir_chrome.sh
while kill -0 "$(cat /estado/chrome.pid)" 2>/dev/null; do
  sleep 2
done
echo "navegador encerrou"
exit 1
