#!/usr/bin/env bash
# Entrypoint do container Eduit Insights.
# Comandos:
#   serve          -> sobe o servidor Flask (padrao)
#   collect-watch  -> loop de renovacao de cookies (coletor Playwright)
#   login          -> login interativo via noVNC (Fase 0 / primeiro login / re-MFA)
#   <outro>        -> executa o comando literalmente
set -e

# Display virtual para o navegador (necessario para login/collect)
if [ "${START_XVFB:-1}" = "1" ]; then
  Xvfb :99 -screen 0 1280x800x24 >/tmp/xvfb.log 2>&1 &
  export DISPLAY=:99
  sleep 1
fi

case "$1" in
  serve)
    exec python run.py --serve
    ;;

  collect-watch)
    exec python -m src.session_collector watch --interval "${COLLECT_INTERVAL:-300}"
    ;;

  login)
    # Expoe o navegador via noVNC para concluir o login Entra + MFA remotamente.
    x11vnc -display :99 -forever -shared -nopw -quiet >/tmp/x11vnc.log 2>&1 &
    websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/novnc.log 2>&1 &
    echo "==============================================================="
    echo " Acesse:  http://<IP-do-servidor>:6080/vnc.html"
    echo " Faca login no SIAA (Entra ID + MFA) na janela do navegador."
    echo " O perfil sera salvo em ${SIAA_PROFILE_DIR}."
    echo "==============================================================="
    exec python -m src.session_collector validate --wait "${LOGIN_WAIT:-600}"
    ;;

  *)
    exec "$@"
    ;;
esac
