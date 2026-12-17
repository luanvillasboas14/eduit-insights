# F5 — Revisão adversarial do #92 (simulada; #92 sem alteração)

**Ferramenta:** `adversarial_92.py`, com sementes reprodutíveis 0..4999 por parte. A saída completa está em `F5-resultado.md`.

```
python adversarial_92.py <checkout #92 bd90266> <checkout com renovador (#93)> 5000
```

## Partes

- **A — máquina de estados.** `recuperacao_seletiva.py` real, sob 5.000 sequências aleatórias. O que varia:
  - classe de coleta por módulo, inclusive desconhecida e contraditória entre N0 e N1;
  - tempo restante de 0 a 480 s;
  - limites da API e agenda;
  - tipo do pedido;
  - cancelamento no passo 1 a 5;
  - falhas de encerramento e de login;
  - 1 ou 2 módulos-alvo, com ou sem saudável;
  - 5% de pedidos contraditórios (alvo também listado como saudável).
- **B — sistema simulado (API + renovador + máquina).** 5.000 sequências de 25 eventos: sondagem, reentrega do mesmo id, reinício no meio da recuperação, segundo pedido concorrente, falha de persistência antes do filho (3%), perda de comunicação no `concluir` (10%). Um módulo é saudável e o outro expirado.
- **C — renovador real** (`canvas_remote/renovador.py`, com os falsos de `test_renovador.py`): falha na gravação de `atual.json` **depois** do filho iniciado.

## Propriedades

| propriedade | resultado |
|---|---|
| nenhuma segunda credencial na mesma execução | ok (0) |
| nenhuma execução duplicada (reentrega, concorrência, reinício) | ok (0) |
| nenhuma publicação sem probe 200 | ok (0) |
| nenhum logoff do SIAA com módulo saudável; nenhum módulo saudável tocado | ok (0) |
| sem laço infinito / estado sem saída | ok (0; ≤ 2 coletas por execução) |
| nenhum pendente sem resultado no fim | ok (0) |
| nenhuma credencial com limite da API, agenda fechada, < 240 s ou cancelada antes | ok (0) |
| **N1 repetido para a mesma queda entre execuções** | **violada:** 1.945 de 5.000 sequências |
| **alvo sem registro com pedido contraditório** | **violada:** 95 (todos os pedidos contraditórios) |
| **falha de persistência com o filho iniciado** (renovador implantado) | **violada** (parte C) |

## Achados

- **A1 — médio (#92).** O bloqueio "um N1 por chave de evidência" e o `sem_progresso_autenticado` só valem **dentro de uma execução**: `n1_usados` fica em memória.
  - **Na simulação:** a mesma queda recebeu outra autenticação completa na execução seguinte em 1.230 casos depois de `sem_progresso_autenticado`, que é justamente o caso que o #92 quer bloquear. Também houve 344 casos depois de `interrompida` e 136 depois de `n1_negado_sem_tempo`. O único caso depois de `publicado` é uma colisão do hash sintético de 12 bits, não um defeito.
  - **Hoje** o limite fica só com o saldo e o teto da API.
  - **Correção proposta:** a API persiste as chaves de N1 tentadas (módulo, classe, evidência) e transforma `sem_progresso_autenticado` em **bloqueio que exige pessoa**. O `Pedido` passa a trazer `n1_ja_tentados`, que `iniciar` carrega em `n1_usados`. O teste é a parte B com `n1_ja_tentados`: precisa dar 0.
- **A2 — baixo (#92).** Um módulo que está em `alvos` e também em `saudaveis` some sem registro: `iniciar` o tira de `pendentes`, e nada vai para `resultado`. **Correção:** registrar `pedido_contraditorio` e não autenticar.
- **C1 — médio-baixo, no renovador implantado (#86/#93), não no #92.**
  - **O que acontece:** se `gravar_atual` falhar (por exemplo, disco cheio) logo depois do `Popen`, a exceção escapa do `executar`. O filho fica **vivo sem leitor de saída**: o pipe pode encher e travar a prova. Nenhum `concluir`/`interrompida` é enviado, e o próximo ciclo fica em "aguardando prova anterior" enquanto a prova segura `prova.lock`.
  - **Reproduzido** com o código real: `excecao_escapou=OSError`, `filho_vivo_sem_leitor=True`, 0 relatos, `proximo_ciclo_livre=False`. A API acaba encerrando por lease (90 s) ou atribuição (600 s), mas o executor só se libera quando a prova termina, e pode não terminar se o pipe travar.
  - **Correção proposta** (pós-prova, com teste): a gravação de `em_execucao` não pode impedir o leitor. Tratar `OSError` aí só com log e seguir, já que `atual.json` com `iniciando` já existe. Outra opção é iniciar o leitor antes da gravação.

**Não foi implementada autenticação real.** Nenhum PR foi alterado.
