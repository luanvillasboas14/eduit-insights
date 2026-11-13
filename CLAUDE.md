@AGENTS.md

## Orientações para o Claude

- Trabalhar em uma tarefa delimitada por vez; não abrir frentes paralelas no mesmo checkout.
- Consultar `HANDOFF-LOGIN-LINUX.md` antes de retomar diagnósticos, para não repetir investigações já feitas.
- Separar fatos comprovados de hipóteses, nos registros e nas respostas. Hipótese não confirmada não vira decisão.
- Usar o Playwright MCP somente quando necessário e sem disputar o navegador com o executor (o executor tem o perfil e o CDP dele).
- Não atualizar navegador, Playwright, Tesseract nem idioma global como tentativa genérica de correção; só com causa comprovada.
- Preservar publicação=0. `canvas_remote/session_publish.py` e `test_session_publish.py` ficam fora da tarefa atual de login.
