# HANDOFF — Login do executor Linux

Registro de retomada. Complementa o `AGENTS.md` (decisões) sem repeti-lo.

**Convenção de evidência neste documento**

- **Validação real**: execução ponta a ponta no ambiente indicado.
- **Teste com captura**: teste automatizado sobre imagem gravada; não prova o ambiente real.
- **Hipótese**: não confirmada.
- Tudo o que vem do "histórico informado" é relato do responsável, **não reverificado nesta sessão**.

## 1. Estado conferido (2026-11-13, somente leitura, verificado nesta sessão)

- Pasta: `C:\Users\Fabio Villas Boas\DEV\eduit-insights-publicacao-producao` (worktree).
- Branch: `feat/executor-linux`, em sincronia com `origin/feat/executor-linux`.
- HEAD: `1ee81c0` — "fix(executor): decide e localiza o alvo na mesma observacao".

### Alterações locais sem commit (estado antes dos commits; ver seção 10)

Modificados:
- `mfa_totp_test/canvas_remote/login_actions.py` — `faixa_metodo_alternativo` e `ponto_metodo_alternativo` (link "Não consigo usar o Authenticator" na tela Aprovar solicitação, com releitura de uma faixa abaixo do título); `observar` usa essa função para o estado `aprovar_solicitacao`.
- `mfa_totp_test/siaa_login_states.py` — `titulo_aprovar_solicitacao` e `linhas_metodo_alternativo`; regex tolerante às variantes de OCR observadas; o classificador aceita a tela pelo título mais evidência do Authenticator.
- `mfa_totp_test/canvas_remote/session_publish.py` e `mfa_totp_test/test_session_publish.py` — **outro escopo** (ver seção 7).

Não rastreados:
- `mfa_totp_test/canvas_remote/fixtures/login_linux/` (5 capturas: `aprovar_entrada`, `aprovar_solicitacao`, `entrar_office365`, `escolha_conta`, `insira_senha`).
- `mfa_totp_test/test_aprovar_solicitacao_ocr.py`.
- Material de revisão: `revisao-feat-executor-linux.zip`, `revisao-resource-connect-resumo.txt`, `revisao-resource-connect.patch`.

## 2. Objetivo e arquitetura (histórico informado)

**Objetivo:** migrar para o executor Linux a automação SIAA que já funciona no Windows, preservando autenticação, coleta e gerenciamento de sessão. Não é reescrita geral.

**"Canvas"** é a imagem da sessão remota do Windows App/AVD. Não tem relação com a plataforma educacional Canvas.

Duas camadas:
- **Página externa do Windows App:** elementos HTML acessíveis por Playwright.
- **Windows remoto desenhado no canvas:** controles internos localizados por imagem/OCR. O Playwright MCP não os transforma em elementos DOM.

O executor Linux já usa Chromium **headed** com Xvfb. Headless **não** deve ser tratado como causa estabelecida das falhas atuais.

## 3. O que já foi comprovado no Windows (histórico informado)

- **Validação real:** provas anteriores validaram o fluxo completo de autenticação.
- **Validação real:** a prova de 10/11 validou coleta acadêmica e financeira, publicação e conferência no painel. Essa execução **começou com o SIAA já autenticado**: não atribuir a ela uma autenticação nova.
- Conclusão: o fluxo funcional existe. O objetivo atual é validá-lo no Linux.

## 4. O que já foi comprovado no Linux (histórico informado)

**Infraestrutura:** montada no EasyPanel, serviço `siaa-executor-linux`, com navegador, Xvfb, CDP, perfil e estado persistentes e segredos montados separadamente.

**Última prova real (validação real), commit `1ee81c0`, 117,4 s, código 1:**
- Login Microsoft externo com senha e TOTP funcionou.
- Conectar e senha do recurso funcionaram.
- Canvas remoto abriu.
- Office365 foi clicado.
- Conta exata confirmada e selecionada.
- "Use sua senha" localizado e acionado.
- Senha do SIAA enviada uma única vez.
- A tela seguinte, "Aprovar solicitação de entradas", ficou **desconhecida**; houve parada sem reenvio.

**Ainda não comprovado no Linux:** método alternativo → TOTP → SIAA autenticado → coleta → publicação. **Publicação permanece 0.**

## 5. Diferenças de ambiente: navegador, versão e idioma

Matriz **observada anteriormente**, não inventário atual:

| | Linux | Windows |
|---|---|---|
| Navegador | Chrome for Testing 158, Playwright 1.65.1 | Chrome 157 / Edge 157 |
| Tesseract | 5.3.0 | 5.4.0 |
| Idiomas instalados | `eng`, `osd`, `por` | dados adicionais em `%LOCALAPPDATA%\tessdata` |
| Idioma efetivo do OCR | só `eng` | `por+eng` |

O diagnóstico relatou que `_tesseract_lang()` não selecionava o `por.traineddata` do Linux (`/usr/share/tesseract-ocr/5/tessdata`), embora instalado.

Na mesma captura (teste com captura):
- Linux com `eng`: título lido como "Aprovar solicitagao de entradas", classificado como desconhecido.
- Linux com `por+eng`: estado reconhecido corretamente.
- Windows: título reconhecido corretamente.
- A leitura da página inteira não achou o link do Authenticator em nenhum dos idiomas no Linux; foi necessário um recorte.

**Cautelas (hipóteses não confirmadas):**
- Não concluir que a versão do Tesseract, isoladamente, causou a diferença: versão **e** idioma efetivo eram diferentes.
- Houve problemas de compatibilidade de navegador no projeto, mas a diferença 157/158 **não** é causa comprovada desta falha de OCR.
- **Não** atualizar ou igualar versões, trocar navegador ou alterar globalmente o idioma como tentativa genérica. Mudança desse tipo exige evidência e validação próprias.

## 6. Correção pendente e testes

A correção local:
- aceita somente variantes de OCR observadas no título e no link;
- exige evidência adicional da tela do Authenticator;
- procura o método alternativo numa faixa abaixo do título;
- mantém a validação da conta.

Testes (relatados, não reverificados):
- **Teste com captura:** 9 testes novos passaram no contêiner com Tesseract 5.3.0 e idioma padrão `eng`. Também houve testes relatados com `por+eng`.
- As suítes existentes no Linux: 163 testes, 6 erros e 9 pulados, **igualmente na base e na cópia corrigida**. A hipótese de ausência da fonte Arial **não foi confirmada** pelos tracebacks.
- A execução direta de `observar` via stdin **não ocorreu** (faltou `docker exec -i`). Não registrar como validação concluída. Os testes com a fixture correspondente passaram.
- **Estado (relato anterior):** correção sem commit e sem deploy. Atualizado na seção 10.

## 7. Aprendizados para evitar repetição (histórico informado)

- OCR duplicado e observador também fazendo OCR causaram disputa de CPU e grandes atrasos. O observador deve apenas capturar imagens.
- Houve outra demora, distinta: requisições Microsoft de políticas e FederationProvider terminaram em timeout após ~271 s. Isso não comprova indisponibilidade mundial.
- SSH/SCP teve timeouts intermitentes. Não confundir transferência pendente com teste em execução.
- Deploy recria o navegador; preservar o perfil não garante preservar a aba.
- O campo de código na escala Linux teve teste com **imagem reduzida**; isso não substitui captura real dessa etapa no Linux.
- O portal usado no teste ponta a ponta era **sintético**; não é prova de SIAA autenticado no Linux.

## 8. Escopo e próximo passo

**Fora do escopo:** `session_publish.py` e `test_session_publish.py` têm alterações locais de outro escopo. Preservar e excluir do trabalho de login (não mexer, não testar, não commitar junto). Publicação permanece em **0**.

**Próximo passo:** um único deploy (login + noVNC), criação da senha do VNC e **uma única prova real delimitada** até o SIAA autenticado, com publicação=0. Deploy e login só com pedido explícito. Detalhes na seção 10.

## 9. Cuidados

- Não ler nem exibir segredos (`senha`, `totp`, cookies).
- Não atualizar navegador, Playwright, Tesseract ou idioma global como correção genérica.
- Não usar o Playwright MCP em disputa com o navegador do executor.
- Não transformar hipótese em fato nem reiniciar análises já documentadas.

## 10. Atualização 2026-11-13 — validação e commits

### Validação executada (resultados reais desta sessão)

Em imagem de teste `siaa-visual-teste:tmp` construída do diretório de trabalho, no host Docker do Easypanel (imagem, contêineres e pastas de teste removidos depois; sem perfil, estado ou segredos reais; executor real intocado):

- **Login (teste com captura, Tesseract real):** os 9 testes de `test_aprovar_solicitacao_ocr.py` passaram (9 OK em 12,1 s) em cópia temporária de `/app/mfa_totp_test`. Tesseract **5.3.0**; idiomas instalados `eng`, `osd`, `por`; idioma efetivo padrão **`eng`** (os testes forçam `eng` e `por+eng` por patch interno; nada global foi alterado). Isso **não** é validação real da tela no Linux.
- **Teste parcial local (Windows):** 5/5 testes de texto de `TituloAprovarSolicitacaoTest` com `cv2` simulado; o ambiente local não tem `cv2` nem Tesseract. Não vale como teste de OCR.
- **Visualização noVNC (teste na imagem, senha descartável só do teste):**
  - Pacotes: `x11vnc 0.9.16-9`, `novnc 1:1.3.0-1`, `websockify 0.10.0`; `/usr/share/novnc/vnc.html` existe e é o arquivo procurado por `sessao_virtual.sh`.
  - Sem `vnc.pass`: `inspecao=sem_vnc`; nenhum `x11vnc`/`websockify`; Xvfb `:99`, Chromium (`DISPLAY=:99`) e CDP (HTTP 200) normais.
  - Com `vnc.pass`: `x11vnc -display :99 -localhost -viewonly` e `websockify` no ar; 5900 e 9222 só em `127.0.0.1`; 6080 em `0.0.0.0` do contêiner (a publicação no Compose limita o host a `127.0.0.1`).
  - `vnc.html` HTTP 200; WebSocket 101 com banner `RFB 003.008`; `x11vnc -Q viewonly` = `viewonly:1`; `-Q display` = `:99`; CDP seguiu 200.
- **Não validado:** autenticação VNC completa e envio de teclado/mouse, renderização no navegador, e a ligação real `127.0.0.1:6080` depois do Compose reescrito pelo EasyPanel (conferir com `docker port` após o deploy). O aviso do build sobre `SIAA_SECRET_DIR` já existia.
- Incidente de limpeza: um `tar -x` órfão da tentativa anterior (meu, confirmado pela linha de comando) ficava parado no contêiner do executor; foi encerrado e `/tmp/aprovar_teste_*` sumiu. Envios por `cat | ssh` do Git Bash travam; funcionou `ssh host 'cat > arquivo' < arquivo`.

### Commits (branch `feat/executor-linux`, sem push)

1. Login: `login_actions.py`, `siaa_login_states.py`, `test_aprovar_solicitacao_ocr.py`, fixtures `login_linux/`.
2. Visualização noVNC: `Dockerfile`, `compose.yml`, `sessao_virtual.sh`, `ROTEIRO-EASYPANEL.md`, remoção de `compose.inspecao.yml`.
3. Documentação: `CLAUDE.md` e este handoff.

Ficam fora, sem commit: `session_publish.py`, `test_session_publish.py` e `revisao-*`.

### Procedimento do deploy e da prova (proposto, não executado)

1. Deploy único do `siaa-executor-linux` pelo EasyPanel (recria o contêiner e o navegador; o perfil persiste, a aba pode não). `SIAA_SESSION_PUBLISH=0` já é o padrão do Compose. Depois, `docker port` deve mostrar `127.0.0.1:6080`.
2. No host, criar `vnc.pass` sem exibir a senha (comando no `ROTEIRO-EASYPANEL.md`, seção noVNC) e recriar o serviço para o `x11vnc` subir.
3. Túnel `ssh -N -L 127.0.0.1:6080:127.0.0.1:6080 168.231.99.126` e abrir `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale&view_only=1`.
4. Uma única execução da prova (`python -m canvas_remote.prova_sessao <limite_s>`, conforme o AGENTS.md; o comando exato para o Linux não está no roteiro), parando no SIAA autenticado, sem gravar cookies e com publicação=0.

## 11. Deploy de 97cfbb1 e falhas de reinício (2026-11-13, verificado nesta sessão)

- Push de `97cfbb1` e um deploy pelo EasyPanel (projeto `banco`, serviço `siaa-executor-linux`, repositório SSH, branch `feat/executor-linux`, `/linux/executor`, `compose.yml`) criaram o contêiner novo. Depois do deploy: `SIAA_SESSION_PUBLISH=0`, volumes `…_executor_perfil` e `…_executor_estado` mantidos, `/segredos` somente leitura, CDP 200 e porta `127.0.0.1:6080` (só loopback no `docker port` e no `ss`). Sem `vnc.pass`, `inspecao=sem_vnc`.
- A senha do VNC foi criada no host com `x11vnc -storepasswd` (`vnc.pass`, modo 600). A primeira tentativa se perdeu porque foi digitada na aba que rodava o túnel (`ssh -N -L`): túnel e criação da senha precisam de abas diferentes.
- **Falha 1 — `docker restart` derruba o executor.** O reinício reaproveita o sistema de arquivos do contêiner: `/tmp/.X99-lock` e o socket `/tmp/.X11-unix/X99` do boot anterior continuam lá. O Xvfb recusa subir ("Server is already active for display 99"), mas `sessao_virtual.sh` só espera o socket existir e segue; o Chromium falha com "Missing X server or $DISPLAY", o CDP não responde (`cdp=nao`) e o script encerra (`restart: "no"`, exit=1). Fato comprovado por `xvfb.log`, `chrome.log` e pelos logs do contêiner.
- **Falha 2 — trava do perfil Chromium.** O contêiner parado foi removido (só ele, sem volumes) e o EasyPanel criou outro. O Chromium também não subiu: `The profile appears to be in use by another Chromium process (16) on another computer (8b871085733c)`. O volume `/perfil` guarda `SingletonLock -> 8b871085733c-16` (hostname do contêiner removido), `SingletonCookie` e `SingletonSocket`, deixados por um Chromium que não encerrou limpo. Sem ferramenta de diálogo no contêiner, o Chromium sai. Hipótese razoável, não provada isoladamente: o deploy de 22:41 funcionou porque o contêiner anterior terminou de forma limpa e removeu as travas.
- **Correção futura (não aplicada, sem código alterado nesta recuperação):** em `sessao_virtual.sh`, antes de remover `/tmp/.X99-lock` ou o socket, verificar se existe um Xvfb realmente ativo no display (por exemplo, o processo ou a conexão ao socket); só remover se estiver órfão. Antes de iniciar o Chromium, tratar `SingletonLock`/`SingletonCookie`/`SingletonSocket` do perfil da mesma forma: remover apenas se o processo apontado (hostname e pid) não estiver vivo neste contêiner. Não usar `rm` indiscriminado.
- Evitar `docker restart` do executor; recriar pelo EasyPanel só depois de encerrar o Chromium de forma limpa.

### Recuperação concluída (verificada nesta sessão)

- Confirmado antes de agir: nenhum contêiner em execução usava `…_executor_perfil`; o único contêiner (parado, exit 1) foi removido sem volumes; o contêiner dono da trava (`8b871085733c`) já não existia. Removidos do `/perfil` só os três links exatos `SingletonLock`, `SingletonCookie` e `SingletonSocket` (os 42 itens restantes do perfil ficaram). Depois, um Deploy do EasyPanel recriou o executor (código `97cfbb1`, sem `docker start`/`restart`).
- Resultado: contêiner no ar; `SIAA_SESSION_PUBLISH=0`; volumes e `/segredos` (somente leitura) preservados; `Xvfb :99`, Chromium com CDP 200; `x11vnc -display :99 -localhost -viewonly` (`-Q viewonly` = 1) e `websockify` ativos; `docker port` e `ss` mostram `127.0.0.1:6080` apenas; `vnc.html` 200 e WebSocket com banner `RFB 003.008` dentro do contêiner e por um túnel novo.
- Túnel antigo: um `ssh -N -L` aberto antes da recriação deixou de responder (timeout) e precisa ser reiniciado (Ctrl+C e rodar de novo).

## 12. Prova real única até SIAA autenticado (2026-11-13, executada e verificada nesta sessão)

**Resultado: SUCESSO, código de saída 0.** Publicação=0; sem coleta e sem publicação.

- Comando: `python -m canvas_remote.prova_sessao 360 --ate autenticado` (interface conferida em `prova_sessao.py`: prazo posicional e `--ate autenticado`; este modo exige `SIAA_SESSION_PUBLISH=0` e termina antes da coleta). Executada no contêiner `banco_siaa-executor-linux-executor-1` (código `97cfbb1`, id `0cc6d31bd015`).
- Início 23:56:07 UTC, fim 23:57:17 UTC. Duração da execução: **69,6 s** (limite 360 s). Última etapa comprovada: `concluido siaa autenticado acoes 7`, `parado antes da coleta`.
- Identificação para retomada: log `/estado/prova-20261113T235607Z.log` e código `/estado/prova-20261113T235607Z.rc` (volume `…_executor_estado`). Nenhuma outra prova foi iniciada; antes e depois não havia processo de prova ativo.
- Pré-condições conferidas antes de iniciar: executor no ar, CDP 200, `SIAA_SESSION_PUBLISH=0`, nenhuma prova ativa. A aba atual do Chromium estava em `windows.cloud.microsoft` (sessão sem login); o fluxo reaproveitou o navegador já ativo (`chrome ja_ativo`), sem relançá-lo.
- Etapas executadas (7 ações): Conectar; Entrar do recurso (senha do recurso preenchida do cofre); Office365; conta institucional (conta exata confirmada); "Use sua senha"; senha do SIAA (envio único); método alternativo ("Não consigo usar o Authenticator", link localizado pela faixa, `origem=faixa`); método de código; TOTP (campo e botão localizados pelo recorte, TOTP gerado e enviado uma vez, clique em Verificar). Transições observadas: `entrar_office365 → escolha_conta → aprovar_entrada → insira_senha → aprovar_solicitacao → verifique_identidade → inserir_codigo → siaa_autenticado`.
- Evidência (sanitizada; o log só traz estados e contagens, sem valores de senha nem TOTP): `observado remoto estado=siaa_autenticado ambiguo=nao` seguido de `concluido siaa autenticado acoes 7`.
- Não executado: coleta acadêmica/financeira, publicação, login por outro caminho, segunda tentativa. Não houve falha, então não houve análise de captura de decisão.
- Observações: a correção de login (`9dea6f6`) cumpriu o objetivo: "Aprovar solicitação" foi reconhecida com o OCR padrão (`eng`) e o link foi achado pela faixa abaixo do título. A leitura "ambíguo=sim" apareceu só em quadros transitórios e foi tratada como espera, sem ação. O noVNC e o túnel existentes não foram tocados.
- Este resultado é **uma** execução com sessão inicial limpa; não prova repetibilidade nem a coleta no Linux.

### Revisão independente de inicialização (subagente somente leitura; proposta, nada aplicado)

Achados adicionais além dos incidentes da seção 11:
- `sessao_virtual.sh` não guarda o PID do Xvfb; testa só `-S` no socket (um socket velho satisfaz o teste).
- `abrir_chrome.sh` sai com 0 ("navegador ja ativo") sem gravar `chrome.pid`; `sessao_virtual.sh` pode vigiar um PID antigo do volume `/estado`.
- `trava_executor.py` deixa o fd do flock herdável (`set_inheritable`), então órfãos podem manter a trava.
- Não há `trap` nem `stop_grace_period`: `docker stop` mata o Chromium por SIGKILL e ele não remove as `Singleton*`.

Proposta de correção (a validar): `lib_sessao.sh` com `x_ativo` (conectar no socket `.X11-unix/X99`) e `limpar_x_orfao` (só remove `.X99-lock` e o socket exatos se não houver Xvfb ativo); `limpar_singleton` (só remove as três `Singleton*` se o hostname for outro ou o pid não for um `chrome` vivo; premissa: `executor.lock` garante um único executor); remover `chrome.pid` antigo; prontidão por `kill -0` do Xvfb, `x_ativo`, CDP com `webSocketDebuggerUrl` e `DISPLAY` do Chromium; `trap TERM/INT/EXIT` que envia SIGTERM ao Chromium, espera ~12 s e só então SIGKILL, depois encerra websockify/x11vnc/Xvfb; `stop_grace_period: 20s` no `compose.yml`. Testes em shell sem navegador real (`linux/executor/tests/test_sessao.sh`, Xvfb e chrome falsos): socket/lock órfãos, Xvfb vivo, lock com pid não-Xvfb, `Singleton*` de outro host, host igual com pid vivo, perfil sem lock, simulação de `docker restart`, SIGTERM em menos de 15 s, `chrome.pid` obsoleto.

### Menor próximo passo

Executar, numa tarefa separada autorizada, **uma** coleta acadêmica+financeira no Linux (publicação=0, sem gravar cookies), reaproveitando a sessão autenticada que já existe no navegador. Depois, a correção de inicialização acima, como commit separado.

## 13. Coleta no Linux (tentativa única, 2026-11-14)

Autorizada: uma validação de coleta acadêmica e financeira, sem login, com
`SIAA_SESSION_PUBLISH=0`, sem push nem deploy.

**Procedimento conferido no código:** `python -m canvas_remote.collect_flow`
sem argumentos (`collect_flow.run`). Não executa login (parte da sessão já
aberta), usa os cookies só em memória (`_consulta_funcional`, `gravar=False`)
e só chama `publish_validated` se `config.enabled` (flag 1). Com flag 0 não
há chamada à API. Executado dentro do contêiner, em segundo plano, com saída
em `/estado/coleta-20261114T011403Z.{log,rc,ini,fim}`.

**Fatos comprovados:**
- Resultado: código 1. 01:14:03–01:14:29 UTC (26 s). Código `97cfbb1`.
- `inicio` ok em 5,3 s; aviso "restaurar" fechado (1 recuperação).
- Parou em `academico_menu` (15,0 s): `RuntimeError item de consulta ausente`
  (`cliques_sem_efeito: item de consulta ausente academico`).
- Validação: academico cookie=nao, http=-, `item_de_consulta_ausente`,
  autenticado=nao. Financeiro não foi tentado. Nenhuma consulta de dados.
- Nenhuma página de login foi relatada pelo fluxo; a mensagem de sessão
  expirada não apareceu. Publicação: nenhuma linha `publicacao` no log.
- Log com 529 bytes, só estados e contagens; sem cookie, token, senha ou TOTP.
- Sem captura de diagnóstico gravada (`diagnostics/` não existe).
- Sem segunda execução e sem alteração de código, perfil ou inicialização.

**Hipóteses (não confirmadas):** o menu do Windows App não exibiu o item de
Consulta Acadêmica no OCR/tamanho Linux, ou a tela remota não estava no
ponto esperado após a prova de autenticação (~1 h antes). Não se sabe se a
sessão remota ainda estava válida.

**Falta validar:** a coleta acadêmica e financeira no Linux; a publicação
(flag 1, fora desta tarefa); a repetibilidade. Próximo passo mínimo:
inspecionar a tela real pelo noVNC (somente leitura) no ponto `academico_menu`
e, se possível, gravar a captura da parada, antes de qualquer nova tentativa.

## 14. Inspeção da tela após a falha de academico_menu (2026-11-14)

Somente leitura: uma captura do canvas via CDP (`locator.screenshot`), sem
clique, navegação, recarga ou nova coleta, mais OCR offline com o código do
próprio fluxo. A captura mostra o estado **atual**, não o instante da falha.
Captura integral descartada (continha o usuário logado); resta o recorte do
menu (`menu_sanitizado.png`, fora do Git, no scratchpad da sessão).

**Fatos comprovados (tela atual):**
- SIAA autenticado: `novo-siaa/secure/core/home.jsf`, aba "Início", "Acessos
  Recentes" com "Login no SIAA 13/11/2026 20:57" (horário remoto, compatível
  com a prova das 23:56 UTC). Sem página de login/access_denied
  (`_raise_if_expired` não disparou).
- Menu lateral aberto, com "Acadêmico" expandido e selecionado; **"Consultas"
  e "Relatórios" recolhidos** (setas fechadas), logo "Consulta Acadêmica" não
  está visível. `_form_matches(academico)` = falso.
- Aviso de cookies do Edge na faixa inferior (Aceitar/Rejeitar/Gerenciar). Sem
  outro diálogo.
- Canvas 1919×838, css 1918×838. Aba AVD única.

**Código (collect_flow.open_consulta):** `_menu` lê o retângulo (0, 20 %, 22 %
da largura, 92 % da altura) com psm 6 e `child_in_group` procura "consulta
acad" abaixo de "Consultas". 1ª volta: "Consultas" achado, `click_line` no
centro da linha, `clicked_consultas=True`, continue. 2ª volta: `child` nulo e
`clicked_consultas` já verdadeiro, então levanta `item de consulta ausente`
(linha 512), sem tentar de novo. Esse `raise` não grava captura: só
`_refuse_screen` e o gravador de caixas escrevem em
`canvas_remote/diagnostics/` (dentro do código, não em `/estado`), e o
diretório não existe no contêiner.

**Fato novo, medido na captura atual:** o OCR devolve "Consultas" como uma
linha única "Consultas 1. Jurid…" com centro x=229, porque o retângulo do menu
(até x=422) invade o painel central ("1. Jurídico…" começa em x=378). A
palavra "Consultas" ocupa x=66–118 (centro ≈ 92). O clique do fluxo cai em
x≈229, y≈278, ~110 px à direita do rótulo, ainda dentro do painel do menu.

**Hipótese (não provada):** esse clique fora do rótulo não expande o nó
"Consultas", e por isso a 2ª volta não vê o filho. Falta evidência: o efeito
real de um clique em x≈229 vs. x≈92 naquele nó (exige um clique, fora desta
tarefa), ou a captura da 2ª volta da própria falha (não gravada). Também não
está provado que o Windows tinha o mesmo texto fundido. Escala e idioma
(`eng`) não são causa comprovada: o OCR leu corretamente "Academico",
"Consultas" e "Relatorios".

**Menor correção candidata (não aplicada):** clicar no centro da primeira
palavra do rótulo (ou limitar o retângulo do menu à largura do painel, ~x<340),
e gravar uma captura do menu em toda parada `item de consulta ausente`.

## 15. Teste de um clique no rótulo "Consultas" (2026-11-14)

Autorizado: um único clique, sem coleta, login, código novo, commit ou deploy.
Nenhum processo `collect_flow`/`prova_sessao` ativo antes. Clique via
`click_shot` (mesmo mapeamento do fluxo) no centro da palavra "Consultas"
localizada por OCR por palavra: x=92, y=282.

**Fatos comprovados:**
- Antes: `child_in_group` nulo, `_form_matches` falso, "Consultas" recolhido.
- Depois (1,2 s): "Consultas" expandido, com "Acesso ao Novo Portal do
  Aluno (suporte)", "Consulta Acadêmica" e "Consulta Envio de Dados para o
  Campus V" visíveis. `child_in_group` achou "consulta academica"; formulário
  ainda não aberto (nenhum clique no filho).
- O alvo no rótulo funciona. O menu do SIAA ficou com "Consultas" expandido.

**Ainda não provado:** que o clique do fluxo em x≈229 não expande (a
observação anterior é compatível, mas não é teste A/B controlado). Além
disso, a linha do filho também funde com o painel central ("consulta
academica 3. jurid"), então o `click_line` no filho cairia no mesmo tipo de
posição deslocada (x≈229), com efeito não testado.

**Correção mínima proposta (não aplicada):** clicar no centro da palavra do
rótulo (ou restringir a faixa do menu a x<340), valendo para "Consultas" e
para o filho, e gravar captura do menu em toda parada `item de consulta
ausente`.

## 16. Correção do localizador do menu (2026-11-14, commit 6211ba9)

Aplicada só em `canvas_remote/screen_nav.py` e `canvas_remote/collect_flow.py`
(mais testes e fixtures). Sem alteração de OCR global, versões, login ou
publicação. Nenhuma coleta nova nem deploy; o contêiner em execução continua
com o código `97cfbb1`.

- O clique de "Consultas" e "Consulta Acadêmica" sai do centro das palavras do
  rótulo (`rotulo_da_linha`: palavras contíguas a partir do início da linha;
  lacuna maior que 2,5 alturas de linha encerra o rótulo e exclui o painel
  central). Exige correspondência única no grupo do módulo; ausente ou
  ambíguo não clica.
- Parada "item de consulta ausente" ou "ambíguo": grava o recorte do menu em
  `<SIAA_STATE_DIR>/diagnostics/menu-captura-<n>-<motivo>.png`. Falha de
  escrita vira nota, sem trocar o motivo da parada.
- Testes: `test_menu_consultas_ocr.py` (16) com Tesseract real, fixtures
  `fixtures/menu_linux/` (a "recolhido" combina o recorte observado antes do
  clique com a faixa x 330–422 do painel central da captura posterior).
- Limite: a correção ainda não foi exercida na tela real.

Ajuste antes do commit: com "Consultas" ilegível (lido como "consuttas" quando
selecionado), a primeira versão limitava o filho só ao próximo *módulo*
(Financeiro), o que incluía Administrativo e Central de Atendimento. Agora o
grupo termina no primeiro item do mesmo nível do cabeçalho do módulo ou no
próximo módulo, e o alvo precisa estar mais recuado que o cabeçalho
(`_grupo_confirmado`, `_TOLERANCIA_RECUO`=8 px). Há testes para filho abaixo de
"Administrativo", filho sem recuo, ausência de cabeçalho e o caso real
ilegível.

**A fixture `menu_consultas_recolhido.png` é composta**, não uma captura única:
recorte real do menu antes do clique (x 0–330) + faixa x 330–422 (painel
central) da captura posterior. A captura integral anterior foi descartada
por conter o usuário logado. Registrado no `LEIAME.md` da pasta e no commit.
`menu_consultas_expandido.png` é captura real.

## 17. Avisos na tela e dispensa (2026-11-14)

Estado visto pela tela X inteira do executor (`PIL.ImageGrab` no display :99,
a mesma imagem do noVNC). Um único controlador; cliques de entrada pelo
XTEST do próprio X (libXtst já presente), sem instalar nada. Sem recarga,
sem fechar abas, sem reiniciar, sem nova coleta, sem alterar flags, versões
ou preferências persistentes.

**Chrome externo (Chrome for Testing 158, hospeda a página do Windows App):**
- Permissão "ver texto e imagens copiados da área de transferência": fechada
  com o X (não Block, não Allow). Voltou a ser pedida pela página depois.
- Permissão "saber sua localização": fechada com o X uma vez. A página pede
  de novo; não repeti, para não acumular dispensas (risco de bloqueio
  automático persistente do Chrome).
- "Salvar senha?": **Not now**. Nada salvo.
- "Restore pages? Chromium didn't shut down correctly": fechado com o X;
  **Restore não clicado**.
- Faixas de informação "Chrome for Testing é só para automação" e
  "flag --no-sandbox não suportada": **permanecem** (fixas por desenho do
  executor; fechar mudaria a altura do canvas).
- Resíduo atual: permissão de área de transferência re-pedida e a faixa dupla.

**Windows App (página externa, em pt-BR):** aviso "Não é possível atualizar
sua localização…": fechado com o X.

**Edge dentro da sessão remota (canvas):** banner de cookies opcionais do
SIAA (Aceitar / Rejeitar / Gerenciar): **permanece**. Qualquer escolha grava
preferência persistente, e Aceitar foi vetado. O indicador "EN Inglês" no topo
não é aviso.

**SIAA continua autenticado (antes e depois):** `home.jsf` visível, usuário
logado, "Acessos Recentes" presentes, `_raise_if_expired` não disparou, menu
"Acadêmico > Consultas" expandido. Evidência sanitizada (usuário e URL do
recurso cobertos) no scratchpad da sessão, fora do Git. A checagem por OCR da
URL no topo do canvas deu falso; a tela mostra `home.jsf` (conferido a olho),
não é sinal de queda.

Efeito colateral a registrar: o XTEST foi usado como ferramenta de entrada
nova só para dispensar esses avisos; nenhum código do repositório mudou.



## 18. Coleta única com a cópia do commit 902ec08 (2026-11-14)

Push feito antes: origin/feat/executor-linux `97cfbb1..902ec08` (fast-forward,
sem force; alterações pendentes de `session_publish.py` e `revisao-*` fora).
Sem deploy: o serviço continua com `97cfbb1` em `/app`, preservado.

**Cópia temporária:** `git archive 902ec08 mfa_totp_test src linux
requirements.txt` extraído em `/tmp/app_coleta_902ec08` no contêiner (removida
ao fim; só ela). Comparada com `/app` ignorando CR: diferem apenas
`collect_flow.py`, `screen_nav.py`, o teste novo e as fixtures `menu_linux`
(o `/app` tem fim de linha CRLF; o commit, LF). `/app` tem `.env` e
`docker-compose.override.yml` que a cópia não precisa. Hash dos `.py` da
cópia: `0ade83ec04dfb601` (`/estado/coleta2-hash-codigo.txt`).

**Verificado antes de executar:** `PYTHONPATH` do contêiner apontava para
`/app`; foi substituído pela cópia e confirmado que `canvas_remote` e `src`
vêm da cópia. CDP `127.0.0.1:9222` respondeu (Chrome 158), 4 abas, 1 AVD;
perfil `--user-data-dir=/perfil` (o do navegador já ativo); mesmo número de
processos principais do Chrome antes e depois (nenhum navegador novo).
`collect_flow` não toma a trava sozinho: executei dentro de `prova_exclusiva`
(`/estado/prova.lock`, a mesma da prova), e confirmei que uma segunda
aquisição é recusada ("prova ja ativa"). `executor.lock` segue retido pelo
serviço. Wrapper executado: `/estado/coleta2-wrapper.py`.

**Execução (uma só):** 01:56:59–02:02:07 UTC, código 1, `fim rc=1
duracao=300.2s`. `SIAA_SESSION_PUBLISH=0`, `SIAA_SESSION_URL/TOKEN` indefinidos,
nenhuma linha de publicação, nenhum login ou envio de credenciais, nenhuma
repetição. Logs: `/estado/coleta2-20261114T015659Z.{log,rc,ini,fim}`.

**Condição inicial (leitura antes de clicar):** menu **já expandido**,
"Consultas" selecionado e ilegível para o OCR (`consultas=ausente`),
`filho=ok`, formulário acadêmico ausente. Portanto esta execução exercitou o
**fallback do filho**, **não** o caminho a partir do menu recolhido, e não o
prova.

**Resultado:**
- `inicio` 3,1 s ok; `academico_menu` 20,5 s ok (a correção abriu a Consulta
  Acadêmica); módulo confirmado (formulário, aba e destaque = academico);
  `academico_rede` 23,2 s ok (filtro `consultaacademico.jsf`, uma reescrita).
- `academico_busca` 250,1 s `RuntimeError requisicao 200 ausente`: o
  Buscar vazio foi clicado, mas `_finished_word` nunca localizou a linha
  200 até o prazo. `validacao: academico cookie=nao http=- autenticado=nao`.
  Financeiro não foi tentado. Nenhum cURL copiado, nenhuma consulta.
- Sessão: não expirou (`_raise_if_expired` negativo na captura final).

**Fatos da captura final (somente leitura, preservada sanitizada em
`/estado/diagnostics/coleta2-form-e-rede-sanitizado.png`):**
- A tela está na Consulta Acadêmica, com a mensagem "Informe o Nome ou RGM
  do aluno" (o Buscar vazio foi processado) e o painel Rede aberto.
- A lista da Rede **contém duas linhas `consultaAcademico.jsf`, status 200,
  xhr**, com o texto destacado em azul (seleção), logo ilegível ao OCR.
- OCR offline dessa captura com o mesmo localizador: `_rede` e `layout_of`
  ok; `_finished_word` = falso; o OCR devolve o cabeçalho da lista mas
  nenhuma linha de requisição. A captura integral foi apagada (continha o
  usuário); resta só o recorte.

**Hipótese (não provada para os quadros do polling):** o texto das linhas da
Rede estava selecionado (branco sobre azul) e o OCR não o lê, então a
requisição 200 existia mas não foi reconhecida. Não se sabe o que selecionou o
texto (a reescrita do filtro é uma suspeita, sem prova). Falta evidência: a
captura dos quadros durante o polling (nenhuma foi gravada nesta parada,
porque `_gerar_consulta_200` não grava diagnóstico).

**Não validado ainda:** coleta acadêmica e financeira completas no Linux,
publicação, repetibilidade e o caminho desde o menu recolhido. Estado deixado:
Consulta Acadêmica aberta com a Rede aberta e linhas selecionadas; nada foi
fechado ou limpo.



## 19. Causa de "requisicao 200 ausente" e correção (2026-11-14, sem commit)

**Comprovado (antes/depois na sessão real, uma única ação):** as linhas
`consultaAcademico.jsf` 200 estavam na Rede com o texto **selecionado**
(branco sobre azul). Com a seleção, o OCR leu a coluna Nome como `['6','6']`
e o status como `poor`: falhou já na **condição do nome** (e o 200 também não
foi lido), logo `request_word` e `_finished_word` deram nulo. Layout e
cabeçalho estavam corretos. Um clique numa área vazia da lista (sem fechar a
Rede, sem mexer no filtro, sem Buscar) limpou a seleção: o OCR leu
`consultaacademico jsf` duas vezes e `200` e `200` nas mesmas linhas,
`_finished_word` verdadeiro. O filtro continuou `consultaAcademico.jsf`.

**Suspeita, não provada:** o `Control+A` de `_replace_filter_text`, com o foco
fora do campo na primeira tentativa (o log tem "filtro reescrito uma vez").
Não foi testado, para não mexer na sessão. Mudança de foco proposta, não
aplicada: trocar `Control+A` por `End` + `Shift+Home` (só seleciona dentro do
campo). Sem validação possível sem interagir, fica como proposta.

**Correção (só em `collect_flow.py`, sem OCR novo):** na espera do 200, se a
leitura falha e a lista tem fundo azul denso de seleção (só cor, área >= 300 px
e densidade >= 50 %; texto azul de link não conta), faz **um** clique numa
área branca da lista abaixo das linhas (bloco 60x24 todo >= 235); sem área
vazia, não clica e anota. `request_word` segue exigindo nome e 200 na mesma
linha e coluna Status.

**Polling:** cada tentativa = captura (~0,4 s) + `_rede` (OCR da tela inteira,
1,6–3,6 s) + OCR do painel (~0,9 s) + pausa de 0,5 s, ou seja ~3,3–5,4 s; os
250,1 s de `academico_busca` equivalem a ~46–76 tentativas (estimativa, a
contagem não era registrada). O laço só termina por prazo: o `deadline` é o
global da execução (300 s), não um limite do passo. Prazo não foi aumentado.
Agora a parada grava nota (`tentativas`, `leitura_media/max`,
`prazo_restante_na_entrada`, `encerramento`, `desselecao_tentada`,
`nome_lido`, `coluna_status`, `selecoes_azuis`) e o recorte
`rede-captura-<n>-requisicao-200-ausente.png` (colunas Nome a Hora, primeiras
linhas) em `<SIAA_STATE_DIR>/diagnostics`.

**Testes (cópia temporária no contêiner; `/app` intacto):**
`test_rede_selecao_ocr.py` (11, Tesseract real, recortes reais em
`fixtures/rede_linux`) + `test_menu_consultas_ocr.py` (16) +
`test_canvas_collector_regressao.py` (36): 63 de 63 OK. Os demais testes
relacionados seguem OK. Pendente: nenhuma execução da coleta com a correção.


## 20. Coleta única com a cópia do commit b135829 (2026-11-14)

Commits (feat/executor-linux): `62d060b` (desseleção, diagnóstico, testes e
fixtures) e `b135829` (handoff). Push `902ec08..b135829`, fast-forward, sem
force; `session_publish.py`, seu teste e `revisao-*` ficaram de fora. Sem
deploy: `/app` segue em `97cfbb1`.

**Cópia temporária:** `git archive b135829` em `/tmp/app_coleta_b135829`
(removida ao fim, só ela). `PYTHONPATH` trocado para a cópia (módulos
confirmados). CDP 9222 respondeu, 1 aba AVD, perfil `/perfil` do navegador já
ativo, processos principais do Chrome iguais antes e depois (4 e 4). Exclusão:
`prova_exclusiva` (`/estado/prova.lock`), segunda aquisição recusada;
`executor.lock` segue com o serviço. Hash dos `.py` da cópia
`47baab6462aa8b72`; wrapper em `/estado/coleta3-wrapper.py`.

**Execução (uma só):** 02:32:46–02:33:36 UTC, código **1**, `duracao=44.4s`.
`SIAA_SESSION_PUBLISH=0`, sem URL/token de publicação, nenhuma linha de
publicação, sem login nem envio de credenciais, sem repetição. Logs:
`/estado/coleta3-20261114T023246Z.{log,rc,ini,fim}`.

**Condição inicial (leitura antes de clicar):** Consulta Acadêmica e Rede já
abertas, `selecoes_azuis=0`. Esta rodada **não prova** a recuperação
automática do texto selecionado na sessão real (a desseleção nem foi
necessária).

**Etapas:** `inicio` 3,7 s ok; `academico_menu` 16,1 s ok; `academico_confirmacao`
3,1 s ok; `academico_rede` 11,2 s ok (filtro aplicado; o texto do campo foi
lido como `igconsultaacademicojsf`, aceito); `academico_busca` 2,4 s ok
(`requisicao 200 ja visivel`, linha `primeira_lista`); `academico_copia` 6,9 s
**falhou**: `RuntimeError clique no cabecalho nome`. Nenhum cURL copiado,
nenhuma consulta, financeiro não tentado. `validacao: academico cookie=nao
http=- autenticado=nao`. A sessão não expirou.

**Causa comprovada (offline, sobre a captura final, ainda com o menu aberto):**
o clique direito caiu na **linha** e abriu o menu certo (Abrir no painel de
fontes, **Cópia ▸**, Reenviar, Classificar por ▸...). O OCR leu "Cópia" como
`cepia`, então `copy_step` = `ausente` e `_line_is_copia` = falso, mas leu
"Classificar por": com isso a salvaguarda em `copy_request_bash` (linha ~1132)
interpretou como o menu do cabeçalho e parou. É falso positivo de OCR do rótulo
"Cópia" (mesma família da variante "solicitagao" do login), não clique no
cabeçalho. Não corrigido nesta rodada (escopo). Recorte sanitizado:
`/estado/diagnostics/coleta3-menu-contexto-sanitizado.png`.

**Fatos auxiliares:** a nova linha de diagnóstico da parada do 200 não foi
exercida (não houve parada ali). O `/estado/diagnostics` ainda guarda
`coleta2-form-e-rede-sanitizado.png`.

**Estado deixado:** o menu de contexto da Rede **continua aberto** sobre a
lista (nenhuma tecla ou clique foi dado depois da parada); Consulta Acadêmica
e Rede abertas, SIAA autenticado.

**Não validado ainda:** coleta acadêmica e financeira completas, publicação,
repetibilidade e o caminho desde o menu recolhido. Próximo passo mínimo:
tolerar a variante OCR de "Cópia" (cepia/copia) no localizador do submenu, com
teste sobre a captura real, e só então uma nova coleta autorizada.


## 21. Correção do menu da requisição ("cepia") (2026-11-14, commit ef21f4d)

Causa da parada da seção 20: "Cópia" lida como `cepia` (OCR `eng`). Correção
em `context_menu.py` e `collect_flow.py`:
- `cepia` aceita só como variante do rótulo Cópia, nesse localizador.
- `identificar_menu(lines, click)`: "requisicao" com 3+ itens exclusivos da
  requisição (Abrir no painel de fontes, Limpar cache/cookies do navegador,
  Bloquear/Limitar solicitações, Reenviar, Editar e reenviar, Substituir
  cabeçalhos...), mais Cópia, sem 3+ nomes de coluna, e com o menu na posição
  do clique (borda esquerda a -10..+100 px do x e o y dentro do retângulo do
  menu). "cabecalho" com 3+ colunas (Nome, Status, Tipo, Iniciador, Tamanho,
  Hora...) e no máximo 1 item de requisição. Os dois conjuntos juntos, ou menu
  longe do clique, dão "ambiguo"; o resto, "insuficiente". "Classificar por" e
  "Opções de cabeçalho" existem nos dois menus e nunca decidem sozinhos.
- `copy_step` devolve "ambigua" com mais de uma Cópia (antes pegava a primeira).
- `copy_request_bash` só abre Cópia se o menu for "requisicao"; senão recusa
  sem novo clique ("clique no cabecalho nome" só com cabeçalho identificado).

**Testes (cópia temporária no contêiner; `/app` intacto):**
`test_menu_copia_ocr.py` (13, recorte real `fixtures/menu_copia_linux`, OCR e
localizadores reais, sem ponto pronto) + os 63 anteriores: 76 de 76 OK; os
demais testes relacionados seguem OK. O menu do **cabeçalho não tem captura
real**: os testes desse caso e de ambiguidade entre menus usam linhas OCR
**sintéticas** (rótulos reais das colunas), declaradas nos testes. Nota
colateral: o primeiro teste revelou que o cluster não inclui itens exclusivos
da requisição, então o retângulo do menu para a posição usa também esses itens.
