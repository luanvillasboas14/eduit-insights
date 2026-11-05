# Implantação HTTPS isolada

`session-lab.localhost` permanece apenas como nome local. Não serve para
certificado público no EasyPanel.

O hostname público ainda não está escolhido. Este repositório não tem acesso
de leitura aos domínios do painel, e o gatilho local de deploy não está neste
diretório. Falta a lista de domínios já cadastrados no EasyPanel do servidor,
ou um hostname DNS real que ainda não esteja ligado a nenhum serviço.

## Origem e build

- Repositório: `git@github.com:luanvillasboas14/eduit-insights.git`
- Branch: `lab/siaa-session-https`
- Dockerfile: `lab/session/Dockerfile`
- Compose: `lab/session/https/docker-compose.yml`
- Contexto da imagem: a raiz do repositório
- Revisão do executor: `43f80655addc46d2e2a56732c18f1dfe6e9447a7`
- O token da implantação é somente `SIAA_HTTPS_LAB_TOKEN`, sem valor no Compose.

O serviço novo no EasyPanel é outro Compose, com projeto
`siaa-session-https-lab` e volume `siaa-session-https-lab-cookies`.
A API não publica porta. O proxy encaminha o hostname exclusivo para
`session-api:5056`. A API e o keepalive usam
`SIAA_PROBE_ORIGIN=http://mock-siaa:8080`.

O token é aleatório, fica em `lab/session/https/.env` neste computador e,
no painel, na variável do serviço novo. O arquivo local está fora do git.

## Testes, depois da implantação

Substitua `HOSTNAME` pelo hostname exclusivo. O token vem do ambiente e não
entra na linha de comando.

```
$env:SIAA_HTTPS_LAB_HOST = "HOSTNAME"
$env:SIAA_HTTPS_LAB_TOKEN = ((Get-Content lab/session/https/.env | Where-Object { $_ -like "SIAA_HTTPS_LAB_TOKEN=*" }).Split("=", 2))[1]
curl.exe -sS -vo NUL "https://$($env:SIAA_HTTPS_LAB_HOST)/health"
curl.exe -sS -o NUL -w "sem token %{http_code}`n" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/academico"
curl.exe -sS -o NUL -w "token errado %{http_code}`n" -H "Authorization: Bearer token-errado" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/academico"
curl.exe -sS -w "`npublicacao academico %{http_code}`n" -H "Authorization: Bearer $($env:SIAA_HTTPS_LAB_TOKEN)" -H "Content-Type: application/json" -d "{\"cookie\":\"JSESSIONID=https-lab-academico\"}" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/academico"
curl.exe -sS -w "`npublicacao financeiro %{http_code}`n" -H "Authorization: Bearer $($env:SIAA_HTTPS_LAB_TOKEN)" -H "Content-Type: application/json" -d "{\"cookie\":\"JSESSIONID=lab-financeiro-https\"}" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/financeiro"
curl.exe -sS -w "`nleitura academico %{http_code}`n" -H "Authorization: Bearer $($env:SIAA_HTTPS_LAB_TOKEN)" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/academico"
curl.exe -sS -w "`nleitura financeiro %{http_code}`n" -H "Authorization: Bearer $($env:SIAA_HTTPS_LAB_TOKEN)" "https://$($env:SIAA_HTTPS_LAB_HOST)/session/financeiro"
```

O certificado precisa apresentar `HOSTNAME`. Sem token e com token errado, a
resposta é 401. As publicações respondem `ok=true` com o tamanho do cookie
fictício. As leituras devolvem o header completo gravado.
