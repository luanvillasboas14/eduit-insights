# Pacote do executor de janeiro (#135 = #128 + #130 + #110). Sem segredos.
BASE=9039eae; TAG=pre-janeiro; PJ=banco_siaa-executor-linux; C=$PJ-executor-1; IMG=$PJ-executor
CODE=/etc/easypanel/projects/banco/siaa-executor-linux/code; R=/var/lib/siaa-retencao/pre-exec-janeiro
OPS="RECONEXAO_WINDOWS_APP REDE_CONFIRMACAO_LENTA RENOVACAO_CLASSIFICACAO_TECNICA OCR_UMA_THREAD"
livre() { docker exec $C python -c "import fcntl,os;fcntl.flock(os.open('/estado/prova.lock',os.O_RDWR),fcntl.LOCK_EX|fcntl.LOCK_NB)" 2>/dev/null; }
vers() { docker run --rm --network none --entrypoint sh $1 -c 'python -V; tesseract --version 2>&1 | head -1; pip freeze; ls /root/.cache/ms-playwright'; }
