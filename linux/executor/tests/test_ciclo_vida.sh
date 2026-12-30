#!/bin/sh
# Testes de ciclo de vida de sessao_virtual.sh / abrir_chrome.sh / lib_sessao.sh com processos
# simulados (Xvfb e chrome falsos, scripts que dormem e leem o ambiente). Não usa navegador, X
# nem rede além de um servidor HTTP local de `python -m http.server` que imita o CDP.
#
# Uso: sh test_ciclo_vida.sh [nome_do_teste ...]     (sem argumentos, roda todos)
# Saída: uma linha PASS/FAIL por teste e um resumo; código != 0 se algum falhar.
# Requer: sh, python, sed, tr, readlink, hostname (nada de flock, Xvfb ou Chromium reais).

# No Windows (Git Bash/MSYS) um link simbólico pendente, como o SingletonLock do Chromium, só
# existe com winsymlinks:lnk. Em Linux isso não faz nada.
case $(uname -s) in
  MSYS* | MINGW* | CYGWIN*) MSYS=winsymlinks:lnk; export MSYS ;;
esac

AQUI=$(cd "$(dirname "$0")" && pwd)
EXEC=$(cd "$AQUI/.." && pwd)
RAIZ_TMP=$(mktemp -d 2>/dev/null || mktemp -d -t ciclovida)
FALHAS=0
TOTAL=0
PULADOS=0
PORTA_BASE=${PORTA_BASE:-39200}

# Mata o que os testes deixaram para trás (servidor HTTP falso, processos "alheios"): só os PIDs
# que eles mesmos registraram.
matar_sobras() {
  for f in "$RAIZ_TMP"/*/cdp/server.pid "$RAIZ_TMP"/*/pids_extra; do
    [ -r "$f" ] || continue
    for p in $(cat "$f" 2>/dev/null); do kill -KILL "$p" 2>/dev/null; done
    rm -f "$f"
  done
}
limpeza_final() {
  matar_sobras
  rm -rf "$RAIZ_TMP"
}
trap limpeza_final EXIT

# ------------------------------------------------------------------ fakes
criar_fakes() { # DIR
  mkdir -p "$1/bin"
  cat >"$1/bin/Xvfb" <<'EOF'
#!/bin/sh
n=${1#:}
modo=${FAKE_XVFB:-normal}
lock="$SIAA_X_LOCK_DIR/.X$n-lock"
sock="$SIAA_X11_UNIX_DIR/X$n"
if [ "$modo" = morre ]; then
  echo "Server is already active for display $n" >&2
  exit 1
fi
if [ -n "${FAKE_FD_ARQUIVO:-}" ]; then
  if ( : >&7 ) 2>/dev/null; then echo aberto >"$FAKE_FD_ARQUIVO.xvfb"; else echo fechado >"$FAKE_FD_ARQUIVO.xvfb"; fi
fi
printf '%10d\n' $$ >"$lock"
[ "$modo" = nao_pronto ] || echo $$ >"$sock"
if [ "$modo" = ignora_term ]; then trap '' TERM; else trap 'rm -f "$lock" "$sock"; exit 0' TERM; fi
n=0
while :; do
  sleep 1 &
  wait $! 2>/dev/null
  n=$((n + 1))
  if [ "$modo" = morre_depois ] && [ "$n" -ge 3 ]; then exit 1; fi
done
EOF
  cat >"$1/bin/chrome" <<'EOF'
#!/bin/sh
modo=${FAKE_CHROME:-normal}
for a in "$@"; do
  case $a in
    --user-data-dir=*) perfil=${a#*=} ;;
    --remote-debugging-port=*) porta=${a#*=} ;;
  esac
done
host=${SIAA_HOSTNAME:-$(hostname)}
if [ "$modo" = morre ]; then
  echo "The profile appears to be in use by another Chromium process" >&2
  exit 1
fi
if [ -n "${FAKE_FD_ARQUIVO:-}" ]; then
  if ( : >&7 ) 2>/dev/null; then echo aberto >"$FAKE_FD_ARQUIVO.chrome"; else echo fechado >"$FAKE_FD_ARQUIVO.chrome"; fi
fi
ln -s "$host-$$" "$perfil/SingletonLock"
ln -s cookie "$perfil/SingletonCookie"
ln -s socket "$perfil/SingletonSocket"
srv=
if [ "$modo" != sem_cdp ]; then
  mkdir -p "$FAKE_CDP_DIR/json"
  echo "{\"Browser\":\"fake\",\"webSocketDebuggerUrl\":\"ws://127.0.0.1:$porta/x\"}" >"$FAKE_CDP_DIR/json/version"
  python -m http.server "$porta" --bind 127.0.0.1 --directory "$FAKE_CDP_DIR" >/dev/null 2>&1 &
  srv=$!
  echo "$srv" >"$FAKE_CDP_DIR/server.pid"
fi
sai() {
  [ -n "$srv" ] && kill "$srv" 2>/dev/null
  # deixa_singleton imita o Chromium real, que sai com SIGTERM sem remover os Singleton*.
  [ "$modo" = deixa_singleton ] || rm -f "$perfil/SingletonLock" "$perfil/SingletonCookie" "$perfil/SingletonSocket"
  exit 0
}
if [ "$modo" = ignora_term ]; then trap '' TERM; else trap sai TERM; fi
n=0
while :; do
  sleep 1 &
  wait $! 2>/dev/null
  n=$((n + 1))
  if [ "$modo" = morre_depois ] && [ "$n" -ge 3 ]; then
    [ -n "$srv" ] && kill "$srv" 2>/dev/null
    exit 1
  fi
done
EOF
  cat >"$1/bin/x11vnc" <<'EOF'
#!/bin/sh
trap 'exit 0' TERM
while :; do sleep 1 & wait $! 2>/dev/null; done
EOF
  cat >"$1/bin/xsonda" <<'EOF'
#!/bin/sh
# "Atende" se o arquivo de socket de mentira traz o pid de um processo vivo.
[ -s "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null
EOF
  cat >"$1/bin/dorminhoco" <<'EOF'
#!/bin/sh
# Processo vivo qualquer, que não é Xvfb nem Chromium.
while :; do sleep 1; done
EOF
  chmod +x "$1/bin/"*
}

novo_ambiente() { # define T, PORTA e exporta o ambiente dos scripts
  T=$(mktemp -d "$RAIZ_TMP/t.XXXXXX")
  mkdir -p "$T/estado" "$T/perfil" "$T/seg" "$T/x11" "$T/xlock" "$T/cdp"
  criar_fakes "$T"
  PORTA=$((PORTA_BASE + TOTAL))   # cada teste roda em subshell: a porta sai do contador do pai
  export SIAA_STATE_DIR="$T/estado" SIAA_PROFILE_DIR="$T/perfil" SIAA_SECRET_DIR="$T/seg"
  export SIAA_X11_UNIX_DIR="$T/x11" SIAA_X_LOCK_DIR="$T/xlock" SIAA_X_SONDA="$T/bin/xsonda"
  export SIAA_CHROME_BIN="$T/bin/chrome" SIAA_CDP_PORT="$PORTA" SIAA_HOSTNAME="host-teste"
  export SIAA_CHROME_GRACE=2 SIAA_AUX_GRACE=1 SIAA_XVFB_GRACE=1 SIAA_XVFB_TENTATIVAS=15
  export DISPLAY=":99" FAKE_CDP_DIR="$T/cdp" PATH="$T/bin:$PATH"
  export SIAA_TESTE=1
  unset FAKE_XVFB FAKE_CHROME FAKE_FD_ARQUIVO SIAA_LOCK_FD
}

# ------------------------------------------------------------------ utilidades
esperar_ate() { # SEGUNDOS cmd...
  _s=$1
  shift
  _n=0
  while [ "$_n" -lt $((_s * 5)) ]; do
    "$@" && return 0
    _n=$((_n + 1))
    sleep 0.2
  done
  return 1
}
tem_texto() { grep -q "$1" "$2" 2>/dev/null; }
vivo() { kill -0 "$1" 2>/dev/null; }
morto() { ! vivo "$1"; }
pid_de() { sed -n "s/^$1=//p" "$T/estado/executor.pids" 2>/dev/null; }

iniciar_supervisor() { # inicia sessao_virtual.sh em segundo plano; define SUP
  # SUP_X=1 liga o rastreio (sh -x) do supervisor ao depurar um teste.
  sh ${SUP_X:+-x} "$EXEC/sessao_virtual.sh" >"$T/sup.log" 2>&1 &
  SUP=$!
}
esperar_saida() { # SEGUNDOS: espera SUP terminar; define RC
  esperar_ate "$1" morto "$SUP" || return 1
  wait "$SUP" 2>/dev/null
  RC=$?
  return 0
}
pronto() { tem_texto "chrome=pronto" "$T/sup.log"; }

# ------------------------------------------------------------------ verificação
falha_msg=
exigir() { # DESCRIÇÃO cmd...
  _d=$1
  shift
  if ! "$@"; then
    falha_msg="$falha_msg
    - $_d"
  fi
}
exigir_nao() { # DESCRIÇÃO cmd...
  _d=$1
  shift
  if "$@"; then
    falha_msg="$falha_msg
    - $_d"
  fi
}
pular() { # MOTIVO (dentro de um teste): registra SKIP, nunca PASS
  PULA="$1"
}
rodar() { # NOME
  TOTAL=$((TOTAL + 1))
  (
    falha_msg=
    PULA=
    "$1"
    if [ -n "$PULA" ]; then
      printf 'SKIP %s (%s)\n' "$1" "$PULA"
      exit 2
    fi
    if [ -n "$falha_msg" ]; then
      printf 'FAIL %s%s\n' "$1" "$falha_msg"
      [ -r "$T/sup.log" ] && sed 's/^/      | /' "$T/sup.log" | tail -n "${LOG_LINHAS:-25}"
      exit 1
    fi
    printf 'PASS %s\n' "$1"
  )
  _rc=$?
  if [ "$_rc" -eq 2 ]; then PULADOS=$((PULADOS + 1)); elif [ "$_rc" -ne 0 ]; then FALHAS=$((FALHAS + 1)); fi
  matar_sobras 2>/dev/null
}

# ------------------------------------------------------------------ testes
t_inicio_normal_e_encerramento_ordenado() {
  novo_ambiente
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "supervisor pronto (chrome=pronto)" pronto
  exigir "xvfb=pronto pid=" tem_texto "xvfb=pronto pid=" "$T/sup.log"
  exigir "inspecao=sem_vnc" tem_texto "inspecao=sem_vnc" "$T/sup.log"
  XP=$(pid_de xvfb)
  CP=$(pid_de chrome)
  exigir "executor.pids tem o Xvfb" test -n "$XP"
  exigir "executor.pids tem o Chromium" test -n "$CP"
  exigir "chrome.pid igual ao registrado" test "$(cat "$T/estado/chrome.pid" 2>/dev/null)" = "$CP"
  exigir "dono_perfil = host-pid do Chromium" test "$(cat "$T/estado/dono_perfil" 2>/dev/null)" = "host-teste-$CP"
  exigir "SingletonLock aponta para o mesmo dono" test "$(readlink "$T/perfil/SingletonLock")" = "host-teste-$CP"
  exigir "Xvfb vivo" vivo "$XP"
  exigir "Chromium vivo" vivo "$CP"
  kill -TERM "$SUP"
  exigir "supervisor encerra em ate 8 s" esperar_saida 8
  exigir "codigo 143 (SIGTERM)" test "${RC:-x}" = 143
  exigir "Chromium encerrado" morto "$CP"
  exigir "Xvfb encerrado" morto "$XP"
  exigir "Chromium saiu com SIGTERM" tem_texto "Chromium (pid $CP) encerrou com SIGTERM" "$T/sup.log"
  exigir "Chromium antes do Xvfb" test "$(grep -n 'Chromium (pid' "$T/sup.log" | head -1 | cut -d: -f1)" -lt "$(grep -n 'Xvfb (pid' "$T/sup.log" | head -1 | cut -d: -f1)"
  exigir_nao "Singleton* removidos pelo proprio Chromium" test -e "$T/perfil/SingletonLock"
  exigir_nao "trava X removida" test -e "$T/xlock/.X99-lock"
  exigir_nao "socket X removido" test -e "$T/x11/X99"
  exigir_nao "executor.pids removido" test -e "$T/estado/executor.pids"
  exigir_nao "chrome.pid removido" test -e "$T/estado/chrome.pid"
}

t_prontidao_falsa_xvfb_recusa_e_nao_abre_navegador() {
  novo_ambiente
  # Sobras de um boot anterior: trava de um pid morto e um "socket" que ninguem atende.
  sleep 0.1 &
  morto_pid=$!
  wait "$morto_pid"
  printf '%10d\n' "$morto_pid" >"$T/xlock/.X99-lock"
  echo "$morto_pid" >"$T/x11/X99"
  FAKE_XVFB=morre
  export FAKE_XVFB
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "diz que o Xvfb encerrou antes de ficar pronto" tem_texto "encerrou antes de ficar pronto" "$T/sup.log"
  exigir "diz tela virtual ausente" tem_texto "tela virtual ausente" "$T/sup.log"
  exigir_nao "nao anuncia xvfb=pronto" tem_texto "xvfb=pronto" "$T/sup.log"
  exigir_nao "nao tenta abrir o navegador" test -e "$T/estado/chrome.pid"
}

t_xvfb_vivo_sem_trava_propria_nao_e_pronto() {
  novo_ambiente
  export FAKE_XVFB=nao_pronto
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "recusa por falta de trava propria/socket" tem_texto "sem trava propria e socket atendendo" "$T/sup.log"
  exigir_nao "nao abre navegador" test -e "$T/estado/chrome.pid"
  exigir_nao "Xvfb de teste nao fica para tras (trava removida)" test -e "$T/xlock/.X99-lock"
}

t_xvfb_morre_no_meio_derruba_o_executor() {
  novo_ambiente
  export FAKE_XVFB=morre_depois
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  CP=$(pid_de chrome)
  exigir "pid do Chromium conhecido" test -n "$CP"
  exigir "terminou por falha do Xvfb" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "registra a falha do Xvfb" tem_texto "o Xvfb encerrou" "$T/sup.log"
  exigir "Chromium encerrado junto" morto "$CP"
}

t_chrome_morre_na_abertura() {
  novo_ambiente
  export FAKE_CHROME=morre
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 20
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "diz que o Chromium encerrou antes do CDP" tem_texto "encerrou antes do CDP responder" "$T/sup.log"
  exigir "diz navegador nao iniciou" tem_texto "navegador nao iniciou" "$T/sup.log"
  exigir_nao "Xvfb nao fica para tras (trava removida)" test -e "$T/xlock/.X99-lock"
}

t_chrome_morre_depois_derruba_o_executor() {
  novo_ambiente
  export FAKE_CHROME=morre_depois
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  XP=$(pid_de xvfb)
  exigir "pid do Xvfb conhecido" test -n "$XP"
  exigir "terminou" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "registra navegador encerrou" tem_texto "navegador encerrou" "$T/sup.log"
  exigir "Xvfb encerrado junto" morto "$XP"
}

t_chrome_ignora_sigterm_recebe_sigkill_e_perfil_e_limpo() {
  novo_ambiente
  export FAKE_CHROME=ignora_term
  iniciar_supervisor
  esperar_ate 30 pronto
  CP=$(pid_de chrome)
  kill -TERM "$SUP"
  exigir "terminou" esperar_saida 15
  exigir "Chromium morto" morto "$CP"
  exigir "registra SIGKILL" tem_texto "ignorou SIGTERM" "$T/sup.log"
  exigir "limpa os Singleton* do Chromium que ele mesmo matou" tem_texto "limpando os Singleton*" "$T/sup.log"
  exigir_nao "SingletonLock removido" test -L "$T/perfil/SingletonLock"
  exigir_nao "SingletonCookie removido" test -L "$T/perfil/SingletonCookie"
  exigir_nao "SingletonSocket removido" test -L "$T/perfil/SingletonSocket"
}

t_singleton_deixado_pelo_chromium_apos_sigterm_e_limpo_pelo_supervisor() {
  novo_ambiente
  export FAKE_CHROME=deixa_singleton
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  CP=$(pid_de chrome)
  exigir "SingletonLock do Chromium presente" test "$(readlink "$T/perfil/SingletonLock")" = "host-teste-$CP"
  kill -TERM "$SUP"
  exigir "terminou" esperar_saida 15
  exigir "Chromium encerrou com SIGTERM (sem SIGKILL)" tem_texto "Chromium (pid $CP) encerrou com SIGTERM" "$T/sup.log"
  exigir "supervisor limpou os Singleton* do Chromium que ja morreu" tem_texto "limpando os Singleton*" "$T/sup.log"
  exigir_nao "SingletonLock removido" test -L "$T/perfil/SingletonLock"
  exigir_nao "SingletonCookie removido" test -L "$T/perfil/SingletonCookie"
  exigir_nao "SingletonSocket removido" test -L "$T/perfil/SingletonSocket"
}

t_singleton_de_outro_pid_nao_e_limpo_no_encerramento() {
  # No encerramento o supervisor só limpa a trava cujo host-pid é o do SEU Chromium.
  novo_ambiente
  export FAKE_CHROME=deixa_singleton
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  rm -f "$T/perfil/SingletonLock"
  ln -s "host-teste-999999" "$T/perfil/SingletonLock"   # outro dono assumiu a trava
  kill -TERM "$SUP"
  exigir "terminou" esperar_saida 15
  exigir "trava alheia intacta" test "$(readlink "$T/perfil/SingletonLock")" = "host-teste-999999"
  exigir_nao "nao anuncia limpeza" tem_texto "limpando os Singleton*" "$T/sup.log"
}

t_sigterm_durante_a_abertura_do_navegador() {
  novo_ambiente
  export FAKE_CHROME=sem_cdp
  iniciar_supervisor
  esperar_ate 15 test -s "$T/estado/chrome.pid"
  CP=$(cat "$T/estado/chrome.pid" 2>/dev/null)
  exigir "Chromium ja iniciado e registrado" test -n "$CP"
  kill -TERM "$SUP"
  exigir "supervisor sai em ate 10 s mesmo sem CDP" esperar_saida 10
  exigir "codigo 143" test "${RC:-x}" = 143
  exigir "Chromium encerrado" morto "$CP"
}

t_trava_x_ativa_nao_e_removida() {
  novo_ambiente
  sh "$T/bin/Xvfb" :99 >/dev/null 2>&1 &
  VIVO_X=$!
  echo "$VIVO_X" >"$T/pids_extra"
  esperar_ate 5 test -e "$T/xlock/.X99-lock"
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 10
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "recusa citando Xvfb ativo" tem_texto "ja tem Xvfb ativo" "$T/sup.log"
  exigir "Xvfb alheio continua vivo" vivo "$VIVO_X"
  exigir "trava X intacta" test -e "$T/xlock/.X99-lock"
  kill -TERM "$VIVO_X" 2>/dev/null
}

t_trava_x_antiga_e_removida_mesmo_com_pid_reaproveitado() {
  novo_ambiente
  sh "$T/bin/dorminhoco" &
  OUTRO=$!
  echo "$OUTRO" >"$T/pids_extra"
  printf '%10d\n' "$OUTRO" >"$T/xlock/.X99-lock"   # pid vivo, mas nao e Xvfb
  : >"$T/x11/X99"
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "inicia normalmente" pronto
  exigir "removeu a trava obsoleta" tem_texto "obsoleta" "$T/sup.log"
  exigir "removeu o socket obsoleto" tem_texto "socket" "$T/sup.log"
  exigir "nao matou o processo que reaproveitou o pid" vivo "$OUTRO"
  kill -TERM "$SUP"
  esperar_saida 10
}

t_perfil_em_uso_por_chromium_vivo_do_mesmo_host_recusa() {
  novo_ambiente
  mkdir -p "$T/bin2"
  cp "$T/bin/dorminhoco" "$T/bin2/chrome"   # processo vivo cujo comando contem "chrome"
  sh "$T/bin2/chrome" &
  CH=$!
  echo "$CH" >"$T/pids_extra"
  ln -s "host-teste-$CH" "$T/perfil/SingletonLock"
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "recusa citando o Chromium em uso" tem_texto "esta em uso pelo Chromium pid $CH" "$T/sup.log"
  exigir "Chromium alheio vivo" vivo "$CH"
  exigir "SingletonLock intacto" test -L "$T/perfil/SingletonLock"
}

t_perfil_antigo_do_mesmo_host_e_limpo_e_inicia() {
  novo_ambiente
  sh "$T/bin/dorminhoco" &
  OUTRO=$!
  echo "$OUTRO" >"$T/pids_extra"
  ln -s "host-teste-$OUTRO" "$T/perfil/SingletonLock"   # pid vivo, mas nao e Chromium
  ln -s cookie "$T/perfil/SingletonCookie"
  ln -s socket "$T/perfil/SingletonSocket"
  echo "preservar" >"$T/perfil/Preferences"
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "inicia" pronto
  exigir "limpou os Singleton* deste conteiner" tem_texto "removendo so os Singleton" "$T/sup.log"
  exigir "dados do perfil intactos" test "$(cat "$T/perfil/Preferences")" = preservar
  exigir "processo alheio continua vivo" vivo "$OUTRO"
  kill -TERM "$SUP"
  esperar_saida 10
}

t_perfil_de_outro_host_sem_prova_recusa() {
  novo_ambiente
  ln -s "outrohost-77" "$T/perfil/SingletonLock"
  ln -s cookie "$T/perfil/SingletonCookie"
  ln -s socket "$T/perfil/SingletonSocket"
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "diagnostico claro" tem_texto "nao ha prova de que o dono terminou" "$T/sup.log"
  exigir "SingletonLock intacto" test "$(readlink "$T/perfil/SingletonLock")" = "outrohost-77"
  exigir "SingletonCookie intacto" test -L "$T/perfil/SingletonCookie"
  exigir "SingletonSocket intacto" test -L "$T/perfil/SingletonSocket"
  exigir_nao "nao abriu navegador" test -e "$T/estado/chrome.pid"
}

t_perfil_de_outro_host_so_com_prova_completa() {
  novo_ambiente
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  ln -s "outrohost-77" "$T/perfil/SingletonLock"
  ln -s cookie "$T/perfil/SingletonCookie"
  ln -s socket "$T/perfil/SingletonSocket"
  tenho_trava_executor() { return 0; }
  # Sem registro do dono: recusa.
  perfil_livre "$T/perfil" >/dev/null
  exigir "sem dono_perfil: recusa" test "$?" -eq 1
  exigir "sem dono_perfil: link intacto" test -L "$T/perfil/SingletonLock"
  # Registro de outro dono: recusa.
  echo "outrohost-99" >"$T/estado/dono_perfil"
  perfil_livre "$T/perfil" >/dev/null
  exigir "registro divergente: recusa" test "$?" -eq 1
  # Registro igual, mas sem o flock do executor: recusa.
  echo "outrohost-77" >"$T/estado/dono_perfil"
  tenho_trava_executor() { return 1; }
  perfil_livre "$T/perfil" >/dev/null
  exigir "sem flock do executor: recusa" test "$?" -eq 1
  exigir "sem flock: link intacto" test -L "$T/perfil/SingletonLock"
  # Registro igual e flock do executor: libera, removendo so os tres nomes.
  tenho_trava_executor() { return 0; }
  echo "preservar" >"$T/perfil/Cookies"
  perfil_livre "$T/perfil" >/dev/null
  exigir "prova completa: libera" test "$?" -eq 0
  exigir_nao "SingletonLock removido" test -L "$T/perfil/SingletonLock"
  exigir_nao "SingletonCookie removido" test -L "$T/perfil/SingletonCookie"
  exigir "dados do perfil intactos" test "$(cat "$T/perfil/Cookies")" = preservar
}

t_singleton_ilegivel_recusa() {
  novo_ambiente
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  ln -s "semhifen" "$T/perfil/SingletonLock"
  perfil_livre "$T/perfil" >/dev/null
  exigir "link sem host-pid: recusa" test "$?" -eq 1
  exigir "link intacto" test -L "$T/perfil/SingletonLock"
}

t_cdp_ja_ativo_exclusivo_recusa_e_avulso_aceita() {
  novo_ambiente
  mkdir -p "$T/cdp/json"
  echo "{\"webSocketDebuggerUrl\":\"ws://x\"}" >"$T/cdp/json/version"
  python -m http.server "$PORTA" --bind 127.0.0.1 --directory "$T/cdp" >/dev/null 2>&1 &
  echo "$!" >"$T/pids_extra"
  esperar_ate 10 sh -c "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORTA/json/version', timeout=1)\" >/dev/null 2>&1"
  sh "$EXEC/abrir_chrome.sh" --exclusivo >"$T/ex.log" 2>&1
  exigir "exclusivo: codigo 1" test "$?" -eq 1
  exigir "exclusivo: sem dono conhecido" tem_texto "sem dono conhecido" "$T/ex.log"
  exigir_nao "exclusivo: nao iniciou nada" test -e "$T/estado/chrome.pid"
  sh "$EXEC/abrir_chrome.sh" >"$T/av.log" 2>&1
  exigir "avulso: codigo 0 (comportamento anterior)" test "$?" -eq 0
  exigir "avulso: navegador ja ativo" tem_texto "navegador ja ativo" "$T/av.log"
  cp "$T/ex.log" "$T/sup.log"
}

t_chrome_pid_antigo_nunca_e_lido() {
  novo_ambiente
  sh "$T/bin/dorminhoco" &
  OUTRO=$!
  echo "$OUTRO" >"$T/pids_extra"
  echo "$OUTRO" >"$T/estado/chrome.pid"        # sobra de um boot anterior
  echo "host-teste-$OUTRO" >"$T/estado/dono_perfil"
  export FAKE_CHROME=morre
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 20
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "processo do pid antigo NAO foi encerrado" vivo "$OUTRO"
  exigir "chrome.pid antigo nao foi reutilizado" test "$(cat "$T/estado/chrome.pid" 2>/dev/null)" != "$OUTRO"
}

t_filhos_nao_herdam_o_fd_do_flock() {
  novo_ambiente
  : >"$T/estado/executor.lock"
  export FAKE_FD_ARQUIVO="$T/fd"
  exec 7>"$T/estado/executor.lock"
  SIAA_LOCK_FD=7
  export SIAA_LOCK_FD
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "inicia" pronto
  exigir "Xvfb nao herdou o fd" test "$(cat "$T/fd.xvfb" 2>/dev/null)" = fechado
  exigir "Chromium nao herdou o fd" test "$(cat "$T/fd.chrome" 2>/dev/null)" = fechado
  kill -TERM "$SUP"
  esperar_saida 10
  exec 7>&-
}

t_fd_sem_variavel_e_herdado_como_antes() {
  # Controle do teste anterior: sem SIAA_LOCK_FD nada é fechado, então o fake enxerga o fd 7.
  novo_ambiente
  export FAKE_FD_ARQUIVO="$T/fd"
  exec 7>"$T/estado/executor.lock"
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "Xvfb herdou o fd (sem a variavel)" test "$(cat "$T/fd.xvfb" 2>/dev/null)" = aberto
  kill -TERM "$SUP"
  esperar_saida 10
  exec 7>&-
}

t_pid_vivo_ignora_zumbi() {
  novo_ambiente
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  sh -c 'exit 0' &
  Z=$!
  sleep 0.5
  exigir_nao "filho terminado e nao colhido nao conta como vivo" pid_vivo "$Z"
  wait "$Z" 2>/dev/null
  exigir "processo vivo conta" pid_vivo "$$"
  exigir_nao "texto nao numerico nao conta" pid_vivo "abc"
}

t_compose_tem_folga_sobre_o_orcamento_de_encerramento() {
  novo_ambiente
  unset SIAA_CHROME_GRACE SIAA_AUX_GRACE SIAA_XVFB_GRACE
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  seg=$(tr -d '\r' <"$EXEC/compose.yml" | sed -n 's/^ *stop_grace_period: *\([0-9]*\)s *$/\1/p')
  exigir "compose define stop_grace_period em segundos" test -n "$seg"
  exigir "folga de pelo menos 5 s sobre o orcamento ($GRACE_TOTAL s)" test "${seg:-0}" -ge $((GRACE_TOTAL + 5))
  exigir "orcamento padrao do Chromium e 12 s" test "$CHROME_GRACE" -eq 12
}

t_xvfb_ignora_sigterm_recebe_sigkill_e_trava_x_e_removida_pelo_supervisor() {
  novo_ambiente
  export FAKE_XVFB=ignora_term
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  XP=$(pid_de xvfb)
  exigir "pid do Xvfb conhecido" test -n "$XP"
  kill -TERM "$SUP"
  exigir "terminou" esperar_saida 15
  exigir "Xvfb morto" morto "$XP"
  exigir "registra SIGKILL do Xvfb" tem_texto "Xvfb (pid $XP) ignorou SIGTERM" "$T/sup.log"
  exigir_nao "trava X removida pelo supervisor (o Xvfb falso nao a removeu)" test -e "$T/xlock/.X99-lock"
  exigir_nao "socket X removido pelo supervisor" test -e "$T/x11/X99"
}

# SIGINT não é testável aqui: um processo iniciado com `&` num shell sem controle de jobs nasce
# ignorando SIGINT e o shell não consegue reativá-lo. O docker stop usa SIGTERM.
t_segundo_sigterm_nao_interrompe_o_encerramento() {
  novo_ambiente
  export FAKE_CHROME=ignora_term
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  XP=$(pid_de xvfb)
  CP=$(pid_de chrome)
  kill -TERM "$SUP"
  sleep 0.6
  kill -TERM "$SUP" 2>/dev/null
  exigir "terminou" esperar_saida 15
  exigir "codigo 143" test "${RC:-x}" = 143
  exigir "Chromium morto (SIGKILL apos o prazo, mesmo com o 2o SIGTERM)" morto "$CP"
  exigir "Xvfb tambem encerrado" morto "$XP"
  exigir "encerramento so uma vez" test "$(grep -c 'encerrando o executor' "$T/sup.log")" -eq 1
}

t_socket_que_responde_sem_xvfb_recusa_sem_remover_nada() {
  novo_ambiente
  sh "$T/bin/dorminhoco" &
  OUTRO=$!
  echo "$OUTRO" >"$T/pids_extra"
  echo "$OUTRO" >"$T/x11/X99"                  # "socket" atendido por um processo vivo
  printf '%10d\n' 999999 >"$T/xlock/.X99-lock"   # trava de um pid inexistente
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 10
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "recusa citando o socket" tem_texto "responde sem Xvfb conhecido" "$T/sup.log"
  exigir "socket intacto" test -e "$T/x11/X99"
  exigir "trava intacta (a decisao vem antes da remocao)" test -e "$T/xlock/.X99-lock"
}

t_inspecao_vnc_fd_ordem_e_aviso() {
  novo_ambiente
  : >"$T/estado/executor.lock"
  : >"$T/seg/vnc.pass"
  cat >"$T/bin/x11vnc" <<'EOF'
#!/bin/sh
if ( : >&7 ) 2>/dev/null; then echo aberto >"$FAKE_FD_ARQUIVO.vnc"; else echo fechado >"$FAKE_FD_ARQUIVO.vnc"; fi
trap 'exit 0' TERM
while :; do sleep 1 & wait $! 2>/dev/null; done
EOF
  export FAKE_FD_ARQUIVO="$T/fd"
  exec 7>"$T/estado/executor.lock"
  SIAA_LOCK_FD=7
  export SIAA_LOCK_FD
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  # Com ou sem /usr/share/novnc (na imagem Debian ele existe e o websockify real sobe).
  exigir "inspecao com VNC anunciada" grep -qE "inspecao=(vnc_sem_novnc|novnc_somente_visualizacao)" "$T/sup.log"
  VP=$(pid_de x11vnc)
  exigir "pid do x11vnc registrado" test -n "$VP"
  exigir "x11vnc nao herdou o fd da trava" test "$(cat "$T/fd.vnc" 2>/dev/null)" = fechado
  kill -KILL "$VP"
  esperar_ate 5 tem_texto "aviso: a inspecao" "$T/sup.log"
  exigir "avisa que a inspecao caiu" tem_texto "aviso: a inspecao" "$T/sup.log"
  exigir "executor segue vivo sem a inspecao" vivo "$SUP"
  kill -TERM "$SUP"
  exigir "terminou" esperar_saida 10
  exec 7>&-
}

t_abrir_chrome_avulso_lanca_sobrevive_e_nao_grava_registro() {
  novo_ambiente
  sh "$EXEC/abrir_chrome.sh" >"$T/av.log" 2>&1
  exigir "avulso: codigo 0" test "$?" -eq 0
  exigir "avulso: cdp=sim" tem_texto "cdp=sim" "$T/av.log"
  exigir_nao "avulso nao grava chrome.pid" test -e "$T/estado/chrome.pid"
  exigir_nao "avulso nao grava dono_perfil" test -e "$T/estado/dono_perfil"
  alvo=$(readlink "$T/perfil/SingletonLock" 2>/dev/null)
  CP=${alvo##*-}
  echo "$CP" >"$T/pids_extra"
  exigir "Chromium sobrevive ao script" vivo "$CP"
  cp "$T/av.log" "$T/sup.log"
  kill -TERM "$CP" 2>/dev/null
}

t_chrome_pid_velho_nao_e_encerrado_em_saida_antecipada() {
  novo_ambiente
  mkdir -p "$T/bin2"
  cp "$T/bin/dorminhoco" "$T/bin2/chrome"
  sh "$T/bin2/chrome" &
  OUTRO=$!
  echo "$OUTRO" >"$T/pids_extra"
  echo "$OUTRO" >"$T/estado/chrome.pid"   # processo vivo chamado chrome, de outro boot
  ln -s "outrohost-77" "$T/perfil/SingletonLock"   # faz o boot sair em perfil_livre
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 15
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "o processo do chrome.pid velho nao foi tocado" vivo "$OUTRO"
  exigir_nao "chrome.pid velho foi removido" test -e "$T/estado/chrome.pid"
}

t_fd_invalido_recusa_e_ausente_avisa() {
  novo_ambiente
  SIAA_LOCK_FD=12
  export SIAA_LOCK_FD
  iniciar_supervisor
  exigir "supervisor termina" esperar_saida 10
  exigir "codigo 1" test "${RC:-x}" = 1
  exigir "recusa fd >= 10" tem_texto "SIAA_LOCK_FD=12 invalido" "$T/sup.log"
  exigir_nao "nao iniciou o Xvfb" test -e "$T/xlock/.X99-lock"
  unset SIAA_LOCK_FD
  iniciar_supervisor
  esperar_ate 30 pronto
  exigir "sem a variavel: avisa e inicia" tem_texto "aviso: sem SIAA_LOCK_FD" "$T/sup.log"
  exigir "sem a variavel: inicia" pronto
  kill -TERM "$SUP"
  esperar_saida 10
}

t_ganchos_de_teste_so_com_siaa_teste() {
  novo_ambiente
  export SIAA_HOSTNAME=host-falso SIAA_CHROME_BIN=/nao/usar SIAA_CDP_PORT=1
  unset SIAA_TESTE
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  exigir "SIAA_HOSTNAME ignorado" test -z "${SIAA_HOSTNAME:-}"
  exigir "SIAA_CHROME_BIN ignorado" test -z "${SIAA_CHROME_BIN:-}"
  exigir "porta do CDP volta ao padrao" test "$CDP_PORT" = 9222
  exigir_nao "host real nao e o falso" test "$(meu_host)" = host-falso
}

t_processo_e_compara_o_executavel_e_nao_a_substring() {
  novo_ambiente
  # shellcheck disable=SC1091
  . "$EXEC/lib_sessao.sh"
  mkdir -p "$T/bin2"
  cp "$T/bin/dorminhoco" "$T/bin2/abrir_chrome.sh"
  cp "$T/bin/dorminhoco" "$T/bin2/chrome"
  sh "$T/bin2/abrir_chrome.sh" &
  A=$!
  sh "$T/bin2/chrome" &
  C=$!
  echo "$A $C" >"$T/pids_extra"
  sleep 0.5
  exigir_nao "abrir_chrome.sh nao e chrome" processo_e "$A" chrome
  exigir "chrome e chrome" processo_e "$C" chrome
  exigir_nao "chrome nao e Xvfb" processo_e "$C" Xvfb
}

t_flock_real_so_o_supervisor_segura_e_orfaos_nao() {
  if [ "$(uname -s)" != Linux ]; then
    pular "so em Linux: usa fcntl.flock e fds herdados reais"
    return 0
  fi
  novo_ambiente
  PYP=$(cd "$AQUI/../../../mfa_totp_test" && pwd)
  PYTHONPATH="$PYP" python -m canvas_remote.trava_executor -- sh "$EXEC/sessao_virtual.sh" >"$T/sup.log" 2>&1 &
  SUP=$!
  esperar_ate 30 pronto
  exigir "chegou a ficar pronto" pronto
  XP=$(pid_de xvfb)
  CP=$(pid_de chrome)
  exigir "pids conhecidos" test -n "$XP" -a -n "$CP"
  PYTHONPATH="$PYP" python -m canvas_remote.trava_executor -- true >/dev/null 2>&1
  exigir "segundo executor recusado (codigo 3) enquanto o supervisor vive" test "$?" -eq 3
  kill -KILL "$SUP"
  sleep 1
  exigir "o Xvfb orfao segue vivo" vivo "$XP"
  exigir "o Chromium orfao segue vivo" vivo "$CP"
  PYTHONPATH="$PYP" python -m canvas_remote.trava_executor -- true >/dev/null 2>&1
  exigir "com o supervisor morto o flock esta livre, mesmo com orfaos vivos" test "$?" -eq 0
  kill -TERM "$CP" 2>/dev/null
  kill -KILL "$XP" 2>/dev/null
  echo "$XP $CP" >"$T/pids_extra"
}

t_partidas_demais_esperam_sem_navegador_e_depois_abrem() {
  novo_ambiente
  a=$(date +%s)
  # Cinco partidas recentes, mais lixo de queda (NUL, texto, linha cortada), uma antiga e uma no futuro.
  { for d in 50 40 30 20 10; do echo $((a - d)); done; printf '\0\0abc\n12\n'; echo $((a - 9000)); echo $((a + 9000)); } >"$T/estado/partidas"
  SIAA_PARTIDAS_ESPERA=4
  export SIAA_PARTIDAS_ESPERA
  iniciar_supervisor
  exigir "avisa a contencao com 5 partidas" esperar_ate 5 tem_texto "contencao: 5 partidas" "$T/sup.log"
  exigir_nao "sem Xvfb durante a espera" tem_texto "xvfb=pronto" "$T/sup.log"
  exigir "abre depois da espera" esperar_ate 30 pronto
  exigir "registro recomeca com uma partida" test "$(wc -l <"$T/estado/partidas")" -eq 1
  kill -TERM "$SUP"
  exigir "encerra" esperar_saida 8
  # SIGTERM durante a espera sai logo, sem abrir nada.
  a=$(date +%s)
  for d in 50 40 30 20 10; do echo $((a - d)); done >"$T/estado/partidas"
  SIAA_PARTIDAS_ESPERA=600
  iniciar_supervisor
  exigir "contencao de novo" esperar_ate 5 tem_texto "contencao: 5 partidas" "$T/sup.log"
  kill -TERM "$SUP"
  exigir "SIGTERM encerra a espera" esperar_saida 5
  exigir "codigo 143" test "${RC:-x}" = 143
  unset SIAA_PARTIDAS_ESPERA
}

t_partidas_normais_nao_esperam() {
  novo_ambiente
  a=$(date +%s)
  # Quatro recentes, uma fora da janela e lixo: ainda abre direto.
  { for d in 40 30 20 10; do echo $((a - d)); done; echo $((a - 1801)); printf '\0\0\0'; } >"$T/estado/partidas"
  iniciar_supervisor
  exigir "abre sem espera" esperar_ate 30 pronto
  exigir_nao "sem contencao" tem_texto "contencao:" "$T/sup.log"
  exigir "guarda as cinco da janela" test "$(wc -l <"$T/estado/partidas")" -eq 5
  kill -TERM "$SUP"
  exigir "encerra" esperar_saida 8
}

# Python de mentira só para o renovador e o guardião: anota quem foi chamado e fica vivo.
python_falso() {
  cat >"$T/bin/python" <<EOF
#!/bin/sh
case "\$1 \${2:-}" in "-m canvas_remote."*) echo "\$2" >>"$T/chamados"; exec sleep 60 ;; esac
exec "$(command -v python)" "\$@"
EOF
  chmod +x "$T/bin/python"
}
chamados() { [ "$(cat "$T/chamados" 2>/dev/null | tr '\n' ' ')" = "$1" ]; }

t_conta_unica_usa_so_o_renovador() {
  for id in "" principal; do
    novo_ambiente
    python_falso
    export SIAA_RENOVACAO=1 SIAA_CONTA_ID="$id"
    iniciar_supervisor
    exigir "renovador direto" esperar_ate 30 chamados "canvas_remote.renovador "
    exigir "pid registrado" esperar_ate 5 tem_texto "renovador=iniciado" "$T/sup.log"
    exigir "orcamento de antes (37 s com os valores reais)" test "$(env -u SIAA_CHROME_GRACE -u SIAA_AUX_GRACE -u SIAA_XVFB_GRACE sh -c '. "$1/lib_sessao.sh"; echo $GRACE_TOTAL' _ "$EXEC")" = 37
    kill -KILL "$(pid_de renovador)"
    exigir "renovador morto: so avisa, como antes" esperar_ate 5 tem_texto "o executor segue sem ele" "$T/sup.log"
    exigir "nao inicia outro" chamados "canvas_remote.renovador "
    kill -TERM "$SUP"
    exigir "encerra" esperar_saida 8
  done
}

t_conta_adicional_tem_guardiao_e_ele_volta_se_morrer() {
  novo_ambiente
  python_falso
  export SIAA_RENOVACAO=1 SIAA_EXECUTOR_ADICIONAL=1 SIAA_CONTA_ID=conta2
  iniciar_supervisor
  exigir "guardiao no lugar do renovador" esperar_ate 30 chamados "canvas_remote.guardiao "
  esperar_ate 5 tem_texto "renovador=iniciado" "$T/sup.log"
  kill -KILL "$(pid_de renovador)"
  exigir "outro guardiao" esperar_ate 10 chamados "canvas_remote.guardiao canvas_remote.guardiao "
  exigir "supervisor continua" vivo "$SUP"
  kill -TERM "$SUP"
  exigir "encerra" esperar_saida 8
  tot=$(env -u SIAA_CHROME_GRACE -u SIAA_AUX_GRACE -u SIAA_XVFB_GRACE sh -c '. "$1/lib_sessao.sh"; echo $GRACE_TOTAL' _ "$EXEC")
  seg=$(sed -n 's/^ *stop_grace_period: *\([0-9]*\)s.*/\1/p' "$EXEC/compose.conta.yml")
  exigir "folga de 5 s no compose da conta ($tot s)" test "${seg:-0}" -ge $((tot + 5))
}

TESTES="t_conta_unica_usa_so_o_renovador
t_conta_adicional_tem_guardiao_e_ele_volta_se_morrer
t_inicio_normal_e_encerramento_ordenado
t_prontidao_falsa_xvfb_recusa_e_nao_abre_navegador
t_xvfb_vivo_sem_trava_propria_nao_e_pronto
t_xvfb_morre_no_meio_derruba_o_executor
t_chrome_morre_na_abertura
t_chrome_morre_depois_derruba_o_executor
t_chrome_ignora_sigterm_recebe_sigkill_e_perfil_e_limpo
t_singleton_deixado_pelo_chromium_apos_sigterm_e_limpo_pelo_supervisor
t_singleton_de_outro_pid_nao_e_limpo_no_encerramento
t_sigterm_durante_a_abertura_do_navegador
t_trava_x_ativa_nao_e_removida
t_trava_x_antiga_e_removida_mesmo_com_pid_reaproveitado
t_perfil_em_uso_por_chromium_vivo_do_mesmo_host_recusa
t_perfil_antigo_do_mesmo_host_e_limpo_e_inicia
t_perfil_de_outro_host_sem_prova_recusa
t_perfil_de_outro_host_so_com_prova_completa
t_singleton_ilegivel_recusa
t_cdp_ja_ativo_exclusivo_recusa_e_avulso_aceita
t_chrome_pid_antigo_nunca_e_lido
t_filhos_nao_herdam_o_fd_do_flock
t_fd_sem_variavel_e_herdado_como_antes
t_pid_vivo_ignora_zumbi
t_compose_tem_folga_sobre_o_orcamento_de_encerramento
t_xvfb_ignora_sigterm_recebe_sigkill_e_trava_x_e_removida_pelo_supervisor
t_segundo_sigterm_nao_interrompe_o_encerramento
t_socket_que_responde_sem_xvfb_recusa_sem_remover_nada
t_inspecao_vnc_fd_ordem_e_aviso
t_abrir_chrome_avulso_lanca_sobrevive_e_nao_grava_registro
t_chrome_pid_velho_nao_e_encerrado_em_saida_antecipada
t_fd_invalido_recusa_e_ausente_avisa
t_ganchos_de_teste_so_com_siaa_teste
t_processo_e_compara_o_executavel_e_nao_a_substring
t_flock_real_so_o_supervisor_segura_e_orfaos_nao
t_partidas_demais_esperam_sem_navegador_e_depois_abrem
t_partidas_normais_nao_esperam"

if [ $# -gt 0 ]; then TESTES="$*"; fi
for t in $TESTES; do rodar "$t"; done
printf '\nResumo: %d testes, %d falhas, %d pulados\n' "$TOTAL" "$FALHAS" "$PULADOS"
[ "$FALHAS" -eq 0 ]
