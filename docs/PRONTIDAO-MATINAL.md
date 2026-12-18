# Prontidão matinal (proposta, desligada por padrão)

- **Objetivo:** começar o expediente (08:30–22:30 BRT) com as sessões disponíveis.
- **O que não muda:** a agenda continua abrindo às 07:30 e a renovação não muda.
- **Como funciona:** a prontidão só lê o que a API, o keepalive e o executor já gravam. Não faz requisição ao SIAA nem toma ação.

## Ligar

| Variável | Valores | Padrão |
|---|---|---|
| `SIAA_PRONTIDAO` | `0`, `observar` (só log, prefixo `[alerta-observacao:…:prontidao]`), `1` | `0` |
| `SIAA_PRONTIDAO_HORARIOS` | três horários locais crescentes | `07:50,08:00,08:20` |
| `SIAA_EXPEDIENTE_INICIO` / `SIAA_EXPEDIENTE_FIM` | HH:MM | `08:30` / `22:30` |

## Verificações

As mesmas em cada horário:
- módulos disponíveis;
- executor e keepalive com sinal;
- episódio bloqueado ou orçamento esgotado;
- renovação desativada ou suspensa;
- renovação de abertura (automática de hoje) terminada em falha.

**Execução em andamento:** um módulo indisponível nessa situação só conta a partir da última verificação.

**Níveis:** um incidente por dia, com nível crescente e a mesma ocorrência.

| Verificação | Acadêmico afetado | Só Financeiro ou infraestrutura |
|---|---|---|
| 07:50 | aviso | aviso |
| 08:00 | atenção | aviso |
| 08:20 | crítico | atenção |

**Ciclo de vida do incidente:**
- só nasce antes das 08:30 e, depois de recuperado com o expediente aberto, não renasce no mesmo dia;
- segue até a recuperação confirmada, que gera uma mensagem;
- ou sai sem aviso às 22:30 ou na virada do dia.

## Sem alertas duplicados (integração com o #96)

- **Causa já avisada:** cada causa tem o alerta que já a cobre: `executor`, `keepalive`, `renovacao` (bloqueio e falha) e `renovacao_suspensa`. Se **todas** as causas estiverem em alertas ativos, a prontidão fica só como `coberto_por` em `GET /alertas`, sem aviso.
- **Módulo indisponível:** não tem outro alerta nessa fase e sempre avisa.
- **Antes das 08:30:** `modulo_indisponivel` (#96) não abre com a prontidão ligada no mesmo canal.
- **Depois das 08:30:** enquanto a prontidão estiver ativa, ela cobre a mesma queda (`COBERTURA`), isto é, a dos módulos ruins sem interrupção desde a preparação. Módulo que voltou e caiu de novo tem o aviso dele.
- **Aviso aberto na véspera:** fica congelado até o fim da preparação; segurar o aviso não é recuperação.
- **Ajuste no #96 incluído aqui:** no modo `observar`, o status dos módulos (`status_publico`) passa a ser lido. Antes, o `observar` do #96 não avaliava `modulo_indisponivel`.
