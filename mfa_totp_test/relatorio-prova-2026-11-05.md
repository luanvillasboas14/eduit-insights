# Provas de 2026-11-05

Revisão de partida: `118b1fb6ec1548a9763c6a8553b5db04c0a612c2`.
Branch `teste/mfa-totp`. Publicação `0` nas duas. Disponibilidade não verificada nas duas.
A recuperação por divergência na espera não foi exercitada em nenhuma.
Código de saída 0 nas duas. Sem push e sem deploy.

## Prova de 210,2 s

- Início do processo: 12:36:35.
- Primeira ação: 12:36:45, conta no login local.
- Login concluído, SIAA autenticado: 12:38:05.
- Coleta concluída: 12:40:06.
- Duração registrada pelo executor: 210,2 s.

O SSO não dispensou o login. No local: conta, senha já preenchida, método alternativo, método de código e um TOTP. No recurso: Conectar, Entrar, Office 365, escolha de conta, “Usar minha senha”, senha já preenchida, método de código e um TOTP. As etapas remotas `use_sua_senha` e método alternativo não foram alcançadas.

Depois do clique na conta houve uma releitura, ainda em escolha de conta, com igualdade exata. A tela avançou para a forma de entrar.

- Acadêmico: cookie sim, HTTP 200, sessão viva. Consulta encontrada e carregada, HTTP 200, sem página de login, 4 iframes.
- Financeiro: cookie sim, HTTP 200, sessão viva. Consulta HTTP 200, sem página de login, 0 vencidos, 0 a vencer, 30 pagos.

## Prova de 187 s

Mesma revisão e o mesmo código. Início 13:09:53. Primeira ação 13:10:02, conta no login local. Login concluído 13:11:09. Coleta concluída 13:13:01. Duração registrada pelo executor: 187,0 s.

O SSO também não dispensou etapas. O caminho local e o remoto repetiram as mesmas etapas exercitadas e as mesmas duas não alcançadas. A releitura após a conta continuou exata e a tela avançou para a forma de entrar.

- Acadêmico: cookie sim, HTTP 200, sessão viva. Consulta encontrada e carregada, HTTP 200, sem página de login, 4 iframes.
- Financeiro: cookie sim, HTTP 200, sessão viva. Consulta HTTP 200, sem página de login, 0 vencidos, 0 a vencer, 30 pagos.
