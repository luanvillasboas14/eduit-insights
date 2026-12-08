# Fixtures da abertura do formulário (canvas Linux)

Capturas reais da renovação automática `rn-643e1b9e` (02/12/2026, só Acadêmico). Usadas por
`test_formulario_academico_lento.py`.

- `recusa_academico_aba_inscricoes.png`: **captura real**, o recorte que a própria recusa gravou
  em `diagnostics/paradas` às 17:15:54 UTC. Faixa das abas, x 14–78 % e y 16–36 % da captura de
  1919×838. A barra do usuário já veio coberta pela sanitização da recusa. Mostra "Início" e a
  aba "Consulta De Candidatos Por Cpf" deixada pela renovação anterior, sem a aba do Acadêmico.
  O OCR reproduz os fatos do log: `formulario=nao aba=inscricoes destaque=ausente`.
- `academico_aberta_depois_da_recusa.png`: **captura real** do canvas (1919×838), lida pelo CDP
  cerca de 35 min depois, sem nenhum clique. A aba "Consulta Acadêmica" está aberta e ativa, e o
  formulário está pronto e vazio, sem dado de aluno. O login do usuário foi coberto, e o OCR
  confirmou que não restou "sair" nem o login.
- `botao_limpar_formulario.png`: recorte **real** (07/12/2026 17:12 UTC, leitura sem clique, com a
  `prova.lock` segura) só do botão "Limpar" do formulário da Consulta Acadêmica com aluno carregado
  (87×30, origem x 855, y 250 da captura de 1919×838). O seletor à esquerda, com dados do aluno,
  ficou fora. Base de `test_formulario_carregado.py`, colado no lugar do "Buscar" de
  `academico_aberta_depois_da_recusa.png`.
