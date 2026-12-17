# AGENTS.md — Eduit Insights

Guia para agentes de IA e desenvolvedores que trabalham neste projeto.

## Visão geral

Eduit Insights consulta o SIAA, consolida dados do aluno (acadêmico, documentos,
financeiro) e apresenta insights em um painel. Fluxo:

```
SIAA -> siaa_http_client -> parser -> Supabase -> demo (Flask/insights) -> painel
```

Arquivos-chave:

- `run.py` — ponto de entrada único.
- `src/demo.py` — servidor Flask, endpoints e construção de insights.
- `src/parser.py` — parser de capturas SIAA -> Supabase.
- `src/siaa_http_client.py` — cliente HTTP JSF/PrimeFaces do SIAA.
- `src/session_collector.py` — coletor de sessão (Playwright) que mantém cookies frescos.
- `src/session_store.py` — armazenamento/validação compartilhada dos cookies de sessão.
- `src/env_loader.py` — carregamento robusto do `.env`.

## Decisões técnicas

### 2026-06-30 — Carregamento robusto do `.env`

- Modelo: Opus 4.7
- Decisão: criar `src/env_loader.py` com fallback manual de parsing quando o
  `python-dotenv` falha ao abrir o arquivo (ex.: lock/permyssão do OneDrive no
  Windows). O `.env` é carregado em `run.py` antes de importar o app, e as
  credenciais do Supabase passam a ser lidas dinamicamente.
- Alternativas descartadas: depender só do `python-dotenv` (falhava com
  `PermissionError` no ambiente do usuário).

### 2026-06-30 — Automação da sessão SIAA via Playwright no servidor

- Modelo: Opus 4.7
- Contexto: os cookies do SIAA expiram e eram copiados manualmente. O objetivo é
  hospedar a aplicação em um servidor próprio (IP de nuvem).
- Validação: teste de IP-locking confirmou que a sessão do SIAA **não está
  amarrada ao IP** — cookies capturados em um IP funcionam de outro (testado via
  4G). Logo, o servidor remoto pode consultar o SIAA direto.
- Decisão: coletar a sessão com um navegador persistente controlado por
  **Playwright** rodando no servidor (perfil em `SIAA_PROFILE_DIR`), com login
  interativo via noVNC (Entra ID + MFA feito por humano). O coletor extrai os
  cookies (incluindo HttpOnly) e grava nos arquivos lidos pelo `siaa_http_client`.
- Por que revê a decisão anterior de "não usar Playwright": aquela decisão valia
  para reproduzir chamadas HTTP da máquina local. Para **hospedar uma sessão
  logada num servidor headless**, Playwright é a ferramenta adequada — a extensão
  de navegador só faria sentido se o navegador logado vivesse numa máquina de
  desktop, o que não é o caso.
- Segurança: o endpoint `POST /siaa-session/update` passou a exigir token
  (`SIAA_SESSION_TOKEN`) por ficar exposto na internet.
- Limitações assumidas: re-MFA humano é inevitável quando a sessão Entra expira;
  Conditional Access pode bloquear o login a partir de IP de datacenter (a ser
  confirmado na Fase 0 — `python -m src.session_collector validate`).
- Alternativas descartadas:
  - Extensão de navegador: ótima para coletar cookies em desktop logado, mas
    inadequada para navegador hospedado em servidor headless.
  - Leitura dos cookies do navegador local (`browser_cookie_importer`): bloqueada
    por app-bound encryption (Chrome/Edge 127+), lock de arquivo e cookies de
    sessão que não chegam ao disco.
  - Re-login programático (usuário/senha/MFA): inviável e indesejável (MFA +
    Conditional Access).

### 2026-06-30 — Coleta da sessão SIAA via CDP no host RemoteApp (substitui o plano Playwright)

- Modelo: Opus 4.7
- Contexto/descoberta: o SIAA **não roda no navegador local**. Ele é um
  **RemoteApp** (Azure Virtual Desktop / Windows App). O login só é aceito de
  dentro desse host remoto (Conditional Access exige o dispositivo/SSO da
  instituição). Isso invalidou as abordagens anteriores (extensão, navegador
  local, e o coletor Playwright na nuvem — o host de nuvem não passaria no
  Conditional Access).
- Restrições do host remoto (validadas empiricamente):
  - Sem internet externa: `https://*.supabase.co` é bloqueado ("conexão
    subjacente estava fechada"). Logo, não dá para enviar cookies para a nuvem
    a partir do host.
  - Sem redirecionamento de disco: `\\tsclient\C` indisponível.
  - Clipboard remoto→local: **só sincroniza em cópia manual** (Ctrl+C);
    `Set-Clipboard` programático não propaga.
  - Sessão do SIAA num Edge separado expira rápido e exige MFA a cada abertura
    (perfil não-blessed pelo Conditional Access). Os cookies, porém, valem ~1 dia
    e funcionam de qualquer IP depois de gerados.
  - Deep-link aos módulos antigos (`/siaa_academico`, `/siaa_financeiro`) dá
    `access_denied` e **derruba a sessão**. É preciso entrar nos módulos **pelo
    menu do portal** para que os `JSESSIONID` daqueles caminhos sejam criados.
- Decisão (fluxo que funciona ponta a ponta):
  1. No host remoto, abrir o **Edge real** com `--remote-debugging-port=9222` e
     `--user-data-dir` dedicado (a trava de debug do Chromium 136+ só vale para o
     perfil `Default`). Logar no SIAA e abrir Consulta Acadêmica e Tesouraria
     pelo menu.
  2. Coletor em **PowerShell + CDP** (`Storage.getCookies` via WebSocket) lê os
     cookies (incluindo HttpOnly) sem navegar (não derruba a sessão), separa por
     caminho de módulo (`/siaa_academico`, `/siaa_financeiro` + cookies de `/`),
     monta os dois headers e grava um JSON no Bloco de Notas.
  3. Usuário faz **Ctrl+A / Ctrl+C** (única cópia manual que sincroniza com a
     máquina local).
  4. Na máquina local, `sync_sessao.py` (modo `--watch`) lê a área de
     transferência e grava `cookies/academico.txt` e `cookies/financeiro.txt`.
  5. O app consulta os RGMs normalmente (validado: found=True, acadêmico +
     financeiro).
- Por que separar por caminho com `.StartsWith()` e não `-like`: o operador
  `-like` do PowerShell não casava o padrão de caminho de forma confiável aqui;
  `.StartsWith()` é determinístico.
- Limitações assumidas: MFA 1x/dia (igual ao uso normal) e uma cópia manual
  (Ctrl+C) por coleta são inevitáveis neste ambiente travado. Automação 24/7
  totalmente sem toque é inviável (host efêmero + sem canal de saída automático).
- Status do plano Playwright (decisão anterior): **descartado para este
  ambiente** — só faria sentido se o SIAA fosse acessível de um servidor próprio,
  o que o Conditional Access do RemoteApp impede.

### 2026-06-30 — Keep-alive da sessão em Python (renovação deslizante, sem PowerShell)

- Modelo: Opus 4.7
- Descoberta validada: cada GET autenticado ao SIAA faz o F5 BIG-IP APM
  **rotacionar** os cookies (`TS01...`, `f5_cspm`) via `Set-Cookie`. Logo, tocar
  no SIAA periodicamente e capturar os cookies novos mantém a sessão viva por
  renovação deslizante (confirmado em `keepalive_probe.py`).
- Decisão: criar `src/session_keepalive.py` — worker em **Python puro** (sem
  PowerShell) que, a cada `--interval` segundos (padrão 300), faz um GET leve por
  módulo (`academico`, `financeiro`) com `requests.Session` **isolada por
  módulo**, deixa o jar capturar os `Set-Cookie` e regrava `cookies/<modulo>.txt`.
  Detecta sessão caída por status (3xx/401/403) e palavras-chave do APM
  (`login`, `authok`, `access_denied`, `my.policy`, `ssoid`); nesse caso NÃO
  sobrescreve o arquivo e loga `[RE-LOGIN NECESSÁRIO]`.
- Semeadura: `semear_sessao.py` recebe o header Cookie colado do **DevTools**
  (sem PowerShell) e grava no módulo. Usado na 1ª vez e nos raros re-logins.
- Limite intransponível: o **login com MFA** só é aceito de dentro do RemoteApp e
  é uma ação humana por design — não automatizável. O keep-alive elimina a
  expiração por **inatividade** (a morte diária observada, causada pelo PC dormir
  à noite); a re-autenticação só é necessária quando o Entra/F5 força (limite
  máximo rígido, a confirmar empiricamente deixando o worker rodar).
- Operação: o worker precisa rodar num host que **não durma** (PC com suspensão
  desligada, ou futuramente um servidor/VPS — o mesmo código roda nos dois).
- Substitui na prática o coletor CDP/PowerShell para o uso contínuo; o PowerShell
  fica como opção apenas para semente, se o usuário preferir.

### 2026-07-02 — Análise financeira completa do aluno (vencidos / a vencer / pagos)

- Modelo: Opus 4.7
- Descoberta (via `descobrir_financeiro.py`, sessão viva): o módulo financeiro
  expõe três iframes irmãos de `vencidos.xhtml`:
  - `aVencer.xhtml` (com **V maiúsculo** — `avencer.xhtml` retorna 404). Colunas:
    Tipo Título, Nr Título, Vencimento, Valor, Desconto, Multa/Juros, Total.
  - `pagos.xhtml`. Colunas: Tipo Título, Nr Título, **Data Pagamento**, **Atraso**,
    Valor, Desconto, Multa/Juros, **Valor Pago**, **Tipo Pagamento** (ex.: `85-PIX`,
    `38-CARTÃO DEB/CRE`).
- Decisão: puxar as 3 telas no `buscar_financeiro_aluno` e parsear cada uma com a
  `categoria` correta (`vencidos` / `a_vencer` / `pagos`). O parser já era genérico;
  faltava fetch + separar 3 campos que colidiam:
  - `data_pagamento` deixou de ser alias de `vencimento` (na tela de pagos a data é
    a de **pagamento**, não de vencimento).
  - `valor_pago` deixou de ser alias de `total` (colunas distintas: a vencer/vencidos
    têm "Total", pagos tem "Valor Pago").
  - `tipo_pagamento` é campo novo (forma: PIX, cartão...).
- Análise de comportamento (só **mensalidades** pagas): veredito de "paga sempre no
  mesmo dia" baseado **exclusivamente na consistência do dia do mês** da Data de
  Pagamento (amplitude ≤3 = muito consistente; ≤7 = consistente; senão irregular).
  Atraso (dias) e forma de pagamento predominante são exibidos como contexto, mas
  **não** entram no veredito (escolha do usuário).
  - Alternativa descartada: usar `Atraso`/vencimento como base do veredito — o usuário
    quer entender o *hábito* de dia de pagamento, independente de pontualidade.
- Persistência: `siaa_titulos_financeiros` ganha as colunas `data_pagamento` (text),
  `tipo_pagamento` (text) e `valor_pago` (numeric). DDL rodada manualmente no SQL
  editor do Supabase (a REST/service_role não executa DDL).
- UI: no painel, três barras clicáveis via `<details>/<summary>` (server-rendered,
  sem JS) — Vencidos, A vencer e Pagos; a de Pagos abre com o veredito de hábito de
  pagamento + histórico.

### 2026-07-06 — Deploy da sessão num servidor 24/7 (serviço de sessão + consumo remoto)

- Modelo: Opus 4.7
- Contexto: o usuário quer parar de depender do PC ligado. Já validado empiricamente
  que a sessão do SIAA é **portável entre IPs** (cookies pegos no RemoteApp funcionam
  no PC local, IP diferente), então rodar o keep-alive num servidor deve funcionar.
- Limite mantido: o **login/MFA** só é possível dentro do RemoteApp (ação humana). O
  servidor não loga; só mantém viva a sessão semeada e é re-semeado nas raras quedas
  duras. Como o servidor fica 24/7, essas quedas praticamente somem.
- Arquitetura escolhida (Opção A — dois servidores):
  - **Servidor de sessão (novo):** roda o keep-alive (`src/session_keepalive.py`) +
    um serviço HTTP mínimo novo `src/session_service.py` (Flask) que:
    - `GET /session/<modulo>` → devolve o header Cookie atual (protegido por token) —
      consumido pelo servidor do painel;
    - `POST /session/<modulo>` + página `GET /` (form protegido) → semeadura via web
      (cola o Cookie header do DevTools de qualquer lugar);
    - usa `session_store` (token via `SIAA_SESSION_TOKEN`, já existente) e compartilha
      a pasta `cookies/` com o keep-alive.
  - **Servidor do painel (antigo):** `_load_cookie_header` ganha precedência 0 =
    puxar do servidor de sessão (`SIAA_SESSION_URL` + `SIAA_SESSION_TOKEN`), com
    fallback para o arquivo local se o remoto estiver indisponível.
- Docker: os `Dockerfile`/`docker-compose.yml`/`docker-entrypoint.sh` do plano
  Playwright (noVNC/Xvfb) ficam **obsoletos** e são substituídos por uma imagem enxuta
  (python-slim, sem navegador) + compose com dois serviços (keepalive, session-api)
  compartilhando o volume `cookies`.
  - Alternativa descartada: rodar o painel completo no servidor (Opção B, mais simples)
    — o usuário roda o painel em outro servidor próprio, que precisa consumir os cookies.
- Segurança: `session_service` deve ficar atrás de HTTPS (proxy reverso do painel
  próprio/Easypanel); o header Cookie é sensível e o token protege os endpoints.

### 2026-07-07 — Deploy efetivo no Easypanel (compose + gatilho) e consumo por IP:porta

- Modelo: Opus 4.8
- Contexto: concretização do plano de 2026-07-06. O servidor de sessão foi
  implantado no Easypanel do usuário (host `168.231.99.126:3000`) via serviço
  do tipo **Compose**, buildando do repositório GitHub.
- Acesso ao repo privado: o repositório foi **transferido** para a conta pessoal
  (`luanvillasboas14/eduit-insights`); o usuário virou admin e cadastrou a
  **deploy key** do Easypanel (SSH). Requisito descoberto: a URL do repositório no
  Easypanel precisa estar em **formato SSH** (`git@github.com:...`) — com URL HTTPS
  a deploy key é ignorada e o build falha com "Cannot access repository".
  Ferramenta usada para diagnosticar/autenticar: **GitHub CLI (`gh`)**.
- Deploy sob demanda: cada serviço Compose expõe um **Gatilho de Implantação**
  (`http://<host>/api/compose/deploy/<token>`) — um `GET` dispara o rebuild. Essa
  URL é guardada localmente em `.easypanel_deploy_url` (gitignored) e é o mecanismo
  pelo qual o agente deploya após um `git push`. O Easypanel dessa versão **não**
  expõe token de API global em Settings; o gatilho por serviço é o caminho.
- Exposição da `session-api`: como o painel roda em **outro servidor**, ele precisa
  alcançar a API pela internet. Sem domínio disponível, decidiu-se **publicar a porta
  no host** (`ports: "5056:5056"`) e consumir via `SIAA_SESSION_URL=http://168.231.99.126:5056`.
  - Alternativa preterida (por ora): `expose` + domínio com HTTPS pelo proxy do
    Easypanel. É o alvo futuro (o token trafega em HTTP puro hoje). O aviso
    "ports ... might cause conflicts" do Easypanel é só alerta; a porta 5056 estava livre.
- Estado validado: `session-api` no ar (`/health` → `{"ok":true}`), token ativo
  (401 sem token, 404 "não semeado" com token correto), cookies `academico` e
  `financeiro` semeados via `POST /session/<modulo>`. Painel consome com
  `SIAA_SESSION_URL` + `SIAA_SESSION_TOKEN`.

### 2026-07-08 — Teto rígido de sessão do Entra (~8h) confirmado empiricamente

- Modelo: Opus 4.8
- Observação: com o keepalive rodando 24/7 no servidor (434 ciclos, sem falha de
  processo), a sessão do SIAA **caiu mesmo assim** ~7h45min após a semeadura:
  semeado 2026-07-07 16:29, primeira queda 2026-07-08 00:15, ambos os módulos
  respondendo **HTTP 302 → login** ("MORTO / precisa re-login").
- Conclusão: existe um **teto rígido de duração da sessão** imposto pelo
  Microsoft Entra ID + F5 BIG-IP APM (não é expiração por inatividade). O
  keepalive elimina a morte por inatividade (renovação deslizante dos TS01*/
  f5_cspm), mas **não vence** esse teto absoluto — reautenticar exige **MFA
  humano**, aceito só de dentro do RemoteApp (Conditional Access amarra o login
  ao dispositivo/SSO da instituição).
- Comportamento correto do worker validado: ao detectar 302 ele **não
  sobrescreve** os arquivos de cookie (preserva o último bom), e sinaliza
  "SESSÃO CAIU" no `keepalive_status.txt`.
- Implicação operacional: é necessário **re-semear** quando a sessão cai (aqui,
  ~a cada 8h). O objetivo "nunca mais tocar" não é alcançável só com este
  ambiente — ver análise de mitigações abaixo.
- Por que não dá para driblar por fora (resumo; análise completa entregue ao
  usuário em 2026-07-08):
  - Não há refresh token acessível ao cliente: o msal_web_app_auth_state/nonce
    são CSRF/nonce, não token; a renovação OIDC ocorre server-side no app SIAA.
  - Login programático (user/senha/MFA) esbarra em MFA + Conditional Access
    (device compliance) — bloqueia login de servidor/datacenter.
  - Renovação silenciosa (PRT) exigiria um dispositivo **persistente e
    Entra-joined/compliant** sob nosso controle; o RemoteApp é efêmero e não
    permite processo persistente.
  - Caminho real para 24/7 de verdade: acesso institucional (conta de serviço /
    API / sessão mais longa) — pedido político à Cruzeiro do Sul, não técnico.
- Mitigações recomendadas (reduzir o atrito, já que eliminar é inviável):
  1. **Alerta na queda** (reusar `disparador_whatsapp`/n8n do usuário) para
     re-seed imediato.
  2. **Re-seed em 1 passo** (página de semeadura já existe; JS puro não pega
     cookies HttpOnly — mantém-se o copiar do header Cookie via DevTools).
  3. **Medir a janela real** semeando logo após um login fresco (a queda em ~8h
     pode ter sido encurtada por os cookies já estarem "no meio da vida").

### 2026-07-08 — Coletor CDP no remoto (re-seed de baixo atrito) + histórico e teste na session-api

- Modelo: Opus 4.8
- Objetivo: reduzir ao máximo o trabalho de re-semear os cookies (necessário
  ~a cada 8h pelo teto do Entra). Bookmarklet foi **descartado**: teste do
  `document.cookie` confirmou que `JSESSIONID`/`INGRESSCOOKIE` são **HttpOnly**
  (só apareceram `TS01*`, `rxVisitor`, `_ga`). Nenhum JS na página lê esses cookies.
- Diagnóstico do ambiente remoto (RemoteApp, usuário `fabio.boas50`): **sem Python**,
  **sem internet de saída** (TCP ao servidor falha → transporte de volta é só
  clipboard), e o **Cookies DB do Edge existe/está fresco** mas fica **travado**
  (não copiável sem admin/VSS).
- Decisão: **coletor via CDP** em `remoto/coletar_siaa_cdp.ps1` (PowerShell puro,
  sem Python). Fluxo: fecha o Edge da sessão (gracioso), **reabre com
  `--remote-debugging-port` no mesmo perfil** abrindo acadêmico **e** tesouraria
  (SSO ainda válido recria o `JSESSIONID` do financeiro — sem novo login), fala
  CDP via `ClientWebSocket` e chama `Network.getCookies` por URL para cada módulo,
  monta os dois headers e joga no **clipboard**. Validado: ambos `OK` com JSESSIONID.
  - Por que não "copiar o perfil": o arquivo `Default/Network/Cookies` está com
    lock exclusivo do Edge → `File.Open` dá sharing violation. Reiniciar o Edge
    uma vez (cookies de sessão persistem no perfil) foi a saída.
  - Risco aceito pelo usuário: abrir o browser com `--remote-debugging-port` é
    técnica monitorada por EDR (pode gerar alerta). Funcionou nesta instituição.
- session-api ganhou apoio ao fluxo (deploy no Easypanel):
  - `GET /history` (token) + histórico TSV `cookies/keepalive_history.tsv` gravado
    pelo keepalive a cada ciclo (ts UTC, status, VIVO/MORTO, rotacionados, hash
    canônico) — para medir rotação/queda. Nunca grava valor de cookie.
  - `extract_cookie_header()` na página/POST aceita **"Copiar como cURL"**, header
    cru ou bloco de headers.
  - Botão **Testar** + `POST /session/<mod>/test` (usa `probe_cookie` do keepalive,
    sonda sem gravar) e campo **"colar os dois"** (`===ACADEMICO===`/`===FINANCEIRO===`)
    que separa e semeia/testa ambos de uma vez.
- Fluxo final de re-seed: rodar o `.ps1` no remoto → colar 1x na página
  (`http://168.231.99.126:5056/?token=...`) → Testar → Semear.

### 2026-10-31 — Coleta no canvas com OCR por região

- Modelo: Grok 4.7
- Decisão: a coleta Acadêmico/Financeiro no Windows App Web fica em
  `mfa_totp_test/canvas_remote/collect_flow.py`. Cada clique sai de um OCR
  da região atual e passa uma vez por `shot_to_css`. A validação continua
  no parser e no probe já comprovados (Edge 156, sem gravar cookies).
- Contexto: a coleta acadêmica por cURL bash foi comprovada (200 JSF).
  Consulta Financeira não abre em cima de abas de consulta deixadas pela
  automação; a recuperação é fechar essas abas, abrir uma Consulta
  Acadêmica nova, buscar e só então clicar o botão uma vez.
- Alternativa descartada: repetir cliques com coordenadas fixas da captura
  anterior.

### 2026-11-01 — Coleta dos dois módulos sem aluno e sem Consulta Financeira

- Modelo: Grok 4.7
- Decisão: `collect_flow` abre cada módulo pelo menu (Consulta Acadêmica e
  Consulta Alunos - Caf), abre o DevTools remoto só depois do formulário,
  filtra a Rede e clica Buscar com o campo vazio. O cURL (bash) é o da
  requisição `consultaAcademico.jsf` ou `consultaTesouraria.jsf`. O submenu
  de Cópia é lido no lado em que aparecer. A validação segue o probe Edge 156,
  sem gravar cookies e sem executar o cURL no shell.
- Contexto: o desvio que acertava o cabeçalho Nome era a linha escolhida, não
  um deslocamento global. O clique usa a caixa CSS da mesma captura
  (`shot_to_css`) e a linha da requisição só vale se a caixa estiver abaixo
  de Nome. O Tesseract recebe DPI fixo para não reescalar o recorte.
- Alternativa descartada: deslocar todo clique 30 px, e o botão Consulta
  Financeira da tela acadêmica.

### 2026-11-02 — Prova integrada acadêmico e financeiro

- Modelo: Grok 4.7
- Validação: uma execução de `python -m canvas_remote.collect_flow` a partir
  do Início, em 123 s, sem intervenção externa. A coleta acadêmica levou
  58,3 s e a financeira 51,8 s. Os dois probes retornaram cookie sim, HTTP 200
  e `provavel_vivo_200_jsf`. Os consumidores em memória confirmaram a consulta:
  acadêmico encontrado e carregado, com 4 iframes; financeiro sem página de
  login, com 0 vencidos, 0 a vencer e 30 pagos.
- Transição: com as duas abas abertas, a aba mais clara confirma o módulo. O
  financeiro foi aberto pelo menu e a Rede recebeu o filtro correspondente.
- Limite respeitado: a execução não grava cookies, não envia nada à
  session-api e não altera produção.
- Próximo trabalho: login/MFA.

### 2026-11-02 — Executor da sessão autenticada até as duas consultas

- Modelo: Grok 4.7
- Decisão: `prova_sessao` reconhece o SIAA já autenticado e chama
  `collect_flow.run`. O filtro da Rede é o de `open_rede` /
  `_apply_network_filter`, o mesmo da correção do campo. Etapas anteriores
  ao ponto inicial ficam `nao_exercitada`.
- Validação: uma execução a partir da sessão já aberta, em 123 s, limite de
  300 s. Login não reiniciado (0 ações). Acadêmico found/loaded, HTTP 200,
  4 iframes. Financeiro HTTP 200, 0 vencidos, 0 a vencer, 30 pagos. Os dois
  probes: cookie sim, HTTP 200, `provavel_vivo_200_jsf`. Recuperação:
  DevTools fechado no início. Sem gravar cookies e sem produção.
- Pendente: a mesma orquestração desde o Chrome dedicado fechado.

### 2026-11-03 — Prova desde o Chrome dedicado fechado

- Modelo: Grok 4.7
- Decisão: o link direto que cai no login Microsoft local chama o tratamento
  local já existente, sem abrir o endereço de novo. A escolha de conta remota
  confirma o endereço no cartão e, se ele não aparecer, na lista da mesma
  captura. “Escolha uma forma de entrar” com “Usar minha senha” é método, não
  aprovação pendente.
- Validação: `python -m canvas_remote.prova_sessao 360` desde o Chrome
  dedicado fechado, das 11:41:39 às 11:45:09, 209 s, código 0. Local: conta,
  “Use sua senha”, senha já preenchida, método alternativo, código e um TOTP.
  Recurso: Conectar e Entrar. Remoto: Office 365, conta institucional, “Usar
  minha senha”, senha já preenchida, método de código e um TOTP. SIAA
  autenticado em 6 ações remotas. A conta remota foi confirmada na primeira
  leitura do cartão, sem releitura vazia. Coleta: avisos de localização e
  restaurar fechados; acadêmico cookie sim, HTTP 200, 4 iframes; financeiro
  cookie sim, HTTP 200, 0 vencidos, 0 a vencer, 30 pagos. Sem gravar cookies
  e sem produção.
- Etapas remotas não exibidas nessa execução: “Use sua senha” e o método
  alternativo do Authenticator.

### 2026-11-03 — Repetibilidade de f357751

- Modelo: Grok 4.7
- Conferência às 11:54:02: HEAD `f357751`, executor sem diferença local,
  link=sim, conta=sim, cofre senha=sim, totp=sim. Há alterações locais fora
  do executor; nada foi descartado.
- Prova 1, 11:54:15–11:57:37, 200,9 s, código 0. Mesmo caminho da referência:
  login local completo, Conectar, Entrar, Office 365, conta, “Usar minha
  senha”, senha preenchida, código e TOTP. Avisos de localização e restaurar
  fechados. Acadêmico e financeiro: cookie sim, HTTP 200; 4 iframes; 0
  vencidos, 0 a vencer, 30 pagos.
- Prova 2, 11:57:39–11:59:47, 127,4 s, código 0. Sessão já válida: Conectar,
  Entrar e SIAA autenticado, com o login remoto `nao_exercitada`. Só o aviso
  de localização foi fechado. Os dois consumidores repetiram o mesmo
  resultado.
- Referência anterior: 209 s, em 11:41:39.

### 2026-11-10 — Executor Linux em serviço separado

- Modelo: Grok 4.7
- Decisão: o navegador do Windows App roda num serviço Linux próprio, com
  tela virtual de 1920×1080, perfil e estado em volumes novos. O CDP fica em
  127.0.0.1:9222 e não é publicado. A inspeção visual só existe no Compose
  opcional, preso a 127.0.0.1:5900 e a um arquivo de senha VNC montado.
  Segredos de Linux são os arquivos `senha` e `totp` em `SIAA_SECRET_DIR`;
  o Windows continua no DPAPI e não lê esses arquivos. Um blob DPAPI é
  recusado, sem tentativa de descriptografar.
- Contexto: a prova 20261110-132849 permanece a base Windows. O login, a
  conta e a coleta são os mesmos módulos. O que impedia importar esse fluxo
  no Linux era a recusa na carga de `remoteapp_dpi` e `remoteapp_window`;
  os tipos de captura passam a carregar, e as funções de tela continuam
  exclusivas do Windows.
- Alternativa descartada: copiar ou abrir os cofres DPAPI dentro da imagem.
- Impacto: executor Linux, lançamento do navegador e leitura de segredos.
  Sem deploy, sem login real e sem publicação.
- Serviço EasyPanel: `siaa-executor-linux`, branch `feat/executor-linux`,
  Compose `linux/executor/compose.yml`. O contexto de build `../..` resolve
  para a raiz do repositório. `/segredos` é somente leitura e aponta para
  `/var/lib/siaa-executor-linux/segredos`, fora do checkout. O diagnóstico
  deixa esse diretório vazio. Os nomes dos volumes são lidos do contêiner
  criado pelo EasyPanel, sem assumir o `name` do Compose. A prova tem trava
  própria, solta também na falha, além da trava do serviço.

### 2026-11-13 — Uma observação decide e localiza o alvo

- Modelo: Claude Opus 5.5
- Decisão: `observar` roda o OCR e a classificação uma única vez por captura
  e, nessa mesma captura, localiza o alvo (cartão da conta, link “Use sua
  senha”, campo e Entrar da senha, campo do código). `perform` captura de
  novo, observa com a mesma função e só age se `confirmar_acao` devolver o
  mesmo passo. Se não confirmar, isso conta como `confirmacao sem acao`: não
  há clique nem envio, e a espera continua até o limite de transição. Alvo
  ausente numa tela reconhecida também espera, em vez de parar. Um quadro
  ilegível não substitui a última observação útil. Toda parada grava a
  captura da decisão, sanitizada, em `diagnostics/parada-decisao.png`.
- Contexto: as capturas existentes mostraram que o campo de senha não era
  encontrado no canvas (âncora e faixa diferentes das usadas no
  preenchimento) e que `read` e `perform` usavam localizadores diferentes
  para “Use sua senha”. A faixa do campo de código não cobria o diálogo no
  tamanho do Linux (verificado com a captura do Windows reduzida a 80 %). Os
  testes simulados injetavam um ponto pronto e por isso não detectavam esses
  defeitos.
- Alternativa descartada: reler o estado no `perform` com outro
  localizador, e nova checagem de conta no ponto da senha (a continuidade
  vem de `confirmed_in_run`).
- Impacto: `canvas_remote/login_actions.py` e os testes com capturas reais.
  A comparação exata da conta e o envio único de senha e TOTP continuam
  iguais. Sem deploy, sem login e com publicação 0.

### 2026-11-16 — Renovador do executor (pull, desligado por padrão)

- Modelo: Claude Opus 5.5
- Decisão: `canvas_remote/renovador.py`, filho de `sessao_virtual.sh` só com
  `SIAA_RENOVACAO=1` (padrão ausente). A cada 30 s testa `prova.lock` sem
  segurá-la e chama `POST /renovacao/executor/sondar` (contrato
  `CONTRATO-RENOVACAO-SIAA.md` da session-api). Com `renovar`, grava
  `/estado/renovacao/atual.json` (atômico), roda
  `python -m canvas_remote.prova_sessao 480` com `SIAA_SESSION_PUBLISH=1` e a
  URL de produção só no ambiente do filho (o serviço continua com publicação
  0), envia `progresso` (mudança de etapa e heartbeat de 20 s) e `concluir`.
  A URL da API é `_URL_PRODUCAO_PUBLICACAO` de `prova_sessao` (nenhuma outra);
  o token vem de `/segredos/session_token` por `_token_do_arquivo`. O fluxo de
  autenticação, coleta e publicação não foi alterado.
- Resultado: lido das linhas que a prova já imprime (`login concluido`,
  `<mod> coleta … | http=… | classe | autenticado=…`, `<mod> consulta …`,
  `publicacao <mod> <status> …`, `parado <motivo>`). Publicação confirmada
  (`publicacao=ok`) e sessão validada (coleta 200 + consulta 200 sem login) são
  campos distintos. Qualquer publicação diferente de `ok`, ou a falta da linha
  depois de `validacao`, vira `incerta`. Paradas de intervenção viram `falhou`
  com `mfa_herdado_ou_ambiguo`, `conta_divergente`, `autenticacao_recusada` ou
  `politica_inesperada`. `parado prova ja ativa` → `cancelada`. Depois de
  credencial enviada nunca há `cancelada`.
- Prazo duro: 510 s (480 + 30) desde o `renovar`; ao estourar, SIGINT (os
  `finally` da prova rodam, 8 s), SIGTERM (4 s) e SIGKILL (2 s) só no PID da
  prova; o `concluir` chega antes dos 600 s da API (atribuição + 600 →
  `interrompida`). Primeiro `progresso` logo após o `renovar`; heartbeat 20 s
  (a API interrompe com 90 s de lease ou 120 s sem progresso). Com credencial enviada, login concluído
  ou alguma publicação → `incerta`/`prazo_excedido`; sem nada disso →
  `falhou`/`prazo_excedido` (não `cancelada`: uma prova que passa do próprio
  prazo é anomalia e `cancelada` não bloqueia, o que repetiria o travamento a
  cada sondagem).
- Reinício: `atual.json` aberto ao subir → `interrompida` (`reinicio_executor`),
  sem reexecutar; sem API, mantém o arquivo e não pede trabalho. `concluir` não
  entregue fica guardado em `atual.json` e é reenviado (nunca a prova).
  Rede/5xx (inclui 503 `estado_ilegivel`)/401 → tenta de novo; 409/404/400 →
  definitivo, limpa o local. Reentrega de `sondar` com id já iniciado
  (`atual.json` ou `/estado/renovacao/executadas`) é ignorada.
- Execução fantasma: `progresso` respondido com 409 `execucao_encerrada` ou
  404 (a API já encerrou a execução) antes de qualquer credencial → a prova é
  encerrada (SIGINT/SIGTERM/SIGKILL só no PID) e o renovador relata
  `cancelada` como relato tardio, sem nova tentativa. Depois de credencial
  enviada a prova NÃO é interrompida (cortar o MFA no meio é pior): conclui e
  relata (a API guarda como `relato_tardio`).
- Alternativas descartadas: API empurrar comando (exigiria endpoint de entrada
  ou socket Docker); renovador segurar `prova.lock` (a prova já a adquire e a
  prova manual precisa continuar possível); repetir a prova sozinho.
- Impacto: `renovador.py`, `test_renovador.py`, `sessao_virtual.sh` (iniciar e
  encerrar o filho, primeiro na ordem), `lib_sessao.sh` (orçamento de
  encerramento 37 s), `compose.yml` (`SIAA_RENOVACAO`), `RENOVACAO.md`. Sem
  deploy, sem login real e com publicação 0 no serviço.

### 2026-11-19 — Coleta: espera limitada da área de transferência após "cURL (bash)"

- Modelo: Claude Opus 5.5.
- Contexto (comprovado no log de `rn-35bf4e2f…`): o menu "Copiar → cURL (bash)" foi achado e clicado uma vez,
  mas a área de transferência não mudou em 0,7 s (`academico_copia RuntimeError clipboard nao mudou`). Não há
  captura; atraso da cópia do Windows App é hipótese.
- Decisão: `_aguardar_clipboard` relê até 6 vezes (0,7 + 4×0,45 + 0,5 = 3 s), sem novo clique e respeitando o
  prazo global; o conteúdo novo vai uma única vez ao validador existente (`validate_curl`, que faz a sonda de
  leitura), que decide se é cURL. Sem mudança → `clipboard nao mudou`, como antes. Atraso só aparece como
  `clipboard atrasado <modulo> leituras=N`, sem conteúdo.
- Alternativa descartada: validar a cada releitura (repetiria a sonda ao SIAA) ou clicar de novo.

### 2026-11-19 — Executor: coleta seletiva por módulo

- Modelo: Claude Opus 5.5.
- Decisão (contrato da API, "Renovação seletiva por módulo"): `sondar` pode devolver `modulos`; o renovador valida
  (subconjunto não vazio de acadêmico/financeiro, sem repetição; fora disso não roda) e chama
  `prova_sessao 480 --modulos <lista>`. Sem `modulos` (API antiga) e na prova manual: os dois, como antes.
- `collect_flow.run(modulos=...)`: coleta só os pedidos (imprime `modulos solicitados …`) e publica cada módulo
  **logo após** a validação funcional dele (publicação confirmada não é desfeita nem repetida). Para na primeira
  falha (sem seguir para o próximo módulo: reduzido após revisão integrada, o caminho de recuperação na tela nunca
  foi provado na tela real). Sem `modulos` (prova manual, API antiga): os dois, publicados no fim, como sempre.
  Prazo único de 480 s.
- Mudança de comportamento (só com `--modulos`): antes, login detectado no 2º módulo descartava também o 1º (tudo
  publicado no fim). Agora o 1º, já validado pela própria consulta, fica publicado.
- `resultado_da_prova(..., modulos=)`: só os pedidos contam para `concluida`; os outros vão `nao_executada`;
  publicação de módulo não pedido → `incerta`.

### 2026-12-08 — Portal SIAA reconhecido pela moldura quando a URL não é lida

- Modelo: Claude Opus 5.5
- Fato: o "Renovar agora" `rn-51a21e23` (07/12, só Acadêmico) parou em 33 s com
  `tela_desconhecida`, antes de qualquer credencial. A tela era o SIAA autenticado deixado pela
  prova p65 (aba "Consulta Alunos - Caf" ativa, DevTools aberto). Na captura preservada o
  reconhecedor implantado acha sessão e módulos, mas não "siaa"/"cruzeirodosul". Recolocando a
  barra de endereço de uma captura real, a mesma tela vira `siaa_autenticado`.
- Limite do fato: a captura tem a URL coberta pela sanitização; que a URL ao vivo não foi lida é
  inferência (o resto do critério passa nos mesmos pixels).
- Decisão: `_moldura_do_portal` aceita como endereço a moldura do portal, só com tudo junto:
  marca "Cruzeiro do Sul", "sair", "Início" e uma aba de consulta, e nenhum marcador do login
  Microsoft (`_blob_has_entra`). As exclusões de login continuam antes.
- Alternativa descartada: aceitar sessão + módulo sem endereço (ampliaria para telas ambíguas).
- Impacto: `siaa_login_states.py`, `test_portal_sem_endereco.py`, fixture
  `login_linux/siaa_caf_devtools_url_coberta.png` (real, URL e login cobertos). Sem deploy.

### 2026-12-08 — Espera pelo plano da Rede depois do F12 ("menu da rede ausente")

- Modelo: Claude Opus 5.5
- Fatos (`rn-86c582e9`, 08/12, Acadêmico, depois da reconexão e login com TOTP): DevTools fechado
  antes do F12 (`filtro localizado nenhum`); `_aguardar_sinal` saiu ao ver a aba **ou** o painel;
  como não houve "rede ausente" e o painel não estava pronto, só a aba foi vista. Uma única decisão
  depois disso deu `sem_menu` → "menu da rede ausente" (8,9 s na etapa), sem captura. Leitura
  posterior, sem clique: Rede selecionada e painel pronto.
- Hipótese (não comprovada, faltou a captura da decisão): o painel ainda renderizava.
- Decisão: `open_rede` relê sem tecla nenhuma (`aguardar_plano_rede`) até um plano acionável
  (`ja_selecionada`, `clicar_rotulo`, `abrir_menu`) ou `ESPERA_PLANO_REDE_S` (12 s), limitado pelo
  prazo global. Vale também com o DevTools já aberto. Sem plano: para como antes ("menu da rede
  ausente"), agora com nota `rede_espera`/`menu_da_rede_ausente` e recorte sanitizado. Nenhum
  segundo F12 (fecharia o painel). Tela recusada por `tela_para_rede` continua recusada.
- Impacto: `collect_flow.py`, `test_espera_plano_rede.py`. Sem deploy.

### 2026-12-08 — Candidato integrado de estabilização (#63 + #64 + #65 + #66 + #67)

- Modelo: Claude Opus 5.5
- Ordem em `_abrir_e_buscar`: menu → confirmação → Rede (com a espera do #67) → formulário (#65)
  → limpeza → Buscar. `ModuloIndisponivel` em qualquer etapa → uma reabertura da aba (#64), mesmo
  prazo e mesma trava.
- Ligação nova: se, depois do único "Limpar" da página, o "Buscar" não volta e a página mostra
  "Funcionalidade indisponível" (ciclo de 07/12, 18:22), `_garantir_buscar` levanta
  `ModuloIndisponivel`; login na página → `SessionExpired`; leitura falha ou sem aviso → a parada de
  antes (`formulario carregado`). Nota `formulario ... resultado=buscar_nao_reapareceu pagina=<classe>`.
- #61 fica fora. Sem deploy.

### 2026-12-16 — Menu do módulo pela árvore estrutural (incidente rn-f8180c08)

- Modelo: Claude Opus 5.5
- Fato (reprodução offline na imagem implantada, sem rede): na captura 57 da `rn-f8180c08` o
  Financeiro estava aberto e o "Consultas" dele recolhido (y 432), mas o psm 6 da caixa do menu
  (x até 22 % da largura, com o painel central dentro) não devolveu essa linha nem a do
  cabeçalho. Com só o painel apagado (x ≥ 322), o mesmo psm 6 devolve "consultas" em y 432.
  Houve um clique no cabeçalho e nenhum em "Consultas"; a releitura única terminou em
  "item de consulta ausente".
- Decisão: `canvas_remote/menu_arvore.py`. As linhas da árvore saem dos pixels da coluna da
  árvore (faixas de tinta, sem o painel central; a borda do painel é medida, com 0,168 w de
  reserva). Um item tem ícone e, se tem filhos, uma seta: aberta (mais larga que alta) ou
  fechada (mais alta que larga). O nível vem da coluna do ícone entre as colunas da própria
  captura; o pai é o item anterior um nível acima. Aberto = filhos visíveis, conferido com a
  seta; a divergência é transição (espera). O rótulo é lido por linha (psm 7; faixa azul exata
  na linha selecionada). Os níveis 0 e 1 aceitam uma letra trocada (semelhança ≥ 0,85, rótulos
  vizinhos ≤ 0,53) e um rótulo desconhecido conta como ilegível (espera); as folhas exigem o
  padrão do módulo. O alvo só vale dentro do grupo: cabeçalho de nível 0 único, "Consultas"
  filho direto único dele, item filho direto único desse "Consultas".
- `open_consulta`: cada passo parte de uma captura estável (duas leituras iguais da árvore, até
  5, 0,35 s entre elas). A árvore incerta, em transição ou ilegível relê (até 3 vezes) e depois
  para. Cabeçalho até 1 clique, "Consultas" até 2 (cada um decidido numa captura estável nova),
  item 1. Ambiguidade ou ausência com tudo legível param sem clique. Os recortes de parada
  passam a sair com o painel central em branco.
- Comparação com o implantado (`c67a769`) em 47 capturas únicas × 3 módulos: 136 decisões
  iguais e 5 diferentes. As diferentes: a captura 57 (o antigo para; o novo abre o "Consultas"
  do Financeiro, y 432) e 4 observações do Acadêmico com o item já visível e selecionado (o
  antigo clicaria em "Consultas", fechando o grupo; o novo clica no item). Custo: a árvore leva
  de 2,3 a 3,8 s por captura (o psm 6 antigo levava de 1,2 a 2,0 s, com `--cpus 1`).
- Alternativa descartada: só apagar o painel antes do psm 6. Corrige a captura 57, mas mantém a
  hierarquia por proximidade de linhas OCR da tela inteira.
- Impacto: `menu_arvore.py`, `collect_flow.open_consulta` e diagnósticos do menu, testes
  (`test_menu_arvore.py`; os testes da orquestração antiga saíram de `test_menu_consultas_ocr.py`
  e `test_menu_consultas_reabertura.py`) e 6 fixtures. Sem deploy, prova ou interação remota.

### 2026-12-17 — Aviso "Funcionalidade indisponível" reconhecido depois do menu

- Modelo: Claude Opus 5.5
- Fato: as duas paradas `formulario ausente` mais recentes (rn-58fdeaab, Acadêmico 14/12; rn-9beb54ba,
  Financeiro 15/12) mostram, no recorte preservado da recusa, o aviso do SIAA "Funcionalidade
  indisponível no momento. Ao persistir, realizar o logoff e logon no SIAA.".
  - O aviso já era reconhecido no Buscar (`classificar_aviso`, reabertura única `_reabrir_uma_vez`), mas não depois do clique no item do menu.
  - Por isso a parada saía como `formulario ausente`, sem a reabertura e com a classe errada.
- Decisão: antes de recusar a tela em `open_consulta`, lê o aviso da página (mesma região e mesma função).
  - Com o aviso, lança `ModuloIndisponivel`, que segue o caminho já existente: uma reabertura e depois `modulo_indisponivel`.
  - Sem o aviso, ou com OCR indisponível, a recusa é a de antes.
- Fora do escopo: a 3ª ocorrência (rn-643e1b9e, 02/12) era a aba Início, ou seja, o módulo ainda não tinha aberto. Foi tratada pela espera de 20 s do #59.
- Testes: `test_menu_aviso_indisponivel.py`, com os recortes reais reposicionados na captura e Tesseract real.

## Convenções

- Responder/registrar em português.
- Não commitar `.env`, `cookies/` nem `.siaa_profile/` (já no `.gitignore`).
- Cookies de sessão são sensíveis: nunca logar seus valores.

### 2026-11-27 — Janela do Edge remoto restaurada antes do login remoto

- Modelo: Claude Opus 5.5
- Contexto: em 27/11 (10:31 e 22:17 UTC) o Edge do RemoteApp abriu em janela restaurada,
  com "Restaurar páginas"; o login do SIAA ficou cortado, sem "Entrar com Office365" visível,
  e a tela ficou desconhecida até a parada. As capturas de login que funcionaram mostram o
  mesmo aviso com a janela maximizada: o que impede é o tamanho da janela, não o aviso.
- Decisão: `canvas_remote/janela_remota.py` (`PreparoJanela`), chamado por
  `_wait_known_remote` antes de qualquer credencial remota. Reusa `restored_window` e
  `maximize_glyph`; só trata a janela cujo cabeçalho é do fluxo (aba/endereço do SIAA ou do
  login Microsoft), com o X de fechar à direita do maximizar. Um clique em maximizar por
  execução, confirmado pela captura seguinte (até 6 s); senão para. Controles não
  identificáveis ou janela fora do fluxo, com tela desconhecida: para sem clique. O aviso
  "Restaurar páginas" não é tocado (as capturas maximizadas com ele são reconhecidas). Depois
  do ajuste a tela é reclassificada e a espera limitada de estado desconhecido continua valendo.
- Preservação: `canvas_remote/paradas.py` grava cada parada em
  `<SIAA_STATE_DIR>/diagnostics/paradas/<UTC>-<pid>-<origem>.{png,txt}` com criação exclusiva
  (sem sobrescrever), além do `parada-decisao.*` de sempre. Só imagem sanitizada e motivo.
  Retenção: até 200 paradas; acima disso apaga só as mais antigas com mais de 14 dias.
- Alternativas descartadas: coordenadas fixas do botão; fechar o aviso (desnecessário);
  reenviar credenciais ou repetir a maximização.
- Impacto: login remoto do executor. Sem deploy, sem login real e com publicação 0.

### 2026-11-27 — Telas transitórias aguardam sem clique antes de maximizar

- Modelo: Claude Opus 5.5
- Contexto: o PR #40 implantado parou na primeira leitura do canvas numa tela de logon do
  Windows ("Aguarde o(a) FSLogix Apps Services"), classificada como janela sem controles,
  em vez de esperar. Rollback para c7fe581 no mesmo dia.
- Decisão: `PreparoJanela.ajustar` só clica com identificação positiva do Edge remoto; nas
  demais situações (`sem_controles`, `nao_e_edge`, indefinida) registra uma vez e aguarda sem
  clique, e a espera limitada de estado desconhecido (20 s) decide a parada. Só a maximização
  não confirmada pela captura seguinte para a prova.
- Impacto: `janela_remota.py` e testes (captura real do FSLogix com o nome coberto). Sem deploy.
- Sanitização das capturas: `_ocultar_captura` também cobre o nome exibido na tela de logon
  do Windows (status "Aguarde o(a) FSLogix...", "Bem-vindo" etc.) e confere por novo OCR.
  Texto restante, imagem ilegível ou falha de codificação levantam `CapturaInsegura`: grava-se
  só o diagnóstico textual (`captura=omitida sanitizacao insegura`), e o `parada-decisao.png`
  antigo é apagado antes, para nunca ficar a imagem de outra parada no lugar.

### 2026-11-28 — Classificação dos erros de login e evidência de credencial

- Modelo: Claude Opus 5.5
- Decisão: o renovador classifica as paradas nas classes do contrato da API (#43):
  `conta_bloqueada`, `credencial_rejeitada`, `codigo_rejeitado`, `solicitacao_negada`,
  `desafio_expirado`, `transacao_invalida`, `tela_desconhecida` e `prazo_excedido` (timeout), e
  envia `evidencia.credencial_na_etapa` (`sim`/`nao`/`desconhecido`) com `evidencia.etapa`. A prova
  registra `intencao credencial …` antes de cada envio; `nao` só com essa instrumentação ativa,
  prova completa e nenhuma intenção nem envio na etapa (intenção sem envio = `desconhecido`). Recusa de senha/código só com frase específica e
  campo visível; a palavra genérica continua parando, como "recusa sem contexto". Conta
  bloqueada e senha recusada no OCR remoto só param (nenhum clique novo). TOTP não declara
  relógio nem código novo (sem repetição). Com a API anterior, o renovador reenvia uma vez no
  contrato antigo só após o 400 `evidencia: campo nao permitido` (nunca em outro 400, rede ou 5xx).
- Detalhes: `docs/CLASSIFICACAO-LOGIN.md`.

### 2026-12-07 — Reconhecimento de "Funcionalidade indisponível" (diagnóstico)

- Modelo: Claude Opus 5.5
- Decisão: na parada da espera do Buscar (`rede_limpa._aguardar_buscar`), a mesma captura é
  lida na região da página (a de `_raise_if_expired`) e classificada por `collect_flow.aviso_da_pagina`:
  `modulo_indisponivel` ("Funcionalidade indisponível") → `ModuloIndisponivel`;
  `sessao_expirada` → `SessionExpired`; `sem_aviso` → a parada da Rede de sempre. A nota registra só
  `pagina=<classe> requisicoes=<n> estado=<motivo>`, sem texto da tela. A quantidade de requisições
  é observação, não causa. A coleta imprime `diagnostico modulo_indisponivel` e, para as duas
  classes, `etapa_interrompida <etapa> <classe>` (antes a sessão expirada chegava ao renovador como
  `coleta:desconhecida`, rn-dd1c339b).
- Contexto: rn-385482d9 (07/12) parou como `quantidade_1`; a observação somente leitura mostrou o
  aviso na aba Consulta Acadêmica, com o portal autenticado e o Financeiro vivo.
- Não feito: nenhuma recuperação (fechar/reabrir a consulta, logoff, novo login). Proposta à parte.
- Impacto: `collect_flow.py`, `rede_limpa.py`, `test_modulo_indisponivel.py` e a fixture sanitizada
  `rede_linux/modulo_indisponivel_academico.png`. Sem deploy e com publicação 0.

### 2026-12-07 — Recuperação limitada do módulo indisponível (uma reabertura da aba)

- Modelo: Claude Opus 5.5
- Decisão: em `_coletar_modulo`, só quando a parada do Buscar é `ModuloIndisponivel` (aviso
  reconhecido, #63), `_reabrir_uma_vez` fecha a aba do módulo pelo "×" (`botao_fechar_da_aba`: uma
  única palavra-símbolo 4–30 px à direita do nome, com traço escuro conferido), confere que a aba
  sumiu e repete menu, confirmação, Rede, limpeza e **um** Buscar. Uma vez por módulo e por execução,
  só com `RESERVA_REABERTURA_S` (120 s) de prazo restante. Aviso de novo, aba que não fecha ou sem
  tempo → `ModuloIndisponivel` (para). Login na tela → `SessionExpired`. Nenhuma outra parada reabre.
- Validação que motivou: ciclo controlado de 07/12 (15:49) e `rn-06c7b5cf` (16:24): aviso some, duas
  XHRs, sonda 200, consulta autenticada, Financeiro intacto, sem logoff e sem login.
- Fora: logoff, novo login, execução extra (o orçamento da API não muda) e Inscrições (fluxo próprio).
- Impacto: `collect_flow.py`, `test_reabertura_modulo.py`, fixture `abas_consulta_academica_e_caf.png`.

### 2026-12-07 — Formulário com aluno carregado: um "Limpar" da página antes do Buscar

- Modelo: Claude Opus 5.5
- Contexto: a prova p64 e a renovação automática `rn-b6a08018` (07/12) pararam em `buscar ausente`.
  A aba Consulta Acadêmica mostrava um aluno carregado ("Limpar" sem "Buscar"); a consulta funcional
  faz busca e carga do aluno com o mesmo cookie. Desde o #60 a coleta exige o clique em Buscar.
- Decisão: nova etapa `<modulo>_formulario` (`_garantir_buscar`), depois de abrir a Rede e antes de
  limpá-la. "Buscar" visível → nada muda. Sem "Buscar" e com o "Limpar" **da página** → um clique e
  espera de até 10 s (limitada pelo prazo global) pelo "Buscar"; se não reaparecer → para
  (`formulario carregado`), sem segundo clique. A área da página é a de `_content_box` cortada na
  borda esquerda do DevTools (`rede_limpa.borda_esquerda_devtools`, a partir do círculo de gravação da
  Rede); sem Rede ou sem borda, nada é clicado. Notas só com classes (`formulario modulo=… estado=…`).
- Por que antes da limpeza da Rede: a requisição gerada pelo "Limpar" não entra na contagem do Buscar.
- Pendente: ciclo controlado no SIAA para confirmar que o "Limpar" do formulário só zera o formulário.
- Impacto: `collect_flow.py`, `rede_limpa.py` (extração de `_circulos_da_barra`, sem mudar
  `botao_limpar`), `test_formulario_carregado.py`, fixture `botao_limpar_formulario.png`. Keepalive,
  cookies e renovação automática inalterados.

### 2026-12-10 — Releitura do filtro da Rede com a borda esquerda (rn-6969fd81)

- Modelo: Claude Opus 5.5
- Fato: no episódio `ep-dacc87e2` a renovação automática do Financeiro (rn-6969fd81, 09/12
  00:34 UTC) logou (7 ações) e parou em `financeiro_rede` com `filtro da rede nao recebeu o
  texto`. O recorte gravado mostra `consultaTesouraria.jsf` no campo; o painel leu
  `onsultatesourariajsf` (sem o "c"), como em rn-2214d359 (03/12). Foi falso negativo da
  verificação por OCR na coleta, não indisponibilidade do SIAA. O Financeiro ficou bloqueado
  (`falha_execucao`) e o episódio ficou aberto.
- Causa no código: a releitura do campo recorta exatamente a caixa da linha lida, e essa caixa
  começava depois do "c" encostado no ícone. No recorte real, 12 px a mais só à esquerda, em 2x,
  leram `consultatesouraria.jsf`.
- Decisão: terceira variante em `_RELEITURA_FILTRO` com extensão só da borda esquerda. Comparação
  exata e regra de ambiguidade (outro filtro, "mais filtros") continuam valendo para todas as
  leituras.
- Alternativas descartadas: tolerância de letra na comparação; margem em todas as bordas (o caso
  do #54 perdeu o texto com margens maiores).
- Fora deste PR (política, session-api): o orçamento de 3 execuções é do episódio inteiro; com o
  Financeiro bloqueado o episódio não fecha e as reexpirações do Acadêmico consomem o mesmo saldo
  até `orcamento_esgotado` (19:10 de 09/12).
- Impacto: `collect_flow.py`, `test_filtro_releitura.py` (leituras extras vazias no mock),
  `test_filtro_releitura_borda.py` e a fixture. Sem deploy, sem login, publicação 0.

### 2026-12-10 — Rótulo "Rede" relido na barra de abas e diagnóstico da Rede ausente (rn-b9a8346a)

- Modelo: Claude Opus 5.5
- Contexto: o Financeiro parou em `lista ilegivel` com a Rede aberta e uma única
  `consultaTesouraria.jsf` 200 xhr. `_rede` devolvia None porque as leituras normais
  leram a aba como "x +"; sem o rótulo, `ler_lista` devolve None.
- Decisão: só com o painel da Rede confirmado (`network_panel_open`), `_rede_na_barra`
  relê a faixa logo acima de uma única linha "Manter log", em escala 3 e 4, e aceita a
  palavra "rede" exata uma única vez. O uso é registrado no log
  (`rede rotulo releitura_barra`). As verificações da requisição não mudam.
- Diagnóstico: com a Rede não encontrada, `diagnostico_rede_ausente` ancora na fileira
  de tipos (não no rótulo), recorta só o DevTools abaixo da barra de endereço, aplica
  `_ocultar_captura` e a checagem de detalhes e grava por `paradas.preservar`. Sem
  garantia de sanitização, grava só os dados técnicos. Falha de gravação não troca o
  erro da parada.
- Validação: captura real `rede_financeiro_aba_rede_nao_lida.png`; prova só Financeiro,
  publicação 0 (releitura usada em 5 capturas, não nas leituras do Buscar).

### 2026-12-10 — Campo do filtro da Rede pela estrutura do DevTools (rn-85f99088)

- Modelo: Claude Opus 5.5
- Contexto: o Financeiro parou em "filtro da rede nao recebeu o texto" com
  `consultaTesouraria.jsf` no campo. O painel lido começa dentro da página do SIAA; na
  fileira de "Mais filtros", o OCR juntou a seta da barra de rolagem da página (fora do
  DevTools) ao começo do campo e leu "acc" (caixa 1436–1490), e essa linha virou o campo.
- Decisão: `_campo_por_estrutura` localiza o campo sem usar o texto lido: esquerda na
  fileira de tipos (borda interna do DevTools), direita antes de "Inverter", altura da
  linha de "Mais filtros". Exige um único "Mais filtros", um único "Inverter" e a fileira de
  tipos logo abaixo. Candidatas da fileira fora da caixa são descartadas, e a caixa inteira
  é relida por `releitura_do_filtro` (comparação exata e recusa de ambiguidade). Sem
  substituição de letras e sem margem nova.
- Validação: captura posterior e recorte da falha (reproduzem "a"/"acc" no código antigo),
  recorte do #69 e capturas dos outros módulos (mesmo resultado do código antigo).

### 2026-12-10 — Espera própria para carregamento reconhecido do aplicativo remoto (proposta)

- Modelo: Claude Opus 5.5
- Contexto: `rn-f85bf395` (17:43Z, ~46 s após o reinício do deploy do #72) fez Conectar e
  Entrar e parou com `tela_desconhecida`: a tela do Windows App "Carregar seu aplicativo está
  demorando um pouco mais do que o esperado" era classificada `desconhecida` e consumia o
  limite de 20 s de `_wait_known_remote`. Nas 24 aberturas bem-sucedidas o desconhecido durou
  4,1–18,9 s; as paradas no limite foram `rn-f1dc7cff` (Edge remoto aberto e em branco, 21,8 s)
  e esta (21,6 s). 40 s depois desta parada a sessão estava "Desconectado" (não se sabe se por
  desistência do Windows App ou outra causa).
- Decisão: só com a frase explícita de carregamento, `_wait_known_remote` espera até 90 s
  (contados desde a primeira vez, nunca reiniciados), sem clique, ajuste ou reenvio de senha,
  TOTP, Conectar ou Entrar; o prazo global da prova continua. Acima de 90 s para com
  `diagnostico carregamento_lento` (o renovador relata `tela_desconhecida`). Tela em branco e
  demais desconhecidas continuam em 20 s; `desconectado` e erros explícitos são classificados
  antes e param na hora.
- Alternativas descartadas: aumentar o limite geral de tela desconhecida; reconectar para medir.
- Revisão (14/12): a espera corre dentro do orçamento de login de 180 s, que ainda precisa do
  login remoto (38–101 s medidos). Só espera pelo carregamento enquanto restarem 105 s; depois o
  quadro volta à regra de 20 s. Teste reproduz o conflito do #73 original (sobravam ~42 s).
- Revisão 2 (14/12): os 20 s depois da espera consumiam a própria reserva. Agora, depois de uma
  espera de carregamento, nenhum quadro de espera (carregamento ou desconhecida) entra nos 105 s:
  para com `carregamento_lento reserva_login restante=…`, antes de credencial remota. A reserva
  é amostra (38–101 s), não máximo garantido; os testes registram o restante efetivo. Carregamento
  visto pela 1ª vez já dentro da reserva segue a regra de 20 s anterior ao #73 (sem piora).
- Impacto: `canvas_remote/login_actions.py`, `test_carregamento_remoto.py` e três capturas
  sanitizadas em `canvas_remote/fixtures/inicializacao_remota/`. Sem deploy.

### 2026-12-14 — Callback do Windows App assentado em rota do SPA (`#/devices`)

- Modelo: Claude Opus 5.5
- Contexto: a automática `rn-c42bcd7f` (14/12, 13:19:38–13:22:41Z) fez o login local (senha e
  TOTP locais enviados; última ação `acao totp` em t=20,5 s) e voltou ao Windows App em t=24,1 s
  (`/spa-signin-oidc`). A aba não saiu desse caminho; em t=181,0 s o orçamento de login (180 s,
  `prova_sessao._LOGIN_BUDGET`) encerrou com `parado tempo esgotado transicao`, mapeado para
  `prazo_excedido`. Conectar, Entrar e o login remoto não foram alcançados (o RDS não foi
  envolvido). Nas execuções anteriores essa transição durou 1,2–2,6 s. Observação somente
  leitura às 15:06Z: aba em `/spa-signin-oidc#/devices`, lista de dispositivos com o aviso de
  boas-vindas do Windows App ("Sua experiência com o Windows... / Próximo"). O log não guarda o
  fragmento, então não está comprovado que às 13:20Z já era essa tela (hipótese forte).
- Decisão: `retorno_em_transicao` considera transição só o callback sem rota do SPA; com
  fragmento `#/...` a página é estável e segue a decisão do catálogo (link já aberto → parada
  `catalogo` imediata com captura sanitizada, sem clique; link não aberto → abre o link direto
  uma vez). Resposta OIDC no fragmento (`#code=`, `#state=`) continua transição.
- Alternativas descartadas: aumentar o orçamento de login; clicar no aviso de boas-vindas
  automaticamente (ação nova na interface, depende de decisão do usuário).
- Revisão (14/12): três estados distintos. Callback em transição = `/spa-signin-oidc` sem rota
  (ou com resposta OIDC no fragmento); catálogo = rota do SPA (`#/devices`, `#/apps`, registrada
  como `rota=`); aviso de boas-vindas = diálogo do carrossel por cima do catálogo, só lido
  (`aviso_boas_vindas=sim|nao|indefinido`), nunca clicado pelo fluxo. Depois do login local
  (credencial local enviada), o catálogo retoma o link direto **uma vez por execução**
  (`SinalLogin.link_retomado`, `acao retomar link direto unica`); na segunda vez para em
  `catalogo` com `retomada=sim`. Um novo pedido de login local depois da retomada cai na guarda
  existente e para sem reenviar credencial.
- Impacto: `canvas_remote/resource_connect.py`, `canvas_remote/login_actions.py`,
  `test_resource_connect.py`. Sem deploy. Aviso dispensado manualmente em 14/12 15:18Z
  ("Próximo" e "Agora não", autorizado pelo usuário).

### 2026-12-14 — Célula Nome relida na mesma captura (rn-200c5277, `nome_nao_exato`)

- Modelo: Claude Opus 5.5
- Fato: o Financeiro parou em `financeiro_busca` com uma única linha `consultaTesouraria.jsf` 200 xhr
  visível (captura 78). Leituras registradas da busca: n=1 `sem_200`, n=2 `ok`, n=3 e n=4
  `nome_nao_exato`. Só a captura 78 (n=4) foi preservada, e só a partir da coluna Nome; as capturas
  de n=1 a n=3 e a página do SIAA à esquerda do DevTools não foram gravadas.
- Reprodução: com o recorte 78 recolocado na posição e a página real da Consulta Alunos - Caf à
  esquerda, o painel (x 690–1917) lê `consultaTesouraria,jjsf`. Com fundo liso, os mesmos pixels do
  DevTools leem o nome exato. Cabeçalhos delimitam Nome em 1455–1597; o ícone `QO` (1453–1467) fica
  antes da fronteira 1471 e o nome inteiro em 1473–1585. Não foi ícone grudado nem recorte incompleto:
  foi conteúdo fora do DevTools alterando a leitura do painel (CLAHE e segmentação do recorte todo).
  Que as leituras n=3/n=4 tenham sido exatamente essas é inferência, não registro.
- Decisão: quando a leitura do painel não dá o nome exato numa linha não ambígua, a mesma captura é
  relida só na célula Nome (da fronteira do ícone ao início da coluna seguinte, altura das palavras
  ±3 px, escala 3, psm 7). A regra é a mesma (nome inteiro, `^...$`); palavra fora da célula, leitura
  vazia ou outro nome continuam recusados; sem sufixo e sem troca de letras. Quantidade, tipo xhr,
  status 200, requisição nova e reconfirmação na cópia não mudam. O log ganha `releitura_nome=c/r`.
- Alternativa descartada: restringir toda leitura do painel ao DevTools (mudança maior, afeta
  cabeçalhos, filtro e rodapé); aceitar por prefixo/sufixo ou corrigir caracteres.

