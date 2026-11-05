# Teste HTTPS isolado

Este arquivo prepara a próxima etapa. Não foi implantado e não reutiliza o
serviço, o domínio, o volume nem as variáveis já publicados.

Hostname previsto: `session-lab.localhost`.
Token exclusivo: `laboratorio-https-token`.
Volume: `siaa-session-https-lab-cookies`.
Projeto Compose: `siaa-session-https-lab`.
Destino das sondas: `http://mock-siaa:8080`.

A API não publica porta no host. O TLS termina no proxy e o proxy encaminha
para `session-api:5056` dentro da rede deste projeto.

## Proxy no EasyPanel

Criar um serviço Compose novo, com nome diferente do serviço já publicado.
Apontar o domínio novo `session-lab.localhost` somente para esse serviço.
O proxy do EasyPanel emite o certificado desse hostname e encaminha o HTTPS
para a porta 5056 do container `session-api`. A porta 5056 não entra na
publicação do host. As variáveis deste serviço são apenas
`SIAA_SESSION_TOKEN=laboratorio-https-token` e
`SIAA_PROBE_ORIGIN=http://mock-siaa:8080`. O volume montado em `/app/cookies`
é `siaa-session-https-lab-cookies`. Não copiar token, domínio, volume ou
variáveis do serviço existente, e não incluir Supabase nem o painel.

## Testes, quando esse proxy existir

1. Certificado: a conexão TLS ao hostname do laboratório completa e o
   certificado apresenta esse hostname.
2. Autenticação: `GET /health` responde 200; `GET /session/academico` sem
   token e com token diferente de `laboratorio-https-token` responde 401.
3. Publicação: `POST /session/academico` e `POST /session/financeiro` por
   HTTPS, com `JSESSIONID` fictício, respondem `ok=true` e o tamanho enviado.
4. Leitura: `GET` de cada módulo devolve o header completo gravado na
   publicação, inclusive pares além de `JSESSIONID`.
