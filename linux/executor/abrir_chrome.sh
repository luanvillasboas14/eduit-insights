#!/bin/sh
set -eu
PORT=9222
PERFIL="${SIAA_PROFILE_DIR:-/perfil}"
export DISPLAY="${DISPLAY:-:99}"
mkdir -p "$PERFIL" /estado
if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/json/version', timeout=2)" >/dev/null 2>&1; then
  echo "navegador ja ativo"
  exit 0
fi
CHROME=$(python -c "import glob; bases=('/ms-playwright','/root/.cache/ms-playwright'); achados=[];
[achados.extend(glob.glob(base+'/chromium-*/chrome-linux64/chrome')+glob.glob(base+'/chromium-*/chrome-linux/chrome')) for base in bases]; print(achados[0] if achados else '')")
if [ -z "$CHROME" ]; then
  echo "navegador ausente"
  exit 1
fi
setsid "$CHROME" \
  --remote-debugging-port="$PORT" \
  --remote-debugging-address=127.0.0.1 \
  --user-data-dir="$PERFIL" \
  --window-size=1920,1080 \
  --window-position=0,0 \
  --no-first-run \
  --no-default-browser-check \
  --disable-dev-shm-usage \
  --no-sandbox \
  "https://windows.cloud.microsoft/" >/estado/chrome.log 2>&1 < /dev/null &
echo $! >/estado/chrome.pid
tentativa=0
while [ "$tentativa" -lt 40 ]; do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/json/version', timeout=2)" >/dev/null 2>&1; then
    echo "cdp=sim"
    exit 0
  fi
  tentativa=$((tentativa + 1))
  sleep 0.5
done
echo "cdp=nao"
exit 1
