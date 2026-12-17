# Quedas do Acadêmico: horário × idade da sessão (16/11–17/12/2026)

Scripts: `quedas_idade_horario.py`, só leitura no servidor; a saída é só agregada.

**Dados:**
- 4.127 pings do Acadêmico, com histórico retido e atual deduplicados;
- 40 publicações do Acadêmico em `renovacao_execucoes.jsonl` (20 manuais, 20 automáticas);
- 212,9 h de sessão viva com publicação conhecida e 30 quedas (ping vivo seguido de 302).

## Resultados

| Pergunta | Resultado | Tipo |
|---|---|---|
| Concentração 10–19 h com idade controlada | Mantel-Haenszel, estratos de idade 0–1, 1–3, 3–6, 6–12 e >12 h: 28 de 30 quedas em 10–19 h; p bilateral = 0,0001 | associação |
| Só quedas terminais (sem volta a 200 sem publicação) | 18 de 19 em 10–19 h; p = 0,0005 | associação |
| Idade | 0–1 h: 0,33 quedas/h; 1–3 h: 0,10; 3–6 h: 0,17; 6–12 h: 0,07; >12 h: 0,05. Fora de 10–19 h há 0 quedas em todas as faixas de até 12 h | associação |
| Dia da semana | dia útil 10–19 h: 0,255/h; sábado 10–19 h: 0,100/h; fora de 10–19 h: 0,015 e 0,056 | amostra pequena no sábado (4 quedas) |
| Origem da publicação | manual 10–19 h: 0,36/h; automática 10–19 h: 0,14/h | **confundida**: as manuais costumam vir depois de episódios difíceis |
| Atividade do executor | Na primeira medição (±10 min), 20 de 30 quedas tinham execução próxima. **Causalidade invertida**: a execução começa **depois** da detecção do 302. Contando só execuções já em curso antes do 302: **0 de 30** | sem evidência de que o executor derrube a sessão |
| Versão (período) | a razão 10–19 h × fora se repete nos 4 períodos (até 05/12, 05–10/12, 10–15/12, 15/12+) | sem efeito de versão visível |
| Quedas transitórias | 11 de 30 voltaram a 200 sem publicação nova; 6 delas em ≤ 7 min, ou seja, um único ping 302 | o #87 (#90) separa esses casos |
| Pausa da agenda | **14 de 14** sessões vivas no fechamento (23:51) estavam em 302 no primeiro ping depois da pausa | fato; a causa (inatividade sem ping) é hipótese consistente com a decisão de 30/06 |

## Limitações

- **Amostra:** 30 quedas em 24 publicações. As quedas da mesma sessão não são independentes. Os IC são largos; os estratos de idade > 6 h têm poucas horas fora de 10–19 h.
- **Medição:** o 302 marca a detecção, com até 8 min de atraso. Mortes durante a pausa são censuradas no cálculo por hora. Publicações por fora de `renovacao_execucoes` (semeadura manual) aparecem como "retorno sem publicação" (44 intervalos) e deixam a idade incerta.
  - Sem esses intervalos, sobram 3 quedas em 10–19 h (p = 0,12): a maior parte das quedas está em sessões com idade incerta.
- **Seleção:** as sessões publicadas de noite vivem pouco por causa da pausa, então a exposição fora de 10–19 h é sobretudo noturna (19–23:51) e no início da manhã.

## O que se pode afirmar

- **Comprovado:** com a idade da sessão controlada, as quedas observadas se concentram em 10–19 h. Não há evidência de que o executor em curso derrube o Acadêmico. Toda sessão viva no fechamento da agenda morre durante a pausa.
- **Não comprovado (sem conclusão causal):** se a concentração vem de carga do SIAA/APM, de política por horário, de uso humano concorrente da conta ou de outro fator. Para distinguir, a classificação do #87 (marca, família e caminho do 302) precisa estar implantada por 1 a 2 semanas.
