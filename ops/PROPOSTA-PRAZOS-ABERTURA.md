# Proposta: prazos da abertura (não implantar sem aprovação)

Documento separado do #118. Nada aqui muda produção. Há dois níveis de evidência:

- `ops/simular_prazos_abertura.py`: conta aritmética, a primeira versão.
- `ops/replay_prazos_abertura.py`: **replay determinístico com o código real** da API (`src/renovacao.py`
  da `main`) e do renovador (base implantada `9039eae`), com relógio simulado e prova fictícia. A saída
  da rodada na imagem Linux do executor (sem rede) está em `ops/replay_prazos_abertura_saida.md`.

## Prazos atuais (fatos, código implantado)

| Onde | Constante | Valor |
|---|---|---|
| prova (`prova_sessao`) | `_LOGIN_BUDGET` | 180 s (login = `min(180, restante)`) |
| renovador | `PRAZO_PROVA_S` + `MARGEM_PRAZO_S` | 480 + 30 = 510 s de prazo duro; depois SIGINT 8, SIGTERM 4 e SIGKILL 2 s |
| renovador | sondagem / heartbeat | 30 s / 20 s |
| API (`renovacao.py`) | `PRAZO_S` + `FOLGA_PRAZO_S` | 480 + 120 = 600 s desde o início → `interrompida/prazo_excedido` |
| API | `LEASE_S` / `HEARTBEAT_MAX_S` / `PENDENTE_MAX_S` | 90 / 120 / 600 s |
| API | `LIMITE_EXECUCOES_AUTOMATICAS` / `ESPERAS_REPETICAO_S` | 3 por episódio (reavaliado na abertura: 2) / 300 e 900 s |

A API devolve `prazo_s` no `renovar`, mas o renovador usa a própria constante. Os dois lados precisam
mudar juntos.

## Configurações comparadas

| | Login | Prova | Renovador | API | Observação |
|---|---|---|---|---|---|
| **A** (atual) | 180 | 480 | 510 | 600 | |
| **C** | 300 | 660 | 720 | 780 | |
| **D** | 420 | 840 | 900 | 960 | |
| **E** | 180 | 480 | 510 | 600 | A + extensão condicional de até 240 s |
| **F** | 300 | 660 | 720 | 780 | C + extensão condicional de até 240 s |

Medições usadas:
- login local: 29 s;
- recurso → login concluído: 112 s;
- coleta e publicação dos dois módulos: 302 s (normal) ou 357 s (lenta); o Acadêmico fica pronto 160 a 167 s depois do início;
- reconexão: 10 s.

### Extensão condicional (protótipo, só no replay)

Regras propostas:
- **Gatilho único.** A extensão só é concedida enquanto o DOM do Windows App mostra a fase de
  inicialização da VM. É a leitura de texto `fase=inicializando_vm` de `reconexao.ler`, sem OCR.
  - Cada 10 s comprovados nessa fase dão 10 s a mais, até 240 s.
  - Telas desconhecidas, canvas preto e "conectando" sem a frase da VM não dão extensão.
- **Janela.** Só antes de qualquer credencial do recurso. Depois da senha do recurso, nada se estende.
- **Alcance.** A mesma extensão vale para os prazos de login e da prova, no executor, e para o prazo
  duro do renovador e o da API, que hoje é `inicio + PRAZO_S + FOLGA`.
  - A API precisa de um campo novo no `progresso`, por exemplo `extensao_s`: acumulado, só crescente,
    limitado a 240 e recusado depois de `credenciais_enviadas` no recurso.
  - O renovador só estende se a API confirmar o valor.
- **Não mudam:** os limites curtos de tela desconhecida, autenticação, canvas que não fica pronto
  (30 e 45 s), heartbeat de 120 s, lease de 90 s e todos os limites de tentativas e credenciais.

## Resultado do replay (código real)

Cada célula mostra o resultado de um Renovar automático.

| Cenário | A | C | D | E | F |
|---|---|---|---|---|---|
| Normal | ok 444 s | ok | ok | ok | ok |
| Coleta lenta | **parcial**: só Acadêmico | ok 500 s | ok | **parcial** | ok |
| Reconexão + lenta | **parcial** | ok 510 s | ok | **parcial** | ok |
| VM 30/60 + reconexão + lenta | login estoura (180 s) | ok | ok | **parcial** | ok |
| VM 120 + reconexão + lenta | login estoura | ok 630 s | ok | **parcial** | ok |
| VM 180 + reconexão + lenta | login estoura | **login estoura** (300 s) | ok 690 s | **parcial** | ok 690 s |
| VM 240 + reconexão + lenta | login estoura | login estoura | ok 750 s | **parcial** | ok 750 s |
| Sem login local, VM 120 + lenta | login estoura | ok | ok | ok | ok |
| Tela desconhecida no login remoto | para em 56 s | 56 s | 56 s | 56 s | 56 s |
| VM que nunca termina, prova presa | 513 a 518 s | 723 a 728 s | 903 a 908 s | 753 a 758 s | 963 a 968 s |

Leitura:
1. **A falha já na coleta lenta.** O Acadêmico é publicado, o Financeiro é cortado e o episódio fica
   **bloqueado** (`falhou/coleta_falhou`, `revisar_e_liberar`).
   - O Financeiro **não** é repetido automaticamente: a evidência é `sim`, pois houve credencial.
   - Isto corrige a versão anterior desta proposta, que dizia o contrário sem ter verificado.
2. **E (A + extensão) não basta.** Ela compensa só o tempo de VM e herda a falha de A na coleta lenta.
3. **C** cobre a VM até 120 s. **D** e **F** cobrem até 240 s com coleta lenta. F faz isso estendendo
   só quando a VM está comprovada.
4. **O custo de prazos longos aparece na prova presa.** Uma prova que não termina sozinha ocupa a
   trava até o prazo duro:
   - D chega a 15 min em **qualquer** travamento;
   - F só chega a 16 min quando a VM está comprovada; fora disso, para em 12 min, como C.
5. **Limites curtos preservados.** A tela desconhecida para em 56 s em todas as configurações.
   Autenticação, heartbeat e lease não dependem da configuração.

### Mecanismos validados com o código real

Todos têm o mesmo comportamento nas cinco configurações, salvo indicação.

| Mecanismo | Resultado |
|---|---|
| Heartbeat em coleta longa sem linhas | 32 progressos aceitos; maior intervalo 20 s; nenhuma interrupção |
| Rede cai de 60 a 260 s, depois das credenciais locais | API `interrompida/sem_heartbeat`; a prova **segue** (sem cortar o MFA) e o resultado chega como relato tardio `concluida` |
| Rede cai de 1 a 150 s, antes de qualquer credencial | Execução fantasma: ao receber 409, o renovador envia SIGINT à prova e relata `cancelada` (tardio) |
| Resposta do `concluir` perdida | `atual.json` fica em `concluindo`; o próximo ciclo reenvia, a API responde 409 e o estado local é limpo; **a prova não roda de novo** |
| Lease | Atribuída sem progresso → `interrompida/lease_expirado` aos 91 s |
| Resposta do `sondar` perdida | Reentrega da mesma execução; a prova roda uma vez |
| `renovar` repetido de execução já iniciada | Ignorado (`reentrega`); nenhuma prova nova |
| Encerramento do supervisor aos 100 s | SIGINT e depois SIGKILL; `atual.json` fica aberto; no reinício vira `interrompida/reinicio_executor` **sem reexecutar** |
| Prazo duro com prova presa | SIGINT no prazo; SIGTERM 8 s depois se a prova ignorar; resultado `incerta/prazo_excedido` |

### Compatibilidade entre versões (replay)

| Executor | API | Resultado |
|---|---|---|
| C ou D | A (antiga) | API `interrompida/prazo_excedido` aos 600 s; a prova termina aos 630 s e vira relato tardio. **Não implantar o executor antes da API.** |
| D | C | ok |
| A | C ou D | ok (o executor antigo termina antes) |
| E | A (antiga) | API interrompe aos 600 s: a extensão exige a API nova |
| F | C | ok |

**Ordem segura:**
1. Implantar a API primeiro.
2. Depois o executor.
3. A extensão é ligada por opção **só depois** dos dois.

**Rollback:** na ordem inversa. Não há estado persistente novo, exceto o campo `extensao_s`, que a API
antiga recusaria; por isso desligue a opção antes de reverter a API.

### Tentativas automáticas em 60 min

| Caso | A | C | D | E | F |
|---|---|---|---|---|---|
| Falha repetível persistente (tela desconhecida sem credencial) | 3: +0, +5,9 e +21,9 min; depois bloqueia | igual | igual | igual | igual |
| Coleta lenta | 1, depois bloqueia (só Acadêmico) | 1, ok | 1, ok | 1, bloqueia | 1, ok |
| VM 240 + reconexão (credencial local) | 1, depois bloqueia | 1, bloqueia | 1, ok | 1, ok | 1, ok |
| VM 240 sem login local (sem credencial) | 1, bloqueia (`prazo_excedido` não é repetível) | 1, bloqueia | 1, ok | 1, ok | 1, ok |

- Entre 07:30 e 08:30, o que decide a abertura é **a primeira tentativa**. Falhas longas
  (`prazo_excedido`, `coleta_falhou` com credencial) nunca se repetem sozinhas, com ou sem
  credencial na etapa.
- O caso de abertura reavaliada (limite 2) não foi reproduzido no replay. Fica como lacuna.

## Recomendação

1. Implantar o #118 sem mudar prazos e medir as fases de VM e reconexão em produção.
2. Se os prazos precisarem mudar, adotar **F**, em duas fases:
   - **C** primeiro: API e depois executor. Isso resolve a coleta lenta e a VM até 120 s.
   - **A extensão condicional** depois, com opção própria.
3. **Não adotar D:**
   - o ganho sobre F é zero no replay;
   - D alonga para 15 min todo travamento, inclusive os que não têm nada a ver com a VM;
   - e prende a trava por mais tempo nos Renovar manuais.
4. Fora deste documento: decidir se `coleta_falhou` só no Financeiro, depois de o Acadêmico ser
   publicado, deveria ser repetível. Hoje bloqueia o episódio.

## Atualização: F aprovada, implementação e integração (23/12)

A direção F, em duas fases, foi aprovada. Os PRs são independentes, estão em rascunho e saem todos
**desligados por padrão**.

| PR | Lado | Base | Opção |
|---|---|---|---|
| #118 | executor: reconexão | `feat/executor-linux` | `SIAA_RECONEXAO_WINDOWS_APP` |
| #120 | API: prazos C | `main` | `SIAA_RENOVACAO_PRAZOS_C` |
| #121 | executor: prazos C | `feat/executor-linux` | `SIAA_RENOVACAO_PRAZOS_C` |
| #122 | API: extensão F | #120 | `SIAA_RENOVACAO_EXTENSAO_VM` |
| #123 | executor: extensão F | #118 (contém o #121) | `SIAA_RENOVACAO_EXTENSAO_VM` |

**Dependência do #123:** a extensão usa a fase `inicializando_vm` lida por `reconexao.ler` do #118.
Ela precisa do #118 e do #121.

**Sincronização da F (código real):**

- A prova comprova a fase no DOM.
- O renovador pede o total **absoluto** à API e grava o total **confirmado** num arquivo da
  execução.
- A prova estende só por `min(comprovado, confirmado)`.
- Sem confirmação, nada se estende.

### Episódio reavaliado na abertura (replay, seção 5; `LIMITE_HERDADO=2`)

- **Cenário:** véspera às 20:00 terminando bloqueada. Durante a noite, as duas sessões caem. A
  abertura das 07:30 passa pela reavaliação **real** (`renovacao_abertura.reavaliar`, ligada como
  em produção).
- **O limite de 2 vale sempre:**
  - nenhuma combinação passou de 2 tentativas no episódio reavaliado;
  - com falha repetível persistente, foram 2 tentativas (+0,1 e +6,0 min) e depois o bloqueio
    `revisar_e_liberar`;
  - falha não repetível (coleta lenta, prazo) dá 1 tentativa e bloqueia.
- **Coleta lenta na véspera:** com C/F a véspera já se recupera, então não há episódio herdado e a
  abertura começa um episódio comum (limite 3). Com A, a véspera bloqueia e a abertura é reavaliada
  (limite 2).
- **VM de 200 s com reconexão na abertura:**
  - A e C falham por prazo e bloqueiam;
  - **F recupera os dois módulos em 1 tentativa.**
- **Abertura normal:** recupera em 1 tentativa em todas as configurações.

### Integração F com o código real (`ops/replay_integracao_f.py`)

- **API e renovador:** código real dos #120, #121, #122 e #123.
- **Prova fictícia:** usa o formato real das linhas e segue a mesma regra de prazo efetivo.
- **Resultado:** 18 casos, invariantes ok em todos.
  - As invariantes: nenhuma extensão sem oferta nem acima de 240; arquivo removido; uma prova por
    execução; a API nunca encerra por prazo antes do relato do renovador.

| Caso | Resultado |
|---|---|
| VM 200 s + reconexão | concluída em 654 s, extensão 200 |
| VM 300 s | concluída em 754 s, extensão limitada a 240 |
| Sem VM ou tela desconhecida | extensão 0; tela desconhecida para em 56 s |
| Rede de progresso fora (sem confirmação) | sem extensão; prova parada no login de 300 s; API `sem_heartbeat` (como hoje) |
| Resposta de progresso perdida | reenvio absoluto, mesma extensão 200 |
| Heartbeat em coleta longa sem linhas | concluída |
| Publicação parcial (VM 240 + coleta lenta) | Acadêmico publicado, Financeiro cortado em 900 s (660 + 240) |
| Prova travada | encerrada em 960 s (720 + 240); a API só expiraria em 1020 s |
| Execução fantasma | encerrada antes de qualquer credencial |

**Versões misturadas:**

- API C+F com executor anterior: A, oferta não usada.
- API anterior com executor C+F: A.
- API só C: C, sem extensão.
- Executor só C: C, com a extensão em 0.
- Só F, sem C: A mais a extensão.
- Tudo desligado: comportamento de produção hoje.

**Rollback no meio da execução:** a execução em andamento mantém prazo e extensão. A próxima segue
o lado que ficou ligado, sempre com o executor usando prazo menor ou igual ao da API.

**Reinício:**

- reinício durante a VM: `interrompida/reinicio_executor`, sem reexecução, arquivo removido;
- reentrega do `renovar`: 1 prova;
- mensagens fora de ordem: total monotônico.

### Ordem segura de implantação

1. **#118** com a opção desligada. Depois, a prova supervisionada (`PROVA-SUPERVISIONADA-118.md`)
   e a ativação.
2. **#120** (API C), desligado. **#121** (executor C), desligado.
3. **#122** (API F), desligado. **#123** (executor F), desligado.
4. **Ligar a C:** a API e depois o executor. Observar.
5. **Ligar a F:** a API e depois o executor.

**Rollback:** desligar o executor e depois a API. Cada execução honra o prazo e a oferta com que
começou. Reverter imagens só sem execução em andamento.

**Não mudam:** orçamento de autenticações, agenda, frequência dos pings, política de credenciais,
lease e heartbeat.

### Lacunas

- A prova fictícia aproxima a comprovação: ela credita 10 s no primeiro degrau, e a real só depois
  de 10 s contínuos (diferença de até 10 s).
- As opções servem de substituto de versão. A equivalência "desligada = versão anterior" está
  provada nos testes de cada PR, não por execução de duas imagens.
- Nenhuma medição real da fase de VM: isso vem da prova supervisionada do #118.
