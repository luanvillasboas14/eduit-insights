# Autonomia operacional: recuperação sem intervenção humana (18/12/2026)

Rodada offline. Nada foi implantado, mesclado ou executado em produção; a produção foi apenas lida.
Base: 92 execuções finais e 39 episódios, 28 dias de agenda entre 17/11 e 18/12/2026.
Marcação usada: **[C]** comprovado, **[S]** simulado, **[I]** indeterminado, **[H]** hipótese.

## Conclusões

1. **[C]** Em 13 das 28 aberturas o sistema nem tentou renovar às 07:30, por causa de um episódio bloqueado em dia
   anterior. Nos últimos 8 dias, isso aconteceu em 7. É a maior causa isolada de indisponibilidade na abertura.
2. **[C]** O Acadêmico estava publicado às 08:30 em 9 dos 28 dias; os dois módulos, em 8.
3. **[S]** Duas mudanças pequenas, só na API, dariam tentativa própria a 16 das 19 aberturas perdidas, sem aumentar
   limite de autenticação. Três continuariam esperando uma pessoa, por falha de login com credencial envolvida.
4. **[I]** Tentar não é publicar. A disponibilidade às 08:30 ficaria entre 9/28 (nenhuma tentativa nova dá certo) e
   25/28 (todas dão). O melhor indício disponível aponta para cerca de 16/28.
5. **[C]** O caso "portal autenticado com sessão do módulo expirada" continua sem solução automática confiável.

## Fase 1. As nove falhas

### Reproduzíveis

| | `rn-f1dc7cff` (10/12) | `rn-86c612c0` (14/12) | `rn-943c004f` (15/12) | `rn-ec45a913` (10/12) |
|---|---|---|---|---|
| Causa | [C] Edge remoto em branco por mais de 20 s | [C] aviso de indisponibilidade do SIAA persistiu depois de reabrir | [C] portal autenticado e Financeiro respondendo 302 | [C] leitura da Rede levou 26,8 s; janela de 20 s acabou antes da confirmação |
| O que provoca de novo | Sessão remota lenta ao subir | Falha do próprio SIAA | Sessão do módulo vencida com a do portal viva | Falta de CPU ou tela grande |
| Módulos | Os dois | Acadêmico | Financeiro | Financeiro |
| Executor hoje | Para em "tela desconhecida" | Reabre uma vez e para | Coleta, recebe 302 e para | Para com motivo "ok" |
| API hoje | Repete só se a credencial não saiu na etapa | Bloqueia | Repete uma vez (302) e bloqueia | Bloqueia |
| Recupera sozinha? | Em parte | Só se o SIAA voltar | Não, com confiança | Sim |
| Solução estrutural | Espera própria para o Edge | Repetição espaçada | Encerrar a sessão remota e entrar de novo, uma vez | Uma leitura a mais |
| PR | #111 | #114 ameniza; a causa é externa | **Falta**; parte do #99 e prova supervisionada | #115 (novo) |

### Sem evidência suficiente

| Execução | Hipótese | Nova ocorrência | Hoje | Recuperação e PR |
|---|---|---|---|---|
| `rn-280df26f` (02/12, três módulos) | Sessão remota caiu logo após reinício do executor | Reinício perto da abertura | `login_falhou`, bloqueia | Parcial: #80 e #81 implantados; #112 reduz a chance. Com credencial enviada, espera uma pessoa |
| `rn-fb3935cc` (19/11, Financeiro) | O filtro da Rede não recebeu o texto; sem captura da falha | Foco perdido na tela remota | `coleta_falhou`, bloqueia | #114 repete em 5 min; causa continua desconhecida |
| `rn-33e2d92d` (24/11, Financeiro) | 302 logo após login completo | Módulo não criou sessão própria | Uma repetição por 302 | #113 na abertura seguinte; falta captura para concluir |
| `rn-8467176b` (25/11, Acadêmico) | Mesma da anterior | Idem | Idem | Idem |
| `rn-dd1c339b` (05/12, os dois) | Compatível com sessão do módulo expirada; parou sem etapa registrada | Portal reaproveitado após horas | `coleta_falhou`, bloqueia | #114 repete e #113 reavalia; a causa pode pedir login novo |

Nenhuma das nove está "resolvida" por não ter voltado a ocorrer. #113 e #114 não removem a causa: evitam que ela
deixe o sistema parado até alguém agir.

**Por que R3 e R4 não cobrem nenhuma das nove.** O R3 (reabrir o módulo na mesma execução) só age em paradas
específicas do menu e do formulário, com a tela reconhecida. As nove pararam no Edge em branco, no aviso do SIAA, na
leitura da Rede, em resposta 302 ou sem etapa conhecida, todas fora da lista dele, e de propósito: reabrir às cegas
repetiria cliques sem saber onde está. O R4 (coleta sem login) só serve quando um módulo já foi validado na mesma
sessão e o motivo está na lista de falhas técnicas aceitas. Nas nove isso não ocorre, e em `rn-943c004f` a sessão do
módulo está vencida: coletar de novo sem login repete o 302.

## Fase 2. Bloqueios que exigem uma pessoa

| Situação | Hoje | Classe | Proposta |
|---|---|---|---|
| Credencial, conta, código ou política recusados | Bloqueia até Liberar | **Segurança** | Manter |
| Falha de login com credencial possivelmente enviada | Bloqueia | **Segurança** | Manter |
| Falha visual após login certo | Bloqueia | Recuperável | #114 |
| Módulo não executado por causa do outro | Bloqueia junto | Recuperável | #114 inclui na repetição |
| Sessão expirada (302) | Uma repetição | Recuperável, limitada | #113 no dia seguinte |
| Portal autenticado, módulo expirado | Uma repetição, quase sempre inútil | Recuperável só com login novo | Falta prova supervisionada |
| SIAA temporariamente indisponível | Bloqueia | Recuperável | #114 repete uma vez; #113 no dia seguinte |
| Navegador desconectado sem credencial | Repete (5 e 15 min) | Já recuperável | Manter |
| Executor reiniciado no meio | Bloqueia | Segurança no mesmo dia | #113 na abertura seguinte |
| Orçamento de 3 esgotado | Bloqueia **sem prazo** | Limite indispensável; duração eterna não | #113 na abertura seguinte |
| Resultado incerto | Bloqueia | Segurança no mesmo dia | #113 na abertura seguinte, com 302 novo |
| Episódio herdado | Impede a abertura | Recuperável | #113 |
| Falha na abertura | Bloqueia o dia inteiro | Recuperável | #114 |
| Falha parcial (só Financeiro) | Bloqueia o Financeiro | Recuperável | #114 com #102 |
| Ausência de progresso | Interrompe em 90 a 120 s e bloqueia | Segurança no mesmo dia | #113 na abertura seguinte |
| Pausa ou suspensão manual | Para | Decisão humana | Manter |

**Por que o dia anterior impede o seguinte.** O episódio abre com a primeira expiração comprovada e só fecha quando
todos os módulos são recuperados. Não existe noção de dia: bloqueio e orçamento gasto ficam no episódio. Como nada
roda, o módulo não se recupera; como não se recupera, o episódio não fecha.

**Política de reavaliação (#113).** Uma vez por dia de agenda, antes da primeira tentativa:

- exige sonda feita depois das 07:30 que prove a expiração do cookie atual;
- arquiva o episódio herdado com o histórico e abre outro com **2** execuções (um episódio comum tem 3);
- é negada se houver falha de autenticação em aberto ou se o histórico não puder ser lido;
- não ocorre com pausa, suspensão ou agenda fechada, nem depois de uma tentativa do próprio dia;
- para depois de 5 aberturas seguidas sem recuperar.

Aplicada aos 13 dias: permitida em 12, negada em 1 (21/11, login falhou com credencial enviada).

## Fase 3. Combinação dos PRs

| PR | Decisão | Motivo |
|---|---|---|
| #113, reavaliação na abertura | **Pacote** | Ataca as 13 aberturas sem tentativa |
| #114, repetição técnica no dia | **Pacote** | Ataca a hora perdida; 15 falhas automáticas desse tipo no histórico |
| #102, prioridade do Acadêmico | **Pacote** | Com o #114, impede que o Financeiro gaste a última tentativa |
| #94, #111, #112, #115 | **Pacote** | Supervisão, Edge em branco, prontidão e leitura lenta; causas comprovadas |
| #109 | **Pacote** | Só testes |
| #110, uma thread no OCR | Pacote, desligado | Ganho só com falta de CPU; ligar depois, sozinho |
| #106, R3 | Fora do primeiro pacote | Compatível e testado; não cobre as nove e pede prova assistida |
| #105 e R4 | Não ligar | O #114 resolve o mesmo caso só na API; dois mecanismos concorreriam |
| #83, orçamento maior | Não | Aumenta autenticações sem mudar o que bloqueia |
| #99, recuperação seletiva | Próxima etapa | Único caminho para o portal autenticado com módulo vencido |
| #96 e #101 | Aguardam | Mostram a situação, não recuperam |

**Portal autenticado com módulo expirado.** [C] Das 17 automáticas que reaproveitaram o portal sem credencial,
3 foram completas; com login completo, 20 de 28. A solução provável é encerrar a sessão do aplicativo remoto e fazer
**um** login completo. Ela usa uma autenticação normal dentro do orçamento, mas a opção exata na tela nunca foi
comprovada e a API ainda não reserva essa execução. Precisa de uma prova supervisionada antes de virar código.

## Fase 4. Abertura das 07:30 às 08:30

Simulação **[S]** com a API real, keepalive com o espaçamento real e executor com durações típicas. O resultado de
cada tentativa é dado pelo cenário, não previsto. Horários de Brasília.

```
07:30 sonda os módulos
  ├ disponíveis ............................ nada a fazer
  └ 302 comprovado
      ├ episódio de dia anterior com tentativa gasta
      │    ├ autenticação em aberto ........ PARA: pessoa
      │    └ senão ......................... novo episódio, 2 tentativas
      └ renova os expirados (Acadêmico primeiro)
           ├ publicou tudo ................. FIM
           ├ autenticação recusada ......... PARA: pessoa
           ├ incerto, interrompida, prazo .. PARA hoje; reavalia amanhã
           ├ 302 ........................... 1 repetição, depois para hoje
           └ falha técnica ................. espera 5 min e repete o que falta
                ├ mesmo módulo de novo ..... PARA hoje; reavalia amanhã
                └ outro módulo ............. espera 15 min, última tentativa
```

| Cenário | Hoje | Proposta | Parada |
|---|---|---|---|
| 1. Dois expirados | 07:30 → 07:37 publicados | Igual | Sucesso |
| 2. Só Acadêmico | 07:30 → 07:34 | Igual | Sucesso |
| 3. Só Financeiro | 07:30 → 07:34 | Igual | No máximo uma só de Financeiro por episódio |
| 4. Bloqueio da véspera | **Nenhuma tentativa** | 07:30 → 07:37 | 2 tentativas no dia |
| 5. Portal autenticado, 302 | 07:30 e 07:42, para 07:44 | Igual, com os dois módulos na segunda | Segundo 302; **continua sem solução** |
| 6. OCR falha após login | Para 07:34 | Repete 07:42 → 07:49 publicados | Mesmo módulo duas vezes |
| 7. Financeiro falha após Acadêmico | Financeiro fica bloqueado | Só o Financeiro, 07:42 → 07:46 | Acadêmico nunca é refeito |
| 8. Edge em branco | 07:36 → 07:43 se a credencial não saiu na etapa | Igual; #111 evita a falha | 3 tentativas |
| 9. Executor fora até 07:50 | 07:50 → 07:57 | Igual; #112 confere antes | Sem executor nada é consumido |
| 10. SIAA indisponível | Para 07:34 | Repete 07:42, para 07:46 | Mesmo módulo duas vezes; reavalia amanhã |
| 11. Autenticação recusada | Para 07:31 | Igual, hoje e amanhã | Pessoa |
| 12. Resultado incerto | Para 07:35 e **continua parado amanhã** | Para hoje; tenta amanhã | Pessoa só após 5 aberturas |

Nos cenários 5, 6 repetido e 10 ainda sobra tempo até 08:30 sem tentativa. Foi uma escolha: repetir a mesma falha
gastaria autenticação sem mudar a condição. Se os dados de janeiro mostrarem falhas que passam com mais tempo, a
terceira tentativa já prevista no orçamento pode ser aproveitada.

## Fase 5. Pacote e validação

- API: [#113](https://github.com/luanvillasboas14/eduit-insights/pull/113), [#114](https://github.com/luanvillasboas14/eduit-insights/pull/114) e #102, integrados em [#116](https://github.com/luanvillasboas14/eduit-insights/pull/116).
- Executor: #94, #109, #110, #111, #112 e [#115](https://github.com/luanvillasboas14/eduit-insights/pull/115), integrados em [#117](https://github.com/luanvillasboas14/eduit-insights/pull/117).
- Todas as opções novas vêm desligadas. O #94 não tem opção: passa a valer com o deploy do executor.

**[C]** Os 34 arquivos de teste da API integrada passaram. O renovador real conversou com a API real em quatro
combinações: pacote com pacote, API nova com executor implantado, API atual com executor novo, e pacote com #106.
Nenhuma recusa de contrato. A API atual lê o estado gravado pela nova, então voltar atrás não corrompe nada.
A API nova com o executor **já implantado** entrega as duas recuperações principais.

**Defeito achado e corrigido nesta rodada:** uma repetição pendente da véspera podia falhar às 07:30 e disparar outra
tentativa no mesmo minuto. Agora a reavaliação só acontece antes da primeira tentativa do dia.

**Pendente:** suíte completa do executor na imagem (Tesseract 5.3). Neste computador há falhas em testes de captura da
Rede, em um de aprovação por OCR e em sete de `test_combinacao_login_local`. As comparadas uma a uma falham
igualmente no código implantado; cinco de `test_destaque_20261218` já falhavam aqui e passaram na imagem na rodada
anterior. Não rodei no servidor para não concorrer com a produção.

## Fase 6. Simulação do histórico

Cada manhã foi avaliada isoladamente, com as regras do código novo aplicadas aos registros reais.

| Medida | Comprovado | Simulado | Indeterminado |
|---|---|---|---|
| Aberturas com tentativa às 07:30 | 15/28 | 27/28 | - |
| Aberturas perdidas com nova chance | - | 16 de 19 | Quantas publicariam |
| Bloqueios da véspera removidos | - | 12 de 13, mais o Acadêmico de 08/12 | - |
| Bloqueios técnicos adiados no mesmo dia | - | 15 falhas automáticas em 30 dias ganhariam repetição, se houvesse saldo | Resultado da repetição |
| Acadêmico pronto às 08:30 | 9/28 (32%) | - | 9 a 25/28; indício de 16/28 (57%) |
| Dois módulos às 08:30 | 8/28 | - | Indício de 12/28 |
| Autenticações adicionais | - | 1 por abertura recuperada; no máximo 2 por dia herdado | Entre 16 e 29 em 28 dias |
| Intervenções manuais | 34 nos 28 dias | - | 26 foram nos 16 dias cobertos; nem todas seriam evitadas |
| Aberturas que ainda exigem pessoa | - | 3 (20, 21 e 27/11) | - |

- **De onde vem o indício de 16/28:** em 7 dos 12 dias liberados, a primeira execução real daquele dia publicou o
  Acadêmico (em 4, também o Financeiro). Foi mais tarde e, em geral, manual. Não prova que às 07:30 daria certo.
- **Minutos do Acadêmico perdidos na janela 08:30–22:30:** 6.406 no total. Nos 16 dias cobertos, 4.814; nos 7 dias
  do indício, 1.090. Os dias em que ninguém agiu (04 e 11/12) contam 840 cada.
- **Autenticações manuais trocadas:** boa parte das adicionais substitui uma manual do mesmo dia; não somei como ganho.

**Continua sem solução:** portal autenticado com módulo vencido, SIAA fora do ar, login recusado, reinício no meio
de uma execução no mesmo dia e o login que para em tela desconhecida depois de enviar credencial.

## Fase 7. Estabilização até janeiro

Datas são proposta; cada linha de produção depende de autorização própria.

| Data | Passo | Avança se |
|---|---|---|
| Sáb 19/12 | Suíte do executor na imagem, fora do horário da agenda | Sem falha nova contra o implantado |
| Sáb 19/12 à noite ou dom 20/12 | Conferir a diferença entre `main` e a versão implantada. **Deploy da API (#116) com tudo desligado**; conferir saúde e estado | Estado legível, sem execução inesperada |
| Dom 20/12 | Ligar `ABERTURA`, `REPETICAO_TECNICA` e `PRIORIDADE_ACADEMICO` | Conferência das três opções |
| 21 a 23/12 | Três aberturas observadas, executor sem mudança | Toda abertura com 302 teve tentativa; nenhum dia com mais de 3 automáticas no mesmo episódio |
| Qua 23/12 à noite | Deploy do executor (#117), opções desligadas | Uma abertura normal em 24/12 |
| 26 a 29/12 | Ligar, uma por dia: #111, #112, #115 | Sem falha nova na etapa tocada |
| 28 a 30/12 | Prova supervisionada do portal autenticado com módulo vencido | Opção de encerrar a sessão comprovada |
| 02 a 06/01 | Avaliar #110 e #106; escrever a recuperação seletiva, se a prova deu certo | Metas abaixo |

Feriados: a agenda atual roda de segunda a sábado e não conhece feriado. Não propus alterá-la.

**Avançar, manter ou reverter**

| Mudança | Avançar | Manter e observar | Reverter (desligar a opção) |
|---|---|---|---|
| #113 | 5 aberturas com tentativa em todo bloqueio técnico herdado | Tenta, mas não publica | Agir com autenticação em aberto, ou mais de 2 automáticas no episódio reavaliado |
| #114 | Uma ou mais recuperações e nenhuma repetição do mesmo módulo além da segunda | Sem ocorrência | Repetir depois de publicação ou de resposta incerta |
| #102 | Acadêmico nunca fica sem tentativa por causa do Financeiro | Sem ocorrência | Financeiro parado mais de um dia por causa dela |
| #111, #112, #115 | Caso real tratado | Sem ocorrência | Falha nova na etapa, ou abertura mais de 2 min mais lenta |
| Geral | - | - | Conta bloqueada ou código rejeitado: desligar `ABERTURA` e `REPETICAO_TECNICA` e parar |

**Indicadores** (base de 28 dias e meta para 06/01)

| Indicador | Base | Meta |
|---|---|---|
| Dias seguidos com abertura automática do Acadêmico | 3 no melhor período, 0 hoje | 5 |
| Acadêmico disponível às 08:30 | 32% | 70% ou mais |
| Disponibilidade na janela 08:30–22:30 | Perda média de 229 min por dia na abertura | Menos de 90 min |
| Sucesso na primeira tentativa | Medir a partir de 21/12 | Sem meta ainda |
| Sucesso após recuperação técnica | Não existia | Registrar numerador e denominador |
| Autenticações por dia de agenda | 2,1 | Até 3 |
| Intervenções humanas por dia | 1,2 | Até 0,3 |
| Minutos evitáveis | 4.814 em 28 dias (teto) | Queda de metade |

## Menor pacote recomendado

**Somente a API (#116), com três opções ligadas.** Não mexe na tela, no OCR, no login nem no MFA, funciona com o
executor atual e desliga por variável de ambiente. O pacote do executor (#117) vem depois, em deploy próprio.
