# Prova real: Acadêmico e Financeiro ao mesmo tempo

Roteiro. **Não executado.** O programa está pronto e só foi usado contra um SIAA simulado, com pessoas fictícias.
Usa as sessões que já existem: não faz login, não renova e não grava cookie.

**Pergunta:** na mesma sessão, uma leitura no Acadêmico e outra no Financeiro, ao mesmo tempo, trazem sempre o dado da pessoa certa?

## 1. Três etapas, cada uma com autorização própria
| | Um par | Piloto | Completa |
|---|---|---|---|
| Pares simultâneos | 1 | 5 | 35 |
| Alunos | 2, com uma matrícula cada | 2 | 4, um deles presencial |
| Pedidos ao SIAA, no ensaio | **88**, que é também o máximo sem falha | 339 | 1.765 |
| Desses, em paralelo | 17 | cerca de 130 | cerca de 900 |
| Teto do programa | **85 + 6 da devolução, e 10 min** | 700 ou 30 min | 2.600 ou 2 h |
| Tempo de consulta estimado | 1 a 2 min | 4 a 6 min | 20 a 30 min |
| Com a espera entre pings | a espera vem antes, fora dos 10 min | até 15 min | cerca de 1 h |
| Janela mínima autorizada | 10 min; recomendo 40 | 30 min | 90 min |
| Só começa se | autorizada | o par foi aprovado | o piloto foi aprovado |

### A primeira prova supervisionada (`par`)
| Limite | Valor |
|---|---|
| Pares e alunos | 1 par, 2 alunos, uma matrícula cada. O arquivo de alunos é o autorizado, conferido pela impressão |
| Repetição | nenhuma. Ping no meio ou falta de sobreposição: **inconclusiva** |
| Pedidos de consulta | **85** |
| Pedidos para devolver a empresa | 3, com uma segunda tentativa se a primeira falhar. Contados à parte: gastar os 85 nunca impede a devolução |
| Teto absoluto | **91** |
| Tempo total | **10 min**, contados do instante em que a pessoa digita a frase, com a reconferência da sessão dentro |
| Login, renovação, credenciais | o programa só faz GET em quatro endereços da session-api e não tem código de login |

**Por que 85.** Ler um aluno custa 8 pedidos no Acadêmico e de 6 a 9 no Financeiro (um por vencido, até 3).

| Parte | Pedidos |
|---|---|
| 2 alunos a sós nos 2 módulos, antes | 34 |
| O par | 17 |
| 2 alunos a sós nos 2 módulos, depois | 34 |

Com alunos sem vencidos, cai para 70. Reler no fim só o que o par leu baixaria para cerca de 68, mas releria o aluno que já está aberto: uma tela presa pareceria certa. **Por isso 85 é o menor valor que recomendo.** Não há folga: um pedido a mais é defeito e para a prova.

**Por que cabe em 10 min, mesmo com tudo dando errado**

| Trecho | Segundos |
|---|---|
| Consulta: depois disto nenhum pedido novo começa | 203 |
| Último pedido, cortado | 27 |
| Espera antes de devolver a empresa | 180 |
| Primeira devolução: conferir a sessão (14) e 3 pedidos (81) | 95 |
| Segunda devolução, igual | 95 |
| **Total** | **600** |

No caso normal são de 1 a 2 min.

Pausar a fila sai dos 203 s: até 20 s, normalmente 2 ou 3. Se as confirmações da pausa ficarem lentas (até 5 s cada) ou ela tiver de ser retomada, a segunda devolução pode não caber. Nesse caso ela não começa: os 600 s valem sempre, e resta o `devolver`.

**O prazo de cada pedido é absoluto** (`pedido_isolado.py`). O `timeout` do `requests` não serve para isso: ele recomeça a cada pedaço recebido, e uma resposta pingada passa do limite. Agora cada conexão vive em um processo próprio, e no prazo o sistema mata o processo. Isso vale para DNS, conexão, cabeçalhos, corpo e enxurrada de dados.

| Trecho | Prazo | Mais a confirmação de que o processo morreu |
|---|---|---|
| Um pedido ao SIAA | 25 s | 27 s |
| Uma leitura da session-api, com os quatro pedidos dela | 12 s | 14 s |

- **Nada continua do nosso lado:** pedido cortado = processo morto e conexão fechada. Se o programa principal morrer, os processos dele também saem. Se um processo não morrer, a empresa **não** é devolvida e o registro diz `pedido_nao_encerrou`.
- **A segunda tentativa de devolver não espera 180 s:** um pedido atrasado da própria devolução só pode pôr a empresa original.

**O que nenhum prazo garante:**
- **O SIAA pode terminar sozinho um pedido que já recebeu.** Cortar deste lado não o cancela lá. Os 180 s de espera são suposição, não medida. Se ele demorar mais que isso, uma troca de empresa atrasada pode desfazer a devolução. Por isso `pedido_sem_resposta: true` pede conferência e mais 3 min de fila pausada.
- **O computador suspenso ou travado** para todos os relógios deste lado. O tempo de parede pode passar de 600 s; ao voltar, os prazos já venceram e nenhuma consulta nova começa. Usar na tomada e sem suspensão.
- **Gravar o registro em disco** não tem prazo. É arquivo local e pequeno.

**Um par primeiro.** Ele usa um quarto dos pedidos do piloto e responde primeiro ao que mais importa: o programa lê as telas reais, a empresa volta ao lugar e os dois módulos não dividem o aluno de forma sistemática. No ensaio, um par bastou para reprovar os cinco defeitos de dado trocado ou repetido testados.

**Um par aprovado não prova segurança.** Uma falha que aparecesse em metade das vezes ainda passaria metade das vezes.

O tempo de consulta é estimado: 0,3 s por pedido no Acadêmico e 1 s no Financeiro, a partir das consultas medidas em 28 e 29/12.

**A fila do painel é pausada pela própria prova** (`pausa_fila.py`), e a pausa é confirmada antes de cada pedido ao SIAA. Se ela se perder, nenhum pedido novo começa, o resultado é inconclusivo e a empresa só é devolvida depois de a fila ser pausada de novo. Detalhes e riscos em [ROTEIRO-PRIMEIRA-PROVA.md](ROTEIRO-PRIMEIRA-PROVA.md).

## 2. Pares
| Prova | O que coincide | Piloto | Completa |
|---|---|---|---|
| abertura × abertura | os dois módulos abrindo pessoas diferentes | 1 | 7 |
| busca × títulos | Acadêmico abrindo a pessoa 1, Financeiro lendo a pessoa 2 | 1 | 7 |
| matrícula × abertura | Acadêmico lendo, Financeiro abrindo outra pessoa | 1 | 6 |
| A-B-A no Acadêmico | Acadêmico abre 2 e volta para 1 enquanto o Financeiro lê 1 | 1 | 4 |
| A-B-A no Financeiro | o inverso | 1 | 4 |
| mesma pessoa | os dois módulos na mesma pessoa | – | 3 |
| pior caso | pessoa presencial, com busca sem empresa | – | 4 |

A etapa de um par usa abertura × abertura: é a que coincide seleção com seleção. Pessoas, empresas e papéis se alternam. Cada bloco usa uma dupla de alunos.

## 3. O que o programa faz
1. **Confere a sessão:** geração conhecida, JSESSIONID diferente em cada módulo, última sonda boa e nenhuma renovação.
2. **Lê cada aluno duas vezes a sós.** Tela que muda sozinha ou alunos parecidos demais: acaba aqui, sem nenhum pedido em paralelo.
3. **Por bloco:** espera um ping, lê as referências, roda os pares, lê as referências de novo e confere a geração e os pings.
4. **Compara tudo o que a tela mostra:** textos, campos, tabelas, títulos e o detalhe com o portador de até 3 vencidos por matrícula. Ficam fora o ViewState e o quadro "Total de Pendências", que o SIAA repete na tela do aluno seguinte mesmo em uso normal.
5. **No fim,** devolve o seletor à empresa que estava lá **antes** da prova e reabre a tela para conferir.

### Empresa original
- A primeira tela diz qual empresa estava selecionada. Se não disser, a prova para antes de mudar qualquer coisa.
- As telas seguintes têm de mostrar a última empresa pedida. Se não mostrarem, o seletor não serve de prova e o resultado é inconclusivo.
- **Sem a empresa de volta, nada é aprovado,** nem com todos os pares certos, e a etapa seguinte não é liberada.
- O aluno que estava aberto não volta: a consulta seguinte sempre abre o seu.

### Autorização durante a prova
O arquivo e o relógio são conferidos **antes de cada pedido**. Mudar ou apagar o arquivo encerra a prova.
- Autorização, alunos, pausa e registro anterior são lidos uma vez e conferidos de novo antes de a fila ser pausada. Qualquer mudança cancela.
- Um bloco só começa se couber inteiro na janela.
- Os últimos 397 s ficam reservados para devolver a empresa, em todas as etapas. Pagam as duas tentativas inteiras. Depois do fim, nenhum pedido é feito.
- Horários proibidos (06:30–09:00 e após 22:00) contam como fim da janela.

### Pedido sem resposta
Quando o tempo se esgota do nosso lado, o SIAA pode terminar o pedido depois. A prova para, espera 180 s e só então devolve a empresa. Se a espera não couber na janela, não devolve e avisa. O programa ainda segura a fila por mais 3 min depois do fim. Os 180 s são suposição: ninguém mediu quanto o SIAA demora para largar um pedido.

**Seleção e leitura precisam coincidir de verdade.** Os dois lados esperam um pelo outro antes de cada pedido crítico. Só vale o par em que a combinação da prova aconteceu, com o pedido mais curto ao menos metade dentro do outro.

### Interromper e recuperar
| Situação | O que fazer |
|---|---|
| Quero parar | **Ctrl+C uma vez.** Nenhum pedido novo começa, o que está em andamento termina e a empresa é devolvida. Não fechar a janela |
| Terminou com `empresa_restaurada: true` | nada: a fila é solta sozinha |
| Terminou com `empresa_restaurada: false` | rodar `devolver` (abaixo) uma vez, na janela de recuperação; ele pausa a fila de novo |
| A janela fechou ou o computador caiu | rodar `devolver`. A fila volta ao normal em cerca de 40 s |
| `pausa_perdida` | nada, se a empresa voltou; senão, `devolver` |
| `sessao_recusada`, `geracao_mudou` ou `renovacao_em_curso` | a sessão da prova já não é a em uso: não há o que devolver. Não forçar renovação; o automático segue sozinho |
| `pedido_sem_resposta: true` | esperar: o programa segura a fila por mais 3 min |

`python prova_paralela.py devolver --autorizacao A.json --pausa F.json --registro R.jsonl` pausa a fila, espera o que faltar para 207 s desde o último registro, confere se a sessão ainda é a mesma e faz até 3 pedidos. Exige pessoa no terminal, a mesma autorização, o mesmo commit e a **janela de recuperação**, escrita à parte.

### Janela de recuperação
A autorização traz duas janelas: `inicio` e `fim`, para a prova, e `recuperacao_inicio` e `recuperacao_fim`, só para o `devolver`. Uma não vale pela outra.

| Regra | Motivo |
|---|---|
| Começa dentro da janela da prova | se a prova cair cedo, a empresa volta logo. As duas nunca rodam juntas: disputam a mesma trava da fila |
| Acaba de 30 a 60 min depois do fim da prova | mesmo que ela termine no último minuto, sobra tempo para reagir. O teto evita uma autorização que valha o dia todo |
| Não entra em horário proibido | igual à prova |
| Só começa se restarem 557 s | é o pior caso inteiro: conectar, esperar 207 s, três pedidos no limite e segurar a fila no fim |
| A pausa da fila nunca passa do fim da janela | perto do fim, ela é menor que 15 min |
| **Uma execução**, gasta quando a fila é pausada | marcada em `A.json.recuperada` e no registro da prova. Falhou depois disso, não há outra |
| Conferida antes de cada pedido | mudar ou apagar a autorização para no pedido seguinte |

Fila ocupada, frase errada, session-api fora do ar ou renovação em curso não gastam a execução: nada foi pausado nem consultado, e dá para tentar de novo dentro da janela.

## 4. Vereditos (`detector_mistura.py`)
| Veredito | Significa | Ação |
|---|---|---|
| `igual` | tudo igual às referências, com seleção e leitura realmente simultâneas | conta a favor |
| `mistura` | há valor de outra pessoa da prova | **parar** |
| `associacao` | títulos certos em outra matrícula, instituição, empresa ou portador | **parar** |
| `divergente` | valor de ninguém da prova, ou título repetido a mais | **parar** |
| `incompleta` | faltou dado, inclusive uma cópia de um título repetido | **parar** |
| `mudou_no_siaa` | a referência mudou entre antes e depois | **parar** |
| `nao_discrimina` | alunos parecidos demais | **parar** |
| `sem_sobreposicao` | faltou a combinação exigida | na primeira prova, **parar**; nas outras, refazer até 5 vezes |

Cada tela é comparada assim que chega. Na primeira diferença, nenhum dos dois lados começa outro pedido.

Também param a prova: tela de login, redirecionamento, erro do SIAA, geração trocada, renovação em curso, session-api sem resposta, lentidão acima do dobro em 3 pares e dois blocos com ping no meio (um, na primeira prova).

## 5. Resultado
| Resultado | Condição |
|---|---|
| **Aprovada** | todos os pares `igual` e as três combinações de seleção e leitura exercitadas |
| **Reprovada** | qualquer `mistura`, `associacao` ou `divergente` |
| **Inconclusiva** | qualquer outro motivo. Repetir exige nova autorização |

- **Um par aprovado prova menos ainda:** só que não há uma falha constante.
- **Piloto aprovado prova pouco:** 5 pares certos ainda admitem até 45 % de falha. Ele serve para ver se o programa funciona no SIAA real, nada mais.
- **Completa aprovada:** até 8,2 % de falha, com 95 % de confiança. Libera só a fase observada: 300 pares em uso real, só para administradores, cada um relido a sós. Com zero erro nos 300, o teto cai para 1 %.
- Depois da prova, observar os dois módulos por 60 min. Uma queda nesse período torna o resultado inconclusivo.

## 6. Como autorizar e rodar
**Condições:** fila do painel sem consulta em andamento, `insights-api` sem uso, uma pessoa acompanhando, fora de 06:30–09:00 e depois de 22:00.

1. **Você** escolhe os alunos e grava um arquivo fora de qualquer repositório. É preciso ao menos duas empresas e um aluno com duas matrículas. Formato: `[{"id": "p1", "matriculas": [{"rgm": "…", "inst": "…", "empresa": "…"}]}, …]`, com `"presencial": true` quando for o caso.
2. **Você** grava a autorização:

```json
{
  "plano": "par",
  "data": "AAAA-MM-DD",
  "inicio": "14:00",
  "fim": "15:00",
  "recuperacao_inicio": "14:00",
  "recuperacao_fim": "15:40",
  "commit": "SHA completo revisado",
  "alunos": "impressão do arquivo de alunos",
  "pausa": "impressão do arquivo da pausa",
  "autorizado_por": "responsável",
  "pausar_fila_do_painel": true,
  "insights_api_sem_uso": true,
  "acompanhante_presente": true
}
```

3. `python prova_paralela.py conferir --autorizacao A.json --alunos P.json --pausa F.json` não consulta nada; só lista o que falta, inclusive as impressões dos dois arquivos.
4. `python prova_paralela.py real --autorizacao A.json --alunos P.json --pausa F.json --registro R.jsonl` pede uma frase digitada no terminal. Sem pessoa no terminal, não roda. Na primeira prova, ele antes espera o keepalive passar (até 10 min, sem tocar no SIAA) e só então pede a frase; os 10 minutos começam aí. Se o momento passar, nada é consultado e a autorização continua valendo. O piloto e a completa pedem também `--anterior`, com o registro inteiro da etapa anterior. Cada autorização serve **uma vez** (fica marcada em `A.json.usada`) e cada prova usa um registro novo.
5. Apagar o arquivo de alunos no fim.

### O que a etapa anterior precisa provar
O programa lê o registro inteiro e recusa se faltar qualquer item:

| Item | Exigência |
|---|---|
| Origem | `real`. **Ensaio simulado nunca autoriza uma etapa real** |
| Plano | a etapa imediatamente anterior, com todos os pares válidos |
| Commit | o mesmo da nova autorização. Mudou o código, volta à primeira etapa |
| Data | entre 60 min e 7 dias atrás; os 60 min são a observação dos dois módulos |
| Empresa | devolvida e conferida; nenhum pedido sem resposta |
| Fila | pausada do começo ao fim, sem nenhuma perda |
| Arquivo | uma prova só, inteira, sem corte ou edição |

A origem não é declarada por quem chama: o programa só aceita `real` com o cliente e o vigia de verdade. A conferência do arquivo protege contra engano, não contra falsificação de propósito; quem barra isso é a pessoa que autoriza.

**Pausar a fila é ação em produção** e faz parte do que a autorização cobre. A pausa tem 15 min e só serve à primeira prova: o piloto e a completa ficam recusados no modo `real` até alguém decidir por quanto tempo a fila pode parar.

**O programa não consegue conferir** se algo fora da fila do painel, como a `insights-api`, está usando a sessão. Isso continua declarado por quem autoriza.

**Privacidade:** o registro só aceita apelidos (`p1`), vereditos, contagens e tempos. Texto livre, número longo ou endereço é recusado. Os valores viram códigos com chave sorteada na hora e nunca gravada.

## 7. Ensaio
`python prova_paralela.py simulado par`, `simulado piloto` ou `simulado completa`, com `--defeito NOME`.

O ensaio passa pelo mesmo código da prova real, por HTTP em `127.0.0.1`.

| Situação injetada | Resultado |
|---|---|
| Nenhum defeito, nas três etapas | aprovada |
| Empresa não volta, tela sem empresa marcada, seletor que não acompanha a troca | inconclusiva |
| SIAA termina um pedido depois do nosso limite, ou responde um byte por vez | inconclusiva; corta no prazo, espera e devolve a empresa |
| Autorização vencida, alterada ou apagada no meio de um bloco | inconclusiva; para no pedido seguinte |
| Módulos dividindo o aluno, troca A-B-A nos dois sentidos, nome trocado | reprovada |
| Título duplicado, valores trocados, portador trocado, matrícula trocada | reprovada |
| Título sumido, login no meio, acesso negado, erro 500 | inconclusiva, parada na hora |
| Renovação com a sessão antiga viva ou morta, renovação em curso | inconclusiva |
| Ping que limpa a tela | inconclusiva |
| Ping sem efeito | na primeira prova, inconclusiva; nas outras, bloco descartado e refeito |
| Orçamento esgotado em vários pontos, Ctrl+C em vários pontos, session-api fora do ar | inconclusiva, com a empresa devolvida |
| Falha ao devolver a empresa | segunda tentativa; se falhar, inconclusiva |
| Pausa da fila perdida, em qualquer ponto | inconclusiva; para no pedido seguinte e só devolve com a pausa retomada |
| Pings repetidos, SIAA lento, tela instável, alunos iguais, sessão ou geração duvidosa, coluna ou total diferente | inconclusiva |

Testes: `python -m unittest test_prova.Conteudo`, e o mesmo com `Primeira`, `Recuperacao`, `Sessao`, `Devolucao`, `Limpa`, `Regras`, `Janela` e `Telas`, e `test_pedido_isolado`, com um servidor local que responde devagar, e `test_pausa` (`Consulta`, `Volta`, `Ponta` e `Janela`), com um painel que disputa a trava. Podem rodar ao mesmo tempo, em 1 a 2 min. Em máquina muito carregada, os testes de prazo curto podem falhar sozinhos.

## 8. O que só a prova real dirá
- Se as telas verdadeiras passam pelo leitor do programa. Ele foi feito pela estrutura conhecida; uma diferença para a prova em vez de virar lista vazia.
- Se o SIAA atende os dois módulos juntos ou põe um na espera do outro. O tempo é medido do nosso lado; a lentidão registrada dá o indício.
- Um valor alheio igual ao da própria pessoa continua invisível. O programa conta em quantas telas isso poderia ocorrer.
