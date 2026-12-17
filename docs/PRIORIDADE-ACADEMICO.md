# P1: prioridade do Acadêmico no orçamento automático (proposta, desligada por padrão)

## Regra

Liga com `SIAA_RENOVACAO_PRIORIDADE_ACADEMICO=1`. Só vale com a repetição ligada (`SIAA_RENOVACAO_REPETICAO=1`).

- **Execução automática sem o Acadêmico** (só Financeiro, ou Financeiro + Inscrições):
  - no máximo **1 por episódio** (`limite_sem_academico`);
  - nunca a **última unidade** do orçamento (`reserva_academico`).
- **Execução que inclui o Acadêmico:** segue a política atual e pode usar a unidade reservada. O Financeiro pendente vai junto, porque é um único login.
- **Nenhum limite aumenta:** o orçamento continua 3 por episódio. As esperas (5 e 15 min), a falha de login e os bloqueios compartilhados não mudam.
- **Falha exclusiva do Financeiro** (coleta ou publicação depois de login ok) bloqueia só o Financeiro.
  - O Acadêmico continua elegível enquanto houver saldo e nenhuma restrição compartilhada.
  - Isso já é verdade hoje; os testes fixam o comportamento.
- **Painel:** os motivos novos aparecem como `monitorando` com ação `renovacao_manual`. O Financeiro precisa de "Renovar agora" e o Acadêmico continua protegido.
  - O resumo da repetição ganha `prioridade_academico`, só quando a P1 está ligada.
- **Liberar** zera também o contador de execuções sem Acadêmico.

## Simulação com o histórico real (16/11–17/12, 87 execuções, 35 episódios com automática)

| | Atual | P1 |
|---|---|---|
| Episódios com orçamento esgotado (3/3) | 5 | 3 |
| Automáticas recusadas | — | 2 (`ep-c1738514` 03/12, `ep-8e3b6db2` 15/12 20:52), as duas falharam no histórico |
| Recuperações do Financeiro perdidas | — | 0 no histórico |
| Saldo preservado em episódios em que o Acadêmico ficou parado | — | 2 episódios |
| Esse saldo teria virado tentativa automática do Acadêmico | — | **0**: nos dois, o Acadêmico estava bloqueado por falha própria (`coleta_falhou`, não repetível) |

**Leitura:**
- A P1 evita gastar o orçamento com o Financeiro sozinho, mas **no histórico não teria recuperado o Acadêmico**.
- O ganho real depende de as falhas do Acadêmico serem repetíveis ou de a coleta parar de falhar. Esse é o alvo do #93, já em produção, e do #94.
- A simulação reproduz a ordem histórica das execuções e ignora liberações no meio de episódios (`ep-dacc87e2` teve 6 automáticas por causa de Liberar). Depois de uma recusa, o histórico real poderia ter seguido outro caminho.

## Comparação

| | Atual | P1 | #83 completo |
|---|---|---|---|
| Orçamento | 3 por episódio, compartilhado | 3 por episódio, com 1 reservada ao Acadêmico | 3 por módulo + teto global de 6 logins em 24 h |
| Financeiro pode esgotar o Acadêmico | sim (15/12) | não | não |
| Logins automáticos a mais possíveis | — | nenhum (só restringe) | sim: em 4 episódios esgotados com módulo pendente, a política permitiria mais logins |
| Ganho medido no histórico | — | 2 tentativas inúteis evitadas | replay anterior: +1 automática (15/12) |
| Superfície da mudança | — | ~40 linhas na API, atrás de flag | ~266 linhas (congelado) |

## Efeitos adversos

1. **O Financeiro pode esperar ação humana mais cedo.** Depois de uma automática dele sozinho que falhe de forma repetível, a segunda não acontece.
   - No histórico isso não custou nenhuma recuperação, mas o Financeiro dependeria de "Renovar agora" ou de uma reexpiração do Acadêmico (que o leva junto).
2. **A reserva pode ficar sem uso.** Se o Acadêmico não reexpirar no episódio, a unidade reservada não serve a ninguém. É o custo da prioridade.
3. **Há mais um motivo de espera no painel.** Ele precisa ser entendido pela operação; os textos estão em `alertas._MOTIVO`.
4. **Nenhum efeito adverso de autenticação:** nenhum login a mais, e as esperas e os bloqueios por falha de login continuam compartilhados.
