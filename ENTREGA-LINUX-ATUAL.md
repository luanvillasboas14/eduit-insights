# ENTREGA-LINUX-ATUAL — retomada da coleta SIAA no executor Linux

Escrito em 2026-11-14 (~19:55 UTC) a partir do que já foi conferido; nada foi reexecutado para este arquivo.
Itens marcados **[CONFERIR]** podem estar desatualizados. Detalhes e histórico: `HANDOFF-LOGIN-LINUX.md` (seções citadas como §N).

> **ESTADO EM 22/11 16:24 UTC (13:24 BRT) — #30 e #31 implantados; validação real pendente (§62).**
> - Executor `62204f8` (login herdado na entrada; menu com "Consultas" selecionado). API `4329018`, painel `8aff13c`.
> - Renovação ativa, "aguardando agenda", sem episódio. 1ª execução real: segunda 23/11 07:30 BRT.
> - Rollback: reverter #31/#30 + um deploy (sempre possível), ou a imagem `:pre-herdado-menu`, retida pelo
>   contêiner parado `siaa-retencao-pre-herdado-menu` (a limpeza diária do host, 00:35 UTC = 21:35 BRT, só
>   apaga imagens sem contêiner). Remover a retenção após a validação de 23/11 (§62).
> - Pendentes: #24 (filtro da Rede), #27 (diagnóstico seletivo).

> **ESTADO EM 21/11 11:48 UTC (08:48 BRT) — sessão recuperada após as falhas de login de 20/11 (§61).**
> - Causa: sessão local do Windows App expirada (login Microsoft durante "conectando") e, na tentativa manual,
>   reuso de aba de login de ~9 h ("sign-in timed out"). Nem credencial recusada nem MFA herdado.
> - Recuperação: aba levada ao endereço inicial do Windows App (sem fechar o Chrome: `restart=no`), uma liberação,
>   execução `rn-448fe706…` concluída/completa; acadêmico e financeiro publicados e `disponivel` no keepalive.
> - Pendente (PRs sem deploy): login Microsoft durante "conectando"; transação expirada antes da senha; campos da
>   seletiva na exportação. #24 continua não implantado.

> **ESTADO EM 19/11 18:06 UTC (15:06 BRT) — renovação seletiva por módulo em produção (§60).**
> - Em produção: API/keepalive/insights-api `4329018`, executor `eb90315`, painel `8aff13c`. Rollback: `:pre-seletiva`.
> - A automática renova só o módulo expirado (os dois = um login), publica cada módulo validado, para na 1ª falha,
>   bloqueia/libera por módulo; "Não executado" para módulo pedido e não tentado. Inscrições continua manual.
> - Acadêmico e Financeiro válidos (ping_ok 18:06); renovação ativa, monitorando, sem episódio.
> - Pendente: 1ª execução seletiva real (nenhuma expiração desde o deploy); #24 (filtro financeiro) não implantado.

> **ESTADO EM 19/11 13:23 UTC (10:23 BRT) — incidente do Acadêmico corrigido e recuperado (§59).**
> - Em produção: API/keepalive/insights-api `2236597` (ping com login confirmado por GET), executor `ca620da`
>   (espera do clipboard), painel `814588d`. Rollback: `:pre-ping-get` e `:pre-clipboard`.
> - Acadêmico válido (renovação de 13:19, uma liberação), Financeiro válido (sessão anterior mantida), Inscrições
>   "Atualização manual necessária". Episódio encerrado; renovação automática ativa.
> - Pendente: falha `financeiro_rede` ("filtro da rede nao recebeu o texto") na execução das 13:15; causa da queda
>   do acadêmico não comprovada; Inscrições aguarda cURL manual.

> **ESTADO EM 18/11 19:31 UTC (16:31 BRT) — módulo manual "Consulta de inscrições" em produção (§58).**
> - Em produção: API/keepalive/insights-api `668ebfb`, executor `99c24a1` (inalterado), painel `814588d`.
>   Rollback: imagens `:pre-inscricoes`.
> - Inscrições: sessão cadastrada pelo usuário no card do painel (Testar e Salvar confirmados), formulário
>   `formParametros`; dois ciclos de ping JSF `ping_ok` (19:24 e 19:30 UTC) junto com acadêmico e financeiro.
> - Só atualização manual: quando expirar, o painel mostra "Atualização manual necessária" (colar cURL novo). Fora da
>   renovação automática, que segue só com acadêmico/financeiro.
> - Agenda inalterada (seg–sáb 07:30–23:51, aleatório 5–8 min). Pendente: observar a expiração natural de inscrições.

> **ESTADO EM 17/11 11:20 UTC (08:20 BRT) — correção do canvas implantada e renovação automática concluída (§56–57).**
> - Em produção: API/keepalive/insights-api `8988ad4`, executor `99c24a1` (renovador ativo, publicação do serviço = 0),
>   painel `1f6cadc`. Rollback: imagens `:pre-canvas`.
> - Falha das 07:30 (`canvas_ready`, 30 s, sem credenciais) corrigida; episódio liberado uma vez às ~11:07 UTC.
> - Renovação automática `rn-3b266032…`: rc 0, 240 s, login completo (1 TOTP local + 1 remoto), acadêmico e financeiro
>   válidos (0/0/30), publicação confirmada e sessão validada nos dois; keepalive em `ping_ok` JSF; sem novo episódio.
>   Painel: captura nova 34 ao vivo.
> - Agenda inalterada: seg–sáb 07:30–23:51 America/Sao_Paulo, ping JSF aleatório 5–8 min. Renovação automática ATIVA.
> - Pendente: observar a próxima expiração/reabertura com o código novo; PR #13 (auditoria) aberto.

> **ESTADO EM 17/11 01:27 UTC (16/11 22:27 BRT) — operação autônoma (§54–55).**
> - Em produção: API/keepalive `081a964`, executor `6dff6ee` (renovador ativo, publicação do serviço = 0), painel `441cd55`.
> - Agenda: seg–sáb 07:30–23:51 America/Sao_Paulo, ping JSF, **intervalo aleatório 5–8 min** (versão 2).
> - **Renovação automática ATIVA**, monitorando, sem episódio; renovação assistida aprovada em 16/11 17:41 BRT.
> - Pendente de observação ao vivo: fechamento 23:51 / reabertura 07:30 no modo aleatório e disparo da renovação por
>   expiração natural.
> - **Auditoria sob demanda (só leitura, saída sanitizada, sem SIAA):** do checkout local
>   `ssh 168.231.99.126 'HORAS=36 python3 -' < ops/auditoria_conexao_siaa.py` (branch `ops/auditoria-conexao-siaa`).
>   Mostra agenda, ciclos fora da janela, fechamentos/reaberturas, saúde dos módulos e do executor, renovações (gatilho,
>   resultado, bloqueio) e vínculos de publicação.
> - **Exportar diagnóstico:** painel → pasta TI → "Conexão SIAA" → card "Diagnóstico" → período (6 h, 24 h, 3 dias, 7 dias)
>   → "Exportar diagnóstico (JSON)" (só admin; só lê registros).
> - Desativar/suspender: mesma página, card "Renovação automática" ("Desativar renovação automática" ou "Suspender novas
>   renovações"). Voltar ao intervalo fixo: editor da agenda → Intervalo "Fixo" (180 s) → Salvar.

> **Publicação vinculada em produção — 16/11 14:23 UTC (§50).** API `6b144be` (merge do PR #4; session-api, keepalive e
> insights-api recriados num único Deploy, código e dependências conferidos) e executor `7db58c1` (cliente `0099978`). Prova
> **p10 rc 0**: login remoto completo (1 TOTP), acadêmico e financeiro válidos (0/0/30); **publicação confirmada nos dois**
> (financeiro `vinculo=sonda_da_publicacao`); sessão validada pela sonda e pelo keepalive (`disponivel`). Painel: consulta ao
> vivo, captura nova 31. Publicação permanente 0. Imagens anteriores em `:pre-vinculo`. Atenção: semeadura manual externa
> pela página da API às 14:18 (autor não identificado), substituída pela publicação do executor.

> **Estado em 2026-11-16 (consolidado; §43–45 do handoff).** Prova p8 com publicação no processo, código `40f72c4`:
> login remoto completo e todas as consultas válidas (acadêmico carregado; financeiro 0 vencidos · 0 a vencer · 30 pagos).
> Publicação **acadêmica confirmada**; **financeira inconclusiva** (`incerto`, sem reenvio, motivo não registrado na p8).
> **Painel validado por consulta ao vivo** (captura nova 29), o que prova o funcionamento, não a origem da sessão financeira.
> **rc 1 original da p8 preservado.** Implantado: `40f72c4` (publicação 0 no serviço). Só local, sem push: `bc92797` (motivo
> padronizado do `incerto`, §45) e o commit de documentação seguinte. Local sem commit: trava de MFA herdado (§42).

> **Missão noturna 16/11 05:00–05:08 UTC (§49): BLOQUEADA antes do deploy.** Commits revisados e enviados: API `582c971`
> (PR luanvillasboas14/eduit-insights#4, sem merge), executor `0099978` (`feat/executor-linux`). Testes: API 65 OK, cliente 78
> OK; 3 revisões independentes sem bloqueador (1 defeito achado e corrigido). Bloqueio: o Deploy do Compose `eduit_insights`
> recria também o `insights-api` (fora da autorização). Nada implantado, nenhuma prova; produção inalterada (API `4c397e7`,
> executor `51164aa`, publicação 0). Decisão pendente: aceitar a recriação do `insights-api` ou separar o Compose.

> **Solução proposta (§48, offline, sem commit):** contrato de publicação vinculada na session-api (`main 4c397e7`):
> `publicacao_id` + registro `{id, origem, hash}` sob a trava; a sonda herda o vínculo só pelo CAS; o cliente confirma pela
> leitura idêntica ou pelo vínculo consistente da sonda. Outra escrita → `divergente`, mesmo com o mesmo `JSESSIONID`. API 42 OK,
> cliente 78 OK, ponta a ponta OK; retrocompatível. Requer deploy da API (session-api + keepalive) e depois do executor.

> **Causa do `incerto` financeiro (§47, comprovada offline):** a session-api de produção sonda o SIAA **dentro do POST** e
> regrava o arquivo com os cookies da sonda antes da leitura de volta; qualquer cookie auxiliar alterado gera
> `mesmo_jsessionid_cabecalho_diferente`. Variante exata da p8/p9 sem evidência. Correção local só de diagnóstico
> (`sonda_api=` na linha do `incerto`), sem commit. Confirmar de verdade exige mudança na API.

> **Atualização 2026-11-16 04:37 UTC (§46).** Implantado **`51164aa`** (contêiner `9328e6d09c9c`, publicação 0). Prova **p9**
> com publicação no processo: login local e remoto completos (TOTP 1x cada), acadêmico e financeiro válidos (0/0/30);
> publicação **acadêmica confirmada**, financeira **`incerto` — `mesmo_jsessionid_cabecalho_diferente`, leitura HTTP 200**
> (sem reenvio). Painel: consulta ao vivo com **captura nova 30** (Buscar = cache 29). **rc 1 mantido.** Trava de MFA herdado
> segue local, fora do build.

> **Resumo de entrega — 2026-11-15 16:35 UTC. Estado: duas provas integradas APROVADAS seguidas no Linux (p5 e p6, rc 0),
> ambas com o SIAA já autenticado. Ainda não é prova de login novo seguido de coleta nem do clique em Buscar.**
> As seções 2–11 abaixo são anteriores; onde divergirem, vale este resumo e `HANDOFF-LOGIN-LINUX.md` §31–39.
>
> - **Código implantado = origem = `7cb3bab`** (contêiner `61b3801ffedd`, imagem `38186ec184ec`, Playwright 1.65.1,
>   Chromium 158.0.8127.18, publicação=0; hashes do `/app` conferidos). Correções em uso: hierarquia do menu (`dcf67ef`, §34)
>   e âncora da aba Rede com parada diagnosticada (`97d08dd`, §36–37).
> - **Prova p5** (`python -m canvas_remote.prova_sessao 480`, sem wrapper nem preparo manual; logs `/estado/p5-20261115.*`):
>   16:13:32–16:15:34 UTC, **121,1 s, rc 0, nenhuma intervenção externa**, publicação=0, log sem valores de cookie/cURL.
>   - Acadêmico: `buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4`; probe cookie=sim, HTTP 200.
>   - Financeiro, três consultas: `buscar_financeiro_aluno http=200 login=nao vencidos=0 a_vencer=0 pagos=30`; probe
>     cookie=sim, HTTP 200.
> - **Ressalvas da p5 (não generalizar):**
>   - o **SIAA remoto já estava autenticado**: login de 12,4 s só com link direto, Conectar, senha do recurso 1x e Entrar;
>     0 ações remotas, nenhum TOTP. **Não prova login novo** (o login completo foi aprovado em separado na p4, §35, e em 13/11).
>   - as **linhas 200 eram preexistentes** nos dois módulos (`requisicao 200 ja visivel`) e **Buscar não foi clicado**.
>   - não se sabe se a aba Rede foi achada pelo recorte antigo ou pela releitura da tela inteira (o log não diz).
> - **Repetição p6** (§39), sem deploy, a partir do estado deixado pela p5 (financeiro aberto, Rede filtrada em tesouraria),
>   depois de pré-checagem só de leitura: 16:31:03–16:32:48 UTC, **104,7 s, rc 0**, nenhuma intervenção, publicação=0.
>   **Nenhuma ação de autenticação** (sem Conectar, senha ou TOTP). Passagem financeiro → acadêmico → financeiro; acadêmico
>   `found=sim loaded=sim http=200 login=nao iframes=4`; financeiro `http=200 login=nao vencidos=0 a_vencer=0 pagos=30`.
>   **Linha 200 preexistente** nos dois módulos (registrada como `requisicao 200 ja visivel`) e **Buscar não clicado**.
> - **Histórico do dia:** p1–p3 (§33) rc 1; p4 (§35) rc 1 em `financeiro_rede` com login completo aprovado (117,8 s) e
>   acadêmico validado; causa investigada na §36 (aba Rede não lida no recorte de `_rede`) e corrigida na §37.
> - **Testes:** `xclip` herdando a saída corrigido em `426ab00` (ainda não implantado). Pendente:
>   `test_modo_autenticado_para_antes_da_coleta` falha por ordem de execução também no código-base (§40).
> - **Marco da publicação única (§41): NÃO concluído.** Implantado `bb0a7ca` (contêiner `ea0853275026`, publicação 0 no
>   serviço); token em `/segredos/session_token` (cópia sem exibição); `/availability` = `expirada`. Prova p7 com publicação
>   só no processo: **rc 1, parada no login remoto** (`aprovar_solicitacao`, link "Não consigo usar meu aplicativo Microsoft
>   Authenticator agora" não localizado; um pedido de aprovação foi enviado ao Authenticator). **Sem coleta e sem
>   publicação**; painel não conferido. Diagnóstico em `/estado/diagnostics/p7-20261115-parada-decisao.*`. Método por
>   processo documentado em `linux/executor/ROTEIRO-EASYPANEL.md`.
> - **Causa da parada da p7 (comprovada offline, 15/11 ~17:50–18:00):** na releitura da faixa abaixo do título, o OCR leu a
>   linha do link como `consigo usar meu aplicativo microsoft authenticator` (caixa em x=813), sem o "Não"; na fixture que
>   funcionou ela sai `n o consigo usar meu aplicativo microsoft authenticator` (x=786). A regra `n[ad ]?o consigo usar`
>   recusava a linha (`faixa_achados=[]`, `ponto=None`). Não foi redação, quebra de linha, recorte nem posição (título e
>   faixa idênticos). **Reproduzido na própria captura sanitizada da p7** (não é simulação).
>   **Correção em commit local `5e0d58e` (sem push, NÃO implantada):** `siaa_login_states.linhas_metodo_alternativo_na_faixa` aceita, só na faixa ancorada ao
>   título, também a linha que **começa** por "consigo usar" e cita "authenticator"; unicidade e título continuam
>   obrigatórios; a classificação da página e as demais regras não mudam (`canvas_remote/login_actions.py` usa a nova função
>   só na faixa). Fixture `canvas_remote/fixtures/login_linux/aprovar_solicitacao_sem_nao.png` (= diagnóstico sanitizado da
>   p7) e 5 testes em `test_aprovar_solicitacao_ocr.py` (ponto no link na captura real; regra antiga recusava; sem
>   "authenticator" ou fora do início não conta; duas linhas → sem ponto; sem título → sem ponto).
>   **Testes** (contêiner, cópia `/tmp/ciclo11`): `test_aprovar_solicitacao_ocr` **aprovado** (todos, incluindo os 5 novos).
>   `test_canvas_login_actions` **não aprovado**: 6 erros, os mesmos do código-base (fixture ausente em
>   `_imagem_sanitizada`); são preexistentes e não validam nem invalidam esta correção.
>   **Próximo passo:** push de `5e0d58e` e do commit de documentação, deploy e nova tentativa do marco (uma prova com
>   publicação só no processo), quando autorizados.
> - **Código implantado vs. local:** implantado = **`bb0a7ca`** (contêiner `ea0853275026`, publicação 0 no serviço). Só local
>   (commits sem push): **`5e0d58e`** (link do Authenticator) e o commit de documentação seguinte. O executor em produção
>   ainda tem a regra antiga do link e pararia da mesma forma na tela de aprovação.
> - **Marco da publicação, rodada de 16/11 00:47–01:06 UTC (§42): BLOQUEADO antes da prova.** Push `bb0a7ca..40f72c4` e
>   deploy (contêiner `dc95d567c084`, código `40f72c4`, publicação 0). A prova **não** foi disparada: a tela remota só é vista
>   depois de conectar, e o código implantado retomaria a "Aprovar solicitação" deixada pela p7 (proibido). Trava preparada
>   **localmente, sem commit, não implantada**: `tela_de_mfa_herdada` para na primeira leitura remota de uma etapa pós-senha.
>   Novos testes OK; 6 erros preexistentes em `test_canvas_login_actions` (não são aprovação). Sem credenciais enviadas, sem
>   publicação; API de produção segue `expirada`.
> - **Código implantado vs. local (atualizado):** implantado = **`40f72c4`** (inclui `5e0d58e`). Só local, sem commit: a trava
>   de MFA herdado (`login_actions.py` e 2 testes).
> - **Prova p8 com publicação (§43), 16/11 02:32:53–02:36:00 UTC, código `40f72c4`: rc 1 — PARCIAL.** Login remoto completo
>   (7 ações, TOTP 1x; link do Authenticator localizado). Acadêmico e as três consultas financeiras **válidos** pelo conteúdo;
>   linha 200 **nova** no acadêmico, preexistente no financeiro. Publicação: **acadêmico confirmado (`ok`)**, **financeiro
>   `incerto`** (sem reenvio). Painel **não conferido**. Serviço segue com publicação 0. Observação prévia da tela remota:
>   login inicial do SIAA (a tela herdada da p7 não existia).
> - **Classificação do `incerto` (§44):** **funcionamento confirmado** — o painel consultou o SIAA ao vivo às 02:41 UTC
>   (`?refresh=1`, captura nova 29) com as sessões servidas pela API: acadêmico e financeiro (0/0/30) sem login. **Publicação:**
>   acadêmico confirmado; financeiro com **origem inconclusiva** (o `/history` só tem ciclos do keepalive: expirado 02:34:37 →
>   vivo 02:37:38, sem escrita registrada entre o POST e a leitura de volta). rc 1 da p8 mantido.
> - **Fora do escopo, sem commit:** `revisao-*`.
> - **Ainda sem prova ao vivo no Linux:** login remoto completo seguido de coleta **e publicação confirmada nos dois módulos**
>   na mesma execução com rc 0 (a p8 fez login completo, consultas válidas e linha 200 nova no acadêmico, mas terminou rc 1
>   pelo financeiro `incerto`); desconexão do cliente seguida de coleta. Exercitar só quando esses
>   estados ocorrerem e forem observados numa pré-checagem, sem provocá-los.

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
