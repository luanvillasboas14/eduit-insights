# Repetição da coleta sem login (R4) — protótipo, desligado

**Estado:** código e testes offline. Nunca rodou em produção. Liga só com `SIAA_RENOVACAO_SEM_LOGIN=1`
**e** `SIAA_RENOVACAO_REPETICAO=1`. Código: `src/renovacao_sem_login.py`; testes:
`tests/test_renovacao_sem_login.py`. Lado do executor: branch `feat/recuperacao-tecnica`
(`canvas_remote/sem_login.py`, `SIAA_COLETA_SEM_LOGIN=1`).

## Para que serve

Uma falha de leitura de tela hoje bloqueia o módulo até alguém liberar. Com a opção ligada, a API pode
pedir até 2 novas execuções **só da coleta**, no portal que já está autenticado. O login nunca é refeito.

## Contrato (campos opcionais e só de lista fechada)

| Rota | Campo | Quem envia | Regra |
|---|---|---|---|
| `POST /renovacao/executor/sondar` | `capacidades: ["coleta_sem_login_v1"]` | executor | só com a opção ligada no executor |
| resposta de `sondar` | `sem_autenticacao: true` (com `modulos`) | API | só para quem anunciou nesta sondagem |
| `POST /renovacao/executor/<id>/concluir` | `evidencia.falha_coleta` | executor | `modulo`, `etapa`, `classe`, `motivo`, `portal_autenticado` |

Classes: `leitura_rede` e `leitura_menu` podem repetir. `carregamento`, `navegacao`, `modulo_indisponivel`,
`indisponivel_siaa`, `sessao_expirada`, `exige_login` e `desconhecida` só informam a causa.

## Quando a API pede uma repetição (todas as condições)

1. Execução automática, `coleta_falhou`, login confirmado e `portal_autenticado=true`.
2. Classe visual. Sem HTTP da coleta, sem publicação incerta e sem interrupção.
3. Orçamento do episódio: 3 execuções, esperas de 5 e 15 min (os limites que já existem).
4. No máximo 2 repetições sem login; a mesma falha (módulo, etapa, motivo) duas vezes encerra.
5. Sonda do keepalive posterior à espera ainda mostra o módulo expirado.

`coleta_falhou` sem `falha_coleta` continua não repetível. Nenhum limite de autenticação muda.

## Por que é seguro voltar atrás ou misturar versões

- O módulo **continua bloqueado** como hoje; a permissão fica em `episodio.sem_login`. API anterior
  ignora essa chave e vê o bloqueio comum.
- Executor antigo não anuncia a capacidade: nunca recebe `sem_autenticacao`, nem em reentrega.
- API antiga recusa `capacidades` e `falha_coleta` com 400: o executor novo reenvia sem o campo.
- Credencial relatada numa execução sem login vira `incerta` e exige revisão.

## Ordem

API com a opção desligada → executor com a opção desligada → medir → ligar no executor → ligar na API.
A configuração só vale depois do próximo redeploy autorizado de cada serviço.
