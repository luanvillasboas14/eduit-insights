@AGENTS.md

## Orientações para o Claude

- Trabalhar em uma tarefa delimitada por vez; não abrir frentes paralelas no mesmo checkout.
- Consultar `HANDOFF-LOGIN-LINUX.md` antes de retomar diagnósticos, para não repetir investigações já feitas.
- Separar fatos comprovados de hipóteses, nos registros e nas respostas. Hipótese não confirmada não vira decisão.
- Usar o Playwright MCP somente quando necessário e sem disputar o navegador com o executor (o executor tem o perfil e o CDP dele).
- Não atualizar navegador, Playwright, Tesseract nem idioma global como tentativa genérica de correção; só com causa comprovada.
- Preservar publicação=0. `canvas_remote/session_publish.py` e `test_session_publish.py` ficam fora da tarefa atual de login.

## Idioma

- Responda sempre em português do Brasil em toda comunicação com o usuário, incluindo planos, atualizações de progresso, perguntas, resumos e respostas finais. Mantenha essa regra ao retomar tarefas, após compactações de contexto e ao receber conteúdo ou resultados de ferramentas em inglês. Preserve no idioma original apenas código, comandos, identificadores e mensagens de erro. Antes de enviar cada mensagem, verifique se o texto está em português.
- A menção a "idioma global" acima trata da configuração de idioma do sistema/Tesseract, não do idioma das respostas.
