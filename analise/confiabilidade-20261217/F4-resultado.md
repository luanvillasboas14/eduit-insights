# F4 — Acadêmico × Financeiro (registros existentes)

Eventos: 3898 (Acadêmico e Financeiro), de 2026-11-21T21:54 a 2026-12-17T02:51 UTC.

## A. Estrutura das respostas e latência

| módulo | período | pings ok | latência do ping mediana/p90/p95 ms | get_inicial 200 mediana/p90 ms | 302 (expirada) | 5xx/0 (indisponível) | expiradas por motivo |
|---|---|---|---|---|---|---|---|
| academico | antes de 01/12 | 784 | 368/610/729 | 554/941 | 232 | 6 | get_inicial 218, login_confirmado_get 14 |
| academico | depois de 01/12 | 489 | 342/569/657 | 334/650 | 207 | 2 | get_inicial 186, login_confirmado_get 21 |
| financeiro | antes de 01/12 | 804 | 233/366/471 | 656/692 | 216 | 0 | get_inicial 206, login_confirmado_get 10 |
| financeiro | depois de 01/12 | 512 | 247/539/594 | 666/727 | 191 | 1 | get_inicial 184, login_confirmado_get 7 |

### Latência do ping por hora local (mediana ms, depois de 01/12)

| hora | 0 | 2 | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 18 | 20 | 22 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| academico | - | - | - | - | 244 | 343 | 443 | 358 | 337 | 301 | 275 | 295 |
| financeiro | - | - | - | - | 233 | 240 | 239 | 254 | 245 | 246 | 286 | 258 |

## B. Trechos vivos e quedas

| módulo | quedas (disponível → expirada) | trechos medidos | duração mediana h | p90 h | quedas 10–19 h local |
|---|---|---|---|---|---|
| academico | 36 | 35 | 4.0 | 24.5 | 24/36 |
| financeiro | 17 | 16 | 14.9 | 23.1 | 4/17 |

Quedas do Acadêmico com queda do Financeiro em até 15 min: **10/36**.

### Duração do trecho por origem da abertura

| módulo | origem | n | mediana h |
|---|---|---|---|
| academico | agendada | 35 | 4.0 |
| financeiro | agendada | 16 | 14.9 |

## C. Sinais antes da queda (últimos 3/5/10 pings) — teste fora da amostra

Treino: antes de 2026-12-08; teste: a partir de 2026-12-08. Casos: as k latências de ping ok imediatamente antes de uma queda. Controles: k pings ok consecutivos seguidos de outro ping ok, no mesmo módulo; na versão pareada por horário, só controles na mesma faixa de 2 h local do caso.

| k | feature | sentido (treino) | AUC treino | casos/controles treino | AUC teste | IC95% teste | casos/controles teste | AUC teste pareado por hora |
|---|---|---|---|---|---|---|---|---|
| 3 | media | maior | 0.64 | 13/1819 | 0.62 | 0.47–0.77 | 13/605 | 0.63 |
| 3 | ultimo | maior | 0.68 | 13/1819 | 0.51 | 0.34–0.66 | 13/605 | 0.51 |
| 3 | max | maior | 0.63 | 13/1819 | 0.65 | 0.50–0.77 | 13/605 | 0.65 |
| 3 | dp | maior | 0.54 | 13/1819 | 0.67 | 0.53–0.79 | 13/605 | 0.68 |
| 3 | inclinacao | maior | 0.56 | 13/1819 | 0.40 | 0.23–0.58 | 13/605 | 0.40 |
| 3 | ultimo_sobre_media | maior | 0.55 | 13/1819 | 0.36 | 0.18–0.54 | 13/605 | 0.36 |
| 5 | media | maior | 0.55 | 12/1752 | 0.56 | 0.41–0.71 | 12/569 | 0.57 |
| 5 | ultimo | maior | 0.63 | 12/1752 | 0.48 | 0.31–0.65 | 12/569 | 0.49 |
| 5 | max | maior | 0.53 | 12/1752 | 0.57 | 0.43–0.73 | 12/569 | 0.59 |
| 5 | dp | menor | 0.53 | 12/1752 | 0.39 | 0.25–0.55 | 12/569 | 0.34 |
| 5 | inclinacao | maior | 0.58 | 12/1752 | 0.56 | 0.39–0.73 | 12/569 | 0.57 |
| 5 | ultimo_sobre_media | maior | 0.56 | 12/1752 | 0.41 | 0.22–0.60 | 12/569 | 0.42 |
| 10 | media | maior | 0.54 | 9/1621 | 0.52 | 0.36–0.72 | 9/494 | 0.47 |
| 10 | ultimo | maior | 0.57 | 9/1621 | 0.46 | 0.23–0.68 | 9/494 | 0.47 |
| 10 | max | maior | 0.53 | 9/1621 | 0.51 | 0.35–0.68 | 9/494 | 0.50 |
| 10 | dp | maior | 0.52 | 9/1621 | 0.56 | 0.37–0.74 | 9/494 | 0.56 |
| 10 | inclinacao | menor | 0.52 | 9/1621 | 0.48 | 0.32–0.71 | 9/494 | 0.47 |
| 10 | ultimo_sobre_media | menor | 0.56 | 9/1621 | 0.56 | 0.31–0.79 | 9/494 | 0.56 |
