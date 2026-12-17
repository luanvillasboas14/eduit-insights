# F7 — Arquitetura e contingência (documento; nenhuma mudança de interface ou produção)

Os fatos vêm do AGENTS.md, dos registros de ops e das fases F1–F6. O que não é fato está marcado como **hipótese** ou **lacuna**.

## 1. Diagrama

```mermaid
flowchart LR
  subgraph SRV["Servidor (Easypanel, projeto banco)"]
    subgraph API["Compose eduit_insights"]
      KA["keepalive<br/>ping JSF a cada 5–8 min na agenda"]
      SA["session-api<br/>cookies, renovação, contrato executor"]
      AL["alertas<br/>estado de ocorrências"]
      IA["insights-api<br/>painel"]
      VOL[("volume cookies<br/>cookies, eventos, histórico,<br/>renovacao_estado, agenda")]
    end
    subgraph EX["Compose siaa-executor-linux"]
      RN["renovador<br/>sonda a cada 30 s"]
      PR["prova_sessao<br/>login + coleta + publicação"]
      CH["Chrome dedicado<br/>Windows App Web (canvas)"]
      EST[("volume estado<br/>perfil, diagnósticos, rn-*.log, prova.lock")]
      SEG[("/segredos (ro)<br/>senha, totp, token")]
    end
    OBS["observador 72 h<br/>(processo do host)"]
    RET[("/var/lib/siaa-retencao<br/>backups pré-implantação")]
  end
  subgraph INST["Instituição"]
    AVD["Azure Virtual Desktop<br/>RemoteApp + Edge"]
    ENTRA["Entra ID + MFA<br/>Conditional Access"]
    F5["F5 BIG-IP APM"]
    SIAA["SIAA<br/>/siaa_academico, /siaa_financeiro"]
  end
  KA -->|GET inicial / POST AJAX| F5 --> SIAA
  KA --> VOL
  SA --> VOL
  AL --> VOL
  IA -->|cookie atual| SA
  IA -->|consulta| F5
  RN -->|sondar / progresso / concluir| SA
  RN --> PR --> CH -->|canvas RDP| AVD
  AVD --> ENTRA
  AVD --> F5
  PR -->|publicação com probe 200| SA
  PR --> EST
  PR --> SEG
  OBS -.->|leitura| VOL
  OBS -.->|leitura| EST
```

## 2. Dependências e pontos únicos de falha

| componente | depende de | SPOF? | efeito da falha | mitigação existente | lacuna |
|---|---|---|---|---|---|
| servidor (host único) | provedor | **sim** | tudo para | backups em `/var/lib/siaa-retencao` | sem host secundário |
| volume `cookies` | disco do host | **sim** | perde estado de renovação, eventos e cookies | tar do volume no backup pré-implantação | sem cópia periódica fora do host |
| session-api | volume, rede | **sim** (API e executor dependem dela) | executor sem trabalho; painel sem cookie | reinício do Compose | sem verificação externa de `/health` |
| keepalive | session-api/volume, SIAA | **sim** (detecção) | quedas não detectadas; nenhuma renovação pedida | — | um ciclo travado não gera alerta próprio (**hipótese**: o observador vê) |
| executor (contêiner único) | Chrome, Windows App, AVD | **sim** (renovação automática) | só renovação manual (DevTools / re-semeadura) | renovação desligável (`SIAA_RENOVACAO`) | sem executor reserva |
| AVD/RemoteApp, Entra, F5, SIAA | instituição | **sim (externo)** | sem login, sem coleta | nenhuma possível | teto de ~8 h de sessão; Acadêmico cai ~10×/semana (F4) |
| segredos (`/segredos`) | arquivos do host | sim | sem senha/TOTP → sem login automático | somente leitura, fora do checkout | sem verificação de validade antes do uso |
| pessoa (MFA herdado, bloqueios) | disponibilidade humana | **sim** | episódio fica até ~7 h fora (F6, inferência) | alertas | resposta humana é o termo dominante |
| Easypanel (deploy) | painel + túnel | não para operação | sem deploy | gatilho por serviço | — |

## 3. Responsabilidades

| quem | faz | não faz |
|---|---|---|
| keepalive | mantém a sessão viva, classifica quedas, registra eventos e histórico | não reloga; não sobrescreve cookie bom com cookie morto |
| session-api | guarda cookies, decide renovação (agenda, saldo, teto), atribui execução, recebe progresso e conclusão | não executa navegador |
| renovador | sonda, grava `atual.json`/`executadas`, roda a prova com prazo de 510 s, relata | não repete prova; não segura `prova.lock` |
| prova_sessao (#86; #93 candidato) | login, coleta por menu → Rede → cópia, probe, publicação | não publica sem probe 200 e consulta sem login |
| alertas | uma ocorrência por episódio, atualiza o texto | não envia nada novo sem mudança de estado |
| pessoa | MFA herdado, bloqueios, re-semeadura, aval de deploy | — |

## 4. Fluxo completo de renovação

1. Um ping do keepalive recebe 302 / `login_confirmado_get` → classe `sessao_expirada` (detecção média de 3,3 min).
2. A session-api abre o episódio e pede renovação do módulo, se a agenda estiver aberta e houver saldo e teto. A primeira execução sai na sondagem seguinte (≤ 30 s).
3. O renovador grava `atual.json` e `executadas` e inicia `prova_sessao 480`. Ele envia `progresso` a cada mudança de etapa e um heartbeat a cada 20 s.
4. **Login:** o portal já autenticado reaproveita a sessão. Se não, faz o login completo (senha + TOTP uma única vez), ~85 s.
5. **Coleta por módulo:** menu (~31 s) → confirmação → Rede (~17 s) → Buscar (~16 s) → cópia (~13 s) → probe → consulta. Com aviso de módulo indisponível (#91), reabre uma vez, se restarem ≥ 120 s.
6. **Publicação:** só com probe 200 e consulta sem login. Em seguida, `concluir`.
7. **Falha:** até 3 execuções por episódio, com esperas de 5 e 15 min. Depois disso, bloqueio e alerta para uma pessoa.
8. **Proposta #92 (não implantada):** N0 (reentrada sem credencial) → N1 (uma autenticação completa) → coleta → `sem_progresso_autenticado`.

## 5. Procedimentos de recuperação

| situação | procedimento | quem |
|---|---|---|
| módulo expirado, renovação automática ok | nenhum | — |
| renovação bloqueada (3 falhas, MFA herdado, conta divergente) | ler `rn-*.log` e `diagnostics/parada-decisao.png` sanitizada → corrigir a causa → **Liberar** e/ou **Renovar agora** (aval humano) | pessoa |
| sessão inteira caída fora da agenda | aguardar a agenda; a primeira sondagem da manhã renova | automático |
| executor travado (prova viva sem progresso) | a API encerra por lease de 90 s ou atribuição de 600 s; o executor só libera quando a prova termina. **Lacuna C1 (F5):** falha de gravação com o filho vivo → reiniciar o contêiner executor (atual.json → `interrompida`) | pessoa |
| session-api fora | reiniciar o serviço no Easypanel; conferir `/health` e `renovacao_estado` | pessoa |
| cookies corrompidos | restaurar do backup de retenção ou re-semear pela página da session-api | pessoa |

## 6. Rollback

| alvo | como | validado? |
|---|---|---|
| API (`eduit_insights`) | backup `pre-api-90-20261217` (imagens `:pre-90`, compose, tar do volume, estados) + reverter `main` para `da2627f` e deploy único | o procedimento foi registrado; **não exercitado** |
| executor | imagem anterior (`188f394a` = #86) + deploy do serviço do executor | idem |
| configuração de renovação | `/root/renov.py suspender|retomar` (v77 → v78 → v79 em 17/12) | **exercitado** em 17/12 |

## 7. Alertas: atuais e lacunas

- **Existentes:** ocorrência de renovação (texto atualizado sem novo envio), sessão caída e bloqueios.
- **Lacunas (propostas, sem implementar):**
  - (a) keepalive parado: nenhum evento há mais de 15 min na agenda;
  - (b) executor sem sondagem há mais de 5 min;
  - (c) prova viva há mais de 10 min (C1);
  - (d) disco do volume acima de 85%;
  - (e) segredos ilegíveis antes do horário de abertura;
  - (f) episódio aberto há mais de 30 min (resposta humana, F6).

## 8. Matriz incidente × resposta

| incidente | sinal | severidade | resposta | prazo-alvo |
|---|---|---|---|---|
| queda de um módulo | `sessao_expirada` no evento | baixa | automática | ≤ 15 min |
| 3 falhas automáticas | bloqueio + alerta | média | pessoa analisa log e libera | ≤ 30 min (F6: maior alavanca) |
| MFA herdado / conta divergente | `parado mfa_herdado_ou_ambiguo` / `conta_divergente` | alta | pessoa; não repetir automaticamente | ≤ 30 min |
| SIAA indisponível (5xx) | `indisponivel_siaa` | externa | aguardar; não autenticar | — |
| aviso "Funcionalidade indisponível" | `modulo_indisponivel` | média | reabertura única (#91/#93); depois, pessoa | — |
| executor travado | sem progresso / `prova.lock` presa | alta | reiniciar o executor | ≤ 15 min |
| host/volume | `/health` falha | crítica | restaurar do backup | — |

## 9. Indicadores diários (todos calculáveis dos registros existentes)

1. Disponibilidade por módulo na agenda (%), e minutos fora por causa: detecção, execução, política, humano, externa (decomposição da F6).
2. Quedas por módulo e por faixa horária; trecho vivo mediano.
3. Renovações: pedidas, executadas, publicadas, falhas por motivo e taxa de sucesso p.
4. Autenticações completas por dia e por evidência (repetições: A1 da F5).
5. Duração da execução: mediana e p95 por etapa (F3); reaberturas e `sem_tempo`.
6. Tempo de resposta humana: do bloqueio ao Liberar.

## 10. Painel operacional (proposta; sem mudança de interface)

- **Faixa 1:** estado atual por módulo (vivo / expirado / renovando / bloqueado), idade da sessão e próxima janela da agenda.
- **Faixa 2:** linha do tempo do dia por módulo, com segmentos coloridos por causa e as execuções marcadas.
- **Faixa 3:** indicadores 1–6 (hoje × média de 7 dias).
- **Faixa 4:** episódios abertos e há quanto tempo; o botão de ação continua no fluxo atual, com aval humano.
- **Fonte:** só leitura de `conexao_eventos.jsonl`, `keepalive_history.tsv`, `renovacao_execucoes.jsonl` e `renovacao_estado.json`. Sem dados de aluno e sem valores de cookie.

## 11. Alternativas de integração institucional

| alternativa | efeito esperado (F6) | dependência |
|---|---|---|
| conta de serviço ou API oficial do SIAA (leitura) | elimina canvas, OCR e MFA: disponibilidade limitada só pelo SIAA | política da instituição |
| sessão mais longa para a conta de integração / exceção no Conditional Access | menos quedas (hipotético: metade → Acadêmico ~99,5%) | TI institucional |
| endpoint de exportação agendada (arquivo/relatório) | consumo em lote, sem sessão interativa | TI institucional |
| dispositivo persistente Entra-joined sob controle da instituição | renovação silenciosa (PRT) sem MFA a cada login | TI institucional |
