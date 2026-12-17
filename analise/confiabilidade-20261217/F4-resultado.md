# F4 — Acadêmico × Financeiro (registros existentes)

Eventos: 3776 (Acadêmico e Financeiro), de 2026-11-21T21:54 a 2026-12-16T13:43 UTC.

## A. Estrutura das respostas e latência

| módulo | período | pings ok | latência do ping mediana/p90/p95 ms | get_inicial 200 mediana/p90 ms | 302 (expirada) | 5xx/0 (indisponível) | expiradas por motivo |
|---|---|---|---|---|---|---|---|
| academico | antes de 01/12 | 784 | 368/610/729 | 554/941 | 232 | 6 | get_inicial 218, login_confirmado_get 14 |
| academico | depois de 01/12 | 411 | 399/578/674 | 349/662 | 200 | 2 | get_inicial 180, login_confirmado_get 20 |
| financeiro | antes de 01/12 | 804 | 233/366/471 | 656/692 | 216 | 0 | get_inicial 206, login_confirmado_get 10 |
| financeiro | depois de 01/12 | 512 | 247/539/594 | 666/727 | 179 | 1 | get_inicial 172, login_confirmado_get 7 |

### Latência do ping por hora local (mediana ms, depois de 01/12)

| hora | 0 | 2 | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 18 | 20 | 22 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| academico | - | - | - | - | 244 | 343 | 445 | 430 | 337 | 428 | 326 | 340 |
| financeiro | - | - | - | - | 233 | 240 | 239 | 254 | 245 | 246 | 286 | 258 |

## B. Trechos vivos e quedas

| módulo | quedas (disponível → expirada) | trechos medidos | duração mediana h | p90 h | quedas 10–19 h local |
|---|---|---|---|---|---|
| academico | 35 | 34 | 4.0 | 25.5 | 23/35 |
| financeiro | 17 | 16 | 14.9 | 23.1 | 4/17 |

Quedas do Acadêmico com queda do Financeiro em até 15 min: **10/35**.

### Duração do trecho por origem da abertura

| módulo | origem | n | mediana h |
|---|---|---|---|
| academico | agendada | 34 | 4.0 |
| financeiro | agendada | 16 | 14.9 |

## C. Sinais antes da queda (últimos 3/5/10 pings) — teste fora da amostra

Treino: antes de 2026-12-08; teste: a partir de 2026-12-08. Casos: as k latências de ping ok imediatamente antes de uma queda. Controles: k pings ok consecutivos seguidos de outro ping ok, no mesmo módulo; na versão pareada por horário, só controles na mesma faixa de 2 h local do caso.

| k | feature | sentido (treino) | AUC treino | casos/controles treino | AUC teste | IC95% teste | casos/controles teste | AUC teste pareado por hora |
|---|---|---|---|---|---|---|---|---|
| 3 | media | maior | 0.64 | 13/1819 | 0.61 | 0.46–0.76 | 12/533 | 0.62 |
| 3 | ultimo | maior | 0.68 | 13/1819 | 0.46 | 0.30–0.62 | 12/533 | 0.47 |
| 3 | max | maior | 0.63 | 13/1819 | 0.63 | 0.47–0.78 | 12/533 | 0.64 |
| 3 | dp | maior | 0.54 | 13/1819 | 0.65 | 0.50–0.81 | 12/533 | 0.67 |
| 3 | inclinacao | maior | 0.56 | 13/1819 | 0.36 | 0.22–0.54 | 12/533 | 0.36 |
| 3 | ultimo_sobre_media | maior | 0.55 | 13/1819 | 0.31 | 0.18–0.49 | 12/533 | 0.30 |
| 5 | media | maior | 0.55 | 12/1752 | 0.55 | 0.40–0.73 | 11/501 | 0.58 |
| 5 | ultimo | maior | 0.63 | 12/1752 | 0.43 | 0.29–0.61 | 11/501 | 0.45 |
| 5 | max | maior | 0.53 | 12/1752 | 0.55 | 0.40–0.72 | 11/501 | 0.58 |
| 5 | dp | menor | 0.53 | 12/1752 | 0.40 | 0.25–0.56 | 11/501 | 0.35 |
| 5 | inclinacao | maior | 0.58 | 12/1752 | 0.53 | 0.37–0.66 | 11/501 | 0.54 |
| 5 | ultimo_sobre_media | maior | 0.56 | 12/1752 | 0.36 | 0.17–0.59 | 11/501 | 0.36 |
| 10 | media | maior | 0.54 | 9/1621 | 0.52 | 0.35–0.71 | 8/436 | 0.47 |
| 10 | ultimo | maior | 0.57 | 9/1621 | 0.39 | 0.19–0.61 | 8/436 | 0.41 |
| 10 | max | maior | 0.53 | 9/1621 | 0.50 | 0.30–0.69 | 8/436 | 0.48 |
| 10 | dp | maior | 0.52 | 9/1621 | 0.58 | 0.38–0.76 | 8/436 | 0.57 |
| 10 | inclinacao | menor | 0.52 | 9/1621 | 0.52 | 0.31–0.72 | 8/436 | 0.50 |
| 10 | ultimo_sobre_media | menor | 0.56 | 9/1621 | 0.62 | 0.41–0.84 | 8/436 | 0.63 |
