#!/bin/sh
# Funções de ciclo de vida do executor Linux. POSIX sh. Incluir com `. lib_sessao.sh`;
# incluir não tem efeito colateral.
#
# Ganhos sobre a versão anterior (falhas comprovadas em HANDOFF-LOGIN-LINUX.md, §11-12):
#  - socket/trava de X antigos não provam Xvfb pronto;
#  - PIDs dos filhos são guardados e acompanhados;
#  - encerramento ordenado (SIGTERM, espera, SIGKILL);
#  - filhos não herdam o fd do flock do executor;
#  - travas só são removidas com prova de que o dono não está ativo.
#
# Ganchos só para teste (todos opcionais, sem efeito em produção):
#  (exigem SIAA_TESTE=1) SIAA_HOSTNAME, SIAA_X11_UNIX_DIR, SIAA_X_LOCK_DIR, SIAA_X_SONDA,
#  SIAA_CDP_PORT, SIAA_XVFB_TENTATIVAS, SIAA_CHROME_BIN, SIAA_PARTIDAS_ESPERA.
#  (ajustes de tempo) SIAA_CHROME_GRACE, SIAA_AUX_GRACE, SIAA_XVFB_GRACE.

# Ganchos de teste só valem com SIAA_TESTE=1 (identidade do host, sonda do X, binário do
# Chromium, diretórios do X, porta do CDP): em produção não há como desviá-los por engano.
if [ "${SIAA_TESTE:-}" != 1 ]; then
  unset SIAA_HOSTNAME SIAA_X_SONDA SIAA_CHROME_BIN SIAA_X11_UNIX_DIR SIAA_X_LOCK_DIR SIAA_CDP_PORT SIAA_XVFB_TENTATIVAS SIAA_PARTIDAS_ESPERA
fi

ESTADO=${SIAA_STATE_DIR:-/estado}
PERFIL_DIR=${SIAA_PROFILE_DIR:-/perfil}
SEGREDOS_DIR=${SIAA_SECRET_DIR:-/segredos}
X_UNIX_DIR=${SIAA_X11_UNIX_DIR:-/tmp/.X11-unix}
X_LOCK_DIR=${SIAA_X_LOCK_DIR:-/tmp}
CDP_PORT=${SIAA_CDP_PORT:-9222}
XVFB_TENTATIVAS=${SIAA_XVFB_TENTATIVAS:-50}
# O Docker religa sem número máximo. Na 6ª partida em 30 min o supervisor espera antes de abrir o navegador.
PARTIDAS_LIMITE=5
PARTIDAS_JANELA=1800
PARTIDAS_ESPERA=${SIAA_PARTIDAS_ESPERA:-900}

# Orçamento de encerramento (segundos), pior caso: cada processo ignora o SIGTERM e ainda gasta a
# espera pós-SIGKILL. O total tem de caber, com folga, em stop_grace_period do Compose.
CHROME_GRACE=${SIAA_CHROME_GRACE:-12}
AUX_GRACE=${SIAA_AUX_GRACE:-2}
XVFB_GRACE=${SIAA_XVFB_GRACE:-3}
ABRIR_GRACE=2
KILL_ESPERA=2
# Renovador (só com SIAA_RENOVACAO=1): no SIGTERM ele encerra a prova em curso (SIGINT 2 s,
# SIGKILL 1 s) e sai. Conta no orçamento mesmo desligado, para o pior caso não depender dele.
RENOV_GRACE=4
# Conta adicional: o guardião espera o renovador, confere que não sobrou processo e só então solta a trava.
conta_adicional() { [ "${SIAA_EXECUTOR_ADICIONAL:-}" = 1 ] || { [ -n "${SIAA_CONTA_ID:-}" ] && [ "$SIAA_CONTA_ID" != principal ]; }; }
conta_adicional && RENOV_GRACE=8
GRACE_TOTAL=$(( (RENOV_GRACE + KILL_ESPERA) + (ABRIR_GRACE + KILL_ESPERA) + (CHROME_GRACE + KILL_ESPERA) + 2 * (AUX_GRACE + KILL_ESPERA) + (XVFB_GRACE + KILL_ESPERA) ))

so_digitos() {
  case $1 in
    '' | *[!0-9]*) return 1 ;;
  esac
  return 0
}

# Vivo e não zumbi. Um filho que terminou continua respondendo a kill -0 até ser colhido.
pid_vivo() {
  so_digitos "$1" || return 1
  kill -0 "$1" 2>/dev/null || return 1
  if [ -r "/proc/$1/stat" ]; then
    _st=$(sed 's/^.*) //' "/proc/$1/stat" 2>/dev/null)
    case $_st in
      Z*) return 1 ;;
    esac
  fi
  return 0
}

linha_de_comando() {
  tr '\0' ' ' 2>/dev/null <"/proc/$1/cmdline"
}

# processo_e PID NOME: vivo e com o executável NOME (basename do argv[0] ou, para scripts
# interpretados, do argv[1]). Não casa por substring: "abrir_chrome.sh" não é "chrome".
processo_e() {
  pid_vivo "$1" || return 1
  tr '\0' '\n' 2>/dev/null <"/proc/$1/cmdline" | sed -n '1,2p' | sed 's#.*/##' | grep -qx "$2"
}

dormir() {
  sleep "$1" &
  wait "$!" 2>/dev/null || true
}

meu_host() {
  if [ -n "${SIAA_HOSTNAME:-}" ]; then
    echo "$SIAA_HOSTNAME"
  elif [ -r /proc/sys/kernel/hostname ]; then
    tr -d '\n' </proc/sys/kernel/hostname
  else
    hostname
  fi
}

# ---------------------------------------------------------------------------------------
# flock do executor: só o supervisor o segura.

# Só fds 3-9: o dash só reconhece um dígito em `N>&-` (com 12 viraria um argumento "12").
fd_trava() {
  case ${SIAA_LOCK_FD:-} in
    [3-9]) echo "$SIAA_LOCK_FD" ;;
    *) return 1 ;;
  esac
}

# iniciar_filho LOG CMD [ARGS...]: segundo plano, sem herdar o fd da trava. Define FILHO_PID.
iniciar_filho() {
  _log=$1
  shift
  _fd=$(fd_trava) || _fd=
  if [ -n "$_fd" ]; then
    eval '"$@" >"$_log" 2>&1 </dev/null '"$_fd"'>&- &'
  else
    "$@" >"$_log" 2>&1 </dev/null &
  fi
  FILHO_PID=$!
}

trava_caminho() {
  echo "$ESTADO/executor.lock"
}

# Este processo segura o flock do executor (o fd herdado aponta para executor.lock).
tenho_trava_executor() {
  _fd=$(fd_trava) || return 1
  [ -e "/proc/$$/fd/$_fd" ] || return 1
  [ "$(readlink "/proc/$$/fd/$_fd" 2>/dev/null)" = "$(trava_caminho)" ]
}

# ---------------------------------------------------------------------------------------
# Contenção de reinícios

# conter_reinicios: registra esta partida e, se houve demais na janela, espera sem navegador nem renovador.
# Linhas ilegíveis (queda no meio da gravação) e horários no futuro são ignorados.
conter_reinicios() {
  _arq="$ESTADO/partidas"
  _agora=$(date +%s)
  _recentes=$(tr -cd '0-9\n' 2>/dev/null <"$_arq" | awk -v a="$_agora" -v j="$PARTIDAS_JANELA" 'length($0) == length(a) && $0 <= a && $0 > a - j')
  _n=0
  [ -n "$_recentes" ] && _n=$(printf '%s\n' "$_recentes" | wc -l)
  if [ "$_n" -ge "$PARTIDAS_LIMITE" ]; then
    echo "contencao: $_n partidas em $((PARTIDAS_JANELA / 60)) min; espera de ${PARTIDAS_ESPERA}s sem navegador nem renovador"
    dormir "$PARTIDAS_ESPERA"
    _recentes=
    _agora=$(date +%s)
  fi
  { [ -n "$_recentes" ] && printf '%s\n' "$_recentes"; echo "$_agora"; } >"$_arq.tmp" && mv "$_arq.tmp" "$_arq"
  return 0
}

# ---------------------------------------------------------------------------------------
# Tela virtual

x_socket() {
  echo "$X_UNIX_DIR/X$1"
}

x_lock() {
  echo "$X_LOCK_DIR/.X$1-lock"
}

# Alguém atende no socket unix. Só a existência do arquivo não prova nada.
x_responde() {
  if [ -n "${SIAA_X_SONDA:-}" ]; then
    "$SIAA_X_SONDA" "$1"
    return $?
  fi
  [ -S "$1" ] || return 1
  python -c "import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(2); s.connect(sys.argv[1])" "$1" >/dev/null 2>&1
}

# preparar_tela N: 0 se pode iniciar o Xvfb; 1 (com diagnóstico) se há dono ativo.
# Remove só a trava e o socket exatos daquela tela, e só com prova de que estão órfãos.
preparar_tela() {
  _l=$(x_lock "$1")
  _s=$(x_socket "$1")
  _p=
  if [ -e "$_l" ]; then
    _p=$(tr -d ' \n\r' 2>/dev/null <"$_l")
    if processo_e "$_p" Xvfb; then
      echo "recusa: a tela :$1 ja tem Xvfb ativo (pid $_p); nada foi removido"
      return 1
    fi
  fi
  # Primeiro decide sobre o socket; só depois remove qualquer coisa.
  if [ -e "$_s" ] && x_responde "$_s"; then
    echo "recusa: o socket $_s responde sem Xvfb conhecido; nada foi removido"
    return 1
  fi
  if [ -e "$_l" ]; then
    echo "tela :$1: trava $_l obsoleta (pid ${_p:-?} nao e um Xvfb vivo); removendo so ela"
    rm -f "$_l"
  fi
  if [ -e "$_s" ]; then
    echo "tela :$1: socket $_s obsoleto (ninguem atende); removendo so ele"
    rm -f "$_s"
  fi
  return 0
}

# aguardar_xvfb N PID LOG [TENTATIVAS]: pronto = PID vivo, trava com o PID e socket atendendo.
aguardar_xvfb() {
  _t=0
  _max=${4:-50}
  while [ "$_t" -lt "$_max" ]; do
    if ! pid_vivo "$2"; then
      echo "falha: o Xvfb (pid $2) encerrou antes de ficar pronto"
      tail -n 5 "$3" 2>/dev/null
      return 1
    fi
    _p=$(tr -d ' \n\r' 2>/dev/null <"$(x_lock "$1")")
    if [ "$_p" = "$2" ] && x_responde "$(x_socket "$1")"; then
      return 0
    fi
    _t=$((_t + 1))
    dormir 0.2
  done
  echo "falha: o Xvfb (pid $2) segue vivo, mas sem trava propria e socket atendendo apos $_max leituras"
  return 1
}

# ---------------------------------------------------------------------------------------
# Perfil do Chromium

limpar_singleton() {
  rm -f "$1/SingletonLock" "$1/SingletonCookie" "$1/SingletonSocket"
}

# O que o último Chromium iniciado por este executor registrou ("host-pid").
dono_registrado() {
  [ -r "$ESTADO/dono_perfil" ] && [ "$(cat "$ESTADO/dono_perfil" 2>/dev/null)" = "$1" ]
}

# perfil_livre PERFIL: 0 se o perfil está livre (limpando só travas comprovadamente antigas);
# 1 com diagnóstico caso contrário. Nunca remove uma trava só porque o hostname difere.
perfil_livre() {
  _lk="$1/SingletonLock"
  if [ ! -e "$_lk" ] && [ ! -L "$_lk" ]; then
    return 0
  fi
  _alvo=$(readlink "$_lk" 2>/dev/null)
  _host=${_alvo%-*}
  _pid=${_alvo##*-}
  if [ -z "$_alvo" ] || [ "$_host" = "$_alvo" ] || ! so_digitos "$_pid"; then
    echo "recusa: SingletonLock em $1 nao e um link host-pid legivel (${_alvo:-vazio}); nada foi removido"
    return 1
  fi
  if [ "$_host" = "$(meu_host)" ]; then
    if processo_e "$_pid" chrome; then
      echo "recusa: o perfil $1 esta em uso pelo Chromium pid $_pid deste conteiner"
      return 1
    fi
    echo "perfil: SingletonLock $_alvo e deste conteiner e o pid $_pid nao e um Chromium vivo; removendo so os Singleton*"
    limpar_singleton "$1"
    return 0
  fi
  # Outro hostname: não dá para ver o processo. Só com prova: este processo segura o flock do
  # executor (nenhum outro supervisor do serviço está ativo) e a trava é a registrada por um
  # Chromium iniciado por este executor.
  if tenho_trava_executor && dono_registrado "$_alvo"; then
    echo "perfil: SingletonLock $_alvo e de um conteiner anterior deste executor (registro em dono_perfil) e o flock do executor e meu; removendo so os Singleton*"
    limpar_singleton "$1"
    return 0
  fi
  echo "recusa: SingletonLock $_alvo aponta para outro host ($(meu_host)) e nao ha prova de que o dono terminou (flock do executor e registro em dono_perfil); nada foi removido. Confirme que nenhum outro conteiner usa $1 e remova so SingletonLock, SingletonCookie e SingletonSocket manualmente"
  return 1
}

cdp_responde() {
  python -c "import json,sys,urllib.request; j=json.load(urllib.request.urlopen('http://127.0.0.1:${CDP_PORT}/json/version', timeout=2)); sys.exit(0 if j.get('webSocketDebuggerUrl') else 1)" >/dev/null 2>&1
}

# O Chromium usa o display esperado (quando o ambiente do processo é legível).
chrome_no_display() {
  [ -r "/proc/$1/environ" ] || return 0
  tr '\0' '\n' 2>/dev/null <"/proc/$1/environ" | grep -qx "DISPLAY=$2"
}

# ---------------------------------------------------------------------------------------
# Encerramento

# parar_processo PID SEGUNDOS NOME: SIGTERM, espera, SIGKILL. 0 = saiu com SIGTERM; 1 = foi preciso SIGKILL.
parar_processo() {
  _pid=$1
  _grace=$2
  _nome=$3
  pid_vivo "$_pid" || return 0
  kill -TERM "$_pid" 2>/dev/null || true
  _i=0
  _max=$((_grace * 4))
  while [ "$_i" -lt "$_max" ]; do
    if ! pid_vivo "$_pid"; then
      wait "$_pid" 2>/dev/null || true
      echo "$_nome (pid $_pid) encerrou com SIGTERM"
      return 0
    fi
    _i=$((_i + 1))
    sleep 0.25
  done
  echo "$_nome (pid $_pid) ignorou SIGTERM por ${_grace}s; enviando SIGKILL"
  kill -KILL "$_pid" 2>/dev/null || true
  # O SIGKILL é assíncrono, e quem não é filho deste shell (o Chromium é filho de
  # abrir_chrome.sh) só some depois de colhido pelo init: espera até 2 s para poder afirmar
  # "morreu" antes de mexer em travas.
  _k=0
  while [ "$_k" -lt $((KILL_ESPERA * 4)) ] && pid_vivo "$_pid"; do
    _k=$((_k + 1))
    sleep 0.25
  done
  # Só colhe se já morreu: um filho em estado D faria o wait bloquear além do stop_grace_period.
  pid_vivo "$_pid" || wait "$_pid" 2>/dev/null || true
  return 1
}
