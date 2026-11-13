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
