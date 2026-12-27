Saída de `REPLAY_API=<ramo da API> python ops/replay_classificacao_tecnica.py` (26/12/2026, local).

No dia 2 o harness repete a mesma sequência (falha e depois ok): a coluna mostra se houve tentativa, não o resultado de uma condição nova.

| Incidente | Configuração | Erro relatado | Exec. dia 1 | Acadêmico dia 1 | Exec. abertura seguinte | Acadêmico dia 2 | Oferta |
|---|---|---|---|---|---|---|---|
| 22/12 | produção hoje (API e executor implantados) | saida_inesperada | 1 | nunca | 1 | nunca | não |
| 22/12 | #125, API implantada | login_falhou | 1 | nunca | 0 | nunca | não |
| 22/12 | #125 sem classificação, API com a opção | login_falhou | 1 | nunca | 0 | nunca | sim |
| 22/12 | #125 + classificação, API implantada | canvas_indisponivel | 1 | nunca | 1 | nunca | não |
| 22/12 | #125 + classificação, API com a opção | canvas_indisponivel | 2 | 07:49 | 2 | 07:49 | sim |
| 23/12 | produção hoje (API e executor implantados) | saida_inesperada | 1 | nunca | 1 | nunca | não |
| 23/12 | #125, API implantada | login_falhou | 1 | nunca | 0 | nunca | não |
| 23/12 | #125 sem classificação, API com a opção | login_falhou | 1 | nunca | 0 | nunca | sim |
| 23/12 | #125 + classificação, API implantada | canvas_indisponivel | 1 | nunca | 1 | nunca | não |
| 23/12 | #125 + classificação, API com a opção | canvas_indisponivel | 2 | 07:49 | 2 | 07:49 | sim |
| 25/12 | produção hoje (API e executor implantados) | saida_inesperada | 1 | nunca | 1 | nunca | não |
| 25/12 | #125, API implantada | login_falhou | 1 | nunca | 0 | nunca | não |
| 25/12 | #125 sem classificação, API com a opção | login_falhou | 1 | nunca | 0 | nunca | sim |
| 25/12 | #125 + classificação, API implantada | canvas_indisponivel | 1 | nunca | 1 | nunca | não |
| 25/12 | #125 + classificação, API com a opção | canvas_indisponivel | 2 | 07:49 | 2 | 07:49 | sim |
