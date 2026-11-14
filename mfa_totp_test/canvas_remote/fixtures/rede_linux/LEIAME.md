# Fixtures da lista da Rede (canvas Linux)

Recortes **reais** (captura de 14/11/2026, canvas 1919x838, região x 1344-1919,
y 300-380) da lista da Rede do Edge remoto, só com Nome, Status, Tipo,
Iniciador, Tamanho e Hora. Sem cabeçalhos HTTP, cookies, cURL nem usuário.

- `rede_lista_selecionada.png`: estado em que a coleta de 14/11 falhou
  ("requisicao 200 ausente"): o texto das linhas está selecionado (branco sobre
  azul) e o OCR não lê nome nem status.
- `rede_lista_normal.png`: o mesmo estado depois de **um** clique numa área
  vazia da lista (sem fechar a Rede, sem mudar o filtro, sem nova busca).
