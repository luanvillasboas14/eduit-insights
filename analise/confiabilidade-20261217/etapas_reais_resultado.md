# Durações reais por etapa (30 execuções com log)

| etapa | n | mediana s | p90 s | p95 s | máx s |
|---|---|---|---|---|---|
| menu | 28 | 30.9 | 45.7 | 52.7 | 68.5 |
| limpeza | 23 | 19.4 | 33.7 | 53.1 | 83.9 |
| rede | 25 | 16.7 | 22.9 | 27.4 | 47.7 |
| busca | 16 | 16.4 | 21.6 | 23.1 | 27.2 |
| copia | 16 | 12.6 | 16.8 | 18.3 | 19.7 |
| inicio | 23 | 8.4 | 11.5 | 12.5 | 31.9 |
| reabertura | 1 | 5.0 | 5.0 | 5.0 | 5.0 |
| confirmacao | 28 | 4.2 | 5.9 | 6.9 | 14.8 |
| formulario | 16 | 2.5 | 3.6 | 6.3 | 12.9 |
| consulta | 16 | 2.3 | 5.3 | 6.9 | 10.5 |
| login (até 'login concluido') | 23 | 75.8 | 119.9 | 126.9 | 150.8 |
| OCR do canvas inteiro (login) | 459 | 1.00 | 2.10 | 2.71 | 31.50 |

## Etapas que não terminaram ok

| etapa | status | n |
|---|---|---|
| busca | ModuloIndisponivel | 2 |
| busca | RuntimeError | 7 |
| menu | RuntimeError | 1 |
| menu | SessionExpired | 1 |
| rede | RuntimeError | 3 |

## Por execução (sem identificadores)

| início (UTC) | versão | login s | soma das etapas s | etapas | situação |
|---|---|---|---|---|---|
| 2026-12-05T13:36 | #59 | 3.8 | 111.5 | 13 | ok |
| 2026-12-05T20:18 | #60 | 62.6 | 95.3 | 8 | ok |
| 2026-12-05T21:02 | #60 | 4.9 | 41.7 | 2 | falha/parcial |
| 2026-12-07T14:12 | #60 | 102.8 | 212.7 | 15 | ok |
| 2026-12-07T14:28 | #60 | 6.0 | 79.7 | 6 | falha/parcial |
| 2026-12-07T16:24 | #60 | 5.1 | 91.4 | 8 | ok |
| 2026-12-07T17:22 | #60 | 5.4 | 64.9 | 6 | falha/parcial |
| 2026-12-07T19:23 | #60 | - | 0.0 | 0 | falha/parcial |
| 2026-12-08T10:30 | #60 | 83.3 | 108.0 | 8 | ok |
| 2026-12-08T15:27 | #60 | 104.6 | 81.5 | 4 | falha/parcial |
| 2026-12-08T16:42 | #68 | 81.5 | 125.6 | 9 | ok |
| 2026-12-08T21:50 | #68 | 86.0 | 107.5 | 9 | ok |
| 2026-12-09T00:34 | #68 | 150.8 | 61.0 | 4 | falha/parcial |
| 2026-12-09T10:30 | #68 | 87.2 | 113.2 | 9 | ok |
| 2026-12-09T14:02 | #68 | 127.3 | 151.6 | 9 | ok |
| 2026-12-10T13:19 | #69 | - | 0.0 | 0 | falha/parcial |
| 2026-12-10T13:55 | #69 | 61.5 | 254.2 | 15 | falha/parcial |
| 2026-12-10T15:09 | #69 | 13.9 | 299.8 | 7 | falha/parcial |
| 2026-12-10T15:26 | #71 | 83.2 | 76.9 | 4 | falha/parcial |
| 2026-12-10T17:43 | #72 | - | 0.0 | 0 | falha/parcial |
| 2026-12-12T14:11 | #72 | 103.0 | 218.1 | 15 | falha/parcial |
| 2026-12-14T13:19 | #72 | - | 0.0 | 0 | falha/parcial |
| 2026-12-14T15:45 | #73/74 | 75.8 | 224.5 | 15 | falha/parcial |
| 2026-12-14T16:24 | #73/74 | 8.2 | 196.1 | 14 | falha/parcial |
| 2026-12-14T18:14 | #73/74 | 4.1 | 54.8 | 2 | falha/parcial |
| 2026-12-14T20:40 | #73/74 | 75.7 | 124.3 | 9 | ok |
| 2026-12-14T20:58 | #73/74 | - | 0.0 | 0 | falha/parcial |
| 2026-12-14T21:06 | #73/74 | - | 0.0 | 0 | falha/parcial |
| 2026-12-14T21:27 | #73/74 | - | 0.0 | 0 | falha/parcial |
| 2026-12-15T12:18 | #73/74 | 123.7 | 284.9 | 15 | falha/parcial |
