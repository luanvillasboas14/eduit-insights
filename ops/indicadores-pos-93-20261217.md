# Indicadores pós-#93 (17/12/2026)

Gerado com `python -m ops.indicadores_pos_deploy <copias> --desde 2026-12-17T11:51:25Z --ate 2026-12-17T12:51:56Z`.
A fonte são cópias de `conexao_eventos.jsonl`, `renovacao_execucoes.jsonl`, `renovacao_estado.json` e
`conexao_agenda.json`, obtidas na leitura única de 12:51:56Z (somente leitura, sem requisição ao SIAA). Período: do container
do executor #93 no ar (11:51:25Z) até a leitura. Nenhum dado de versão anterior entra nas contagens: a queda aberta antes
das 11:51:25Z aparece só como "herdada".

| Indicador | Acadêmico | Financeiro |
|---|---|---|
| Disponibilidade em agenda | 85.2% (52/61 min) | 85.2% (52/61 min) |
| Sondas no período | 8 | 8 |
| Estado no início | sessao_expirada | sessao_expirada |
| Queda herdada (versão anterior) | sim; voltou 2026-12-17T11:59:55.012Z (renovacao_manual) | sim; voltou 2026-12-17T11:59:55.012Z (renovacao_manual) |
| Expirações | 0 | 0 |
| Quedas encerradas / aberta | 0 / nenhuma | 0 / nenhuma |
| Recuperações espontâneas | 0 | 0 |
| Recuperações por origem | — | — |
| Tempo de recuperação médio / máximo | — / — | — / — |
| Duração de sessão (completas) | média —, máx — (n=0) | média —, máx — (n=0) |
| Sessão aberta no fim | 52 min 1 s | 52 min 1 s |
| Renovações automáticas / manuais | 0 / 1 | 0 / 1 |
| Taxa de sucesso | 100.0% (1/1) | 100.0% (1/1) |
| Falhas por etapa | nenhuma | nenhuma |
| Autenticações realizadas | 1 | 1 |

Intervenções humanas no período: 2 (renovações manuais 1, liberações 0, configuração alterada: sim).
Execuções no período: 1 (concluida: 1); autenticações realizadas: 1.

## Fatos

- Os dois módulos entraram no período **caídos**. A queda vinha da versão anterior e o episódio estava aberto desde 15/12 20:16Z.
- Os dois voltaram juntos às 11:59:55Z pela única renovação manual autorizada, que concluiu com publicação e validação nos dois módulos.
- De 11:59:55Z até a leitura (52 min) não houve expiração, queda nem renovação automática. As 8 sondas por módulo depois do retorno foram todas `disponivel`.
- Os 9 min indisponíveis em agenda (de 61) são o fim da queda herdada, entre 11:51 e 11:59.
- Autenticações realizadas no período: 1, a da renovação manual, que atendeu os dois módulos.
- Intervenções humanas: 2, a retomada da renovação (v81, 11:52:24Z) e o "Renovar agora".

## Lacunas

- Uma hora de dados ainda não mede duração de sessão nem recuperação espontânea depois do #93 (n=0). O relatório deve ser regerado com o mesmo `--desde` depois do horário comercial.
- A disponibilidade em agenda usa a agenda atual para todo o período. Ela não mudou hoje.
