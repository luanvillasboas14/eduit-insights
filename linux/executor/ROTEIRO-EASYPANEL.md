# Serviço siaa-executor-linux

Serviço novo. Não reutilize o Compose, os volumes nem o domínio da
session-api ou do laboratório.

## Painel

- Tipo: Compose
- Nome do serviço: `siaa-executor-linux`
- Branch: `feat/executor-linux`
- Arquivo Compose: `linux/executor/compose.yml`
- Caminho de build: `.`

O campo de build é a raiz do repositório. O Compose pede
`context: ../..` e `dockerfile: linux/executor/Dockerfile`; a partir de
`linux/executor/compose.yml`, `../..` é essa raiz. Preencher o caminho de
build com `linux/executor` faz o Dockerfile não encontrar `requirements.txt`.

Não acrescente porta. Não acrescente `SIAA_SESSION_TOKEN`,
`SIAA_SESSION_URL`, `SIAA_AVD_URL` nem `SIAA_LOGIN_ACCOUNT`.
O Compose já define `SIAA_SESSION_PUBLISH=0`.

## Montagens resolvidas

Relativas ao arquivo `linux/executor/compose.yml`:

| Origem no Compose | Caminho resolvido | Destino | Tipo |
| --- | --- | --- | --- |
| `./segredos` | `linux/executor/segredos` | `/segredos` | bind, somente leitura |
| `executor_perfil` | `siaa-executor-linux_executor_perfil` | `/perfil` | volume novo |
| `executor_estado` | `siaa-executor-linux_executor_estado` | `/estado` | volume novo |

Não selecione volumes já existentes. O diagnóstico inicial exige o bind
vazio: somente `.gitkeep`. Sem `senha`, sem `totp`, sem `vnc.pass` e sem
`entrada.env`.

## SSH do host

Entre na raiz do checkout deste serviço. Confira o bind e recuse o
diagnóstico se aparecer qualquer arquivo além de `.gitkeep`:

```sh
realpath linux/executor/segredos
find linux/executor/segredos -type f ! -name .gitkeep -printf '%f\n'
docker volume ls --format '{{.Name}}' | grep '^siaa-executor-linux_'
```

A segunda saída tem de ficar vazia. A terceira só pode listar volumes
deste nome, depois que o EasyPanel criar o serviço. Não faça `cat`,
`echo` nem `docker inspect` de outro serviço.

O EasyPanel faz o build e a subida. Não rode `docker compose up` por cima
do serviço dele.

## Terminal do contêiner

O diretório de trabalho da imagem é `/app/mfa_totp_test`.

```sh
python -m canvas_remote.diagnostico_executor --somente-dependencias
python -m canvas_remote.diagnostico_executor
```

A captura fica em `/estado/tela-inicial.png`. Esse terminal não cria
arquivo de segredo e não recebe senha, TOTP nem token.

## Arquivos privados, só depois do diagnóstico

Ainda no SSH do host, na pasta resolvida `linux/executor/segredos`.
Os comandos criam arquivos vazios. O valor entra pelo editor, não pela
linha de comando:

```sh
cd linux/executor/segredos
umask 077
: > senha
: > totp
chmod 600 senha totp
nano senha
nano totp
```

Feche o editor antes de abrir o outro. Não use `echo`, `printf` nem
histórico para gravar o conteúdo. `entrada.env` continua fora do Git e
fora deste diagnóstico; quando existir, também fica só no host, com
`SIAA_AVD_URL` e `SIAA_LOGIN_ACCOUNT`, e não entra na imagem.

A senha do VNC, se a inspeção for ligada depois, é gravada pelo prompt do
`x11vnc -storepasswd` num arquivo `vnc.pass` nesse mesmo diretório. O
Compose de inspeção é `linux/executor/compose.inspecao.yml` e publica só
`127.0.0.1:5900`. Não use esse arquivo no diagnóstico inicial.
