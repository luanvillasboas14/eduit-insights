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

## Convenções

- Responder/registrar em português.
- Não commitar `.env`, `cookies/` nem `.siaa_profile/` (já no `.gitignore`).
- Cookies de sessão são sensíveis: nunca logar seus valores.
