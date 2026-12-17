# Estabilidade preventiva das sessões do SIAA — decisões técnicas (17/12/2026)

## Escopo e legenda

- **Escopo:** análise offline. As únicas exceções foram duas leituras de diagnóstico no servidor, pedidas para a queda do Financeiro.
- **O que não houve:** alteração em produção, deploy, merge, renovação, Liberar, logout, interação remota ou requisição ao SIAA. Observadores intactos.
- **Base:** `origin/main` `4b59f7c` (API em produção).
- **Dados:** união das cópias retidas no servidor, de 16/11 15:53Z a 17/12 15:51Z:
  - 8.385 pings de Acadêmico e Financeiro;
  - 6.671 eventos de conexão, 99 deles com os campos do #90;
  - 87 execuções.
- **Prioridade:** a janela de necessidade é **08:30–22:30 BRT (11:30–01:30Z)**. O **Acadêmico é crítico** e o Financeiro é secundário.

**Legenda:** [F] fato medido · [H] hipótese · [L] limite de observabilidade · [E] estimativa.

---

## 0. Diagnóstico de hoje: queda do Financeiro às 15:51Z

**Sequência:**

| Horário (UTC) | O que aconteceu |
|---|---|
| 11:59:25 | Publicação manual dos dois módulos (`rn-efd5a9c4`) |
| até 15:45:22 | Pings JSF 200 a cada 5–8 min, com TS01 rotacionado |
| 15:51:09 | Financeiro: ping com redirect para `acesso_negado`; GET de confirmação também 302 |
| 15:51:20 | Automática `rn-75f24e8d` (só Financeiro) atribuída 11 s depois |
| 15:55:06 | Execução concluída: login ok, coleta 200, consulta ok, publicação ok |
| 15:58:40 | Financeiro volta: `visao_aberta` 200, `retorno=publicacao`, `queda_s=450` |

**Campos do #90 na queda:**
- `ping_familia=acesso_negado` e `ping_caminho=mesmo_modulo`;
- `ping_jsessionid=alterado` e `get_jsessionid=alterado`: o servidor emitiu um JSESSIONID novo;
- `ping_afinidade=nao_recebido`;
- `queda_sinal=acesso_negado`.

**Leitura:**
- **[F]** A aplicação do Financeiro deixou de reconhecer a sessão que o ping das 15:45:22 tinha usado com sucesso. A sessão durou 3 h 52 min desde a publicação.
- **[F]** Não houve sinal de Entra nem do F5 (APM), nem troca do cookie de afinidade (`INGRESSCOOKIE`).

**Respostas diretas:**
- **Acadêmico:** continuou disponível o tempo todo.
  - Pings 200 às 15:51:09 e às 15:58:40, depois da autenticação.
  - **[F]** A autenticação do executor para o Financeiro **não afetou o Acadêmico**: sem JSESSIONID novo, mesmo ViewState do lado do cliente.
- **Renovação:** a automática disparou e terminou **concluída e completa**. Queda observada até o Financeiro voltar: 7,5 min (450 s).
- **Orçamento:** o episódio `ep-dccc4dc6` usou 1 das 3 execuções e foi encerrado às 15:55:06Z. Hoje não há episódio aberto, e o próximo começa com 3/3 disponíveis. A política atual não tem limite global de logins em 24 h.
- **Alertas:** nenhum aberto, e nenhum foi disparado; a queda durou menos que os limiares.

---

## 1. Eficácia do keepalive

### 1.1 O que o ciclo faz (código)

1. **Sem visão guardada para o cookie atual:** um GET da página do módulo (`_jsf_get_inicial`), que:
   - classifica com `situacao_operacional`;
   - extrai o formulário fixo (`formPrincipal` no Acadêmico, `form` no Financeiro) e o único `javax.faces.ViewState`;
   - valida a action: https, host do SIAA, prefixo do módulo, sem credencial na URL.
2. **Com visão guardada:** um POST AJAX vazio por módulo (`execute=@none`, `render=@none`) com o último ViewState.
   - Só é `disponivel` se a resposta for `partial-response` 200, sem redirect, sem marca de login e **com ViewState novo** no `<update>`.
3. **Persistência:**
   - o cookie (com os `Set-Cookie` capturados pelo jar) e a visão nova são gravados juntos, por compare-and-swap sobre a versão lida no início do ciclo;
   - uma publicação ou semeadura no meio vence;
   - se o servidor sinalizar `ViewExpired`, a visão é refeita pelo GET no mesmo ciclo.
4. **Sinal de login no ping:** não basta. A sessão só é declarada expirada se o GET de confirmação, com jar limpo, também mostrar login.
5. **Agenda:** fora da agenda (hoje 23:51–07:30 local, seg–sáb) **não há nenhuma requisição**.

### 1.2 Camadas da sessão

| Camada | O ping `@none` comprova? | Evidência |
|---|---|---|
| F5 BIG-IP (TS01*, f5_cspm) | **Sim, toca e renova** | [F] TS01 rotacionado em 94–95 % dos 200 (Acadêmico 2.053/2.173; Financeiro 2.183/2.291) |
| Entra ID / SSO do portal | **Não toca** | [F] as quedas não passam por `entra` nem `apm` (#90); [L] nenhuma requisição nossa vai ao Entra; a idade dessa sessão não é observável |
| Roteamento (ingress, `INGRESSCOOKIE`) | Comprova que a requisição foi roteada a um nó que reconheceu a sessão | [F] afinidade `nao_recebido` em 100 % dos pings 200 e nas quedas de hoje: **não houve reatribuição visível de nó** |
| HttpSession da aplicação (JSESSIONID) | **Comprova que existia no instante**; renovação do prazo é provável, não comprovada | [F] `ping_jsessionid=nao_recebido` em todos os 200 (o servidor reconheceu a sessão); na queda, `alterado` (o servidor criou outra); [H] pela semântica de servlet, o acesso renova a inatividade daquela sessão, mas não um prazo absoluto nem uma invalidação externa |
| Estado da visão JSF (ViewState) | **Não diz nada sobre o servidor** | [F] **`ping_vs_formato=cliente` em 100 %** (46 Acadêmico, 34 Financeiro): o estado da visão viaja no próprio ViewState, que muda a cada ping por reserialização. Um ViewState novo não prova estado guardado no servidor, e `ViewExpired` por despejo de visões não se aplica |
| Formulário | Persistência ok | form_id e action fixos, gravados com a visão; refeitos pelo GET se mudarem |

### 1.3 Acadêmico × Financeiro

- **[F]** Mesmo código, mesma cadência (mediana de 391 s, mínimo 300, máximo 530) e mesma latência (mediana de 250 ms, p95 de cerca de 510 ms).
- **[F] Taxa de quedas por hora viva:**

  | Módulo | até 30/11 | desde 01/12 | desde 06/12 |
  |---|---|---|---|
  | Acadêmico | 0,077 | 0,389 | 0,303 |
  | Financeiro | 0,044 | 0,053 | 0,078 |

- **[F]** As duas quedas registradas com o #90 (Acadêmico às 10:30Z e Financeiro às 15:51Z de hoje) têm a **mesma assinatura**: `acesso_negado`, mesmo módulo, JSESSIONID novo, sem troca de afinidade.

### 1.4 Conclusões

- **[F]** O keepalive faz o que pode ser verificado: mantém o F5 ativo e comprova, a cada 5–8 min, que a sessão da aplicação existe.
- **[F]** As quedas são **perda da HttpSession na aplicação**: o servidor cria uma sessão nova e nega acesso. Não são queda de autenticação externa nem troca de nó visível.
- **[H]** Pouco provável que seja inatividade.
  - Contra: a sessão estava viva 6 min antes, e sessões de 10–16 h com o mesmo ping existiram até 30/11.
  - Mais compatíveis: invalidação no servidor (reinício ou escalonamento sem replicação, despejo sob carga, política de sessão), prazo absoluto variável ou interferência de outro uso da conta.
- **[F]** **Toda sessão viva no fechamento morreu durante a noite**: Acadêmico 12/12 e Financeiro 14/14.
  - [L] Não dá para separar inatividade (7 h 39 min sem nenhuma requisição) de invalidação noturna.
- **[L]**
  - Não sabemos o prazo de inatividade da aplicação.
  - Não vemos a sessão do portal ou do Entra.
  - O cliente não distingue invalidação de expiração.
  - Só a instituição pode dizer o que mudou em 01/12.

---

## 2. Experimentos controlados (desenho; nada executado)

**Variável de resposta:** quedas por hora viva do Acadêmico dentro de 08:30–22:30, com a assinatura do #90 (`queda_sinal`, `*_jsessionid`, `*_afinidade`).

**Linha de base:** 0,30/h (desde 06/12), com IC95 % de cerca de 0,17–0,49 (16 quedas em 52,7 h).

| Braço | O quê | Requisições/dia por módulo (agenda de 981 min) | Acréscimo | Custo por requisição |
|---|---|---|---|---|
| A | JSF `@none`, 5–8 min (atual) | ~151 | — | ~250 ms, resposta parcial pequena |
| B | JSF `@none`, 3 min fixo | ~327 | **+176/dia (+117 %)** | igual ao A |
| C | GET leve da página do módulo, 5–8 min | ~151 | 0 em quantidade | ~400–900 ms; página inteira renderizada (mais carga no SIAA por requisição) |

- Só no Acadêmico, que é onde está o problema: B soma cerca de 1.050 requisições por semana.
- **Operações permitidas:** os três usam requisições que o navegador de um usuário faz (página do módulo e AJAX JSF). Nenhum toca login, Entra, F5 ou limites de sessão. B fica numa cadência comparável à de um usuário ativo. Fora de escopo: qualquer forma de reautenticar, refrescar token ou estender sessão além do que o servidor concede.
- **Expectativa a priori [H]:**
  - B tem **baixa** chance de ajudar: a sessão já caiu 6 min depois de um ping bem-sucedido, e um timeout de inatividade menor que 6 min mataria quase todas as sessões.
  - C testa se o GET da página toca algo que o `@none` não toca, como atributos de sessão ou filtros de segurança. Hipótese plausível, não comprovada.

**Tamanho de amostra** (Poisson, unilateral, α = 0,05, poder 0,8, contra a base de 0,30/h):

| Efeito a detectar | Exposição por braço | Dias úteis por braço [E] |
|---|---|---|
| −70 % (0,30 → 0,09/h) | ~30 h vivas | 5–6 (com cerca de 5–6 h vivas/dia hoje) |
| −50 % (0,30 → 0,15/h) | ~67 h vivas | 11–13 |
| −30 % | ~210 h | inviável |

- Com três braços alternados, são de 3 a 7 semanas.
- Decisão: só detectar efeitos grandes (≥ 60–70 %). Efeito pequeno não muda a meta de 99 % (§6).

**Controle de vieses:**
- **Horário:** 28 de 30 quedas foram entre 10 e 19 h. Cada braço ocupa o dia inteiro e a taxa é comparada por faixa horária.
- **Idade da sessão:** estratificar a exposição em 0–1 h, 1–3 h e > 3 h desde a publicação.
- **Diferenças entre dias:** braço sorteado por dia em blocos (A/B/C em ordem aleatória a cada 3 dias úteis), evitando o mesmo braço sempre no mesmo dia da semana. Registrar o calendário acadêmico: dezembro é fim de semestre, com carga atípica.
- **Executor:** separar a exposição a menos de 60 min de uma execução.
- **Controle concorrente:** o Financeiro fica sempre no braço A.
- **Rastreio:** versão de configuração anotada no início e no fim de cada dia.

**Critérios de sucesso:**
- o limite superior do IC95 % da taxa do braço abaixo de 0,15/h;
- sem aumento de `acesso_negado` em outra família;
- latência p95 abaixo de 2 vezes a base.

**Critérios de interrupção imediata:**
- destino `entra` ou `apm`;
- respostas 403 ou 429 ou sinais de WAF;
- aviso da instituição ou conta bloqueada;
- mais de 2 renovações por dia acima da base;
- latência p95 acima de 2 vezes a base por 30 min.

**Ordem:** C antes de B. B só se C falhar **e** houver evidência de inatividade.

---

## 3. Abertura do expediente

### 3.1 Histórico na janela 08:30–22:30 [F]

- **Acadêmico pronto às 08:30:** 8 de 28 dias.
  - Quando não estava pronto, levou mediana de **167 min** para ficar disponível.
  - Em 4 dias não ficou disponível em nenhum momento.
  - Perda média na abertura: **238 min por dia** (mediana 142).
- **Financeiro pronto às 08:30:** 9 de 28 dias. Quando não estava, levou mediana de 263 min; em 8 dias não ficou disponível.
- **Automática de abertura (07:30):** 15 execuções, 8 concluídas e 7 falhas.
  - **Desde 01/12 houve só 4**, em 15 dias úteis.
  - Nos outros dias, o episódio do dia anterior estava bloqueado ou sem orçamento e entrou na manhã impedindo a automática.
  - Exemplo: 15/12 20:16Z → 17/12 11:59Z.
- **Noite:** toda sessão viva no fechamento estava morta na abertura (Acadêmico 12/12, Financeiro 14/14). **A abertura sempre precisa de uma autenticação.**

### 3.2 Simulação offline com a API real (relógio injetado, terça 07:30:20)

| Cenário | Estado / motivo | Executor recebe |
|---|---|---|
| S0 as duas expiradas (normal) | monitorando / `aguardando_executor` | renovar Acadêmico + Financeiro (uma autenticação) |
| S0b só o Acadêmico | monitorando / `aguardando_executor` | renovar só o Acadêmico |
| S1 orçamento esgotado ontem (3/3) | bloqueada / `orcamento_esgotado` → `revisar_e_liberar` | nada |
| S2 episódio bloqueado ontem (`conta_divergente`) | bloqueada / `episodio_bloqueado` → `intervencao_humana` | nada |
| S3 executor parado | monitorando / `aguardando_executor` (igual ao normal) | nada; o alerta `executor` (> 180 s sem sinal) é o único aviso |
| S3 executor volta em +30 min | monitorando / `aguardando_executor` | renovar os dois |
| S4 renovação suspensa | desativada / `suspensa` → `renovacao_manual` | nada |
| S5 SIAA indisponível (503 ou rede) | monitorando / `sem_evidencia` | nada (correto: não autentica sem evidência de expiração) |
| S5 SIAA volta expirado (+20 min) | monitorando / `aguardando_executor` | renovar os dois |
| S6 execução noturna interrompida | bloqueada / `episodio_bloqueado` na manhã seguinte | nada |

- **Resultado:** a política faz o certo nos casos normais e se protege nos anômalos.
- **O risco operacional:** S1, S2 e S6 **só são resolvidos por humano**, e nada avisa antes das 08:30 que o expediente vai começar sem sessão.
- Simulação reproduzível em `ops/simular_abertura.py` (copiar para `tests/` num checkout da API).

### 3.3 Janela de preparação 08:00–08:30 (avaliação)

- **Hoje a "preparação" já começa às 07:30:** a agenda abre e a automática roda. Ela dá 60 min de folga e cabe em 3 tentativas pelas esperas de 300 s e 900 s.
- **Mover a autenticação para as 08:00** reduziria a folga para 30 min:
  - cabe 1 tentativa e 1 repetição (08:00–08:04, espera de 5 min, 08:09–08:13);
  - a 3.ª tentativa (08:28 + 4 min) já não cabe.
  - Não há ganho de duração de sessão, porque as quedas diurnas dependem do horário e não da idade (análise de 17/12).
- **Recomendação:** não mudar a agenda (fica como está). Usar **08:00–08:30 como janela de prontidão**, isto é, verificação e escalonamento humano, não uma nova autenticação.

### 3.4 Rotina de prontidão proposta (mantém todos os limites; só observa e avisa)

| Horário local | Verificação | Ação |
|---|---|---|
| 07:30 | agenda abre; automática normal | — |
| **07:50** | o Acadêmico está `disponivel`? Algum episódio está `bloqueada` ou `orcamento_esgotado`? O executor deu sinal nos últimos 3 min? | se o episódio estiver bloqueado ou o executor parado: **aviso humano** (40 min de antecedência) |
| **08:00** | a automática de abertura falhou ou não rodou? | aviso com o motivo exato (`motivo_estado`) e a ação sugerida (Liberar ou manual) |
| **08:20** | o Acadêmico ainda não está disponível? | aviso crítico: expediente sem Acadêmico |
| 08:30 | início da janela de necessidade | registro do indicador "pronto às 08:30" |
| 22:30 | fim da janela | — |

- Implementação futura: uma regra no `alertas` ou no monitor externo (§5). Não muda política nem agenda.
- **Impacto [E]:** nos dias em que o bloqueio vinha da véspera, a ação humana passaria de "quando alguém notar" para antes das 08:30.

---

## 4. Isolamento dos módulos e prioridade do Acadêmico

### 4.1 O problema, nos dados [F]

**Episódio `ep-8e3b6db2` (15/12):**

| Horário | Execução |
|---|---|
| 20:16 | automática do Acadêmico, falhou |
| 20:31 | automática **só do Financeiro**, falhou |
| 20:52 | automática **só do Financeiro**, falhou |

- Resultado: orçamento 3/3 esgotado e episódio bloqueado.
- O Acadêmico ficou sem sessão até a manual de 17/12 11:59Z, cerca de 1,5 dia útil.

**Episódio `ep-dacc87e2` (09–14/12):**
- A falha do Financeiro de 09/12 00:34 manteve o episódio aberto por 5 dias.
- As reexpirações do Acadêmico passaram a disputar o mesmo saldo, até o bloqueio de 14/12.

### 4.2 Alternativas

| Política | O que muda | Limites de autenticação | Ganho no histórico [E] | Esforço / risco |
|---|---|---|---|---|
| **Atual** | 3 execuções automáticas por episódio, compartilhadas; bloqueio por módulo | 3 por episódio; esperas de 300 s e 900 s | — | — |
| **P1 — prioridade do Acadêmico (mínima)** | Financeiro sozinho: **no máximo 1 automática por episódio** e **nunca a última unidade** (1 reservada a execuções que incluam o Acadêmico). Com os dois expirados, a execução continua conjunta (um login) | iguais (nenhum aumento) | `ep-8e3b6db2`: a 2.ª automática do Financeiro (20:52) seria recusada e 1 unidade ficaria para o Acadêmico. **Não garante a recuperação**: a falha das 20:16 bloqueou o Acadêmico por falha própria, e só uma falha repetível usaria a reserva | ~30 linhas em `_elegivel_automatica`/`_alvos_automatica`, atrás de flag; risco baixo (só restringe) |
| **P2 — #83 mínimo (contexto por módulo)** | Quando o Acadêmico se resolve e só o Financeiro fica bloqueado por falha **própria** (coleta ou publicação depois de login ok), a reexpiração do Acadêmico abre um **contexto novo** com saldo próprio. Mantém um **limite global de 6 logins automáticos em 24 h** (do #70) | compartilhados: global 24 h, `falhas_login` e esperas | `ep-dacc87e2`: o Acadêmico deixa de ser barrado pelo Financeiro travado. O replay do #77 sobre 09–15/12 mostrou ganho de 1 automática (15/12 10:31) | médio; toca o ciclo de episódio |
| **#83 completo** | #70 + #77 + #79: saldo por módulo, devolução de não tentados, falha de interface fora dos limites de autenticação, teto de interface 3 | global 6/24 h + `falhas_login` + teto de interface | o replay só mostrou 1 automática a mais; mais superfície de mudança | alto (266 linhas na API); congelado |

- **Recomendação:** **P1 primeiro** (só restringe e protege o crítico), avaliado sobre o histórico de 2–3 semanas antes de qualquer implantação.
- P2 só se a reexpiração do Acadêmico com o Financeiro travado voltar a acontecer.
- O #83 completo continua congelado.
- Nenhum PR existente foi alterado.

---

## 5. Monitoramento independente (arquitetura proposta, nada criado)

**Princípio:** o servidor só **empurra** sinais (heartbeat) e expõe status somente leitura. O monitor fica em infraestrutura separada, nunca consulta o SIAA e alerta também quando o **servidor inteiro** some.

```
[servidor 168.231.99.126]                      [infra independente]
 keepalive ─┐                                    n8n (VPS/cloud separado)  ── WhatsApp / e-mail
 renovador ─┼─ heartbeat 5 min (HTTPS push) ───► webhook "dead man's switch"   (escalonamento)
 alertas  ──┘                                        │
 API /health, /conexao/status (só leitura) ◄──────── poll 2–5 min (token de leitura próprio)
                                                Uptime Kuma ou healthchecks (2.º monitor, outro provedor)
```

**Sinais:**

| Sinal | Como o monitor vê | Alerta se |
|---|---|---|
| Servidor ou API no ar | poll `/health` | 2 falhas seguidas |
| Keepalive vivo | heartbeat **ou** `conexao/status`: idade do último ping | mais de 12 min sem ping dentro da agenda |
| Acadêmico | `conexao/status` | `sessao_expirada` por mais de 15 min na janela 08:30–22:30 |
| Renovação | `renovacao/status`: `estado`/`motivo_estado` | `bloqueada` (qualquer motivo) ou `orcamento_esgotado` |
| Executor | `executor.visto_em` e heartbeat próprio | mais de 3 min sem sinal |
| Serviço de alertas | heartbeat próprio | sem heartbeat; o alerta interno também pode falhar |
| Prontidão | regras de 07:50, 08:00 e 08:20 (§3.4) | — |
| Silêncio total | o dead man's switch não recebe nada | 10 min: **servidor fora** |

**Alternativas:**
- **n8n numa VPS de outro provedor**, que você já usa: flexível, mas exige manter mais um servidor.
- **healthchecks.io (plano gratuito) + Uptime Kuma** num segundo host: só heartbeat e HTTP, sem lógica; muito simples.
- **Cron num segundo computador** com `curl` e o disparador de WhatsApp: mínimo, frágil.
- **Recomendação:** healthchecks para o dead man's switch, mais n8n para as regras de negócio (prontidão, bloqueio).

**Pré-requisitos de segurança:**
- HTTPS na frente da API: hoje é `http://IP:porta`, e o token trafega em claro.
- Um **token só de leitura** para o monitor, separado do token de sessão.
- Nenhum valor de cookie no payload.

---

## 6. Meta de 99 % na janela real

### Orçamento de indisponibilidade

- Janela: 08:30–22:30 = **840 min por dia** (seg–sáb, 5.040 min por semana).
- **99 % → 8,4 min por dia** (50 min por semana) por módulo. O Acadêmico é a meta.

### Custo de uma expiração [E], com os dados atuais

| Componente | Duração |
|---|---|
| Detecção | metade do intervalo entre pings, ~3,3 min (5–8 min) |
| Atribuição ao executor | ≤ 30 s (hoje: 11 s) |
| Execução concluída | mediana de 3,4 min (p90 de 4,2) |
| **Total, com sucesso na 1.ª tentativa** | **~7–8 min** (hoje: 7,5 min) |
| Com 1 falha e repetição (espera de 300 s) | ~16 min |
| Com bloqueio | horas (mediana de 118–167 min; dias inteiros nos piores casos) |

### Compatibilidade com 99 %

- **≈ 1 expiração por dia na janela**, com **100 % de sucesso na primeira tentativa** e **o Acadêmico pronto às 08:30** todos os dias.
- Equivalente: MTTR ≤ 8 min com no máximo 1 expiração por dia, ou ≤ 4 min com 2. Este último é inviável com a execução de 3,4 min mais a detecção.

### Situação atual [F]

| Indicador | Valor |
|---|---|
| Disponibilidade do Acadêmico na janela | média de 40 % desde 06/12 (mediana 39,5 %); 76,9 % até 30/11 |
| Expirações do Acadêmico na janela | 0,30/h × ~14 h ≈ **4 por dia** |
| Custo mínimo dessas expirações | ≈ 30 min/dia ≈ **96,4 % de teto**, mesmo com sucesso de 100 % e prontidão perfeita |
| Êxito das automáticas | 21/53 (40 %) no total; 5/17 desde 06/12 (a maioria foi `coleta_falhou`, alvo do #86/#93, implantado hoje e ainda sem amostra) |
| Perda média na abertura | 238 min/dia no Acadêmico |

**Conclusão [E]:** **99 % não é alcançável sem reduzir a taxa de expiração do Acadêmico** para perto do nível de antes de 01/12 (0,077/h ≈ 1 por dia). Esse fator depende do SIAA ou da instituição (§1.4). As melhorias do nosso lado levam o teto, no máximo, para cerca de 96–97 % com a taxa atual.

### Impacto esperado por melhoria (minutos por dia recuperados no Acadêmico, sem presumir sucesso) [E]

| Melhoria | Base nos dados | Recupera (estimativa) | Condição |
|---|---|---|---|
| Pronto às 08:30 (prontidão + escalonamento às 07:50/08:00) | perda de 238 min/dia na abertura; 20/28 dias sem prontidão | **até ~150–200 min/dia** | o humano atender ao aviso; automática de abertura com êxito |
| Êxito das automáticas (#93 em produção, #94) | 60 % de falha; falha leva a bloqueio e horas | ~60–120 min/dia | taxa de êxito real ≥ 80 % (medir 2 semanas) |
| Prioridade do Acadêmico (P1) | 2 episódios em 30 dias com o Acadêmico parado por orçamento ou episódio do Financeiro | ~1–2 dias úteis a menos de parada por mês (≈ 30–60 min/dia em média) | falha do Acadêmico repetível |
| Monitoramento externo + escalonamento (#96) | espera humana dominante (F6) | proporcional ao tempo até ação humana | canal de aviso confiável |
| Reduzir a taxa de expiração (instituição; experimento C) | 0,30/h hoje × 0,077/h antes | ~20–25 min/dia, e é **o que libera os 99 %** | depende do SIAA; C pode não ter efeito |

---

## 7. Decisões técnicas consolidadas

Ordem por impacto esperado no Acadêmico, desempatando pelo menor esforço e risco.

| # | Decisão | Impacto | Esforço | Risco | Evidência | Pré-requisito / próximo passo |
|---|---|---|---|---|---|---|
| D1 | **Rotina de prontidão 07:50 / 08:00 / 08:20** com aviso humano (só observa) | muito alto | baixo | muito baixo | forte (20/28 dias sem prontidão; 238 min/dia) | regra no `alertas` ou no monitor externo; não muda política |
| D2 | Medir o êxito das automáticas com o **#93** (já em produção) e implantar o **#94** depois da observação | alto | baixo (já pronto) | baixo | média (60 % de falha antes; coleta como causa dominante) | indicador semanal pelo `relatorio_final_72h.py` (#98) |
| D3 | **Pedido institucional:** mudança no SIAA Acadêmico em 01/12, política de sessão e caminho oficial (conta de serviço ou API) | **o único que libera 99 %** | baixo do nosso lado | nenhum | forte (data abrupta; assinatura `acesso_negado` + JSESSIONID novo; sem troca de afinidade) | levar os dados do #90 |
| D4 | **P1, prioridade do Acadêmico** no orçamento (Financeiro sozinho ≤ 1 e nunca a última unidade) | médio-alto | baixo | baixo (só restringe) | média (2 episódios em 30 dias) | replay sobre 2–3 semanas antes de propor PR |
| D5 | **Monitoramento externo** (heartbeat + n8n/healthchecks) com HTTPS e token de leitura | médio (reduz espera humana; cobre o servidor fora) | médio | baixo | média (F6: espera humana dominante) | HTTPS e token de leitura antes |
| D6 | **#96** em modo `observar`, depois ligado, com o Acadêmico como crítico | médio | baixo | baixo | média | após o fim da janela de 72 h |
| D7 | **Experimento C** (GET de página no Acadêmico), com o Financeiro em A como controle | incerto (até −20 min/dia) | médio (1 deploy, 1–2 semanas) | baixo-médio (carga, política institucional) | fraca (hipótese) | D3 respondido ou sem resposta em 2 semanas; aval |
| D8 | P2 (#83 mínimo, contexto por módulo com limite global de 24 h) | baixo-médio | médio | médio | fraca (replay: +1 automática) | só se D4 não bastar |
| D9 | Experimento B (3 min) | baixo | baixo | médio (+117 % de requisições) | contra (queda 6 min depois do ping) | só com evidência de inatividade |
| D10 | Janela de autenticação às 08:00 (no lugar das 07:30) | negativo | — | — | reduz as tentativas que cabem antes das 08:30 | **não recomendada**; manter a agenda |

**Não faz parte desta rodada:** qualquer implementação, mudança de agenda ou política, deploy, renovação ou Liberar. As decisões D1–D10 dependem do seu aval.
