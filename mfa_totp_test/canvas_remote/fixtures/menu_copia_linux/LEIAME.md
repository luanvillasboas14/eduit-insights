# Fixture do menu de contexto da requisição (canvas Linux)

`menu_requisicao.png`: recorte **real** (captura de 14/11/2026, canvas 1919x838,
região x 1344-1919, y 280-780) do menu aberto pelo clique direito na linha
`consultaAcademico.jsf` da Rede do Edge remoto. Só itens de menu e duas linhas
da lista (nome truncado, tamanho, hora). Sem cabeçalhos HTTP, cookies, cURL nem
usuário.

Com o OCR padrão (idioma `eng`) o item "Cópia" é lido como `cepia`; foi o que
parou a coleta de 14/11 com "clique no cabecalho nome". Não há captura real do
menu do **cabeçalho** da lista: os testes desse caso usam linhas OCR sintéticas
(declaradas como tal nos testes), com os rótulos reais das colunas.
