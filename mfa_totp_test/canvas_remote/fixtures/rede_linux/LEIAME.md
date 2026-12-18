# Fixtures da lista da Rede (canvas Linux)

Recortes **reais** (captura de 14/11/2026, canvas 1919x838, região x 1344-1919,
y 300-380) da lista da Rede do Edge remoto, só com Nome, Status, Tipo,
Iniciador, Tamanho e Hora. Sem cabeçalhos HTTP, cookies, cURL nem usuário.

- `rede_lista_selecionada.png`: estado em que a coleta de 14/11 falhou
  ("requisicao 200 ausente"): o texto das linhas está selecionado (branco sobre
  azul) e o OCR não lê nome nem status.
- `rede_lista_normal.png`: o mesmo estado depois de **um** clique numa área
  vazia da lista (sem fechar a Rede, sem mudar o filtro, sem nova busca).
- `rede_financeiro_com_rede_do_academico.png`: **captura real da tela inteira**
  (15/11/2026 15:42 UTC, 1919x838, só leitura, depois da prova p4): Consulta
  Alunos - Caf aberta, com o DevTools deixado pela etapa acadêmica (Rede
  aberta, filtro `consultaAcademico.jsf`). Sanitizada por região: barra do
  navegador e endereço (y < 82), cabeçalho do SIAA com instituição e usuário
  (x < 1340, y 82–168), linhas da lista da Rede (x ≥ 1345, y 322–776), faixa
  inferior (y ≥ 776) e qualquer texto lido com dígitos ou e-mail. Na tela
  **bruta** o recorte de `_rede` não lia a aba "Rede"; depois da sanitização o
  OCR volta a lê-la, por isso os testes simulam a leitura do recorte principal
  sem o rótulo.
- `filtro_wsvcon01_lido_wsveon01.png`: recorte **real** (30/11/2026 ~17:16 UTC, depois
  da prova do #54, só leitura) do campo de filtro da Rede, canvas 1919x838, região
  x 1430–1600, y 164–192. Contém apenas o ícone do filtro e o texto `wsvcon01.jsf`
  digitado pela prova. A leitura do painel deu `c_wsveon01jsf`; os testes usam o recorte
  na posição original (campo em x 1454–1549, y 170–186).
- `rede_inscricoes_acumulada.png`: captura **real** (30/11/2026 ~20:05 UTC, só leitura, depois das
  execuções `rn-3394496d`, `rn-8dea7652` e `rn-4ce04875`) do DevTools do Edge remoto, canvas 1919x838.
  Só a região do DevTools (x ≥ 1447, y ≥ 83) é mantida; o resto (página do SIAA, com instituição e
  usuário) é preenchido de cinza-escuro. Rede filtrada por `wsvcon01.jsf` com **"Manter log" marcado** e
  três linhas `wsvcon01.jsf` 200, documento, 10,7 kB, uma de cada execução; a de cima (selecionada)
  é a que `primeira_lista` copiou. Sem URL completa, cabeçalho, cookie ou cURL.
- `rede_inscricoes_vazia_apos_f5.png`: captura **real** (30/11/2026 20:16 UTC, só leitura) da parada da
  prova do #56. Depois do Limpar e do F5 do portal, com "Manter log", a lista filtrada por `wsvcon01.jsf`
  está vazia, mas mostra os cabeçalhos e o rodapé "0 / 38 solicitações" no lugar do indicador de lista
  vazia. Mesma sanitização: só o DevTools (x ≥ 1447, y ≥ 83).
- `rede_inscricoes_vazia_indicador.png`: captura **real** (01/12/2026 ~15:05 UTC, só leitura) depois da
  parada de `rn-2b99d321`. DevTools aberto na sessão nova (login completo), lista filtrada por
  `wsvcon01.jsf` vazia com o indicador "No momento registrando a atividade de rede" e o tooltip do
  botão Limpar visível. Mesma sanitização: só o DevTools (x ≥ 1447, y ≥ 83).
- `rede_inscricoes_icone_qo.png`: captura **real** (01/12/2026 17:53 UTC) gravada pela própria parada de
  `rn-e037399b` em `inscricoes_abertura` (`nome_nao_exato`). Exatamente uma linha `wsvcon01.jsf` 200,
  documento, depois da limpeza. Na execução o OCR leu o ícone de documento (x 1453–1467) como `QO` e o
  nome ficou `qowsvcon01jsf`; o texto começa em x 1473 (coluna Nome em 1455). Mesma sanitização: só o
  DevTools (x ≥ 1447, y ≥ 83). Base de `test_inscricoes_nome_icone.py`.
- `rede_academico_duas_xhr_buscar.png`: captura **real** (05/12/2026 ~13:07 UTC, só leitura, com a
  `prova.lock` segura) depois da parada de `p60b-20261205` em `academico_busca` (`trafego_concorrente`).
  Lista filtrada por `consultaAcademico.jsf`, confirmada vazia antes de **um único** clique em Buscar:
  duas linhas `consultaAcademico....` (nome truncado pela coluna), 200, xhr, iniciador `jquery.js.jsf`.
  O OCR não lê o cabeçalho "Tipo" (o "xhr" cai no intervalo de Status). A página do SIAA foi apagada:
  só o DevTools (x ≥ 1448). Base de `test_rede_limpa_academico_financeiro.py`.
- `modulo_indisponivel_academico.png`: captura **real** (07/12/2026 15:31 UTC, só leitura, com a
  `prova.lock` segura e sem clique) depois da parada de `rn-385482d9` em `academico_busca`
  (`quantidade_1`). Canvas 1919x879. A aba Consulta Acadêmica mostra "Funcionalidade indisponível no
  momento. Ao persistir, realizar o logoff e logon no SIAA."; a Rede, filtrada por
  `consultaAcademico.jsf`, tem uma única linha 200, xhr, 1,1 kB. Sanitizada por região (cinza-escuro):
  barra do Windows App, abas e endereço (y < 120), cabeçalho do SIAA com instituição e usuário
  (x < 1448, y 120–212) e rodapé (últimos 30 px). Conferida por OCR: nenhum texto com usuário ou e-mail;
  os dígitos restantes são da interface (contadores, tempos, status). Base de `test_modulo_indisponivel.py`.
- `abas_consulta_academica_e_caf.png`: recorte **real** (07/12/2026 15:48 UTC, leitura sem clique, com a
  `prova.lock` segura) só da linha das abas do SIAA, canvas 1919x838, origem x 325, y 173 (516x34). Abas
  "Início", "Consulta Acadêmica ×" e "Consulta Alunos - Caf ×". O OCR lê o "×" da Acadêmica como `*`
  (x 574–581) e o da Caf como `x` (x 759–766). Sem usuário, URL ou dado de aluno. Base de
  `test_reabertura_modulo.py`.
- `filtro_consultatesouraria_lido_sem_c.png`: recorte **real** gravado pela própria coleta na recusa
  do filtro do Financeiro (rn-6969fd81, 09/12/2026 00:37 UTC), canvas 1919x838, origem x 1448,
  y 168 (167x25). Contém apenas o ícone do filtro e o texto `consultaTesouraria.jsf` digitado pela
  coleta. A caixa da linha do campo (x 1488–1595, y 174–186) começa depois do "c"; o painel leu
  `onsultatesourariajsf`. Usado em `test_filtro_releitura_borda.py`.
- `rede_financeiro_aba_rede_nao_lida.png`: captura **real** do canvas (1919x838), somente leitura, de
  10/12/2026 14:01:29 UTC, 36 s depois da parada do Financeiro em `lista ilegivel` (rn-b9a8346a),
  sem ação entre elas. O texto da URL e o login estão cobertos com a cor do fundo; não há dado de
  aluno, cookie nem cabeçalho. Rede aberta com uma única `consultaTesouraria.jsf` 200 xhr. As
  leituras normais não leem o rótulo da aba "Rede". Usado em `test_rede_rotulo_barra_abas.py`.
- `filtro_financeiro_seta_da_pagina.png`: captura **real** do canvas (1919x838), somente leitura, de
  10/12/2026 15:29:58 UTC, 36 s depois da recusa do filtro do Financeiro (rn-85f99088), sem ação
  entre elas. Texto da URL e login cobertos com a cor do fundo; sem dado de aluno, cookie nem
  cabeçalho. O campo tem `consultaTesouraria.jsf`; a seta da barra de rolagem da página (x 1436–1444)
  fica na mesma fileira. Usado em `test_filtro_campo_estrutura.py`.
- `filtro_financeiro_seta_da_pagina_recorte_falha.png`: recorte **real** gravado pela coleta na própria
  recusa (rn-85f99088, captura 47), origem x 1396, y 170 (114x24): seta, contorno do campo em foco e
  "consu". Usado em `test_filtro_campo_estrutura.py`.
- `rede_financeiro_nome_celula_c78.png`: recorte **real** gravado pela parada de `rn-200c5277` (14/12/2026
  ~15:50 UTC, `financeiro_busca`, `nome_nao_exato`), captura 78, canvas 1919x838: x 1447–1917, y 110–834
  (do início da coluna Nome menos 8 px ao fim do painel), só o DevTools. Uma linha `consultaTesouraria.jsf`
  200 xhr, iniciador `jquery.js.jsf`. A página do SIAA à esquerda não foi gravada; os testes a recompõem
  com `rede_financeiro_com_rede_do_academico.png`. Base de `test_rede_nome_celula.py`.
- `rede_financeiro_tipo_c75_20261216.png`, `rede_financeiro_ok_c19_20261210.png`,
  `rede_academico_tipo_c40_20261215.png`: recortes **reais** gravados pelo executor
  (`recorte_da_lista`, da coluna Nome até o fim do painel, canvas 1919x838; c75 da `rn-2ff2cbf4`,
  16/12 15:53 UTC; c19 de 10/12; c40 da `rn-fde25f7e`, 15/12 20:20 UTC). Só a lista da Rede (nome,
  status, tipo, iniciador, tamanho, hora), sem cabeçalhos de requisição nem dados de aluno. No painel
  inteiro o OCR não lê o rótulo "Iniciador" e a coluna Tipo vai até "Hora" (``tipo_nao_xhr``);
  usados por `test_rede_colunas_divisores.py` (colunas pelos divisores da tabela).
- Seleção de texto na lista (18/12/2026, `rn-5b4d0346`). Recortes x 1447–1918, y 60–833 da captura
  1919x838 (só o DevTools, com a barra de abas). Capturas da tela do executor antes e depois do clique
  autorizado numa área branca da lista.
  - `rede_academico_selecao_rn_5b4d0346.png`: as duas linhas do Buscar (200, xhr) com o texto do painel
    inteiro selecionado, até o rodapé. A leitura dá `nome_nao_exato`.
  - `rede_academico_desselecionada_rn_5b4d0346.png`: os mesmos pixels sem a seleção. A leitura dá `ok`.
