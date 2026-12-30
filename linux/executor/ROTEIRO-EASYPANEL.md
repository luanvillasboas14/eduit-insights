# Serviço siaa-executor-linux

Serviço novo. Não reutilize o Compose, os volumes nem o domínio da
session-api ou do laboratório. A única porta publicada é o noVNC, presa a
`127.0.0.1:6080` do host (ver "Visualização da tela"). Nunca defina
`SIAA_SESSION_TOKEN` no Environment (o token fica em `/segredos/session_token`;
o Compose não o repassa). O Compose deixa `SIAA_SESSION_PUBLISH=0` por padrão e
repassa `SIAA_AVD_URL`, `SIAA_LOGIN_ACCOUNT` e, só quando definidos,
`SIAA_SESSION_PUBLISH` e `SIAA_SESSION_URL` a partir do Environment do serviço
(ver "Publicação assistida"). Senha e chave
TOTP não entram nesse Environment.

## Painel

- Tipo: Compose
- Nome do serviço: `siaa-executor-linux`
- Branch: `feat/executor-linux`
- Caminho de build: `/linux/executor`
- Arquivo Compose: `compose.yml`

A opção Criar arquivo .env grava o Environment em `.env` nesse caminho
de build. O Compose interpola `${...}` a partir do `.env` do diretório
do projeto, que é o diretório do arquivo Compose. Com o caminho de build
`/`, o `.env` fica na raiz e o arquivo em `linux/executor` não o carrega.
O contexto de build continua `../..`, a raiz do repositório.

## Segredos fora do checkout

O destino no contêiner é `/segredos`, somente leitura. A origem no host,
fixada no Compose, é:

`/var/lib/siaa-executor-linux/segredos`

Esse caminho não fica dentro do repositório. Não copie cofre, senha, TOTP
nem token para o checkout.

No SSH do host, antes do diagnóstico, crie o diretório vazio:

```sh
sudo install -d -m 700 /var/lib/siaa-executor-linux/segredos
find /var/lib/siaa-executor-linux/segredos -type f -printf '%f\n'
```

A segunda saída tem de ficar vazia. Não use `cat` nem `echo`.

O preenchimento é posterior ao diagnóstico e continua no host. Os
comandos só criam arquivos vazios; o valor entra pelo editor:

```sh
cd /var/lib/siaa-executor-linux/segredos
umask 077
: > senha
: > totp
chmod 600 senha totp
nano senha
nano totp
```

Feche um editor antes de abrir o outro. Não use `echo`, `printf` nem o
histórico. `senha` é a senha em texto UTF-8. `totp` é a chave Base32 do
autenticador, a mesma do cadastro Windows; não grave o código temporário
de seis dígitos. A senha da visualização (VNC) é criada à parte, no host,
na seção "Visualização da tela (noVNC)" abaixo.

## Visualização da tela (noVNC, somente leitura)

O `x11vnc` espelha o mesmo display `:99` do Chromium, em modo somente
visualização e preso ao loopback do contêiner. O `websockify` serve o noVNC
na porta 6080 do contêiner; o `compose.yml` a publica só em
`127.0.0.1:6080` do host. O EasyPanel usa o `compose.yml` do painel, sem
arquivos adicionais: por isso a porta está nele. Sem `vnc.pass`, nada é
iniciado.

Criar a senha no host, sem exibi-la (o prompt não ecoa; só os 8 primeiros
caracteres valem no VNC). Use a imagem do próprio serviço, que já tem o
`x11vnc`; substitua `IMAGEM` pelo nome mostrado em `docker ps`:

```sh
docker run --rm -it --entrypoint x11vnc \
  -v /var/lib/siaa-executor-linux/segredos:/s IMAGEM -storepasswd /s/vnc.pass
sudo chmod 600 /var/lib/siaa-executor-linux/segredos/vnc.pass
```

Depois do deploy, no seu computador (a porta do túnel fica em `127.0.0.1`):

```sh
ssh -N -L 127.0.0.1:6080:127.0.0.1:6080 168.231.99.126
```

Abra `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale&view_only=1`
e digite a senha no próprio noVNC (nunca na URL). Para parar: Ctrl+C no
túnel. Para desligar a visualização, remova `vnc.pass` e recrie o serviço.

## Nomes reais das montagens

O `name` do Compose não define o nome que o EasyPanel grava. Depois que
o painel criar o contêiner, no SSH do host, identifique-o pela lista e
leia só as montagens:

```sh
docker ps --format '{{.ID}} {{.Names}} {{.Ports}}'
docker inspect --format '{{range .Mounts}}{{.Type}} {{.Destination}} rw={{.RW}} volume={{.Name}} origem={{.Source}}{{println}}{{end}}' CONTAINER_ID
```

A coluna de portas fica vazia. Os destinos esperados são `/perfil`,
`/estado` e `/segredos`. Em `/segredos`, `rw=false` e a origem é
`/var/lib/siaa-executor-linux/segredos`. O campo `volume=` é o nome real
de cada volume nomeado. Não reutilize um nome que já pertença à API ou
ao laboratório.

Não rode `docker inspect` sem `--format`. Esse formato não imprime
variáveis nem o conteúdo dos arquivos.

## Terminal do contêiner

O diretório de trabalho da imagem é `/app/mfa_totp_test`.

```sh
python -m canvas_remote.diagnostico_executor --somente-dependencias
python -m canvas_remote.diagnostico_executor
```

A captura fica em `/estado/tela-inicial.png`. Esse terminal não cria
arquivo de segredo e não recebe senha, TOTP nem token. O EasyPanel faz
o build e a subida.

## Reinício, encerramento e travas do perfil

O supervisor (`sessao_virtual.sh`, com `lib_sessao.sh`) agora:

- só considera o Xvfb pronto com o PID vivo, a trava `/tmp/.X99-lock` com esse PID e o socket
  atendendo; trava e socket de um boot anterior só são removidos quando o dono não é um Xvfb
  vivo, e nada é removido se o socket ainda responde;
- guarda os PIDs em `/estado/executor.pids` e encerra em ordem (Chromium, noVNC, x11vnc, Xvfb) com
  SIGTERM e depois SIGKILL; o Compose define `stop_grace_period: 45s`;
- limpa os `Singleton*` do Chromium que ele mesmo iniciou e que já morreu (o Chromium real não os
  remove ao receber SIGTERM);
- não repassa o fd do flock aos filhos: um Chromium órfão não segura `executor.lock`;
- **recusa iniciar** (com o motivo no log) quando não consegue provar que o perfil está livre.

`SingletonLock` apontando para **outro hostname** só é limpo se o flock do executor é deste processo
e `/estado/dono_perfil` registra exatamente aquele dono (gravado só pelo supervisor).

**Reinício do servidor.** O Compose usa `restart: unless-stopped`: depois de reboot ou queda, o Docker religa o
contêiner e o supervisor limpa as travas órfãs. Um executor parado de propósito continua parado. A proibição de
`docker start`/`docker restart` valia para o supervisor anterior a `04fb45b` (14/11/2026), que não limpava essas
travas. Com o atual, `docker start` de um executor **parado** é seguro, desde que nenhum outro contêiner use os
volumes. Para trocar código, continue usando o Deploy do EasyPanel.

**Limpeza das 23h.** Com "Daily Docker Cleanup" ligado, o EasyPanel roda às 02:00 UTC
`docker system prune --volumes --all --force --filter label!=keep=true`: apaga contêiner parado, imagem sem contêiner e
rede sem contêiner em execução. Em 29/12/2026 isso apagou o executor, parado por um reinício do servidor. O Compose marca
o contêiner e a rede com `keep=true`; os dois são necessários, porque sem a rede o `docker start` falha.

**Contenção.** O Docker religa sem número máximo. Na 6ª partida em 30 min, o supervisor espera 15 min sem navegador nem
renovador (`contencao:` no log) e recomeça a contagem (`/estado/partidas`). Um `docker stop` durante a espera sai na hora.

Implantação e volta: [IMPLANTACAO-132.md](IMPLANTACAO-132.md).

## Primeira migração (código `97cfbb1` → esta versão)

Nomes reais (conferidos no host): projeto EasyPanel `banco`, serviço `siaa-executor-linux`, projeto
Compose `banco_siaa-executor-linux`, serviço Compose `executor`, contêiner
`banco_siaa-executor-linux-executor-1`, imagem `banco_siaa-executor-linux-executor:latest`.
Volumes: `banco_siaa-executor-linux_executor_perfil` (`/perfil`) e
`banco_siaa-executor-linux_executor_estado` (`/estado`). Segredos: bind somente leitura
`/var/lib/siaa-executor-linux/segredos` (`/segredos`).

**Preservar:** perfil, estado e segredos. Nenhum passo abaixo apaga volume: não use
`docker volume rm`, `docker rm -v`, `docker system prune`, nem, **durante esta migração**, `docker restart`/`docker start` no
executor. Publicação continua `SIAA_SESSION_PUBLISH=0` (padrão do `compose.yml`); fora da publicação assistida não defina
`SIAA_SESSION_PUBLISH`, `SIAA_SESSION_URL` nem `SIAA_SESSION_TOKEN` no Environment do serviço (só `SIAA_AVD_URL` e
`SIAA_LOGIN_ACCOUNT`).

1. **Deploy normal** pelo EasyPanel (serviço `siaa-executor-linux`, branch `feat/executor-linux`, caminho
   `/linux/executor`, `compose.yml`). O contêiner antigo recebe SIGTERM com o prazo antigo de 10 s.
2. **Olhe o log do contêiner novo:** `docker logs --tail 60 banco_siaa-executor-linux-executor-1`.
   - Se aparecer `chrome=pronto`, pule para as verificações pós-deploy.
   - Se aparecer `recusa: SingletonLock ... nao ha prova de que o dono terminou` e o contêiner sair com
     código 1 (`restart: "no"`), o contêiner antigo deixou os `Singleton*` sem o registro `dono_perfil`
     (o código antigo nunca o gravou). Faça o passo 3 **uma única vez**.
3. **Remoção excepcional dos três Singleton, com guarda.** Só roda se **nenhum contêiner em execução**
   usar o volume do perfil, por filtro de volume **e** por varredura das montagens de todos os
   contêineres em execução (volume pelo nome ou pelo caminho no host, inclusive bind). Contêineres
   parados (como o que acabou de recusar) não contam. Cole no host:

   ```sh
   VOL=banco_siaa-executor-linux_executor_perfil
   IMG=banco_siaa-executor-linux-executor:latest
   SRC=$(docker volume inspect -f '{{.Mountpoint}}' "$VOL") || exit 1
   # (a) filtro de volume: contêineres EM EXECUCAO com o volume
   A=$(docker ps -q --filter "volume=$VOL")
   # (b) varredura das montagens de TODOS os contêineres em execução (nome do volume ou caminho)
   B=$(for c in $(docker ps -q); do docker inspect -f '{{.Name}} {{range .Mounts}}{{.Name}}|{{.Source}} {{end}}' "$c"; done | grep -F -e "$VOL" -e "$SRC")
   if [ -n "$A" ] || [ -n "$B" ]; then echo "ABORTA: em uso por: $A $B"; false; else
     echo "ok: nenhum conteiner em execucao usa $VOL"
     docker ps -a --filter "volume=$VOL" --format 'parado/ref: {{.Names}} {{.Status}}'
     # lista o que existe, so os nomes exatos
     docker run --rm --network none --entrypoint sh -v "$VOL:/perfil" "$IMG" -c 'ls -l /perfil | grep Singleton; echo "itens antes: $(ls -A /perfil | wc -l)"'
     docker run --rm --network none --entrypoint sh -v "$VOL:/perfil" "$IMG" -c 'rm -f /perfil/SingletonLock /perfil/SingletonCookie /perfil/SingletonSocket; echo "itens depois: $(ls -A /perfil | wc -l)"; ls -A /perfil | grep -c "^Singleton"'
   fi
   ```

   A saída "itens depois" deve ser, no máximo, 3 a menos que "itens antes", e a contagem final de
   `Singleton*` deve ser 0. Qualquer `ABORTA` significa parar e investigar: não force.
4. **Deploy de novo** pelo EasyPanel (não `docker start` do contêiner que saiu). Depois, os deploys
   seguintes não precisam de intervenção.

**Se algo falhar:** faça Deploy do commit anterior (`97cfbb1` ou o último que funcionava). Não apague
volumes. Se o código antigo for parado com SIGTERM, o Chromium pode deixar os três links de novo; o
remédio é o mesmo passo 3 com as mesmas guardas.

## Verificações pós-deploy

Contêiner `C=banco_siaa-executor-linux-executor-1` (o nome pode mudar se o EasyPanel recriar o projeto).

- **Código implantado:** o commit mostrado pelo EasyPanel no último deploy é o esperado, o id da imagem
  mudou (`docker inspect -f '{{.Image}}' $C`; o anterior era `sha256:d99d8ba15957...`) e os arquivos novos
  existem: `docker exec $C sh -c 'test -f /app/linux/executor/lib_sessao.sh && grep -c SIAA_LOCK_FD /app/mfa_totp_test/canvas_remote/trava_executor.py'`
  (deve imprimir 1 ou mais).
- **StopTimeout = 45:** `docker inspect --format '{{.Config.StopTimeout}}' $C` deve mostrar `45`
  (o contêiner anterior não tinha o campo). Se o EasyPanel regravar o compose e mostrar outro valor,
  ajuste no painel.
- **Publicação = 0:** `docker exec $C printenv SIAA_SESSION_PUBLISH` mostra `0`;
  `docker exec $C sh -c 'test -z "$SIAA_SESSION_URL" && echo url_vazia; printenv SIAA_SESSION_TOKEN; echo rc=$?'`
  mostra `url_vazia` e `rc=1` (a partir de `426ab00` a variável da URL existe, vazia).
- **Montagens preservadas:**
  `docker inspect --format '{{range .Mounts}}{{.Destination}} rw={{.RW}} vol={{.Name}} origem={{.Source}}{{println}}{{end}}' $C`
  mostra `/perfil` e `/estado` com os volumes `banco_siaa-executor-linux_executor_perfil` e
  `..._executor_estado`, e `/segredos` com `rw=false` e origem `/var/lib/siaa-executor-linux/segredos`.
- **Supervisor:** `docker logs $C 2>&1 | grep -E 'xvfb=pronto|inspecao=|cdp=sim|chrome=pronto'` mostra as
  quatro, com `inspecao=novnc_somente_visualizacao`.
- **Chromium/CDP:** `docker exec $C python -c "import json,urllib.request as u; print(bool(json.load(u.urlopen('http://127.0.0.1:9222/json/version')).get('webSocketDebuggerUrl')))"`
  mostra `True`; `docker exec $C cat /estado/executor.pids` traz supervisor, xvfb, x11vnc, websockify e
  chrome; `docker exec $C sh -c 'cat /estado/dono_perfil; readlink /perfil/SingletonLock'` mostra o mesmo
  `host-pid` duas vezes.
- **Flock só no supervisor:**
  `docker exec $C sh -c 'S=$(sed -n s/^supervisor=//p /estado/executor.pids); X=$(sed -n s/^xvfb=//p /estado/executor.pids); K=$(sed -n s/^chrome=//p /estado/executor.pids); for p in $S $X $K; do echo $p $(ls -l /proc/$p/fd | grep -c executor.lock); done'`
  deve mostrar 1 ou mais para o supervisor e `0` para Xvfb e Chromium.
- **noVNC somente visualização:**
  `docker exec $C sh -c 'for d in /proc/[0-9]*; do tr "\0" " " < $d/cmdline 2>/dev/null; echo; done | grep -E "x11vnc|websockify" | grep -v grep'`
  deve mostrar `x11vnc ... -localhost -viewonly ... -rfbauth /segredos/vnc.pass` e
  `websockify --web /usr/share/novnc 6080 127.0.0.1:5900`.
- **Porta 6080 só no loopback:** `docker port $C` mostra apenas `6080/tcp -> 127.0.0.1:6080`; no host,
  `ss -ltn | grep -E ':(6080|9222|5900)\b'` mostra só `127.0.0.1:6080` (nada em `0.0.0.0` nem em 9222/5900).
- **Parada ordenada (opcional, só em janela de manutenção):** `docker stop $C` leva poucos segundos,
  o contêiner sai com código 143, e no próximo deploy não há recusa.

## Publicação assistida (a partir de `426ab00`)

Uma execução, com o usuário presente. Só o destino de produção ou o laboratório, exatamente como em
`canvas_remote/prova_sessao.py` (`_URL_PRODUCAO_PUBLICACAO`, `_LAB_PUBLISH_URL`), em HTTPS. Endereço público
de produção: `https://siaa-session-prod.6tqx2r.easypanel.host` (Traefik → `http://banco_eduit_insights_session-api:5056`,
interno). Nunca usar o HTTP do IP na porta 5056.

**Como as variáveis chegam:** o Environment do serviço vira `code/linux/executor/.env`, usado só para
interpolar `${...}` no `compose.yml`. Variável que o `compose.yml` não referencia não chega ao contêiner.

**Token:** arquivo `session_token` em `/var/lib/siaa-executor-linux/segredos/` (montado em `/segredos`,
somente leitura), uma linha, dono root, modo 600, com o mesmo valor de `SIAA_SESSION_TOKEN` da session-api de
destino. Sem o arquivo (ou vazio) a prova recusa a publicação antes de abrir o navegador. Não colocar o token no
Environment, em logs, em documentos ou na linha de comando. Conferência sem exibir:
`test -s /var/lib/siaa-executor-linux/segredos/session_token && stat -c '%U %a %s' ...`.

**Ligar só na prova (método adotado; o serviço continua com publicação 0, sem deploy para ligar ou desligar):**
`docker exec -d -w /app/mfa_totp_test -e SIAA_SESSION_PUBLISH=1 -e SIAA_SESSION_URL=https://siaa-session-prod.6tqx2r.easypanel.host $C sh -c '...python -m canvas_remote.prova_sessao 480 > /estado/<nome>.log 2>&1; echo $? > /estado/<nome>.rc'`.
Só esse processo enxerga as duas variáveis (não são segredo); o token vem de `/segredos/session_token`. Antes:
consulta autenticada a `/availability` com o token do arquivo (sem exibir); `pausa`, desconhecido ou erro → não
executar (a própria prova também para nesses estados). Pré-checagem só de leitura (prova ativa, cliente, SIAA).

**Cópia do token (sem exibir):** no host, com `umask 077`, extrair `SIAA_SESSION_TOKEN` do ambiente do contêiner
`banco_eduit_insights-session-api-1` direto para `session_token.tmp` por pipe, conferir uma linha não vazia,
`chown root:root`, `chmod 600`, `mv` para `session_token`; conferir só a igualdade dos hashes e `stat`. Não
sobrescrever um arquivo existente.

**Resultado por módulo (linha `publicacao <modulo> <status> http=<código>`):**
- `ok`: POST aceito e leitura de volta idêntica. Única confirmação.
- `divergente`: a leitura de volta tem outro JSESSIONID (ou nenhum): há outra sessão gravada. Não reenviar.
- `incerto`: leitura de volta indisponível, ou mesmo JSESSIONID com cabeçalho diferente (pode ser renovação do
  keepalive ou outro publicador; não comprova origem). **Nunca reenviar automaticamente.** Registrar como
  inconclusivo; verificar o efeito pelo painel (consulta de um RGM: encontrado, sem página de login) e o
  `GET /history` da session-api (só status e hash, sem valores); decidir com o usuário se haverá nova execução.
- `recusado`, `nao_autorizado`, `incompativel`, `falha`: nada confirmado; rc 1. Não repetir sem diagnóstico.

**Desligar:** nada a fazer no método por processo: ao terminar a prova a publicação não existe mais.
Conferir `printenv SIAA_SESSION_PUBLISH` = `0` e URL vazia no serviço. O arquivo `session_token` pode ficar:
com a publicação desligada ele não é lido. (O caminho pelo Environment do serviço, com deploy, continua possível,
mas não é o adotado.)
