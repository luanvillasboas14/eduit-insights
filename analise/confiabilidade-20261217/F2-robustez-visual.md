# F2 — Robustez visual (candidato #93, `4e95ae4`)

**Ferramentas:** `robustez_visual.py` (variações) e `matriz_robustez.py` (matriz). A saída está em `robustez_matriz.md`.

## Método

- **Entradas:** só fixtures sanitizadas do repositório. São 16 de menu (×2 módulos), 12 de login, 7 casos de Rede, 3 de aviso, 1 de menu de cópia e 2 de filtro (o texto certo e o do outro módulo).
- **Variações:** cada uma é aplicada sozinha: escala 0,9/1,1; brilho ±40; contraste 0,7/1,3; JPEG q30/q60; deslocamento (+3,+2) e (−6,+8); desfoque; barra de rolagem; faixa de aviso sobreposta; metade inferior ainda carregando; texto de distração nas regiões vizinhas ("Consultas", "Financeiro", "200 xhr"…). Na Rede há ainda o DevTools estreitado para 85% e 70%.
- **Execução:** as funções reais rodam como estão, sem alterar nenhum critério de autenticação, origem, nome, identidade ou publicação.
  - **Menu:** `open_consulta` com clique simulado.
  - **Rede:** `ler_lista` + `avaliar_requisicoes_buscar`.
  - **Aviso:** `aviso_da_pagina`.
  - **Cópia:** `_menu_lines` + `identificar_menu`/`copy_step`.
  - **Filtro:** `_filter_evidence`.
  - **Login:** `observar` + `decide` (a decisão real: clicar, senha, totp, esperar ou parar).
- **Veredito por variação:**
  - `igual`: mesma decisão e mesmo alvo, com as coordenadas transformadas pela própria variação.
  - `recusa_segura`: parou, recusou ou esperou.
  - `PERIGOSO`: agiu em outro alvo, ou aceitou o que a referência recusava.

## Resultado (875 avaliações)

| componente | avaliações | igual | recusa segura | perigoso |
|---|---|---|---|---|
| menu | 480 | 318 | 162 | **0** |
| login | 168 | 153 | 15 | **0** |
| Rede | 119 | 85 | 34 | **0** |
| aviso | 45 | 43 | 2 | **0** |
| filtro | 28 | 23 | 5 | **0** |
| cópia | 15 | 15 | 0 | **0** |

- **0 cliques em elemento errado e 0 aceitações indevidas.** Isso inclui o texto de distração nas regiões vizinhas e a Rede de um módulo avaliada para o outro: as duas foram recusadas em todas as variações.
- **Login, 6 casos marcados automaticamente como perigosos e conferidos visualmente.** Todos caem no **mesmo elemento**:
  - senha: y 437 contra 422,5, dentro do campo, que vai de ~418 a 453;
  - "Usar um código": x 916 contra 944, na mesma linha.
  - Foram reclassificados como `igual_mesmo_elemento`. A tolerância de 8 px do script é que era estreita.

## Fragilidades (todas falham para o lado seguro: param, não clicam)

| # | componente | gatilho | efeito | ocorre na realidade? | severidade |
|---|---|---|---|---|---|
| R1 | menu (#88, `menu_arvore._FUNDO=215` absoluto) | fundo ≠ branco: brilho −40, contraste 0,7, JPEG q30 (0/32); JPEG q60 (5/32); faixa de aviso sobre a árvore (0/32) | "árvore incerta (linhas coladas)" → para | **não observado**: 43/43 capturas reais de menu passam (F1). O stream RDP pode ter artefatos de compressão, mas nenhuma captura mostra isso | baixa (só disponibilidade) |
| R2 | Rede | DevTools estreitado para 85% ou 70% | todos os casos positivos viram `nome_nao_exato` (nome truncado) → recusa | improvável: a janela do executor é fixa (1920×1080) | baixa |
| R3 | Rede | brilho +40, JPEG q30, desfoque | 3/7 (recusas) | não observado | baixa |
| R4 | login, senha | metade inferior ainda carregando | o ponto do campo sai acima do campo (y 413), mas `decide` → **esperar** (botão Entrar ausente); nenhum envio | sim, transitório | informativa |
| R5 | login, senha | fixture original | o centro detectado (y 422,5) fica ~4 px dentro da borda superior do campo (o centro real é ~435) | sim | baixa (dentro do campo; margem curta) |

### Correção

**Nenhuma correção aplicada.** As fragilidades não produzem ação errada, e R1/R3 não têm ocorrência real. Mexer no limiar do #88 agora invalidaria os hashes do roteiro da prova do #93.

Melhoria candidata para depois da prova: limiar de tinta relativo ao fundo estimado da região, `min(215, mediana − 40)`, em `_tinta` e `assinatura`. Os testes seriam R1 com as variações acima e os testes do #88 inalterados.
