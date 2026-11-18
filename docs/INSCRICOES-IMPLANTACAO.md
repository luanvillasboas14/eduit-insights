# Consulta de inscrições — implantação mínima e validação

Módulo `inscricoes` (sessão manual por cURL + ping JSF). Contrato: `docs/CONTRATO-CONEXAO-SIAA.md`,
seção "Módulo manual `inscricoes`". Nada aqui faz login, coleta ou publicação automática.

## Regras da validação

- O cURL é colado **somente** no card "Consulta de inscrições" da página "Atualizar sessão SIAA" do
  painel (rota protegida, só admin). Nunca em chat, terminal, ticket, log ou na página da session-api.
- O cURL carrega cookies de sessão e a busca original (CPF). O sistema só aproveita os cookies; mesmo
  assim, quem copia deve fechar a aba do DevTools depois e não salvar o texto em arquivo.
- Não repetir "Salvar" em caso de resposta incerta: primeiro olhar a Conexão SIAA.

## Ordem de implantação

1. **Backup das imagens** (no servidor): marcar as imagens atuais da session-api, do keepalive e da
   insights-api com `:pre-inscricoes`.
2. **API**: merge do PR do `eduit-insights` em `main` e Deploy do Compose `eduit_insights` no
   EasyPanel (recria session-api, keepalive e insights-api; sem auto-deploy).
   Conferir:
   - contêineres novos com o código do merge; `/health` 200;
   - `GET /conexao/status`: `modulos.inscricoes.estado = "nao_configurada"`; acadêmico e financeiro
     com os mesmos estados de antes; agenda (seg–sáb 07:30–23:51 America/Sao_Paulo, aleatório
     5–8 min) e pausa inalteradas;
   - `GET /renovacao/status`: igual ao de antes (inscrições não aparece);
   - log do keepalive: nenhuma linha `inscricoes` (o módulo não configurado não é sondado);
   - `/availability` igual ao de antes.
3. **Painel**: merge do PR do `dcz-crm-sync` em `master` (o GitHub Actions implanta). Conferir que
   "Atualizar sessão SIAA" mostra o terceiro card e que "Conexão SIAA" mostra Inscrições
   "Não configurada", sem aviso de renovação.

## Validação com o cURL (uma vez, por pessoa autorizada)

1. No SIAA (sessão já logada), abrir a Consulta de inscrições, fazer uma consulta qualquer, abrir o
   DevTools → Network → requisição `wsvcon01.jsf` → Copy → **Copy as cURL (bash)**.
2. Colar no card "Consulta de inscrições" e clicar **Testar** (não grava nada).
   - Esperado: `VIVO` e "formulário `<id>`". Registrar o id mostrado (o exemplo indica
     `formParametros`).
   - `INCONCLUSIVO` com "formulário não identificado": **parar**; registrar os ids listados e o motivo
     (`formulario_ausente`/`formulario_ambiguo`) para ajustar `session_jsf.FORMULARIOS`.
   - `EXPIRADA`: copiar um cURL novo (sessão do navegador já caiu) e testar de novo.
   - Destino recusado: o cURL não é da página `/siaa_vestibular/secure/ves/wsvcon01/wsvcon01.jsf`.
3. Clicar **Salvar** uma vez. Esperado: `SALVO` e "confirmada pelo SIAA"; o campo é limpo.
4. Em "Conexão SIAA": Inscrições passa a "Válida" no próximo ciclo (até 8 min); o histórico filtrado
   por Inscrições mostra `get_inicial`/`visao_aberta` e depois `ping`/`ping_ok` no modo Ping JSF.
   Acadêmico e financeiro seguem iguais; renovação automática sem episódio novo.
5. Quando a sessão expirar, o card mostra "Atualização manual necessária"; a renovação automática não
   é acionada por isso. Repetir os passos 1–3.

## Reverter

- Desligar só o módulo: apagar `cookies/inscricoes.txt` (e `.inscricoes.*` do mesmo diretório) no
  volume `banco_eduit_insights_cookies`; o keepalive para de sondar e o status volta a "Não configurada".
- Reverter o código: voltar as imagens `:pre-inscricoes` e o commit anterior do painel.
