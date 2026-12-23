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
