# Aberturas: antes e depois do #135

Corte: 27/12/2026 12:25 (Brasília). As três primeiras colunas são **medidas**; a última coluna é **simulação** e pode usar definições um pouco diferentes.

| Indicador | Todo o histórico (17/11 a 26/12, 35 dias) | 7 aberturas anteriores (19/12 a 26/12, 7 dias) | Depois (nenhuma abertura ainda) | Simulado p/ janeiro |
|---|---|---|---|---|
| Acadêmico às 08:30 | 31 % (11 de 35) | 43 % (3 de 7) | – | – |
| Financeiro às 08:30 | 34 % (12 de 35) | 43 % (3 de 7) | – | – |
| Os dois prontos às 08:30 | 29 % (10 de 35) | 43 % (3 de 7) | – | 85,6 % |
| Sucesso na 1ª tentativa | 23 % (8 de 35) | 29 % (2 de 7) | – | – |
| Falhas recuperadas sem pessoa, no dia | 15 % (4 de 27) | 20 % (1 de 5) | – | – |
| Dias com execução manual | 54 % (19 de 35) | 29 % (2 de 7) | – | – |
| Disponibilidade Acadêmico | 54,4 % | 66,5 % | – | 88,4 % |
| Disponibilidade Financeiro | 56,8 % | 66,5 % | – | 82,7 a 85,6 % |
| Minutos indisponíveis por dia | mediana 515, média 515, máximo 980 | mediana 109, média 328, máximo 980 | – | 121 |
| Duração de uma renovação dos dois | mediana 264 s, máxima 480 s (23) | mediana 403 s, máxima 480 s (5) | – | – |
| Autenticações por dia | 1,8, máximo 5 | 1,4, máximo 2 | – | – |
| Reconexões tentadas | 0 | 0 | – | – |
| Leitura da tela (OCR) | mediana 1,0 s, p90 2,3 s (963) | mediana 0,9 s, p90 4,2 s (139) | – | – |
| Leitura da Rede (OCR) | mediana 3,8 s, p90 8,3 s (380) | mediana 4,3 s, p90 9,4 s (91) | – | – |

## Antes: dia a dia

| Dia | Abertura | Recuperação | Pronto Ac. / Fin. | 08:30 Ac. / Fin. | Min. indisp. Ac. / Fin. | Sem dado | Autent. | Reconex. | Falhas |
|---|---|---|---|---|---|---|---|---|---|
| 17/11 | falhou na 1ª | sem pessoa | 08:11 / 08:11 | sim / sim | 41 / 41 | 1 / 1 | 1 | ? | 07:30 login_falhou |
| 18/11 | 1ª tentativa | - | 07:34 / 07:34 | sim / sim | 4 / 4 | 1 / 1 | 1 | ? | – |
| 19/11 | 1ª tentativa | - | 07:34 / 07:34 | **não** / sim | 160 / 4 | 1 / 1 | 2 | ? | 07:43 coleta_falhou; 10:15 coleta_falhou |
| 20/11 | falhou na 1ª | com pessoa, parcial | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 1 | ? | 07:30 login_falhou; 16:36 login_falhou |
| 21/11 | sem tentativa automática | sem pessoa | 08:48 / 08:48 | **não** / **não** | 86 / 78 | 1 / 1 | 2 | ? | 19:22 coleta_falhou |
| 23/11 | 1ª tentativa | - | 07:34 / 07:34 | sim / sim | 22 / 107 | 1 / 3 | 2 | ? | 22:08 coleta_falhou |
| 24/11 | sem tentativa automática | com pessoa | 13:11 / 13:11 | **não** / **não** | 370 / 346 | 1 / 11 | 2 | ? | – |
| 25/11 | 1ª tentativa | - | 07:34 / 07:34 | sim / sim | 259 / 4 | 1 / 59 | 3 | ? | 18:56 coleta_falhou; 23:48 login_falhou |
| 26/11 | falhou na 1ª | com pessoa | 09:08 / 09:08 | **não** / **não** | 103 / 98 | 1 / 1 | 2 | 0 | 07:30 coleta_falhou; 16:01 login_falhou |
| 27/11 | falhou na 1ª | com pessoa | 20:44 / 20:44 | **não** / **não** | 794 / 794 | 1 / 1 | 4 | 0 | 07:30 login_falhou; 19:17 login_falhou; 19:58 login_falhou |
| 28/11 | 1ª tentativa | - | 07:34 / 07:34 | sim / sim | 4 / 7 | 1 / 1 | 2 | ? | – |
| 30/11 | falhou na 1ª | sem pessoa | 07:35 / 07:35 | sim / sim | 8 / 5 | 1 / 1 | 1 | 0 | 07:30 coleta parou em inscricoes_menu; 16:34 coleta parou em inscricoes_copia |
| 01/12 | 1ª tentativa | - | 07:34 / 07:34 | sim / sim | 649 / 4 | 1 / 1 | 2 | 0 | 14:48 coleta parou em inscricoes_abertura |
| 02/12 | sem tentativa automática | com pessoa | 13:30 / 13:33 | **não** / **não** | 892 / 363 | 1 / 1 | 2 | 0 | 13:15 desconexão do Windows App; 14:14 coleta parou em academico_menu; 17:26 coleta parou em academico_copia; 17:38 coleta parou em academico_copia |
| 03/12 | falhou na 1ª | não recuperou no dia | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 1 | 0 | 07:30 coleta parou em financeiro_rede |
| 04/12 | sem tentativa automática | não recuperou no dia | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 0 | ? | – |
| 05/12 | sem tentativa automática | com pessoa | 10:38 / 10:38 | **não** / **não** | 696 / 536 | 1 / 1 | 1 | 0 | 18:02 coleta_falhou |
| 07/12 | sem tentativa automática | com pessoa | 11:16 / 11:17 | **não** / **não** | 911 / 227 | 1 / 1 | 1 | 0 | 11:28 coleta parou em academico_busca; 14:22 coleta parou em academico_busca; 16:23 tela_desconhecida |
| 08/12 | 1ª incompleta | com pessoa | 13:45 / 07:33 | **não** / sim | 378 / 140 | 1 / 1 | 5 | 0 | 12:27 coleta parou em academico_rede; 21:34 coleta parou em financeiro_rede |
| 09/12 | 1ª incompleta | não recuperou no dia | 07:34 / – | sim / **não** | 474 / 980 | 1 / 1 | 2 | 0 | – |
| 10/12 | sem tentativa automática | com pessoa, parcial | 11:00 / – | **não** / **não** | 883 / 980 | 1 / 1 | 4 | 0 | 10:19 tela_desconhecida; 10:55 coleta parou em financeiro_busca; 12:08 coleta parou em financeiro_busca; 12:26 coleta parou em financeiro_rede; 14:43 tela_desconhecida |
| 11/12 | sem tentativa automática | não recuperou no dia | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 0 | ? | – |
| 12/12 | sem tentativa automática | com pessoa, parcial | 11:17 / – | **não** / **não** | 238 / 980 | 1 / 1 | 1 | 0 | 11:11 coleta parou em financeiro_busca |
| 14/12 | sem tentativa automática | com pessoa | 12:50 / 16:13 | **não** / **não** | 744 / 523 | 1 / 1 | 3 | 0 | 10:19 tempo do login esgotado; 12:45 coleta parou em financeiro_busca; 13:24 coleta parou em academico_busca; 15:14 coleta parou em academico_menu; 17:58 tela_desconhecida; 18:06 tela_desconhecida; 18:27 tela_desconhecida |
| 15/12 | sem tentativa automática | com pessoa | 09:24 / 16:30 | **não** / **não** | 780 / 927 | 1 / 1 | 2 | 0 | 09:17 coleta parou em financeiro_busca; 17:16 coleta parou em academico_busca; 17:31 coleta parou em financeiro_copia; 17:52 coleta parou em financeiro_menu |
| 16/12 | sem tentativa automática | com pessoa, parcial | 12:54 / – | **não** / **não** | 462 / 980 | 1 / 1 | 2 | 0 | 12:48 coleta parou em financeiro_busca; 17:55 coleta parou em financeiro_menu |
| 17/12 | sem tentativa automática | com pessoa | 08:59 / 08:59 | **não** / **não** | 105 / 93 | 1 / 1 | 3 | 0 | – |
| 18/12 | falhou na 1ª | com pessoa | 10:48 / 10:48 | **não** / **não** | 352 / 318 | 1 / 31 | 2 | 0 | 07:30 coleta parou em academico_busca; 08:35 coleta parou em academico_menu |
| 19/12 | falhou na 1ª | com pessoa | 10:13 / 10:13 | **não** / **não** | 163 / 163 | 1 / 1 | 2 | 0 | 07:30 login_falhou |
| 21/12 | 1ª tentativa | - | 07:35 / 07:37 | sim / sim | 12 / 25 | 1 / 1 | 2 | 0 | – |
| 22/12 | falhou na 1ª | não recuperou no dia | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 1 | 0 | 07:30 exceção TimeoutError |
| 23/12 | falhou na 1ª | com pessoa | 09:19 / 09:19 | **não** / **não** | 109 / 109 | 1 / 1 | 2 | 0 | 07:30 exceção TimeoutError |
| 24/12 | 1ª tentativa | - | 07:36 / 07:36 | sim / sim | 6 / 6 | 1 / 1 | 1 | 0 | – |
| 25/12 | falhou na 1ª | não recuperou no dia | – / – | **não** / **não** | 980 / 980 | 1 / 1 | 1 | 0 | 07:30 exceção TimeoutError |
| 26/12 | falhou na 1ª | sem pessoa | 07:49 / 07:49 | sim / sim | 32 / 19 | 46 / 46 | 1 | 0 | 07:30 coleta parou em academico_busca |

**Falhas por causa (antes):** login_falhou: 9; coleta_falhou: 7; coleta parou em academico_busca: 6; tela_desconhecida: 6; coleta parou em financeiro_busca: 6; coleta parou em academico_menu: 3; coleta parou em financeiro_rede: 3; exceção TimeoutError: 3; coleta parou em academico_copia: 2; coleta parou em financeiro_menu: 2; coleta parou em inscricoes_menu: 1; coleta parou em inscricoes_copia: 1; coleta parou em inscricoes_abertura: 1; desconexão do Windows App: 1; coleta parou em academico_rede: 1; tempo do login esgotado: 1; coleta parou em financeiro_copia: 1

**Etapas das renovações concluídas (antes), mediana e máxima:** login 82/141 s; inicio 8/26 s; academico_menu 35/51 s; academico_confirmacao 4/15 s; academico_rede 18/46 s; academico_busca 17/54 s; academico_copia 13/24 s; academico_consulta 2/7 s; financeiro_menu 46/63 s; financeiro_confirmacao 4/12 s; financeiro_rede 18/34 s; financeiro_busca 18/43 s; financeiro_copia 18/26 s; financeiro_consulta 6/11 s; academico_limpeza 21/44 s; financeiro_limpeza 22/50 s; academico_formulario 2/11 s; financeiro_formulario 3/12 s; academico_reabertura 6/6 s; financeiro_reabertura 10/10 s

**Envios de credencial (antes, logs instrumentados):** senha local: 19; totp local: 19; senha recurso: 35; entrar recurso: 35; senha remoto: 32; totp remoto: 32

