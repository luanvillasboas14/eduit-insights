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
