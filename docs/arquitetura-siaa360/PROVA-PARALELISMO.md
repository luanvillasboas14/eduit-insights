# Prova real: Acadêmico e Financeiro ao mesmo tempo

Roteiro. **Não executado.** O programa está pronto e só foi usado contra um SIAA simulado, com pessoas fictícias.
Usa as sessões que já existem: não faz login, não renova e não grava cookie.

**Pergunta:** na mesma sessão, uma leitura no Acadêmico e outra no Financeiro, ao mesmo tempo, trazem sempre o dado da pessoa certa?

## 1. Três etapas, cada uma com autorização própria
| | Um par | Piloto | Completa |
|---|---|---|---|
| Pares simultâneos | 1 | 5 | 35 |
| Alunos | 2, com uma matrícula cada | 2 | 4, um deles presencial |
| Pedidos ao SIAA, no ensaio | **88** | 339 | 1.765 |
| Desses, em paralelo | 17 | cerca de 130 | cerca de 900 |
| Teto do programa | 200 pedidos ou 25 min | 700 ou 30 min | 2.600 ou 2 h |
| Tempo de consulta estimado | 1 a 2 min | 4 a 6 min | 20 a 30 min |
| Com a espera entre pings | até 10 min | até 15 min | cerca de 1 h |
| Janela mínima autorizada | 20 min | 30 min | 90 min |
| Só começa se | autorizada | o par foi aprovado | o piloto foi aprovado |

**Recomendo começar com um par.** Ele usa um quarto dos pedidos do piloto e responde primeiro ao que mais importa: o programa lê as telas reais, a empresa volta ao lugar e os dois módulos não dividem o aluno de forma sistemática. No ensaio, um par bastou para reprovar os cinco defeitos de dado trocado ou repetido testados.

**Um par aprovado não prova segurança.** Uma falha que aparecesse em metade das vezes ainda passaria metade das vezes.

O tempo de consulta é estimado: 0,3 s por pedido no Acadêmico e 1 s no Financeiro, a partir das consultas medidas em 28 e 29/12. O mínimo de 88 pode cair para cerca de 70 sem as releituras alternadas, mas a referência ficaria mais fraca.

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
- Um bloco só começa se couber inteiro na janela.
- Os últimos 150 s ficam reservados para devolver a empresa. Depois do fim, nenhum pedido é feito.
- Horários proibidos (06:30–09:00 e após 22:00) contam como fim da janela.

### Pedido sem resposta
Quando o tempo se esgota do nosso lado, o SIAA pode terminar o pedido depois. A prova para, espera 180 s e só então devolve a empresa. Se a espera não couber na janela, não devolve e avisa. **Nesse caso, manter a fila pausada por pelo menos 3 min.** Os 180 s são suposição: ninguém mediu quanto o SIAA demora para largar um pedido.

**Seleção e leitura precisam coincidir de verdade.** Os dois lados esperam um pelo outro antes de cada pedido crítico. Só vale o par em que a combinação da prova aconteceu, com o pedido mais curto ao menos metade dentro do outro.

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
| `sem_sobreposicao` | faltou a combinação exigida | refazer, até 5 vezes |

Cada tela é comparada assim que chega. Na primeira diferença, nenhum dos dois lados começa outro pedido.

Também param a prova: tela de login, redirecionamento, erro do SIAA, geração trocada, renovação em curso, session-api sem resposta, lentidão acima do dobro em 3 pares e dois blocos com ping no meio.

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
**Condições:** fila do painel pausada, `insights-api` sem uso, uma pessoa acompanhando, fora de 06:30–09:00 e depois de 22:00.

1. **Você** escolhe os alunos e grava um arquivo fora de qualquer repositório. É preciso ao menos duas empresas e um aluno com duas matrículas. Formato: `[{"id": "p1", "matriculas": [{"rgm": "…", "inst": "…", "empresa": "…"}]}, …]`, com `"presencial": true` quando for o caso.
2. **Você** grava a autorização:

```json
{
  "plano": "par",
  "data": "AAAA-MM-DD",
  "inicio": "14:00",
  "fim": "15:00",
  "commit": "SHA completo revisado",
  "autorizado_por": "responsável",
  "fila_do_painel_pausada": true,
  "insights_api_sem_uso": true,
  "acompanhante_presente": true
}
```

3. `python prova_paralela.py conferir --autorizacao A.json --alunos P.json` não consulta nada; só lista o que falta.
4. `python prova_paralela.py real --autorizacao A.json --alunos P.json --registro R.jsonl` pede uma frase digitada no terminal. Sem pessoa no terminal, não roda. O piloto e a completa pedem também `--anterior`, com o registro inteiro da etapa anterior. Cada autorização serve **uma vez** (fica marcada em `A.json.usada`) e cada prova usa um registro novo.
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
| Arquivo | uma prova só, inteira, sem corte ou edição |

A origem não é declarada por quem chama: o programa só aceita `real` com o cliente e o vigia de verdade. A conferência do arquivo protege contra engano, não contra falsificação de propósito; quem barra isso é a pessoa que autoriza.

**O programa não consegue conferir** se a fila está mesmo pausada: isso depende da frente do painel. Se alguém consultar no meio, a diferença aparece e a prova para.

**Privacidade:** o registro só aceita apelidos (`p1`), vereditos, contagens e tempos. Texto livre, número longo ou endereço é recusado. Os valores viram códigos com chave sorteada na hora e nunca gravada.

## 7. Ensaio
`python prova_paralela.py simulado par`, `simulado piloto` ou `simulado completa`, com `--defeito NOME`.

O ensaio passa pelo mesmo código da prova real, por HTTP em `127.0.0.1`.

| Situação injetada | Resultado |
|---|---|
| Nenhum defeito, nas três etapas | aprovada |
| Empresa não volta, tela sem empresa marcada, seletor que não acompanha a troca | inconclusiva |
| SIAA termina um pedido depois do nosso limite | inconclusiva; espera e devolve a empresa |
| Autorização vencida, alterada ou apagada no meio de um bloco | inconclusiva; para no pedido seguinte |
| Módulos dividindo o aluno, troca A-B-A nos dois sentidos, nome trocado | reprovada |
| Título duplicado, valores trocados, portador trocado, matrícula trocada | reprovada |
| Título sumido, login no meio, acesso negado, erro 500 | inconclusiva, parada na hora |
| Renovação com a sessão antiga viva ou morta, renovação em curso | inconclusiva |
| Ping que limpa a tela | inconclusiva |
| Ping sem efeito | bloco descartado e refeito; aprovada |
| Pings repetidos, SIAA lento, tela instável, alunos iguais, sessão ou geração duvidosa, coluna ou total diferente | inconclusiva |

Testes: `python -m unittest test_prova.Conteudo`, e o mesmo com `Sessao`, `Devolucao`, `Limpa`, `Regras`, `Janela` e `Telas`. Podem rodar ao mesmo tempo, em cerca de 1 min.

## 8. O que só a prova real dirá
- Se as telas verdadeiras passam pelo leitor do programa. Ele foi feito pela estrutura conhecida; uma diferença para a prova em vez de virar lista vazia.
- Se o SIAA atende os dois módulos juntos ou põe um na espera do outro. O tempo é medido do nosso lado; a lentidão registrada dá o indício.
- Um valor alheio igual ao da própria pessoa continua invisível. O programa conta em quantas telas isso poderia ocorrer.
