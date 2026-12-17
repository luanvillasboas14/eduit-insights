# O que é o JSESSIONID emitido no 302? Desenho de validação controlada (17/12/2026)

- **Situação:** só análise e proposta. Nada foi implementado nem executado, exceto a instrumentação passiva da Fase 0, que está em PR separado e sem deploy.
- **Legenda:** [F] fato do projeto · [DOC] documentação oficial · [INF] inferência · [L] limite.
- **Base:** `ops/jsessionid-302-20261217.md`.

## 1. As quatro possibilidades e o que distingue cada uma

| Hipótese | Previsão observável | Plausibilidade hoje |
|---|---|---|
| **H1 — sessão anônima** (o contêiner criou uma HttpSession nova ao atender o pedido sem sessão válida) | o cookie, apresentado sozinho ao módulo, leva de novo a acesso negado ou login; a cada requisição, um valor novo (ou o mesmo, se reapresentado) | **alta** [F]: valor diferente a cada uma das 27 sondas; [DOC] `getSession()` cria sessão nova quando não há sessão válida e o `Set-Cookie` sai antes do commit, inclusive num 302 |
| **H2 — sessão ainda autenticada** (rotação, como `changeSessionId()`) | o cookie novo, apresentado ao módulo, devolve a página 200 sem login | **baixa**: [DOC] `changeSessionId` troca o id **na autenticação** (Tomcat: `changeSessionIdOnAuthentication`), não ao negar acesso; um 302 para `acesso_negado` não combina com rotação de sessão válida |
| **H3 — etapa intermediária de autenticação** (o 302 inicia um fluxo de SSO ou OIDC que recupera a sessão sem credencial) | seguindo o `Location` com o jar da resposta, a cadeia passa pelo portal, Entra ou OIDC e volta ao módulo, ou pede login | **baixa a média**: [F] o destino observado é `acesso_negado` no próprio módulo e não Entra/APM; [F] porém, reabrir pelo menu do portal recria a sessão do módulo (5 casos) |
| **H4 — indeterminado** | qualquer resultado misto, ou um destino fora das classes | — |

**Fase 0 (passiva, PR em rascunho)** já separa parte disso sem nenhuma requisição a mais:
- `Path` do JSESSIONID = **mesmo módulo** e de sessão → compatível com H1 ou H2, não com H3;
- `Path` = raiz ou outro → indica cookie do portal, compatível com H3;
- `Cache-Control: no-store` com destino `acesso_negado` → página final, o que pesa contra H3;
- `Max-Age=0` ou `Expires` passado → o servidor **apagou** a sessão (invalidação explícita), o que pesa contra H2.

## 2. Experimento controlado (Fase 1), com conta de testes autorizada

### Pré-requisitos (bloqueantes)

1. **Autorização escrita da instituição** para:
   - o uso de uma **conta de testes própria** (nunca a conta de produção, para não tocar a sessão do portal nem o MFA da conta que publica);
   - o volume previsto (abaixo de 30 requisições por sessão de teste, cerca de 5 sessões).
2. A conta de testes faz login **pelo fluxo oficial** (RemoteApp, Entra e MFA, feitos por humano). O experimento nunca autentica nem envia credencial.
3. **Ambiente separado de produção:**
   - outro diretório de cookies (nunca `banco_eduit_insights_cookies`);
   - outro processo;
   - sem acesso ao token da session-api;
   - sem publicar.
   - Nem o keepalive nem a renovação automática da produção enxergam a conta de testes.
4. O log grava **só classes**, nunca valores: as do #90 e da Fase 0, mais `salto_n`, `classe_destino`, `cookie_reapresentado=sim|nao` e `resultado`.

### Protocolo por sessão de teste

1. **Preparo (humano):** login da conta de testes no RemoteApp, abertura do módulo pelo menu e coleta do header pelo fluxo atual de coleta, numa pasta de teste.
2. **Controle (t0):** um ping JSF `@none`. Ele deve dar 200 e `jsessionid=nao_recebido`.
3. **Esperar a expiração natural.** A sessão não é provocada nem invalidada, e não há logout: o keepalive de teste segue no ritmo de produção (5–8 min) até o primeiro 302 confirmado.
4. **No primeiro 302**, numa única execução e na ordem abaixo:
   - **T1, reapresentar só o cookie novo do 302:** jar limpo com os cookies de infraestrutura da resposta e o JSESSIONID novo; um GET à página do módulo, **sem seguir redirect**.
     - 200 sem login → **H2**;
     - 302 para acesso negado ou login com o **mesmo** JSESSIONID (`reemitido_igual` ou `nao_recebido`) → sessão anônima reconhecida → **H1**;
     - outro JSESSIONID novo → anônima descartável → **H1**.
   - **T2, seguir o `Location` como um navegador:** a partir do jar da resposta 302 original, no máximo 3 saltos, só GET, registrando a classe de cada um.
     - Para em qualquer página de login, Entra, APM ou formulário de credencial.
     - Termina na página do módulo 200 → **H3** (recuperação silenciosa).
     - Termina em página final de negação → **H1**.
     - Termina em Entra, APM ou login → **H3 interativo** (exige o fluxo humano; fora de escopo).
   - **T3, sem nova requisição:** registrar se a sessão **antiga** continua morta no próximo ciclo (302), o que separa uma queda transitória de uma expiração.
5. **Encerramento:** apagar a pasta de cookies de teste. Nenhum cookie sai desse ambiente.

### Amostra e duração

- Cerca de **5 expirações naturais** da conta de testes, com pelo menos 2 em dias diferentes e 1 em cada faixa de horário (manhã e tarde).
- Com 5/5 iguais, a hipótese fica estabelecida para fins operacionais. Resultados mistos → **H4**, e o caso é levado à TI.
- **Duração:** dias úteis, conforme a taxa de queda da conta de testes. Com a taxa atual do Acadêmico (cerca de 0,3 por hora viva), são cerca de 2–4 dias.

### Interrupção imediata

- Qualquer destino `entra` ou `apm` em T1 (T2 pode chegar a eles, mas para ali).
- 403, 429 ou sinal de WAF.
- Aviso da instituição.
- Qualquer queda na produção coincidente com um teste. Nesse caso o experimento é suspenso até a análise, mesmo sem ligação aparente.

## 3. Por que não usar a conta de produção

| Risco | Detalhe |
|---|---|
| Sessão do portal compartilhada | [F] Os cookies de raiz são comuns aos módulos e o link direto já derrubou a sessão (AGENTS, 30/06). Seguir o `Location` com a conta de produção poderia derrubar o Acadêmico. |
| Renovação automática | Um 302 forjado pelo teste poderia virar evidência de expiração e consumir orçamento. Com a conta de produção, o teste dividiria a mesma pasta e as mesmas travas de cookie. |
| Atribuição | A queda seguinte do módulo saudável ficaria sem explicação. |

**Alternativa sem conta de testes (pior):** só as Fases 0 e 3. A Fase 0 provavelmente já separa H3 de H1/H2, e T1 é a única etapa que separa H1 de H2. Sem conta de testes, T1 fica para a TI responder.

## 4. Documentação oficial sobre a finalidade dos cookies e a renovação de sessões

| Tema | O que está documentado | Fonte |
|---|---|---|
| Criação de sessão no 302 | [DOC] `getSession()` cria uma HttpSession nova se não houver válida; com cookies, isso precisa ocorrer antes do commit da resposta (vale para um 302) | Javadoc `HttpServletRequest` (Tomcat 10.1): https://tomcat.apache.org/tomcat-10.1-doc/servletapi/jakarta/servlet/http/HttpServletRequest.html |
| Troca do id | [DOC] `changeSessionId()` troca o id da mesma sessão; o Tomcat faz isso **na autenticação** por padrão (anti-fixação) | https://tomcat.apache.org/tomcat-10.1-doc/config/valve.html |
| Expiração da HttpSession | [DOC] só por inatividade (`setMaxInactiveInterval`); a especificação não prevê prazo absoluto | https://tomcat.apache.org/tomcat-10.1-doc/servletapi/jakarta/servlet/http/HttpSession.html |
| JSF com estado no cliente | [fonte secundária] O ViewState carrega a visão inteira, então expirar a sessão não gera `ViewExpired` por si só. O ViewState não prova autenticação. | https://www.eclipse.org/lists/starter-dev/msg00631.html |
| `TS01…` | [DOC] cookies do F5 ASM/Advanced WAF para as proteções de segurança (integridade de cookies); não autenticam | https://techdocs.f5.com/kb/en-us/products/big-ip_asm/manuals/product/asm-implementations-11-5-0/33.html (K6850 exige login) |
| `f5_cspm` | [DOC] telemetria do AVR (tempo de carregamento da página) | https://clouddocs.f5.com/api/irules/AVR__disable_cspm_injection.html |
| Sessão do APM | [DOC] Inactivity Timeout e **Maximum Session Timeout** (teto absoluto, independente de atividade) | https://techdocs.f5.com/en-us/bigip-15-0-0/big-ip-asm-implementations/common-elements-for-the-access-profile-in-access-policy-manager.html |
| `INGRESSCOOKIE` | [DOC] nome padrão da afinidade do ingress-nginx; criado quando falta ou não casa com um backend; se o backend some, a requisição vai para outro | https://kubernetes.github.io/ingress-nginx/examples/affinity/cookie/ |
| SIAA / Cruzeiro do Sul | **Nada público** sobre sessão, renovação ou API | — (só pelo canal institucional) |

**Leituras [INF]:**
- O teto de cerca de 7 h 45 min de 07/2026 é compatível com um Maximum Session Timeout de 8 h no APM, um valor comum em guias de segurança. A configuração real da instituição é desconhecida.
- Se a sessão do pod sumir sem replicação, o ingress manda para outro pod, que não a conhece → acesso negado e JSESSIONID novo. Isso combina com o padrão observado.
  - [L] A ausência de `INGRESSCOOKIE` reemitido não prova que foi o mesmo pod: a documentação não diz se ele é reemitido nesse caso.
- A semântica padrão favorece H1. Nada na documentação pública descreve recuperação silenciosa da sessão de um módulo por HTTP.

## 5. Garantias do desenho

- Sessões de produção: nenhuma requisição com a conta de produção além do keepalive atual.
- Sem valores nos logs: só enums. Os testes do PR da Fase 0 verificam que nenhum valor, URL ou domínio aparece.
- Sessão publicada: a Fase 0 não grava cookie, e a Fase 1 usa outra pasta e outra conta.
- Renovação automática: a Fase 0 não altera decisões; a Fase 1 fica fora da API e do executor de produção.

## 6. Próximos passos sugeridos

1. Revisar e, quando quiser, implantar a Fase 0. Ela não faz nenhuma requisição a mais e responde parte das hipóteses na próxima expiração natural.
2. Pedir à TI: confirmação das hipóteses, os timeouts e a autorização para uma conta de testes (perguntas em `jsessionid-302-20261217.md` §3).
3. Fase 1 só com a conta de testes autorizada e o seu aval.
