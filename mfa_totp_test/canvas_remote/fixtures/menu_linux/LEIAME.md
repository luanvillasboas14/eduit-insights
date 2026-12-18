# Fixtures do menu (canvas Linux)

Recortes sanitizados do menu do SIAA no canvas do executor Linux (região
x 0–422 da captura de 1919×838). Não há dados pessoais nos recortes.

- `menu_consultas_expandido.png`: **captura real** posterior ao clique, com
  "Consultas" expandido e selecionado. O OCR lê o rótulo selecionado como
  "consuttas"; serve para o filho e para o caso de "Consultas" ilegível.
- `menu_consultas_recolhido.png`: **imagem composta, não é uma captura única**.
  A captura integral do estado anterior ao clique foi descartada por conter o
  usuário logado; sobrou só um recorte do menu (x 0–330). A fixture combina
  esse recorte (estado real, antes do clique) com a faixa x 330–422 da
  captura posterior (texto do painel central, que não depende da árvore do
  menu). O OCR reproduz a linha fundida "Consultas 1. Jurid" observada na
  falha.
- `menu_consultas_selecionado_recolhido.png`: **captura real** (diagnóstico do
  executor, parada de 21/11/2026 22:22 UTC, `menu-captura-8-item-de-consulta-ausente.png`).
  "Consultas" selecionado e recolhido; o psm 6 lê "Consuttas)" e a faixa azul lê
  "Consultas". Recorte do menu (sem a barra do usuário). Reproduz a parada sem nenhum
  clique no código anterior a 22/11/2026.
- `menu_filho_destacado_composto.png`: **imagem composta, não é uma captura única**.
  Base: `menu_consultas_expandido.png` (real); "Consulta Acadêmica" recebeu a faixa azul
  de item selecionado (cor medida na própria captura) e a linha de "Consultas" foi tomada
  de `menu_consultas_recolhido.png` (sem destaque). Serve ao caso "árvore expandida com
  o filho destacado".
- `menu_financeiro_selecionado_ocr_falso.png`: **captura real** (diagnóstico do
  executor, parada de 26/11/2026 10:32 UTC, `menu-captura-35-item-de-consulta-ausente.png`,
  renovação `rn-1a5343b8`). "Financeiro" expandido e selecionado, "Consultas" recolhido.
  O psm 6 lê o rótulo selecionado como "OGD" (y 316) e a faixa azul lê "Financeiro"
  (y 315). No código de c1a0741 as duas linhas entravam no menu; "OGD", 1 px abaixo e
  com o mesmo recuo, fechava o grupo do Financeiro e "Consultas" ficava ausente.
- `menu_vestibular_selecionado.png` e `menu_vestibular_expandido_selecionado.png`: prova do #51 em
  29/11/2026 (Inscrições), "Vestibular" selecionado antes e depois do clique que expande o grupo.
  Recorte da caixa do menu (x 0–422, y 167–770), sem a barra do usuário.
- Árvore estrutural (16/12/2026, incidente `rn-f8180c08`). Capturas reais do executor Linux,
  recorte da caixa do menu (x 0–422, y 167–770), com a faixa x ≥ 322 (painel central) em branco,
  igual às observações iniciais que o executor já grava sanitizadas. Só rótulos do menu.
  - `menu_rn_f8180c08_financeiro_recolhido.png`: observação inicial do Financeiro na
    `rn-f8180c08`. Acadêmico aberto com "Consulta Acadêmica" selecionada; Financeiro recolhido.
  - `menu_rn_f8180c08_financeiro_aberto_consultas_recolhido.png`: captura 57, a parada
    "item de consulta ausente" da `rn-f8180c08`, depois do clique no cabeçalho. Financeiro
    aberto e selecionado, com o "Consultas" dele recolhido (y 432), e o "Consultas" do
    Acadêmico aberto (y 282). Na captura original o painel central fazia o psm 6 perder a linha
    y 432; com o painel apagado o psm 6 a lê, e a árvore estrutural a acha nos dois casos.
  - `menu_academico_recolhido_financeiro_aberto.png`: observação inicial do Acadêmico na prova
    do #72 (10/12/2026). Acadêmico recolhido; Financeiro aberto com "Consulta Alunos - Caf"
    selecionada.
  - `menu_ambos_abertos_filho_financeiro_selecionado.png`: observação inicial do Financeiro no
    incidente de 15/12/2026 20:16. Os dois grupos e os dois "Consultas" abertos.
  - `menu_ambos_recolhidos.png`: observação inicial do Acadêmico na `rn-f8180c08`. Só os cinco
    cabeçalhos.
  - `menu_consultas_selecionado_ilegivel.png`: captura 38 (parada "item de consulta ausente").
    "Consultas" do Acadêmico aberto e selecionado; o recorte da linha lê "eons alot" e a faixa
    azul exata lê "Consultas".
- Folha destacada (18/12/2026). Capturas reais, recorte x 0–422, y 167–770, faixa x ≥ 322 em branco.
  - `menu_filho_academico_destacado_rn_16fbe511.png`: captura 7, parada "item de consulta ausente" da
    manual `rn-16fbe511`. Portal reaproveitado da execução das 07:30, com "Consulta Acadêmica" ainda com o
    destaque de nó selecionado. A primeira variante lia "consulta"; a faixa azul invertida lê o nome inteiro.
  - `menu_filho_academico_destacado_tela_20261218.png`: o mesmo estado, da captura da tela do executor
    feita antes da intervenção autorizada (mesma geometria do canvas: viewport menos 41 px no topo).
