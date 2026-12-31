# Parecer: módulo complementar do SIAA

30/12/2026. Análise de código, sem acesso à produção e sem login. **Nada foi implementado.**
Avalia a proposta de contrato da frente complementar (versão 1, de 30/12) contra a API `main` 9e577a0, o executor cd510af e os PRs 106 e 136 a 140, todos em rascunho.
O que passa a valer entre as frentes está em [CONTRATO-ENTRE-FRENTES.md](CONTRATO-ENTRE-FRENTES.md), já na versão 3. Este parecer avaliou a versão 1.

## 1. Conclusão

**Compatível, com oito ajustes.** A ideia central está certa: aproveitar o portal já autenticado, nunca fazer login e ficar fora do episódio dos módulos essenciais. O código confirma os motivos para não repetir o caminho de Inscrições.

Três pontos precisam mudar antes de qualquer implementação:

1. **A sessão colada por uma pessoa pode ser um acesso concorrente na conta principal.** Isso já causou pedido de MFA. Vale para a contingência e para a primeira prova da frente.
2. **"Logo depois da renovação" não acontece com as regras propostas.** O episódio continua aberto até o keepalive confirmar a sessão.
3. **Uma negativa de acesso pode derrubar o portal inteiro**, e não só o módulo complementar.

**Ordem:** primeiro a prova do PR 137; depois o módulo complementar, desligado; o PR 140 continua em espera e não bloqueia esta frente.

## 2. Ajustes necessários

| # | A proposta diz | O que o código mostra | Ajuste |
|---|---|---|---|
| 1 | contingência e primeira prova com sessão colada pelo admin | o contrato não diz de qual login ela sai. Outro login na conta principal é acesso concorrente | só vale sessão tirada do **portal que o executor já mantém aberto**, com `prova.lock`. Nunca de um login novo na conta principal |
| 2 | roda depois do `concluir`, sem episódio aberto | depois do `concluir`, o episódio só fecha com sonda boa do keepalive: uma, ou **duas seguidas** com a repetição ligada (`_confirmar_recuperacoes`). A 5 a 8 min por ping, são cerca de 5 a 16 min | manter a regra e assumir a espera. É melhor: a sessão essencial já foi confirmada. Falta medir se o portal continua autenticado até lá |
| 3 | `sem_permissao` é um resultado como os outros | já foi visto: abrir módulo por endereço deu acesso negado e **derrubou a sessão** (AGENTS.md, 30/06) | entrar só pelo menu. Uma negativa suspende o módulo na primeira vez, sem segunda tentativa |
| 4 | `renovacao.json` "byte a byte igual" | cada `sondar` grava `executor.visto_em` e `trava_livre` nesse arquivo | exigir igualdade de tudo, **menos do bloco `executor`** |
| 5 | 120 s de prazo, com volta ao Início | uma coleta essencial levou 52 a 58 s na prova de referência; confirmar o portal pode levar até 60 s | 120 s no total, com 25 s guardados para a volta. Se não couber, falha com `prazo` |
| 6 | sem keepalive; `GET` informa a validade | sem ping, ninguém sabe se a sessão vale. Chamar de "válida" seria palpite | estado `publicada`, com a idade. O consumidor avisa quando ela expirar |
| 7 | segura a vez entre contas | a principal espera a vez com **preferência**, bloqueia a adicional e, aos 780 s, abre incidente crítico | o complementar tenta **uma vez, sem esperar**. Ocupada, desiste |
| 8 | não cita a prova do PR 137 | a prova para se houver renovação, mas **não enxerga** coleta complementar. E a pausa da fila não segura o executor | complementar desligado nos dias de prova |

## 3. Avaliação por tema

**Autenticação existente: reutilizável.** O PR 106 já traz o modo sem login: não abre navegador nem link, exige o portal em duas leituras seguidas e tem três travas contra envio de credencial. Nunca rodou no ambiente real. Portal autenticado também não garante módulo vivo: a frente contou 5 publicações em 19 execuções sem login.

**Cookies: isolamento possível nos arquivos, não no portal.** Arquivo, rota e registro próprios impedem mistura do nosso lado. Mas as sessões vêm do mesmo login. Sair, trocar de conta ou receber uma negativa afeta todas. Cada cookie só pode ser enviado ao caminho do próprio módulo. É provável, sem prova, que o complementar divida a sessão com Inscrições, por serem da mesma aplicação.

**Recuperação independente: sim.** O módulo fica fora de `modulos_ativos()` e de `VALID_MODULES`. Assim não abre episódio, não gasta orçamento e não impede o episódio de fechar. O custo é aceitar que ele fique fora do ar até a próxima renovação.

**Tentativas de autenticação: preservadas.** Nenhuma etapa usa credencial. A garantia tem de ser testada como zero leituras dos cofres e zero envios, inclusive com a senha já preenchida pelo navegador.

**Prioridade do Acadêmico e do Financeiro: preservada, com atraso limitado.** Uma renovação que surja durante a coleta espera até 120 s, mais até 30 s da sondagem seguinte. Hoje a mediana de uma renovação é de 3,8 min. Com o teto de 3 coletas por dia, o executor fica ocupado no máximo 6 min por dia. No consumo, uma leitura complementar ocupa a mesma fila do atendimento e deve ficar abaixo dele.

**Concorrência e travas.** São três, e uma não substitui a outra:

| Trava | Protege | O complementar |
|---|---|---|
| `prova.lock` | o navegador do executor | segura durante a coleta |
| Vez entre contas (PR 140) | CPU e renovação das duas contas | uma tentativa, sem esperar |
| Fila do painel | a sessão durante a leitura | usa a mesma fila, uma operação por vez |

O renovador atual fica parado enquanto uma prova roda. Para continuar dando sinal à API durante a coleta, o ciclo complementar precisa ser acompanhado sem travar o laço. Sem isso, o alerta de executor sem sinal ainda não dispararia (limite de 180 s), mas a margem seria de só 60 s.

**Keepalive e renovação automática: sem mudança.** Nenhum ping novo no início. Um ping próprio altera a frequência de acessos e exige decisão à parte, com medida de duração em mãos.

**Falhas do complementar.** A mais séria não é ele parar, é a tela que ele deixa. A coleta essencial já começa clicando em Início e fechando menu e avisos, mas não foi testada com uma aba complementar aberta. Por isso a volta ao Início tem de ser confirmada e, sem confirmação, o módulo é suspenso.

| Falha | Efeito nos essenciais | Resposta |
|---|---|---|
| Expira ou não é encontrado | nenhum | espera a próxima renovação |
| Trava no meio | até 120 s de atraso | encerrado à força e suspenso |
| Deixa a tela fora do Início | **pode prejudicar a próxima renovação** | suspenso até uma pessoa conferir |
| Acesso negado | **pode derrubar o portal** | suspenso na primeira vez |
| Navegação a mais derruba módulos | 7 quedas contra 3,1 esperadas na hora seguinte ao uso do executor (PR 136): sinal fraco | observar 60 min depois de cada coleta, na fase de teste |
| API complementar com defeito | nenhum, se o arquivo e a trava forem próprios | rotas desligadas |

## 4. Compatibilidade com os PRs

| PR | Situação | Relação |
|---|---|---|
| 106, coleta sem login | rascunho; conflita com o executor atual em 3 arquivos | **necessário só em parte.** Extrair o modo sem login para um PR pequeno. A recuperação R3 e os módulos independentes não são necessários |
| 136, contrato de sessões | documento | compatível. Campo desconhecido já deve ser ignorado |
| 137, prova na mesma sessão | em e6d7d1d, aguardando nova auditoria | complementar desligado nos dias de prova. Uma aprovação futura vale só para Acadêmico com Financeiro: **não cria uma terceira via** |
| 138, duas sessões | protótipo | sem conflito |
| 139, estado e gestor de contas | rascunho | o bloco `complementares` cabe: o leitor atual só confere os campos que conhece. As reservas do gestor recusam outros módulos. Se um dia ele for usado, o complementar terá de reservar a conta inteira |
| 140, segunda conta | em espera | não é pré-requisito. Quando voltar, será ele a se ajustar ao executor da época. Conflita com o 106 em 4 arquivos |

## 5. Respostas às seis perguntas

1. **O PR 106 entra, e em que ordem?** Não inteiro. Entra um PR novo, só com o modo sem login. Ordem: prova do 137, modo sem login, complementar desligado e, quando houver segunda conta, o 140.
2. **Pode ocupar o executor por até 120 s?** Sim, já com a volta ao Início, com o episódio fechado, fora da abertura e no máximo 3 vezes por dia.
3. **A principal pode segurar a vez nesse tempo?** Sim, se a vez estiver livre. Uma tentativa, sem esperar e sem registrar preferência.
4. **Quem escreve a parte do executor?** A infraestrutura: laço, travas, prazos, volta ao Início e publicação. A frente complementar entrega o reconhecimento da tela, com capturas sanitizadas e testes.
5. **O bloco cabe na versão 1 do estado?** Sim, como campo opcional.
6. **Restrito à conta principal?** Sim. A segunda conta foi pensada só para Acadêmico e Tesouraria.

## 6. O que continua sem prova

| Dúvida | Como responder |
|---|---|
| O portal continua autenticado 5 a 16 min depois da renovação? | registros da fase sem consumidor |
| O complementar divide a sessão com Inscrições? | primeira prova, comparando só impressões |
| A coleta essencial funciona depois de uma aba complementar? | offline com capturas; depois, prova supervisionada |
| Abrir a tela ou trocar filtro grava algo? | prova supervisionada, antes e depois |
| Quanto a sessão dura sem ping? | fase sem consumidor |
| A navegação a mais aumenta as quedas? | 60 min de observação por coleta |

Limites deste parecer: a tela do módulo complementar não foi vista por esta frente, e os números de uso dela vêm do documento recebido.
