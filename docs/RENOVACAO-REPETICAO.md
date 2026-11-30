# Renovação: contrato novo e política de repetição (PR 1)

## Estado

- **Contrato:** ativo ao implantar a API. As classes novas de erro e o campo `evidencia` passam a
  ser aceitos; com o executor atual nada muda.
- **Política de repetição:** **desligada por padrão**. Liga só com `SIAA_RENOVACAO_REPETICAO=1`
  na session-api, e **por último** (ver a ordem abaixo).
- **503 isolado (keepalive):** ativo ao implantar.

## Contrato (`POST /renovacao/executor/<id>/concluir`)

Classes novas em `erro`: `tela_desconhecida`, `desafio_expirado`, `transacao_invalida`,
`credencial_rejeitada`, `conta_bloqueada`, `codigo_rejeitado`, `solicitacao_negada`.

Campo opcional `evidencia`:

| Campo | Valores | Ausente |
|---|---|---|
| `credencial_na_etapa` | `nao`, `sim`, `desconhecido` | `desconhecido` |
| `etapa` | `login_local`, `login_remoto`, `desconhecida` | `desconhecida` |
| `relogio_verificado` | booleano | não comprovado |
| `codigo_novo` | booleano | não comprovado |

`prazo_excedido` (timeout) já fazia parte do contrato e continua aceito.

A API anterior a este PR recusa o campo `evidencia` com **400 `evidencia: campo nao permitido`**;
é essa resposta exata que o executor (PR 2) trata como incompatibilidade de contrato.

Com a política desligada, as classes novas bloqueiam como hoje: `credencial_rejeitada`,
`conta_bloqueada`, `codigo_rejeitado` e `solicitacao_negada` pedem intervenção humana; as demais,
revisão e liberação. Erros antigos e genéricos (`login_falhou`, `desconhecido`,
`saida_inesperada`…) **nunca** viram transitórios.

## Política (só com `SIAA_RENOVACAO_REPETICAO=1`)

- **Orçamento:** até **3 execuções automáticas por episódio**. O episódio é o contexto de login
  compartilhado: Acadêmico e Financeiro entram na mesma execução e contam uma vez. Módulo que
  entra depois no episódio não cria orçamento novo. Execução manual não consome o orçamento.
- **Esperas:** toda execução automática seguinte do episódio (repetição ou reexpiração) espera
  5 min depois do fim da 1ª e 15 min depois do fim da 2ª. Antes de executar, exige uma sonda de
  sessão expirada **posterior** à hora prevista (conferência).
- **Elegíveis** (todas exigem `evidencia.credencial_na_etapa == "nao"` **e** `evidencia.etapa` em
  `login_local`/`login_remoto`; sem etapa ou com etapa desconhecida, nada repete): `tela_desconhecida`,
  `desafio_expirado`, `transacao_invalida`, `canvas_indisponivel`, `navegador_falhou`. Se houve
  envio de credencial, ou se isso é desconhecido, bloqueia para análise.
- **Coleta 302 depois de login ok:** no máximo **1** repetição, dentro do teto geral.
- **TOTP (`codigo_rejeitado`):** limite de 1, mas **desativado** (`TOTP_REPETICAO_HABILITADA =
  False`) até existir verificação confiável do relógio e de código novo.
- **Nunca repetem:** recusa explícita (senha, código, solicitação negada), conta bloqueada, conta
  divergente, MFA herdado/ambíguo, política inesperada, resultado incerto, interrupção e erros
  genéricos.
- **Orçamento esgotado:** bloqueio `orcamento_esgotado` → revisão e liberação.
- **Só os pendentes:** uma execução pede apenas os módulos não resolvidos com evidência válida e
  fresca de expiração. Módulo publicado e validado fica resolvido e não sofre coleta nem login,
  a menos que uma sonda **posterior à resolução**, na versão publicada do cookie, mostre que ele
  expirou de novo (reexpiração real). Com a sonda 200, ele nunca entra.
- **Reexpiração dentro do episódio:** usa o saldo restante (sem orçamento novo) e respeita a
  espera. Depois de recuperação confirmada e episódio encerrado, uma nova expiração abre outro
  episódio.
- **Publicação incerta:** nunca repete por falta de uma linha de log. Reconcilia com a versão
  persistida e sonda autenticada: duas sondas 200 de ciclos distintos na mesma versão gravada
  resolvem o módulo.
- **Recuperação sem execução (mesmo hash ou não):** um 200 autenticado suspende a renovação do
  módulo (`confirmando_recuperacao`); só uma segunda sonda autenticada, de ciclo posterior e na
  mesma versão, fecha. Uma expiração no meio desfaz a suspensão. Hash novo indica troca de sessão,
  mas não é exigido.
- **Linhagem com rotação (30/11/2026):** o keepalive grava, para cada sonda, a versão que ela testou
  (`hash_versao`, a mesma leitura usada no CAS) e a versão que gravou depois da rotação dos cookies
  (`hash_persistido`, devolvido pelo commit CAS, sob a trava do módulo). A sonda só vale se a versão
  gravada ainda for a atual; a segunda confirma só se testou exatamente a versão gravada pela
  primeira. Publicação concorrente ou qualquer outra escrita quebra a cadeia (recomeça na sonda
  seguinte); a mesma sonda vista de novo não conta. Sem `hash_persistido` (keepalive anterior), vale
  a regra antiga (testada == atual), que só se cumpre sem rotação. Antes disso, com o TS01
  rotacionando a cada 200, nenhum episódio fechava por reconciliação.
- **Liberar:** autorização auditada de orçamento novo (`orcamento.liberacoes`: quando, versão,
  módulos, execuções antes, última falha). Não marca a sessão como recuperada; só evidência
  validada encerra a indisponibilidade.
- **Persistência:** orçamento, espera e contadores ficam no episódio gravado. Reinício, ping ou
  virada do dia não reiniciam nada; agenda fechada e suspensão só adiam. A trava global e a
  atribuição atômica do `sondar` continuam valendo.

### Visível no status (antes de ativar)

`GET /renovacao/status` → `episodio.repeticao`: `politica_ativa`, `limite`, `execucoes`, `saldo`,
`proxima_tentativa_em`, `aguardando_repeticao`, `confirmando_recuperacao`,
`intervencao_necessaria`, `ultima_falha`, `liberacoes`. Com a política ligada e um módulo
aguardando, o status é `monitorando/aguardando_repeticao`; um módulo bloqueado ao lado aparece
em `intervencao_necessaria`. O painel e os alertas ainda precisam exibir isso (PR 4).

## Indisponibilidade por módulo (keepalive)

- **Falha HTTP (ex.: 503) de um módulo:** só esse módulo ganha espaçamento próprio (5, 15, 30 e
  60 min, em `indisponibilidade_modulos.json`); enquanto espera, ele nem sonda. O módulo saudável
  segue o ritmo normal. Um 200 antigo de outro módulo não é usado como prova de nada.
- **Falha compartilhada:** se outro módulo automático também está falhando (sem sucesso depois),
  abre a pausa global de sempre (5, 15, 30 e 45 min) e os espaçamentos por módulo são limpos.
- **Falha de rede** (sem resposta HTTP): pausa global, como antes.
- **Resposta útil** (200 ou sessão expirada): limpa o espaçamento do módulo.
- Indisponibilidade **nunca** é evidência de sessão expirada: não abre episódio nem login.

## Testes

- **Comportamento antigo:** os testes existentes fixam a política **desligada** (`_Base.POLITICA
  = False`, independente do ambiente). Com o ambiente sem a variável: 430 testes, todos
  aprovados (mesmo total da base).
- **Política nova:** `test_renovacao_politica_cenarios` roda **todos** os cenários antigos de
  novo com a política ligada. Os 6 que divergem de propósito são substituídos por versões com a
  expectativa nova (episódio só fecha com confirmação; reexpiração usa o saldo; liberar com o
  reexpirado), e os 4 que só passavam por causa da espera ganham continuação depois dela.
  `test_renovacao_repeticao` cobre contrato, orçamento, espera, conferência, coleta 302, TOTP,
  parcial só com pendentes, reinício, agenda e virada do dia, concorrência, publicação incerta,
  recuperação com mesmo hash, liberar, desligar depois de ligar, rebaixamento, resumo no status e
  o 503 por módulo. Com `SIAA_RENOVACAO_REPETICAO=1`: 132 testes, todos aprovados.

## Recuperação de estado e volta ao binário anterior

- **Desligar a política** (remover a variável): a próxima transação já não repete. O estado
  continua legível por esta versão; módulos marcados para repetir ficam como
  `tentativa_consumida` → renovação manual.
- **Voltar à versão anterior da API:** a versão anterior recusa (arquivo ilegível, falha fechada)
  um estado com classe nova em `execucao_atual`/`ultima_execucao` ou com bloqueio
  `orcamento_esgotado`. Antes de trocar a imagem, **com esta versão ainda no ar**:
  1. suspender a renovação e conferir que não há execução ativa;
  2. `python -m src.renovacao_rebaixar` (simula e lista as mudanças);
  3. `python -m src.renovacao_rebaixar --aplicar`: troca a classe nova pela equivalente antiga
     (a original fica em `erro_detalhado`) e `orcamento_esgotado` por `falha_login` ou
     `falha_execucao` (continua bloqueado). Guarda uma cópia do arquivo atual ao lado
     (`renovacao_estado.json.antes-rebaixar-<UTC>`); idempotente; recusa com execução ativa;
  4. trocar a imagem.
- **Nunca** restaurar um backup antigo do estado: ele perderia execuções e publicações
  posteriores. O histórico `renovacao_execucoes.jsonl` (só acréscimo) não é reescrito; a versão
  anterior apenas ignora as linhas com classes novas.
- Verificado com o validador real da versão anterior (`main f75da78`): estado com classe nova e
  estado com `orcamento_esgotado` passam de **ilegível** para **legível** depois do rebaixamento.

## Ordem de implantação e ativação

1. **API (este PR), política desligada.** Conferir status, agenda, suspensão e um `concluir` do
   executor atual aceito. Efeito imediato: só o espaçamento por módulo do 503.
2. **Executor (PR 2):** classificação fina e `evidencia.credencial_na_etapa`. Só depois da API (a
   API antiga recusa as classes novas com 400).
3. **Keepalive (PR 3):** espaçamento de pings por módulo expirado/bloqueado.
4. **Painel e alertas (PR 4):** próxima tentativa, saldo, aguardando confirmação e intervenção
   necessária, sem avisos repetidos.
5. **Observação** com a política ainda desligada: classificação e evidência conferidas contra as
   capturas preservadas das falhas reais.
6. **Ativação, por último:** `SIAA_RENOVACAO_REPETICAO=1` na session-api, com autorização
   própria. Desativação: remover a variável.
