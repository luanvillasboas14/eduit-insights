# Prova supervisionada do #118 (procedimento; não executar sem aprovação)

## Objetivo

Validar o código do #118 numa prova real e supervisionada, com publicação zero, sem alterar a imagem
implantada, o Compose, a agenda, o keepalive ou a API.

**Não provocar desconexão.** A reconexão só é exercitada se a aba já estiver em "Desconectado" por
conta própria. Caso contrário, a prova valida o caminho normal com o código novo, e a reconexão fica
coberta pelos testes: Chromium com HTML sintético mais páginas falsas.

## Isolamento

- **Código:** o #118 é copiado para `/tmp/pr118` **dentro do contêiner em execução** (`docker cp`).
  - A imagem `banco_siaa-executor-linux-executor:latest`, o `/app` e o Compose não mudam.
  - A prova roda com `PYTHONPATH=/tmp/pr118/mfa_totp_test:/tmp/pr118` e `-w /tmp/pr118/mfa_totp_test`.
- **Opções só no processo da prova**, nunca no Environment do serviço:
  - `SIAA_SESSION_PUBLISH=0`;
  - `SIAA_RECONEXAO_WINDOWS_APP=1`.
  - `SIAA_SESSION_URL` vazio e `SIAA_SESSION_TOKEN` ausente.
- **Concorrência:** a prova segura `/estado/prova.lock`. Enquanto isso o renovador informa
  `trava_livre=false`, e a API não atribui execução automática nem manual. Nada precisa ser suspenso.
- **Navegador:** o mesmo Chromium e o mesmo perfil do executor, sem copiar perfil e sem segunda sessão.

## Janela

- Fora de 07:30–08:30 e fora de horário de pico de consulta. Exemplo: começo da tarde, num dia útil
  sem fechamento.
- **Risco a aceitar antes:** um login novo pode encerrar a sessão do SIAA que está publicada. Isso é
  hipótese, não comprovada nem descartada.
  - Se acontecer, o keepalive vê 302 e a renovação automática corrige, com `publicacao=1`, como em
    produção.
  - Por isso, a janela precisa admitir uma renovação automática logo depois.

## Pré-condições (todas obrigatórias; qualquer "não" adia)

1. `renov.py status` mostra `execucao_atual=None`, `episodio=None` e `bloqueado=None`.
2. `prova.lock` livre.
3. Últimos dois pings do keepalive com HTTP 200 nos dois módulos.
4. Nenhum alerta aberto.
5. `docker inspect` do contêiner: a imagem é a implantada (ID anotado), `SIAA_SESSION_PUBLISH=0` e
   `SIAA_RECONEXAO_WINDOWS_APP` ausente.
6. A árvore do #118 copiada confere por SHA-256 com o commit aprovado.
7. Captura passiva da aba (sem clique), registrando o estado inicial: Desconectado, catálogo ou
   recurso aberto.

## Cópias de segurança (antes)

Gravadas em `/var/lib/siaa-retencao/prova118-<data>/`, com chmod 600 e SHA256SUMS:
- cópia de leitura de `renovacao_estado.json`, `renovacao_execucoes.jsonl`, `alertas_estado.json` e
  das últimas 50 linhas de `keepalive_history.tsv`;
- hash das versões de cookie publicadas (`read_module_state`), **sem os valores**;
- `docker inspect` do contêiner, com o Environment filtrado sem segredos;
- `ls -la` e hash de `/estado/renovacao/`;
- captura passiva inicial.

## Execução (uma única vez)

```
docker exec -d -e SIAA_SESSION_PUBLISH=0 -e SIAA_RECONEXAO_WINDOWS_APP=1 -e SIAA_SESSION_URL= \
  -e PYTHONPATH=/tmp/pr118/mfa_totp_test:/tmp/pr118 -w /tmp/pr118/mfa_totp_test <contêiner> \
  sh -c 'python -m canvas_remote.prova_sessao 480 > /estado/prova118.log 2>&1; echo $? > /estado/prova118.rc'
```

- O acompanhamento é feito pelo log e pelo `.rc`, a cada 2 min, sem depender do SSH.
- **Não repetir:** em qualquer parada, preservar o log e terminar ali. Nada de segundo Reconectar,
  nova credencial ou nova prova.
- **Abortar se:**
  - houver qualquer pedido de autenticação fora do padrão;
  - aparecer conta divergente;
  - aparecer tela desconhecida depois de uma credencial.
  - Nesse caso, a prova para sozinha. Não há intervenção manual no navegador.

## Critérios objetivos de aprovação

Todos verificados no `prova118.log` e nos arquivos da API:

| # | Critério | Aprova |
|---|---|---|
| 1 | Código de saída | `rc=0` |
| 2 | Login | linha `login concluido`, até 180 s |
| 3 | Coleta | `academico` e `financeiro` com `http=200`, `provavel_vivo_200_jsf` e `autenticado=sim`; consultas com `login=nao` |
| 4 | Publicação zero | nenhuma linha `publicacao <modulo> ok`; o hash das versões publicadas é o mesmo de antes |
| 5 | Credenciais | no máximo uma de cada (senha local, TOTP local, senha do recurso, TOTP remoto); nenhuma depois de uma parada |
| 6 | Reconexão, se o estado inicial era Desconectado | exatamente uma `acao reconectar unica`; nenhuma `parado desconectado` |
| 7 | Reconexão, se o estado inicial não era Desconectado | nenhuma linha `acao reconectar` |
| 8 | Canvas | nenhuma `parado canvas nao ficou pronto`; nenhum `observado canvas=uniforme_*` seguido de clique |
| 9 | Estabilidade | nenhum `Traceback`; duração ≤ 480 s |
| 10 | Produção intacta | depois da prova: `execucao_atual=None`, nenhum episódio criado pela prova e dois pings HTTP 200 por módulo |

**Reprovação:**
- qualquer item fora do critério;
- uma segunda ação de reconexão;
- credencial além do previsto;
- qualquer publicação.

Uma reprovação não é repetida: vai para diagnóstico.

## Rollback (sempre, aprovada ou não)

1. Confirmar que a prova terminou (`.rc` presente) e que `prova.lock` está livre.
2. `docker exec <contêiner> rm -rf /tmp/pr118`.
3. Mover `/estado/prova118.log` e `.rc` para a retenção.
4. Conferir que a imagem e o Environment do contêiner são os anotados nas pré-condições.
5. `renov.py status` e dois pings do keepalive.
6. Se o keepalive mostrar 302 depois da prova (risco da janela), deixar a renovação automática agir.
   Um Renovar manual só com autorização explícita.

Nada é implantado nesta prova. A implantação do #118 é um passo separado, que depende desta
aprovação: build de imagem nova, troca e rollback pela imagem anotada.
