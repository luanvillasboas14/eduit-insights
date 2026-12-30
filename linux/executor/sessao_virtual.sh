#!/bin/sh
# Supervisor do executor Linux: Xvfb, inspeção noVNC (opcional) e Chromium.
# É o processo principal do contêiner (entrypoint.sh -> trava_executor -> este script).
# Só ele segura o flock do executor; os filhos não herdam o fd (iniciar_filho).
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
. "$DIR/lib_sessao.sh"

export DISPLAY="${DISPLAY:-:99}"
tela="${DISPLAY#:}"
mkdir -p "$ESTADO" "$PERFIL_DIR" "$SEGREDOS_DIR"

# Um chrome.pid de outro boot nunca pode ser lido: removido já aqui, antes de qualquer saída.
rm -f "$ESTADO/chrome.pid"

# O fd do flock é entregue por trava_executor. Só 3-9 funcionam no `N>&-` do dash.
if [ -n "${SIAA_LOCK_FD:-}" ]; then
  case $SIAA_LOCK_FD in
    [3-9]) ;;
    *)
      echo "recusa: SIAA_LOCK_FD=$SIAA_LOCK_FD invalido (esperado um digito de 3 a 9); os filhos herdariam o flock"
      exit 1
      ;;
  esac
else
  echo "aviso: sem SIAA_LOCK_FD (fora do trava_executor): os filhos herdam todo fd aberto e nao ha prova de flock"
fi

XVFB_PID=
VNC_PID=
WS_PID=
CHROME_PID=
ABRIR_PID=
RENOV_PID=
ABRIU=0
ENCERRANDO=0

registrar_pids() {
  {
    echo "supervisor=$$"
    echo "xvfb=$XVFB_PID"
    echo "x11vnc=$VNC_PID"
    echo "websockify=$WS_PID"
    echo "chrome=$CHROME_PID"
    echo "renovador=$RENOV_PID"
  } >"$ESTADO/executor.pids.tmp" && mv "$ESTADO/executor.pids.tmp" "$ESTADO/executor.pids"
}

# Encerramento ordenado, idempotente: Chromium primeiro (para ele soltar as travas do perfil),
# depois os auxiliares e por último o Xvfb. Roda no EXIT, inclusive após SIGTERM/SIGINT.
encerrar_tudo() {
  [ "$ENCERRANDO" = 1 ] && return 0
  ENCERRANDO=1
  trap '' TERM INT
  echo "encerrando o executor (orcamento ${GRACE_TOTAL}s)"
  # O renovador primeiro: ele encerra a prova em curso antes de o Chromium sair.
  [ -n "$RENOV_PID" ] && parar_processo "$RENOV_PID" "$RENOV_GRACE" "renovador"
  [ -n "$ABRIR_PID" ] && parar_processo "$ABRIR_PID" "$ABRIR_GRACE" "abrir_chrome.sh"
  # O PID pode ter sido gravado por abrir_chrome.sh antes de o supervisor lê-lo; só vale se
  # este supervisor chegou a lançá-lo (o arquivo foi removido no início deste boot).
  if [ -z "$CHROME_PID" ] && [ "$ABRIU" = 1 ]; then
    CHROME_PID=$(cat "$ESTADO/chrome.pid" 2>/dev/null || true)
  fi
  if [ -n "$CHROME_PID" ]; then
    processo_e "$CHROME_PID" chrome && parar_processo "$CHROME_PID" "$CHROME_GRACE" "Chromium"
    # O Chromium real não remove os Singleton* ao receber SIGTERM (validado no contêiner). Fomos nós
    # que o iniciamos e ele já morreu: só então as travas dele (host-pid iguais) são nossas.
    if ! pid_vivo "$CHROME_PID" && [ "$(readlink "$PERFIL_DIR/SingletonLock" 2>/dev/null)" = "$(meu_host)-$CHROME_PID" ]; then
      echo "limpando os Singleton* do Chromium (pid $CHROME_PID) que ja encerrou"
      limpar_singleton "$PERFIL_DIR"
    fi
  fi
  [ -n "$WS_PID" ] && parar_processo "$WS_PID" "$AUX_GRACE" "websockify"
  [ -n "$VNC_PID" ] && parar_processo "$VNC_PID" "$AUX_GRACE" "x11vnc"
  if [ -n "$XVFB_PID" ]; then
    parar_processo "$XVFB_PID" "$XVFB_GRACE" "Xvfb"
    if ! pid_vivo "$XVFB_PID"; then
      # Só os arquivos exatos desta tela, e só se o dono registrado já terminou.
      _p=$(tr -d ' \n\r' 2>/dev/null <"$(x_lock "$tela")")
      [ "$_p" = "$XVFB_PID" ] && rm -f "$(x_lock "$tela")" "$(x_socket "$tela")"
    fi
  fi
  rm -f "$ESTADO/executor.pids" "$ESTADO/chrome.pid"
  return 0
}

trap 'encerrar_tudo' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

conter_reinicios
preparar_tela "$tela" || exit 1

iniciar_filho "$ESTADO/xvfb.log" Xvfb "$DISPLAY" -screen 0 1920x1080x24 -ac +extension GLX +render -noreset
XVFB_PID=$FILHO_PID
registrar_pids
if ! aguardar_xvfb "$tela" "$XVFB_PID" "$ESTADO/xvfb.log" "$XVFB_TENTATIVAS"; then
  echo "tela virtual ausente"
  exit 1
fi
echo "xvfb=pronto pid=$XVFB_PID"

if [ -f "$SEGREDOS_DIR/vnc.pass" ]; then
  # Somente visualização, presa ao loopback do contêiner (o x11vnc só aceita o websockify local).
  # A única entrada é o noVNC na porta 6080, que o compose.yml publica só em 127.0.0.1 do host.
  iniciar_filho "$ESTADO/vnc.log" x11vnc -display "$DISPLAY" -rfbport 5900 -rfbauth "$SEGREDOS_DIR/vnc.pass" -localhost -viewonly -forever -shared
  VNC_PID=$FILHO_PID
  if command -v websockify >/dev/null 2>&1 && [ -f /usr/share/novnc/vnc.html ]; then
    iniciar_filho "$ESTADO/novnc.log" websockify --web /usr/share/novnc 6080 127.0.0.1:5900
    WS_PID=$FILHO_PID
    echo "inspecao=novnc_somente_visualizacao"
  else
    echo "inspecao=vnc_sem_novnc"
  fi
  registrar_pids
else
  echo "inspecao=sem_vnc"
fi

# Só este processo segura o flock; confere o perfil antes de abrir o navegador.
perfil_livre "$PERFIL_DIR" || exit 1

# Em segundo plano e com `wait`, para um SIGTERM durante a abertura não ficar preso até o fim.
# Sem o fd da trava: o Chromium não pode manter o flock vivo se o supervisor morrer.
rm -f "$ESTADO/chrome.pid"
ABRIU=1
_fd=$(fd_trava) || _fd=
if [ -n "$_fd" ]; then
  eval 'sh "$DIR/abrir_chrome.sh" --exclusivo '"$_fd"'>&- &'
else
  sh "$DIR/abrir_chrome.sh" --exclusivo &
fi
ABRIR_PID=$!
wait "$ABRIR_PID"
rc=$?
ABRIR_PID=
CHROME_PID=$(cat "$ESTADO/chrome.pid" 2>/dev/null || true)
if [ "$rc" -ne 0 ]; then
  echo "navegador nao iniciou (abrir_chrome.sh rc=$rc)"
  exit 1
fi
if ! processo_e "$CHROME_PID" chrome; then
  echo "falha: chrome.pid (${CHROME_PID:-vazio}) nao aponta para um Chromium vivo"
  CHROME_PID=
  exit 1
fi
registrar_pids
echo "chrome=pronto pid=$CHROME_PID"

# Renovador (pull da session-api), só com SIAA_RENOVACAO=1. Padrão ausente = não sobe.
# Sem o fd da trava (iniciar_filho). A saída fica em $ESTADO/renovador.log.
RENOVADOR=canvas_remote.renovador
conta_adicional && RENOVADOR=canvas_remote.guardiao   # ele inicia o renovador e o encerra se passar do limite
if [ "${SIAA_RENOVACAO:-}" = 1 ]; then
  iniciar_filho "$ESTADO/renovador.log" python -m "$RENOVADOR"
  RENOV_PID=$FILHO_PID
  registrar_pids
  echo "renovador=iniciado pid=$RENOV_PID"
else
  echo "renovador=desligado"
fi

# Acompanha os dois processos essenciais. noVNC, x11vnc e o renovador não são essenciais:
# avisam e seguem.
avisou_vnc=0
avisou_renov=0
while :; do
  if ! pid_vivo "$XVFB_PID"; then
    echo "falha: o Xvfb encerrou (pid $XVFB_PID)"
    exit 1
  fi
  if ! pid_vivo "$CHROME_PID"; then
    echo "navegador encerrou"
    exit 1
  fi
  if [ "$avisou_vnc" = 0 ]; then
    if { [ -n "$VNC_PID" ] && ! pid_vivo "$VNC_PID"; } || { [ -n "$WS_PID" ] && ! pid_vivo "$WS_PID"; }; then
      echo "aviso: a inspecao (x11vnc/websockify) encerrou; o executor segue sem ela"
      avisou_vnc=1
    fi
  fi
  if [ "$avisou_renov" = 0 ] && [ -n "$RENOV_PID" ] && ! pid_vivo "$RENOV_PID"; then
    _rc=0
    conta_adicional && { wait "$RENOV_PID" 2>/dev/null || _rc=$?; }
    if [ "$_rc" -gt 2 ]; then
      # Guardião morto: o renovador e a prova morreram com ele. O próximo confere o que sobrou e solta a trava.
      echo "aviso: o guardiao encerrou rc=$_rc; iniciando outro"
      dormir 2
      iniciar_filho "$ESTADO/renovador.log" python -m "$RENOVADOR"
      RENOV_PID=$FILHO_PID
      registrar_pids
    else
      echo "aviso: o renovador encerrou (ver $ESTADO/renovador.log); o executor segue sem ele"
      avisou_renov=1
    fi
  fi
  dormir 1
done
