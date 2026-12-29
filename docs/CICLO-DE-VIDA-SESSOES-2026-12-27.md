# Ciclo de vida das sessões do SIAA (17/11 a 27/12/2026)

Offline, com cópias do histórico. Nenhuma mudança em produção. Analisador: `ops/ciclo_vida_sessoes.py`; testes em `ops/test_ciclo_vida_sessoes.py`.

## Resultado

- **As sessões não têm teto de 8 h.** Com pings, chegaram a 16,3 h.
- **O Acadêmico cai bem mais que o Financeiro:** 29 quedas no expediente em 50 publicações, contra 9 em 32.
- **Nenhuma queda de 22 a 27/12**, em 45,7 h vivas do Acadêmico. É pouco para dizer que acabou.
- **O maior ganho está em a renovação funcionar na primeira vez,** não em pings mais frequentes.

| | Acadêmico | Financeiro |
|---|---|---|
| Publicações | 50 | 32 |
| Queda no expediente | 29 | 9 |
| Expirou à noite, sem pings | 19 | 21 |
| Substituída ainda viva | 1 | 1 |
| Sem nenhuma confirmação | 1 | 1 |
| Vivas após 4 / 8 / 12 h (Kaplan-Meier) | 57 / 49 / 37 % | 90 / 85 / 73 % |

Quedas do Acadêmico por hora viva: 0,062 até 30/11; 0,363 de 01 a 15/12; 0,047 de 16 a 21/12; 0 depois.

## O ping mantém a sessão?

- À noite, sem pings por cerca de 7,7 h, **todas** expiraram, até sessões com só 8,3 h de idade. Se o ping fosse irrelevante, isso teria chance perto de 1 em 1.000.
- Uma limpeza noturna no servidor do SIAA explicaria o mesmo. Os dados não separam as duas causas.
- O Financeiro sobreviveu a 78 min sem ping. Aumentar a frequência não deve ajudar.
- As 70 expirações vistas pelo ping foram confirmadas por GET. Nenhum alarme falso.

## Causas testadas

| Hipótese | Resultado |
|---|---|
| Lote de Matérias derruba o Acadêmico | **Sem sinal:** 1 queda durante ou até 1 h depois; o acaso daria 0,8 (p = 0,56) |
| Rotina programada às 18 h | **Sem sinal:** 1 queda entre 18:00 e 18:15 em cada módulo (p = 0,38 e 0,13) |
| Causa comum aos dois módulos | **Há sinal:** 4 das 9 quedas do Financeiro a até 15 min de uma do Acadêmico; o acaso daria 0,3 (p < 0,001) |
| Login novo de um módulo derruba o outro | Não observado |

Em 6 quedas, o Acadêmico voltou com a mesma sessão em 5 a 26 min, sem publicação nova. Parte das "quedas" é recusa passageira do SIAA.

## Indisponibilidade na agenda, 17/11 a 26/12

| | Acadêmico | Financeiro |
|---|---|---|
| Fora do ar | 45,9 % | 43,0 % |
| Por abertura não recuperada | 10.217 min | 13.637 min |
| Por queda no expediente | 5.317 min | 1.040 min |
| Por falha externa | 241 min | 13 min |

Quase tudo é anterior à versão de 27/12 (#134 e #135). Cenários para os 5.317 min de quedas do Acadêmico:

| Estratégia | Minutos |
|---|---|
| Recuperação certa na primeira vez em 60 / 80 / 95 % | 2.279 / 1.267 / 507 |
| Pings duas vezes mais frequentes | 5.260 |
| Esperar uma segunda sonda antes de renovar | 5.375 |

Esperar a segunda sonda custa pouco e evitaria alguns logins, já que parte das sessões volta sozinha. Fica como hipótese; nada foi alterado.

## Lacunas

- As consultas do painel não puderam ser contadas, só o lote de Matérias.
- A trava do painel não alcança o keepalive, a `insights-api` nem o navegador do executor.
- Para concluir mais: registrar início e fim de cada consulta por módulo, sem dado de aluno, e comparar com os pings.
