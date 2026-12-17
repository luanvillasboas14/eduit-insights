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

### 2026-11-11 — Cookie morto virava pausa global: `/test` recusado e cookie novo não destravava

- Modelo: Claude Fable 5.1
- Sintoma: Matérias dos Alunos (DCZ) parado em "Consulta ao vivo adiada"; log do
  keep-alive em `academico pausa status=None` com `http_403 status=302` a cada
  backoff, `financeiro pausa` sem nunca sondar.
- Causa: o Acadêmico morreu e o SIAA passou a responder **302 →
  `access_denied.jsf`**. `situacao_operacional` classificava qualquer
  `access_denied` como `http_403`, e `http_403` abre **pausa controlada** (um
  estado só para os dois módulos, backoff até 45 min). Em pausa,
  `/session/<m>/test` recusava rodar e `POST /session/<m>` só gravava o
  arquivo: a única saída era esperar a sonda do backoff acertar.
- Decisão:
  1. `session_situacao`: 3xx com `access_denied` é **`sessao_expirada`**
     (AGENTS 2026-10-30: cookie inválido com UA novo dá 302 para
     `access_denied.jsf`). 403 cru segue `http_403` (WAF ambíguo).
  2. `session_store`: `expirada` guarda **`modulo`**; a sonda viva de outro
     módulo não a limpa (sem flap acadêmico/financeiro). Chave opcional,
     estado antigo continua válido.
  3. `bloqueia_acao_automatica` só bloqueia `desconhecido` e pausa por
     `indisponivel_siaa`. Pausa por `http_403`/`inconclusivo` é problema de
     cookie: o `/test` manual roda.
  4. `POST /session/<m>`: depois de gravar, `liberar_sonda` (zera backoff e
     reserva da pausa por 403/inconclusivo) e roda `keepalive_once(m)` na hora;
     a resposta traz `sonda: {alive, status, classe}`. Salvar um cookie vivo
     destrava o DCZ imediatamente.
- Testes: `tests/test_disponibilidade.py::SessaoMortaNaoViraPausaTest`.
- DCZ (`siaa/availability.py`): mensagens para pausa `http_403`/`inconclusivo`
  e `expirada (modulo)`, fallback mostra `estado/motivo`; `/api/materias-alunos/diag`
  devolve o `/availability` cru.

### 2026-10-30 — User-Agent do Edge 156 (WAF do SIAA barra o 147 com 403)

- Modelo: Claude Opus 5.5
- Problema: todo cURL novo aparecia como morto (HTTP 403) no Testar do
  `session-api`. Com o mesmo cookie, o SIAA responde 200 para Chrome/Edge 150
  e 156 e 403 para o 147, com a página "Opss, página não encontrada!" do WAF.
  Cookie inválido com UA novo dá 302 para `access_denied.jsf`, não 403.
- Decisão: `src/siaa_http_client.py` (usado pelo `session-api` e pelo
  `keepalive`) e os apps locais em `SIAA/` mandam UA e `sec-ch-ua` do Edge 156.
  O `dcz-crm-sync` usa os mesmos valores. Se o WAF subir o corte de novo,
  trocar a versão nos dois projetos.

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

### 2026-11-16 — Ping AJAX JSF opcional no keepalive (modo `jsf`, desligado)

- Modelo: Claude Opus 5.5
- Decisão: o keepalive ganha o modo `jsf` (`SIAA_KEEPALIVE_MODO=jsf` ou
  `--modo jsf`), **desligado por padrão**; o GET de página continua o padrão e
  os dois modos nunca rodam no mesmo ciclo. Mecanismo adaptado de
  `mfpi1209/keepalive-siaa` (`scripts/siaa.mjs`): POST AJAX vazio
  (`javax.faces.partial.execute=@none`, `render=@none`, `Faces-Request:
  partial/ajax`) com o ViewState mais recente. Não foram trazidos Postgres,
  fila, agenda aleatória nem UI. Intervalo inalterado (180 s).
- Fluxo por módulo: sem visão guardada para o JSESSIONID atual, o ciclo é um
  GET da página protegida (mesmo critério de sessão do modo GET) que extrai o
  formulário esperado e o ViewState **de dentro dele**; nos ciclos seguintes o
  ciclo é só o POST. Uma requisição por módulo por ciclo (duas só quando o
  ping volta com visão expirada e o mesmo ciclo refaz o GET inicial).
- Formulários (sem presumir igualdade entre módulos): acadêmico `formPrincipal`
  (cliente `siaa_http_client`); financeiro `form` (capturas de
  `consultaTesouraria.jsf` de 2026-06-29; o cliente não faz POST JSF nesse
  módulo). Se o formulário esperado não estiver na página, o módulo segue
  tocado pelo GET inicial (motivo `formulario_ausente`), sem adivinhar outro.
- Persistência: `.<mod>.jsf_view.json` {form_id, action, referer, view_state,
  jsessionid_sha, atualizado_em}, no diretório dos cookies (permissão
  restrita, nunca logado, não lido pela API). A visão só é usada se o sha do
  JSESSIONID bater com o cookie vigente. `commit_jsf_result` grava cookie e
  visão juntos, sob a trava do módulo, só sobre a versão lida no início
  (CAS): publicação, semeadura ou sonda da API durante o ping vencem e a
  resposta antiga é descartada. Cookie inalterado não é regravado (vínculo da
  publicação intacto); cookie rotacionado é gravado como sonda e herda o
  vínculo pelo CAS.
- Classificação do ping (timeout 10 s conexão / 30 s leitura): HTTP 200
  sozinho não confirma. `disponivel` exige partial-response com ViewState novo
  e sem erro/redirect/login. `sessao_expirada`: redirect HTTP ou `<redirect>`
  JSF para login/`access_denied`, ou marcas de login no corpo (inclusive
  CDATA; frases como "sessão expirou" só contam em página HTML e depois da
  checagem de ViewExpired). `visao_expirada`: ViewExpiredException — **não** é
  falta de login: nada da resposta é aceito (nem um JSESSIONID novo), a visão
  é descartada e o mesmo ciclo refaz o GET inicial com o cookie gravado; esse
  GET decide a sessão e a disponibilidade (inclusive a reserva de pausa).
  `inconclusivo`: resposta incompatível, sem ViewState, redirect JSF
  não-login, outro erro JSF; visão descartada, GET no ciclo seguinte.
  `indisponivel_siaa`: timeout, rede, 5xx (visão mantida).
- Revisão independente (2 agentes Sonnet, só leitura): sem bloqueador.
  Corrigidos antes do commit: ViewExpired com texto "sessão expirou" virava
  `sessao_expirada`; visão expirada em pausa reagendava a pausa como
  `inconclusivo`; visão validada só depois de gravar o cookie; formulário em
  comentário HTML; `;jsessionid=` na action guardada; `<redirect>` para
  `login.jsf`. Aceitos: disponibilidade aplicada antes do commit (igual ao
  GET); `--once` sem trava de instância; status "Tudo certo" também com
  `inconclusivo` (texto do modo GET mantido).
- Não comprovado: que o POST `@none` prolongue a sessão mais que o GET (nem
  que algum dos dois reinicie a inatividade); o formulário do financeiro ao
  vivo; o comportamento no corte diário observado ~06:00 UTC. Medir antes de
  trocar o padrão.
- Validação ao vivo e volta ao GET: ver README, seção "Modo JSF do keepalive".

### 2026-11-16 — Agenda e status da conexão SIAA

- Modelo: Claude Opus 5.5
- Decisão: implementar no backend o contrato `docs/CONTRATO-CONEXAO-SIAA.md`
  (seção "Ajustes" registra os esclarecimentos). Módulo novo `src/conexao.py`
  (agenda, pausa manual, janelas, status, eventos); `run_forever` do keepalive
  passa a ser um laço de ticks (≤10 s) do `Agendador`; session-api ganha
  `GET /conexao/status`, `GET /conexao/historico`, `GET/PUT /conexao/agenda` e
  `POST /conexao/pausa-manual`, com o mesmo token. Rotas antigas,
  `/availability` e o TSV `keepalive_history.tsv` não mudam.
- Persistência no volume `cookies`: `conexao_agenda.json` e
  `conexao_pausa.json` (gravados pela API sob a trava `.conexao.lock`,
  mkstemp+replace, `versao` para 409), `conexao_status.json` (só o keepalive,
  atômico, a cada tick) e `conexao_eventos.jsonl` (só o keepalive, campos do
  contrato, corte em 3000 linhas a cada 50 anexos). Sem arquivo: agenda
  inativa (operação de sempre). Arquivo corrompido: tratado como inativo,
  keepalive segue, `ilegivel: true` no status.
- Laço: a cada tick lê agenda e pausa; pausa manual ou agenda ativa e fechada →
  nenhuma requisição ao SIAA (cookies e visão JSF ficam como estão); senão
  `executar_ciclo` quando vence o intervalo (`agenda.intervalo_s` ou o do
  comando). Fechada→aberta ou fim da pausa: uma verificação imediata
  (`origem=reabertura`); primeiro ciclo após subir: `inicio`. Sem login
  automático; expirada → `precisa_renovacao=true`. Uma thread, sem laços
  paralelos; trava de instância, `_write_status`, TSV e linha impressa mantidos.
  Fuso America/Sao_Paulo via `zoneinfo`, com reserva fixa UTC−3 se a imagem
  não tiver a base de fusos (o Brasil não tem horário de verão desde 2019).
- Auditoria — chamadas ao SIAA que ficam **fora** da agenda e da pausa manual:
  - sonda síncrona do `POST /session/<mod>` (publicação/semeadura,
    `keepalive_once` direto);
  - `POST /session/<mod>/test` (`probe_cookie`);
  - `python -m src.session_keepalive --once` (uso manual);
  - consultas do `insights-api` / `src/demo.py` (`siaa_http_client`);
  - outro repositório, painel `dcz-crm-sync`: "Consultar SIAA agora" e jobs
    como Matérias dos Alunos (estes consultam `/availability` antes, que **não**
    reflete a agenda nem a pausa manual).
  Decisão: **não** bloquear essas chamadas manuais nesta etapa; o status lista
  `fora_da_agenda` no JSON. A agenda controla só o keepalive: não há promessa
  de "zero tráfego ao SIAA fora do horário".
- Alternativas descartadas: thread separada para a agenda (dois laços tocando
  o SIAA); reiniciar o contêiner para aplicar a agenda; pausa manual via
  `/availability` (misturaria pausa humana com pausa por indisponibilidade).
- Não comprovado: efeito da janela fechada sobre a sessão (o teto do Entra
  continua; fechar a janela por horas tende a deixar a sessão cair por
  inatividade, e a reabertura só detecta, não renova). Sem deploy nesta etapa.

### 2026-11-16 — Renovação automática: decisão e estado na session-api

- Modelo: Claude Opus 5.5
- Decisão: a session-api decide e guarda o estado da renovação; o executor
  Linux só **puxa** trabalho por HTTPS de saída (`POST /renovacao/executor/sondar`)
  e informa progresso/resultado. Módulo novo `src/renovacao.py`; rotas novas em
  `src/session_service.py` (`/renovacao/status`, `/execucoes`, `/config`,
  `/suspensao`, `/solicitar`, `/liberar` e `/renovacao/executor/...`), mesmo
  token. Contrato: `docs/CONTRATO-RENOVACAO-SIAA.md` (seção "Ajustes" registra
  os esclarecimentos). Rotas antigas, `/availability` e o formato de
  `/conexao/*` não mudam; o keepalive não sabe da renovação (só passa a gravar,
  no status interno, o hash da versão sondada — ver correções abaixo).
- Persistência no volume `cookies`: `renovacao_estado.json` (sob a trava
  própria `.renovacao.lock`, RLock + fcntl/msvcrt, mkstemp+replace, `versao`
  para 409) e `renovacao_execucoes.jsonl` (uma linha por mudança de estado,
  só campos públicos, ~2000 linhas). Padrão sem arquivo: `ativa=false`.
  Arquivo corrompido: **falha fechada** (não atribui nada, status `bloqueada`/
  `estado_ilegivel`); só PUT config/POST suspensão reparam, com corte de
  evidência no instante do reparo.
- Regra do automático (tudo sob a trava, no instante da atribuição): config
  ativa e não suspensa; agenda aberta (ou inativa) e legível; sem pausa manual;
  disponibilidade não `pausa`/`desconhecido`; evidência `sessao_expirada` do
  keepalive fresca (`≤ 2*intervalo + 60 s`), com worker `ativo` e `em ≥
  ativo_desde`; episódio não bloqueado e com 0 tentativas; nenhuma execução
  ativa. Rede/5xx/visão expirada/inconclusivo/403/status antigo não disparam.
  Nada por duração presumida. Dois módulos = um episódio = uma execução.
- Episódio com id estável (`ep-` + hash do instante da primeira evidência),
  persistido; termina com os dois módulos `disponivel` depois dele ou com
  renovação `concluida` (corte impede reabrir com evidência velha).
  `falhou`/`incerta`/`interrompida` bloqueiam até "Liberar"; `cancelada` sem
  credenciais devolve a tentativa.
- Execuções: `pendente` (só manual) → `atribuida` (lease 90 s) → `em_execucao`
  (heartbeat ≤ 120 s; teto início + 600 s) → final. Prazos avaliados em toda
  leitura/sondagem, sem thread. `pedido_id` idempotente; 409 com execução ativa.
  Janela que fecha durante não interrompe: registra `janela_fechou_durante`.
- Manual: decisão humana; ignora ativa, **suspensão** (suspensão bloqueia só o
  automático), agenda e bloqueio; respeita execução ativa, pausa manual e
  disponibilidade desconhecida; não conta como tentativa automática; se falhar
  com episódio aberto, bloqueia o episódio.
- Alternativas descartadas: thread/timer na API para prazos (avaliação
  preguiçosa basta e sobrevive a reinício); disparo por duração da sessão
  (8/12 h); API empurrar comando ao executor (sem socket/SSH, só pull);
  cancelar pela API uma execução já atribuída quando a janela fecha (o executor
  pode já estar no login).
- Correções da revisão independente (mesmo dia): (A/B) a evidência
  `sessao_expirada` passou a ser amarrada à versão do cookie sondada — o
  keepalive grava, só no status interno (`sondas`), o hash da versão lida antes
  da sonda e o início do ciclo; a API exige hash == versão atual do arquivo e
  início do ciclo > corte. Ciclo em voo durante a publicação ou a re-semeadura
  não reabre episódio nem dispara após Liberar/Ativar/Retomar. Formato público
  de `/conexao/*` inalterado (testado). (D) no máximo 3 canceladas automáticas
  por episódio (depois `cancelamentos_repetidos`) e 300 s de espera entre uma
  cancelada e a próxima atribuição. (E) reentrega reinicia `inicio`/lease.
  (F) evidência com `em > agora + 60 s` recusada. Defesa: `cancelada` depois
  de etapa ≥ `autenticado` vira `falhou`/`saida_inesperada` (não devolve a
  tentativa). Alternativa descartada: corte só por horário (não distingue o
  ciclo em voo da sonda legítima sobre o cookie novo).
- Não comprovado: integração com o executor real e o painel (feitos em
  paralelo contra o contrato). Sem deploy, sem commit nesta etapa; testes só
  offline (`tests/test_renovacao.py`).

### 2026-11-16 — Intervalo aleatório opcional e exportação de diagnóstico

- Modelo: Claude Opus 5.5
- Decisão: a agenda (`conexao_agenda.json`, mesma `versao`/409) ganha
  `intervalo_modo` (`fixo` padrão | `aleatorio`) e `intervalo_min_min`/
  `intervalo_max_min` (1..30 min, `min ≤ max`, obrigatórios no aleatório).
  Arquivo sem os campos = fixo. O `Agendador` sorteia **uma vez por ciclo
  concluído** (fonte injetável, padrão `random.SystemRandom`; inteiro uniforme
  de segundos em `[min*60, max*60]`) e grava `worker.agendamento` no status
  interno; ticks, leituras da API e reinícios não sorteiam de novo. Reinício
  retoma o agendamento (passado → já; futuro → espera; além de
  `agora + máximo` → limita). Mudança de config durante a espera só limita a
  `agora + novo máximo`. Fechado/pausa manual: agendamento `null`, nenhuma
  sonda; reabertura verifica na hora (`origem=reabertura`). Tick ≤10 s,
  `visto_em`, trava de instância, relógio regressivo e exceção no ciclo
  inalterados; renovador e seus intervalos não foram tocados.
- Modo fixo: próxima execução = fim do ciclo + intervalo fixo vigente (como
  antes). Única diferença: um reinício com a próxima execução no futuro espera
  por ela em vez de sondar na subida (sem agendamento gravado, sonda já).
- Status: `worker` ganha `intervalo_modo`, `intervalo_min_s`,
  `intervalo_max_s`, `intervalo_sorteado_s`, `proxima_execucao` (a agendada;
  `null` fechado/pausado/disponibilidade em pausa). `desatualizada` deixou de
  ser `2*intervalo+60`: `visto_em` > 120 s, ou agendada + 120 s vencida sem
  verificação posterior, ou nenhuma verificação por mais que a maior espera
  possível + 120 s (ciclos só adiados). A renovação usa o **maior** intervalo
  do modo em vigor na evidência fresca (`2*max + 60 s`).
- `GET /conexao/diagnostico?desde&ate` (mesmo token; padrão 24 h, máximo
  7 dias): módulo novo `src/diagnostico.py`, só leitura de arquivos existentes
  (eventos, status, agenda, pausa, disponibilidade, estado/execuções da
  renovação, esta calculada numa cópia), lista branca campo a campo, limites
  5000 sondas / 500 renovações com `truncado`. Nunca exporta cookie,
  ViewState, token, hash, `publicacao_id`, JSESSIONID, `executor_id`,
  `pedido_id`, ids de execução/episódio, texto livre da pausa, aluno ou log.
- Contrato: `docs/CONTRATO-INTERVALO-DIAGNOSTICO.md` (seção "Ajustes").
  Testes: `tests/test_intervalo_aleatorio.py`, `tests/test_diagnostico.py`;
  três asserções antigas ajustadas à regra nova (forma do GET da agenda,
  campos do `worker`, `desatualizada` por `visto_em`).
- Não comprovado / fora de escopo: a aleatoriedade só distribui as
  verificações no tempo; **não** há evidência de que evite detecção nem de que
  aumente a duração da sessão (o teto do Entra continua). Painel não
  implementado nesta etapa. Sem deploy, sem commit.
- Alternativas descartadas: sortear a cada tick ou a cada leitura (mudaria a
  próxima execução sob polling); re-sortear ao mudar a config (adiaria a
  verificação); exportar linhas do `keepalive_history.tsv` (tem hash de
  cookie).

### 2026-11-18 — Módulo manual "Consulta de inscrições" (inscricoes)

- Modelo: Claude Opus 5.5 (coordenação), testes por agentes Sonnet.
- Decisão: terceiro módulo de sessão, `inscricoes`, na mesma session-api/keepalive/armazenamento, atualizado só
  por cURL colado no painel (card em "Atualizar sessão SIAA") e mantido pelo ping JSF da agenda existente.
  `VALID_MODULES` continua `academico`/`financeiro` (agora `MODULOS_AUTOMATICOS`): renovação automática,
  disponibilidade global e executor não mudam por construção. Novos `MODULOS_MANUAIS`/`TODOS_MODULOS`.
- cURL como dado (`src/sessao_inscricoes.py`): tokenização bash própria (aspas, `$'...'`, continuação),
  sem shell; HTTPS + host + caminho exatos (inclusive a action do formulário); só o header Cookie é extraído; o
  POST original (busca por CPF) nunca é repetido nem gravado. Testar = GET + ping `@none` sem gravar.
- Isolamento: o keepalive só sonda inscrições configurada; falha dela não grava `disponibilidade.json`
  (`_pausa_confirmada` não chama `aplicar_resultado_sonda` para módulo manual) e não muda `/availability`.
  Estados novos `nao_configurada` e `atualizacao_manual`; `precisa_renovacao` sempre false.
- Formulário: identificado na página (único POST com ViewState e action permitida; preferido `formParametros`),
  porque o id do exemplo ainda não foi validado ao vivo.
- Alternativas descartadas: incluir inscrições em `VALID_MODULES` (arrastaria renovação, pausa global e
  evidência da renovação); executar o cURL ou repetir o POST (carrega CPF).
- Impacto: `session_store`, `session_jsf`, `session_keepalive`, `conexao`, `session_service`, `renovacao`
  (MODULOS explícito), `diagnostico`, contrato `docs/CONTRATO-CONEXAO-SIAA.md`. Sem deploy e sem chamada real.

### 2026-11-19 — Ping JSF com sinal de login é confirmado por GET (incidente de 19/11)

- Modelo: Claude Opus 5.5.
- Contexto (comprovado nos registros): às 10:43:10 UTC o ping do acadêmico voltou com redirect para login 7 min
  depois de a visão ser aberta, sem nenhuma escrita no cookie, sem consumidor concorrente e com o login (APM)
  vivo (financeiro `ping_ok` no mesmo ciclo; navegador remoto autenticado). Um único ping virou
  `sessao_expirada`, disparou a renovação e a visão suspeita foi repetida a cada ciclo. Causa da perda não
  comprovada (sessão do módulo acadêmico invalidada no SIAA ou visão inválida tratada pelo app como login).
- Decisão: sinal de login no ping (redirect HTTP/JSF, login no XML, 401/403 com login) não decide sozinho.
  `_confirmar_login_por_get` descarta a visão (CAS sobre a versão lida) e faz o GET da página protegida no mesmo
  ciclo, com jar novo semeado com essa versão (nenhum cookie da resposta suspeita). GET com JSF válido → visão
  refeita, `disponivel`, motivo `visao_refeita_apos_login`, sem renovação. GET com login → `sessao_expirada`,
  motivo `login_confirmado_get`. GET com rede/403/5xx/inconclusivo → vale a classe do GET (não autoriza
  renovação). Publicação nova durante o ping ou o GET vence (`substituida`); a visão suspeita nunca volta.
- Custo: um GET a mais, só quando o ping indica login.
- Alternativa descartada: tratar todo redirect de login como visão inválida (esconderia expiração real).

### 2026-11-19 — Renovação automática seletiva por módulo

- Modelo: Claude Opus 5.5 (coordenação); painel por agente; revisões por agentes.
- Contexto: em 19/11 só o acadêmico expirou, mas a renovação coletou e publicou os dois; a coleta do financeiro
  (saudável) falhou e bloqueou o episódio inteiro.
- Decisão (contrato `docs/CONTRATO-RENOVACAO-SIAA.md`, "Renovação seletiva por módulo"): o episódio guarda estado
  por módulo (`modulos_estado`: tentativa, bloqueio, resolvido). A automática atinge só os módulos do episódio não
  resolvidos, não bloqueados, sem tentativa e com evidência fresca sobre o cookie atual; dois no alvo = uma execução.
  `sondar` devolve `modulos`. Na conclusão, cada solicitado `ok` é resolvido (nunca desfeito) e o resto é bloqueado
  sozinho; `concluida` exige só os solicitados; publicação de módulo não solicitado → `incerta`. `liberar` solta só
  os bloqueados (`modulos_liberados`); o manual atinge os não resolvidos. Status ganha `alvos`; execução ganha
  `modulos_solicitados`, `resultado` (completo/parcial/falha/cancelada) e `situacao` por módulo (derivados também
  para execuções antigas). Episódio antigo sem `modulos_estado` herda os valores do episódio.
- Reduzido após revisão integrada: módulo resolvido fica resolvido até o episódio terminar (sem reabertura no mesmo
  episódio). O executor para na primeira falha (sem seguir para o próximo módulo), mas publica cada módulo validado.
- Inscrições continua fora (`MODULOS` = acadêmico, financeiro). Prazo global de 480 s inalterado.
- Ordem de implantação: executor (sem `modulos` coleta os dois, como antes) → API → painel.

### 2026-12-16 — Classificação passiva das quedas e dos retornos (X1/X2)

- Modelo: Claude Opus 5.5
- Decisão: `src/classificacao_quedas.py` acrescenta ao evento do keepalive, só com
  enums e um inteiro: onde e qual evidência de autenticação apareceu
  (`*_marca`: caminho/query/corpo/nenhuma; `*_familia`: entra/apm/acesso_negado/
  login_siaa/texto_sessao/nenhuma), a classe do caminho do destino (`*_caminho`)
  e o formato do ViewState do ping (`ping_vs_formato`). Na primeira falha depois
  de `disponivel`, `queda_sinal` (aplicacao_indisponivel, autenticacao_externa,
  acesso_negado, login_siaa ou indeterminado); no primeiro `disponivel` seguinte,
  `retorno` (mesma_sessao, mesma_sessao_com_execucao, publicacao,
  intervencao_externa ou indeterminado) e `queda_s`.
- Contexto: desde 01/12 o Acadêmico teve quatro 302 que voltaram a 200 com o
  mesmo cookie (01/12 14:06, 14:35, 18:17; 09/12 18:13). O keepalive os tratava
  como sessão expirada. São os casos de regressão dos testes.
- Regras: nenhuma requisição a mais; sem sinal suficiente, `indeterminado`.
- Revisão (16/12): o estado (última classe e falha aberta) persiste em
  `cookies/.classificacao_quedas.json`, gravado só quando muda e com hashes
  salgados pelo próprio arquivo (nunca o hash direto do JSESSIONID); ilegível →
  começa vazio. `intervencao_externa` exige escrita manual DEPOIS da queda
  (origem passou a `manual`, ou a versão manual mudou); JSESSIONID diferente
  sozinho é `indeterminado` (o servidor pode reemitir). Evento com horário
  anterior ao último é ignorado; execuções só contam se o arquivo cobre o
  intervalo. Classe, motivo, pausa, espaçamento, gravação de
  cookie e a evidência da renovação não mudam.
- Alternativa descartada: reclassificar o 302 sem marca como "temporário" já na
  queda (não há sinal do servidor que separe isso de uma expiração antes do
  retorno).

### 2026-12-16 — Texto do alerta de renovação acompanha o episódio

- Modelo: Claude Opus 5.5
- Fato: o incidente de renovação é um por episódio (`ep.desde`), e `alertas.ciclo` gravava
  título, módulo e motivo com `setdefault`, só na 1ª detecção. No episódio de 15/12 o texto
  ficou "Bloqueado: Acadêmico … 1 de 3" depois de o Acadêmico ser resolvido e o Financeiro
  bloquear com 3 de 3.
- Decisão: os campos de exibição seguem a condição atual a cada ciclo. O texto avisado fica em
  `*_inicial`, e `atualizado_em` marca a última mudança. Nenhum aviso novo é enviado pela
  mudança; a ocorrência e a deduplicação ficam iguais. `GET /alertas` ganha `atualizado_em` e
  `motivo_inicial`.
- Alternativa descartada: reabrir ou reenviar o aviso a cada mudança (repetiria a notificação
  no mesmo episódio).

### 2026-12-17 — Diagnóstico de quedas nunca impede o keepalive

- Modelo: Claude Opus 5.5
- Decisão: `criar_rastreador()` constrói o rastreador do #87.
  - Se a importação ou a construção falhar, devolve um `RastreadorInerte` (sem observação) e o keepalive sobe igual.
  - `conexao.evento` passa a validar os campos novos sem depender do import: sem o módulo, eles ficam nulos e o restante do evento é idêntico.
- Registro técnico: só etapa e tipo da exceção, uma vez por etapa e processo.
  - Etapas: `import`, `construcao`, `observar`, `sinais`, `leitura`, `persistencia`.
  - Nunca entram a mensagem nem o caminho.
- Teste de equivalência: a mesma sequência de pings com e sem o diagnóstico gera as mesmas decisões (`precisa_renovacao`, estado, classe) e os mesmos eventos fora dos campos novos.

## Convenções

- Responder/registrar em português.
- Não commitar `.env`, `cookies/` nem `.siaa_profile/` (já no `.gitignore`).
- Cookies de sessão são sensíveis: nunca logar seus valores.

### 2026-11-28 — Contrato de classes de login e política de repetição (desligada)

- Modelo: Claude Opus 5.5
- Decisão: a API aceita classes de login mais finas (`tela_desconhecida`, `desafio_expirado`,
  `transacao_invalida`, `credencial_rejeitada`, `conta_bloqueada`, `codigo_rejeitado`,
  `solicitacao_negada`) e `evidencia.credencial_na_etapa` em `concluir`. A política de repetição
  (até 3 execuções automáticas por episódio/login compartilhado, esperas de 5 e 15 min,
  conferência fresca, coleta 302 e TOTP com no máximo 1 repetição, TOTP desativado) só liga com
  `SIAA_RENOVACAO_REPETICAO=1`. Tela desconhecida e transitórias só repetem com prova de que
  nenhuma credencial saiu na etapa. Recuperação sem execução (200 autenticado, mesmo hash ou não)
  suspende a renovação do módulo e só fecha com uma segunda sonda autenticada de ciclo
  posterior; publicação incerta reconcilia pela mesma regra e nunca repete. "Liberar" vira
  autorização auditada de orçamento novo. Toda execução automática seguinte do episódio respeita a
  espera; só módulos pendentes com expiração válida e fresca entram. No keepalive, falha HTTP de
  um módulo só espaça esse módulo (5, 15, 30, 60 min); a pausa global só abre com falha
  compartilhada ou de rede. `python -m src.renovacao_rebaixar` prepara o estado para voltar à
  versão anterior da API (nunca restaurar backup antigo). Ativação da política por último, depois
  de executor, keepalive e painel/alertas compatíveis.
- Alternativas descartadas: tratar `login_falhou` antigo como transitório; orçamento por módulo
  (duplicaria logins); fechar o episódio com um único 200.
- Detalhes, diferenças esperadas e ordem de ativação: `docs/RENOVACAO-REPETICAO.md`.

### 2026-11-28 — Espaçamento dos pings por módulo expirado ou bloqueado

- Modelo: Claude Opus 5.5
- Decisão: `src/espacamento_pings.py`, chamado por `keepalive_once` antes de cada ping, desligado
  por padrão (`SIAA_KEEPALIVE_ESPACAMENTO=1`). Lê o estado da renovação: módulo válido/aguardando
  a 1ª tentativa/confirmando recuperação pinga no ritmo normal; aguardando repetição espera até
  `proxima_em` (conferência); bloqueado ou sem tentativa prevista pinga a 15, 30 e 60 min. Uma
  publicação nova devolve o ritmo normal até a sessão publicada aparecer expirada. Falha de
  leitura = ping normal. Detalhes: `docs/ESPACAMENTO-PINGS.md`.
