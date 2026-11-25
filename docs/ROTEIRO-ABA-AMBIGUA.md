# Roteiro: validação ao vivo e rollback do PR #38 (aba ambígua → Rede limpa → requisição nova)

**Não executado.** Este roteiro é para revisão. A causa do 302 de 24/11 continua sendo **hipótese** (requisição
preexistente com cookie anterior ao login); o roteiro só verifica o comportamento novo.

## O que a mudança comprova e o que não comprova
- No caminho da aba ambígua, a coleta limpa a lista da Rede com um clique no botão "Limpar". Ela exige evidência
  **positiva** de lista vazia (o indicador visual confirmado e nenhuma linha do módulo) em duas capturas, e confere
  de novo na captura imediatamente anterior ao Buscar. Depois, clica Buscar uma vez e aceita exatamente uma
  requisição do módulo com HTTP 200. Antes da cópia, confere de novo na própria captura da cópia. `validate_curl`
  e a sonda continuam obrigatórios.
- **Comprova:** a requisição copiada é **posterior à limpeza**, portanto da página e da sessão atuais.
- **Não comprova:** que a requisição foi **causada pelo Buscar**, caso a página gere tráfego automático para a
  mesma URL. Duas requisições do módulo fazem a coleta parar (`trafego_concorrente`), mas uma única requisição
  automática no lugar da do Buscar não seria distinguida.
- Ctrl+L não é usado: o foco e o efeito desse atalho no canvas remoto não foram comprovados.

## Validação pendente: indicador visual de lista vazia (bloqueia o caminho ambíguo)
- `MARCADORES_LISTA_VAZIA` em `collect_flow.py` está **vazio**, porque o texto que o Edge deste ambiente mostra
  com a lista da Rede vazia ainda não foi confirmado. Enquanto estiver vazio, a aba ambígua **para antes de
  qualquer clique** (`aba_ambigua … caminho=limpeza_rede resultado=indicador_nao_confirmado`), sem limpar, sem
  Buscar e sem cópia. O módulo fica sem coleta e o episódio bloqueia como antes.
- A posição do botão "Limpar" também está pendente. O ícone não tem texto e é localizado como o círculo logo à
  direita do ponto vermelho de gravação.
- Para confirmar, quando autorizado: numa prova manual autorizada, fora da agenda e sem publicação, com a Rede
  aberta e filtrada, obter uma captura **sanitizada** do painel da Rede vazio e da barra com o botão "Limpar".
  Registrar o texto normalizado do indicador e a posição do botão, preencher `MARCADORES_LISTA_VAZIA` em outro
  commit revisado e acrescentar um teste com essa captura.

## Pré-condições (antes de qualquer implantação)
1. Head do PR conferido; a base `feat/executor-linux` sem mudanças novas (se houver, revisar antes).
2. Renovações suspensas (`POST /renovacao/suspensao`), sem execução ativa, sem `atual.json` e com a trava
   `prova.lock` livre.
3. Backup da imagem atual do executor com `docker save` e sha256 em `/var/lib/siaa-retencao/<pasta>/`, com o
   contêiner de retenção parado (Exited).
4. Agenda, retries, publicação (`SIAA_SESSION_PUBLISH=0` no serviço) e Inscrições inalterados.

## Implantação (quando autorizada)
1. Merge com `--match-head-commit` e **um** Deploy do Compose `siaa-executor-linux`. Confirmar o disparo pela
   recriação do contêiner antes de qualquer novo clique.
2. Conferir:
   - hash de `collect_flow.py` e `network_panel.py` igual ao da branch;
   - supervisor, Xvfb, Chrome/CDP local e o renovador sondando;
   - volumes `executor_perfil` e `executor_estado`; `/segredos` somente leitura;
   - `SIAA_RENOVACAO=1` e `SIAA_SESSION_PUBLISH=0`.

   **Não fechar o Chrome** (`restart=no`).
3. Retomar as renovações e confirmar que o estado está coerente com a agenda.

## Validação ao vivo (só por execução natural ou prova autorizada)
Sem login, ping, renovação ou publicação forçados. Na primeira renovação natural depois do deploy, ler no log da
execução (`/estado/renovacao/rn-*.log`, só as linhas não sensíveis):

| Situação | Esperado no log | Resultado esperado |
|---|---|---|
| Aba confirmada | `confirmacao … destaque=<modulo>` | Fluxo de antes (pode haver `requisicao 200 ja visivel`); coleta e sonda 200 |
| Aba ambígua, indicador pendente (hoje) | `destaque=ausente`; `aba_ambigua … resultado=indicador_nao_confirmado`; `etapa_interrompida … requisicao nova sem evidencia indicador nao confirmado` | Parada **sem clique, sem cópia**; nada publicado do módulo; o episódio bloqueia como antes |
| Aba ambígua, indicador confirmado, nova encontrada | `aba_ambigua … caminho=limpeza_rede linhas_antes=N linhas_depois=1 resultado=ok`; `requisicao nova <modulo>`; `captura … linha linha_nova` | Coleta e sonda 200; publicação ok |
| Aba ambígua sem evidência | `resultado=` um destes: `botao_limpar_ausente`, `limpeza_malsucedida`, `sem_indicador`, `trafego_antes_do_buscar`, `trafego_concorrente`, `sem_requisicao`, `sem_200`, `lista_ilegivel`; ou `linha_nova=<motivo>` na cópia | Coleta parada **sem cópia**; nada publicado do módulo |

Critérios:
- **Validado:** um caso ambíguo real com `resultado=ok` e sonda 200, depois de o indicador ter sido confirmado.
  Isso também reforça a hipótese do 302, sem comprová-la.
- **Seguro, mas não validado:** caso ambíguo parado sem cópia. Conferir o motivo e decidir; a recuperação é pela
  ação manual da correção A, sem repetir.
- **Falha do PR:** qualquer cópia no caminho ambíguo sem `linha linha_nova` na mesma execução, qualquer clique
  com `indicador_nao_confirmado`, ou publicação de cookie que a sonda não validou.
- O diagnóstico deve conter só contagens, motivos e coordenadas. Conferir que não aparece cookie, cURL, token
  nem CPF.

## Rollback
1. Suspender as renovações; confirmar que não há execução ativa e que a trava está livre.
2. Reverter o merge na `feat/executor-linux` e fazer **um** Deploy do `siaa-executor-linux`. Outra opção é
   recriar o serviço com a imagem retida (`gunzip -c <arquivo> | docker load`, se ela não existir mais; conferir
   o sha256 antes).
3. Conferir que o hash de `collect_flow.py` é igual ao da versão anterior, além dos processos, do CDP e das
   variáveis; retomar as renovações. Não fechar o Chrome.
4. O rollback não mexe na API nem no painel (a correção A continua valendo para a recuperação manual).
