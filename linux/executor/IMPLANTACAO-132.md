# Implantação e volta do #132

Só o executor. API, painel e demais serviços não mudam. Nenhuma variável de ambiente nova. **Exige autorização.**

`C=banco_siaa-executor-linux-executor-1`, `R=/var/lib/siaa-retencao`.

## Antes

1. Fora das 07:20–08:30 e das 22:50–23:10. Os dois módulos com HTTP 200 e `execucao_atual` nula.
2. `feat/executor-linux` em `194b072`; o merge do #132 é o único commit novo.
3. Guardar volumes, `.env` do serviço e compose, como em `$R/pre-recriacao-20261230`.
4. Imagem de volta em arquivo, com `fim` = 0 e SHA-256 conferido: `$R/imagem-194b072-20261230/executor.tar.gz`. As limpezas
   não alcançam arquivos; uma tag sozinha é apagada.

## Implantar

1. Merge do #132 e **um** Deploy do serviço no EasyPanel. A chamada costuma estourar o tempo: não repetir, acompanhar.
2. Conferir:
   - código do servidor no SHA do merge e arquivos da imagem iguais aos do commit;
   - `docker inspect`: `unless-stopped`, `keep=true` no contêiner e na rede `banco_siaa-executor-linux_default`;
   - log com `chrome=pronto` e `renovador=iniciado`, sem `contencao:`;
   - sinal do executor na API em até 1 min e nenhuma renovação iniciada com os módulos em 200;
   - versões do Python (`pip freeze`) comparadas com `versoes-novas.txt`.
3. Dois pings seguidos com HTTP 200 nos dois módulos.
4. Guardar a imagem nova em arquivo.
5. No dia seguinte: contêiner presente depois das 23h e renovação das 07:30 concluída.

## Voltar

Voltar se o executor não der sinal em 5 min, se `contencao:` aparecer ou se a renovação falhar por causa do supervisor.
Uma falha com credencial já enviada **não** se resolve voltando: parar e revisar.

- **Normal:** reverter o merge e um Deploy. Volta a `restart: "no"`, exposto de novo à limpeza das 23h.
- **Se o build falhar:** na pasta `linux/executor` do código em `194b072`,
  `docker load -i $R/imagem-194b072-20261230/executor.tar.gz` e
  `docker compose -p banco_siaa-executor-linux -f compose.yml -f docker-compose.override.yml up -d --no-build`.
  Conferir antes, com `docker inspect`, o nome do projeto e os arquivos nos rótulos `com.docker.compose.*`.

Perfil, estado e segredos não são tocados em nenhum caminho. `/estado/partidas` é ignorado pela versão anterior.
