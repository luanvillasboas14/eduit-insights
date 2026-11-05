# Laboratório isolado da sessão

A revisão do executor permanece `43f80655addc46d2e2a56732c18f1dfe6e9447a7`.
A revisão destes componentes é `9d9645d90717348407f1a2fd87f7a45e2bbe76d6`.
Este diretório não altera o Compose de produção, o painel nem o processo manual.

O projeto Compose é `siaa-session-lab`. O volume é `siaa-session-lab-cookies`.
O token é `laboratorio-token`. A API publica só em `127.0.0.1:15056`.
A API e o keepalive usam `SIAA_PROBE_ORIGIN=http://mock-siaa:8080`. Sem essa
origem, o keepalive continua apontando para o destino atual; a origem não
pode ser o SIAA.

Não há cookies, `.env` nem volume de produção nesta imagem. O `.dockerignore`
já exclui `.env` e `cookies/*.txt`.

Subida, quando o Docker local estiver ativo:

```
docker compose -f lab/session/docker-compose.yml up -d --build
```

A comparação anterior falhou: o esperado era `JSESSIONID=publicacao-nova` e o
volume tinha `JSESSIONID=publicacao-nova; TS01=laboratorio`. O teste corrigido
comparou o header completo e os dois módulos permaneceram iguais depois do
reinício. A persistência está em `test_persistencia.py`.
O teste HTTPS isolado está descrito em `https/README.md` e ainda não foi
implantado.
