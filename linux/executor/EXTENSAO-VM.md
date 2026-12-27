# Extensão condicional F (desligada por padrão)

Proposta F, fase 2. Fica sobre os prazos C (`PRAZOS-C.md`) e a leitura de fase do #118
(`canvas_remote/reconexao.py`).

## Regra

- **Quando estende:** até **240 s** a mais, só com evidência **positiva** de inicialização da VM.
  - A evidência é o texto visível da fase `inicializando_vm`, lido por `reconexao.ler` (DOM, sem
    OCR), na etapa do recurso.
  - A extensão vale só **antes da credencial do recurso**: a primeira "senha do recurso" ou
    "Entrar no recurso" a encerra de vez.
- **O que não estende:**
  - tela desconhecida, canvas preto ou oculto sem a fase;
  - "conectando", "abrindo porta";
  - falha de autenticação ou ausência de progresso.
- **Contagem:** só leituras contínuas (intervalo de até 5 s), em degraus de 10 s.

## Sincronização (três lados, total absoluto)

| Lado | Faz | Opção |
|---|---|---|
| API | Execução nova grava `_extensao_max_s=240` e `_extensao_s=0`. Devolve `extensao_max_s` no `renovar`. No `progresso`, aceita `extensao_s` (total absoluto) só nas execuções que tiveram a oferta. Guarda `max(anterior, min(novo, teto))` e não aceita aumento depois de `autenticado`. Expira em `início + prazo + extensão + 120`. | `SIAA_RENOVACAO_EXTENSAO_VM=1` (session-api) |
| Renovador | Só com a opção ligada **e** a oferta na atribuição. Passa à prova o máximo e o caminho de um arquivo desta execução. Lê `observado extensao vm total=Ns`, pede o total no `progresso` e o reenvia nos heartbeats. Ignora pedidos depois da credencial do recurso. Grava no arquivo o total que a API **confirmou**. O prazo duro cresce só pelo confirmado. | `SIAA_RENOVACAO_EXTENSAO_VM=1` (executor) |
| Prova | Estende os prazos do recurso, do login e o global só pelo **efetivo**: `min(comprovado aqui, confirmado no arquivo)`. | só pelo ambiente que o renovador passa |

## Garantias

- **Sem extensão duplicada.** Os valores são totais absolutos e só crescem. Repetição, reentrega,
  mensagem atrasada ou fora de ordem não somam nada. A prova estende cada prazo pelo ganho desde a
  última leitura, nunca pelo total de novo.
- **Perda de comunicação.** Sem confirmação, nada se estende. A prova para no prazo normal (C ou A),
  antes de ir a credenciais com um tempo que o renovador cortaria.
- **Reinício do executor.** A execução vira `interrompida/reinicio_executor`, como hoje. O arquivo
  tem o id da execução no nome e não serve a outra execução.
- **Versões misturadas:**
  - API sem F: não há oferta, então nada se estende e `extensao_s` nunca é enviado.
  - Executor sem F: a oferta é ignorada e a API fica em 0 (prazo C ou A).
  - API F com a opção desligada no meio: a execução em andamento mantém a oferta. Execução sem
    oferta recebe 400 em `extensao_s`, como antes.
- **Ordem dos prazos com 240 s confirmados:** prova até 900 s, renovador 960 s e API 1020 s, sempre
  com folga de 60 s em cada degrau.
- **Não mudam:** credenciais, MFA, tentativas, esperas, agenda, pings, lease, heartbeat, limites de
  tela desconhecida e de canvas, e o limite de uma reconexão.

## Ordem segura

1. Implantar o #118 com as opções desligadas.
2. Implantar os prazos C: primeiro a API, depois o executor.
3. Implantar a F: API e executor, com as opções desligadas.
4. Ligar a C: API e depois o executor. Observar.
5. Ligar a F: API e depois o executor.

**Rollback:** desligar o executor e depois a API. Para reverter imagens, esperar não haver execução
em andamento.
