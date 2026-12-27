# Prazos C da renovação (desligados por padrão)

Proposta aprovada em 23/12 (F em duas fases; esta é a fase 1). Ver `ops/PROPOSTA-PRAZOS-ABERTURA.md` no #119.

| | Atual (A) | C |
|---|---|---|
| Login (`prova_sessao`) | 180 s | 300 s |
| Prova (argumento) | 480 s | 660 s |
| Renovador (prazo duro) | 510 s | 720 s |
| API (`inicio + prazo + folga`) | 600 s | 780 s |

## Como liga

- **Duas opções independentes, as duas necessárias:**
  - API: `SIAA_RENOVACAO_PRAZOS_C=1` no serviço `session-api`. Execuções **novas** passam a ter
    `prazo_s=660`, gravado na própria execução.
  - Executor: `SIAA_RENOVACAO_PRAZOS_C=1` no Environment deste serviço.
- **Regra do executor:** o renovador só usa C quando a opção dele está ligada **e** a API devolveu
  `prazo_s=660`, inteiro exato, na atribuição.
  - Qualquer outra combinação roda A, idêntico ao atual: API antiga, opção de um lado só, valor
    diferente, ausente ou de outro tipo.
- **Login de 300 s:** o renovador repassa `SIAA_PROVA_LOGIN_S=300` só ao processo da prova, só no
  perfil C. Um valor herdado do serviço é descartado.

## Garantias

- Com a opção desligada, o comportamento é o mesmo de antes:
  - argumento 480;
  - prazo duro igual ao injetado (510 s);
  - nenhuma variável nova no filho;
  - mesmas linhas de log.
- O executor nunca usa um prazo maior que o concedido pela API. Assim não há `interrompida` por
  versão misturada.
- O prazo fica gravado em cada execução da API: desligar a opção no meio não encurta uma execução
  em andamento.
- **Não mudam:**
  - credenciais, tentativas, esperas, agenda e frequência dos pings;
  - lease (90 s), heartbeat (20/120 s) e sondagem (30 s);
  - limites de tela desconhecida e de canvas.

## Ordem segura

1. **Implantar (opções desligadas):** API e executor, em qualquer ordem.
2. **Ligar a API:** a partir daqui, execuções novas recebem `prazo_s=660`, e o executor antigo ou
   desligado continua rodando A.
3. **Ligar o executor.**

**Rollback:** desligar o executor e depois a API, sem esperar o fim de execuções em andamento (cada
lado honra o prazo com que a execução começou). Reverter a imagem da API só sem execução C em andamento.
