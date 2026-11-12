# Serviço siaa-executor-linux

Serviço novo. Não reutilize o Compose, os volumes nem o domínio da
session-api ou do laboratório. Não publique porta. Não defina
`SIAA_SESSION_TOKEN` nem `SIAA_SESSION_URL`. O Compose já deixa
`SIAA_SESSION_PUBLISH=0` e repassa `SIAA_AVD_URL` e
`SIAA_LOGIN_ACCOUNT` a partir do Environment do serviço. Senha e chave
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
de seis dígitos. A senha do VNC, se a inspeção for ligada depois, sai do prompt
de `x11vnc -storepasswd` para `vnc.pass` nesse mesmo diretório. O arquivo
`linux/executor/compose.inspecao.yml` publica só `127.0.0.1:5900` e não
entra no diagnóstico.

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
