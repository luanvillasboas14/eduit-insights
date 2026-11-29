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
