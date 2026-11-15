# ENTREGA-LINUX-ATUAL — retomada da coleta SIAA no executor Linux

Escrito em 2026-11-14 (~19:55 UTC) a partir do que já foi conferido; nada foi reexecutado para este arquivo.
Itens marcados **[CONFERIR]** podem estar desatualizados. Detalhes e histórico: `HANDOFF-LOGIN-LINUX.md` (seções citadas como §N).

> **Resumo de entrega — 2026-11-15. Estado: correção da hierarquia do menu revisada e commitada localmente (`dcf67ef`); sem
> push, sem deploy, sem validação ao vivo. Não existe execução integrada aprovada no Linux.**
> As seções 2–11 abaixo são anteriores; onde divergirem, vale este resumo e `HANDOFF-LOGIN-LINUX.md` §31–34.
>
> - **Origem = `ca9ed28`; local à frente com `dcf67ef` (correção) e o commit de documentação.** Implantado: `afa489e` (contêiner `81abfe17e1dd`, Playwright 1.65.1, Chromium 158,
>   publicação=0) — **sem** a correção abaixo. Commits e deploys: §33.
> - **Provas integradas (15/11): três, todas rc 1** (§33). Login aprovado nas duas últimas (68–76 s), recuperação de
>   "Desconectado" e botão Verificar por cor exercitados ao vivo; a coleta parou em `academico_menu` nas provas 2 e 3.
>   Resultados de coleta válidos: só os parciais de 14/11 (§31–32).
> - **Causa geral:** a borda da caixa do OCR não representa o recuo da árvore (começa na seta, no ícone ou no texto conforme
>   a leitura e a seleção).
> - **Solução atual (§34):** recuo = início do ícone do item, medido nos pixels, para toda linha do menu; linha sem nó não
>   entra (sem hierarquia, sem clique); o clique continua separado, no texto do rótulo (inclusive o do cabeçalho).
> - **Commitado em `dcf67ef` (`mfa_totp_test/`):** `canvas_remote/collect_flow.py`, `canvas_remote/screen_nav.py`,
>   `test_menu_consultas_ocr.py`; fixture nova `canvas_remote/fixtures/menu_linux/menu_consultas_selecionado_filho_visivel.png`.
> - **Testes:** 121 OK, offline, no contêiner do executor (cópia `/tmp/ciclo7`): `python -m unittest test_menu_consultas_ocr
>   test_canvas_collector_regressao test_desconectado_e_menu test_menu_copia_ocr`. Quatro asserções da rodada anterior foram
>   ajustadas à nova definição do nó (justificativas na §34).
> - **Limitações:** limiares medidos só no canvas Linux (fluxo Windows não retestado); linha selecionada mal lida aparece
>   duplicada com o mesmo recuo; fragmento entre linhas pode encerrar um grupo cedo (para sem clicar). Aceitas após revisão
>   independente (§34, itens 5–7): se os cabeçalhos vizinhos perdessem todos o nó, o grupo do Acadêmico se estenderia
>   (hipótese; ambiguidade ainda impede o clique); `test_2` nega `ambiguo` em vez de fixar o valor (não rodado nesta etapa).
> - **Fora do escopo, sem commit:** `canvas_remote/session_publish.py`, `test_session_publish.py`, `revisao-*`.
> - **Próximo passo:** push, um deploy e **uma** `prova_sessao 480`. Ainda sem prova ao vivo: coleta acadêmica e
>   financeira integradas, fechamento de menu, clique em Buscar do financeiro.
>
> **Revisar primeiro, nesta ordem:** (1) `mfa_totp_test/canvas_remote/screen_nav.py` — `recuo_do_no`, `rotulo_do_cabecalho`,
> `rotulo_da_linha`, `grupo_expandido`; (2) `mfa_totp_test/canvas_remote/collect_flow.py` — `_menu`, `rotulos_selecionados`,
> `open_consulta`; (3) `mfa_totp_test/test_menu_consultas_ocr.py` — `HierarquiaPelosPixelsTest` e
> `SequenciaCompletaNasImagensTest`; (4) `HANDOFF-LOGIN-LINUX.md` §34.

## 1. Objetivo e critério de conclusão
Autenticar no SIAA (login existente, MFA por TOTP) **e** executar **uma** coleta acadêmica + financeira no
executor Linux, com **publicação=0**. Concluído quando: login `siaa_autenticado`; acadêmico com busca carregada e
financeiro com as 3 telas (vencidos, a vencer, pagos) com dados esperados (não só HTTP 200, sem página de login);
cookies/cURL só em memória; nenhuma chamada de publicação. Marcar se a linha 200 da Rede foi nova ou preexistente.

## 2. Código e ambiente
- Checkout local: `C:\Users\Fabio Villas Boas\DEV\eduit-insights-publicacao-producao`, branch `feat/executor-linux`.
- HEAD = `origin/feat/executor-linux` = **`4bd7f56`** (pino do Playwright em `ff3a56b`; supervisor novo `04fb45b`; menu/Rede
  `6211ba9`,`62d060b`,`ef21f4d`). **[CONFERIR]** `git fetch` antes de agir.
- Implantado (EasyPanel `banco/siaa-executor-linux`, deploy 15:56 UTC): contêiner `banco_siaa-executor-linux-executor-1`
  (`1e905fcabe89`), imagem `cd47bdfe1cfc` = código de `4bd7f56`. Versões fixadas e verificadas: **Playwright 1.65.1,
  Chromium 158.0.8127.18**, Python 3.12.16, Tesseract 5.3.0 (modelos eng/por; o efetivo é `eng`). `StopTimeout=45`.
  Outras dependências seguem sem pino (§27). Imagem 159 anterior: `siaa-executor-linux-executor:159-anterior`.
- **O `/app` NÃO tem as duas correções do MFA abaixo.** Backup do perfil (Chromium 158 abriu o perfil real sem recusa):
  volume `siaa-perfil-bkp-20261114-pre158` (sensível; não exportar; §28).

## 3. Alterações locais NÃO commitadas (preservar; sem commit feito)
Correções recentes (§29, testadas em cópia temporária no Linux: `test_aprovar_solicitacao_ocr.py` 18/18):
1. `mfa_totp_test/siaa_login_states.py`: `_OPCAO_CODIGO` tolera o OCR `eng` "usar um cddigo de verificagao" no estado
   `verifique_identidade` (antes: ambíguo → parava).
2. `mfa_totp_test/canvas_remote/login_actions.py`: `botao_verificar_por_cor` (plano B do botão Verificar: caixa azul única +
   rótulo exato lido invertido; só quando o recorte psm 6 não acha) e seu uso em `_enviar_totp.ler()`. **Nunca exercitado ao vivo.**
3. `mfa_totp_test/test_aprovar_solicitacao_ocr.py` (+9 testes) e fixtures reais sanitizadas em
   `mfa_totp_test/canvas_remote/fixtures/login_linux/`: `verifique_identidade.png`, `inserir_codigo_botao_azul.png`.
4. `HANDOFF-LOGIN-LINUX.md`: seções 28–30 ainda sem commit.
**Fora do escopo (não tocar):** `mfa_totp_test/canvas_remote/session_publish.py`, `mfa_totp_test/test_session_publish.py`
(modificados antes desta fase) e os untracked `revisao-*` (zip, resumo, patch).

## 4. Pontos de entrada, logs e evidências
- Login + coleta integrados: `python -m canvas_remote.prova_sessao <prazo_s> [--ate autenticado]` (`--ate autenticado` exige
  publicação=0 e para antes da coleta). Só login: `python -m canvas_remote.login_actions`. Só coleta (sessão já autenticada):
  `canvas_remote.collect_flow` (sem argumentos; usa `run()`); exclusão mútua: `trava_executor.prova_exclusiva` (`/estado/prova.lock`).
- Dentro do contêiner o diretório de trabalho é `/app/mfa_totp_test` (PYTHONPATH `/app/mfa_totp_test:/app`).
- Inicialização/supervisor: `linux/executor/{sessao_virtual.sh,abrir_chrome.sh,lib_sessao.sh,compose.yml,ROTEIRO-EASYPANEL.md}`;
  testes de ciclo de vida em `linux/executor/tests/` (§23–25).
- Logs no volume `banco_siaa-executor-linux_executor_estado` (`/estado`): `prova-20261113T235607Z.*` (login OK),
  `coleta-…T011403Z`, `coleta2-…T015659Z`, `coleta3-…T023246Z`, `coleta4-…T030915Z`, `coleta5-…T191916Z` (login, 83 s),
  `coleta6-…T192418Z`, `coleta7-…T192911Z`, `coleta8-…T194640Z` (retomadas); cada um com `.log/.rc/.ini/.fim`.
- Evidências sanitizadas: `/estado/diagnostics/` (`coleta2-…`, `coleta3-menu-contexto-…`); `canvas_remote/diagnostics/parada-decisao.{png,txt}`
  (em `/app` e em `/tmp/ciclo1`; sobrescritos a cada parada). Scratchpad local da sessão: `…\claude\504285cd…\scratchpad\`.
- **`/tmp/ciclo1` (dentro do contêiner, some se ele for recriado):** cópia de `/app/mfa_totp_test` com as correções 1–3 e
  as fixtures. Uso: `PYTHONPATH=/tmp/ciclo1/mfa_totp_test:/app` (hashes LF: `siaa_login_states.py 498400ecabf2`,
  `login_actions.py 553d72a6e13e`). **[CONFERIR]** se ainda existe.

## 5. Acesso (já configurado; sem conteúdo de credenciais)
- SSH ao host `168.231.99.126` por chave (alias direto no comando `ssh`). Contêiner: `docker exec banco_siaa-executor-linux-executor-1 …`.
- EasyPanel `http://168.231.99.126:3000/projects/banco/compose/siaa-executor-linux` (o usuário faz o login; ícones: Deploy, Stop).
- noVNC somente visualização (porta 6080 só em `127.0.0.1`), túnel local: `ssh -N -L 127.0.0.1:6080:127.0.0.1:6080 168.231.99.126`
  (sugestão: `-o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes`); URL
  `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale&view_only=1`; a senha do VNC é digitada no próprio noVNC.
- Segredos: bind somente leitura `/var/lib/siaa-executor-linux/segredos` → `/segredos` (arquivos `senha`, `totp`, `vnc.pass`).
  Link e conta vêm do Environment do serviço (`SIAA_AVD_URL`, `SIAA_LOGIN_ACCOUNT`). **Não ler nem registrar valores.**

## 6. Provas aprovadas
- Login até SIAA autenticado no Linux (Chromium 158 anterior): 2026-11-13, 69,6 s, rc 0, 7 ações (§12). Windows: coleta integrada e login (AGENTS.md).
- Menu do módulo e Rede: correção do clique por palavras (`6211ba9`) e desseleção do texto da Rede (`62d060b`) abriram a Consulta
  Acadêmica e acharam a linha 200; "Cópia" lida como `cepia` corrigida (`ef21f4d`) com testes no recorte real (§14–22).
- Supervisor: ciclo de vida 33/33 + integração com Xvfb/Chromium reais, recriação com outro hostname e recusas de perfil (§24).
- **Nunca validado no Linux:** o `copiar cURL`/probe e as consultas acadêmica e financeira (a coleta nunca passou de `academico_copia`),
  nem o plano B do botão Verificar ao vivo, nem a coleta com Chromium 158 pós-migração.

## 7. Bloqueios atuais e hipóteses abertas
- **Autenticação do dia 14/11 não concluída** (§29–30): o OCR (`eng`) leu "cddigo" (corrigido, local) e depois o recorte não leu
  "Verificar" (plano B, local). A última retomada (19:46–19:47) parou: após clicar "método de código" a Microsoft mostrou
  "Problema ao verificar sua conta. Tente novamente." (`falha_verificacao_conta`). Nenhum código foi gerado/submetido nessa retomada.
- Hipótese (não provada): transação de login parada ~26 min expirou. Aberta: o plano B resolve o botão ao vivo?
- Salvaguarda existente: iniciar já em "Inserir código" é recusado (`tela antiga de inserir codigo`); não contornar.
- Próximo passo mínimo: um **login novo e completo** (reenvia senhas/TOTPs; pedir autorização explícita ao usuário) com o código
  corrigido (`/tmp/ciclo1` ou, melhor, commit + deploy das correções 1–3), seguido da coleta.
- Credenciais enviadas hoje (sem valores): camada local senha+TOTP 1x, recurso senha 1x, SIAA senha 1x; TOTP do recurso digitado 1x, não submetido.

## 8. Limites de segurança
Publicação=0; `session_publish.py` e seu teste intocados; cookies/cURL só em memória (nunca em log/arquivo/captura); envio único de
senha/TOTP; conta exata; sem login/coleta repetidos por tentativa e erro (máx. 2 ciclos de correção por tarefa); sem alterar versões,
OCR global, arquitetura ou salvaguardas; sem commit/push/deploy sem pedido; sem `docker restart`; sem apagar volumes (perfil, estado,
backup); não tocar nos outros ~29 serviços do host; capturas só sanitizadas (cobrir URL, e-mail, dígitos). Cópia/gravação com `Singleton*`
só pelo procedimento do roteiro.

## 9. Comandos que funcionaram (adaptar prazos; sempre em segundo plano com log + rc no servidor)
- **Login até autenticado:** `docker exec -d -w /app/mfa_totp_test C sh -c 'python -m canvas_remote.prova_sessao 360 --ate autenticado > /estado/X.log 2>&1; echo $? > /estado/X.rc'`.
- **Login + coleta integrados (código do `/app`):** o mesmo com `prova_sessao 480` (sem `--ate`).
- **Código temporário (correções locais):** `docker exec -d -w /tmp/ciclo1/mfa_totp_test C sh -c 'PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/ciclo1/mfa_totp_test:/app python -m canvas_remote.prova_sessao 420 > /estado/Y.log 2>&1; echo $? > /estado/Y.rc'`.
- **Só coleta com a sessão autenticada:** wrapper que usa `prova_exclusiva` e chama `collect_flow.main([])` (modelo: `/estado/coleta3-wrapper.py`).
- Testes no Linux: copiar `/app/mfa_totp_test` para `/tmp/…`, sobrepor arquivos, `PYTHONPATH=<cópia>:/app python -m unittest …`
  (6 erros em `test_canvas_login_actions` já existem na base). Captura sem clicar: `playwright connect_over_cdp` + `refresh()`.

## 10. Conexão móvel instável
Rodar tudo com `docker exec -d` gravando `.log/.rc/.ini/.fim` em `/estado`; consultar com `ssh` curtos (`timeout`, `ServerAliveInterval`).
Se o SSH cair, reconectar e ler o mesmo log; **não** redisparar. Transferências: não usar `cat > f < arquivo` nem `scp` (travam acima de
~100 KB); enviar em pedaços de ~12 KB em base64 por argumento, conferindo tamanho e sha256, ou compactar com gzip; reaproveitar arquivos
com hash válido; manter pacotes no servidor até o fim da tarefa. Queda do túnel noVNC não indica falha do executor.

## 11. Última tela observada — **[CONFERIR]**
2026-11-14 19:47:21 UTC (≈16:47 em Brasília): Edge remoto em "Verifique sua identidade" com a mensagem vermelha "Problema ao
verificar sua conta. Tente novamente." e as opções "Aprovar uma solicitação…" e "Usar um código de verificação"; sem campo de código.
O Chrome externo exibia o aviso "Restore pages?" (irrelevante). O estado pode ter mudado; capturar de novo antes de qualquer ação.
