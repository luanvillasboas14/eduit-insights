# Prova real: Acadêmico e Financeiro ao mesmo tempo

Roteiro. **Não executado.** O programa está pronto e só foi usado contra um SIAA simulado, com pessoas fictícias.
Usa as sessões que já existem: não faz login, não renova e não grava cookie.

**Pergunta:** na mesma sessão, uma leitura no Acadêmico e outra no Financeiro, ao mesmo tempo, trazem sempre o dado da pessoa certa?

## 1. Duas etapas, cada uma com autorização própria
| | Piloto | Completa |
|---|---|---|
| Pares simultâneos | 5 | 35 |
| Alunos | 2 | 4, um deles presencial |
| Pedidos ao SIAA, no ensaio | 336 | 1.762 |
| Teto do programa | 700 pedidos ou 30 min | 2.600 pedidos ou 2 h |
| Duração esperada | 5 a 20 min | cerca de 1 h |
| Só começa se | autorizada | autorizada e com o piloto aprovado |

A estimativa anterior, de 460 pedidos em 15 min, estava errada. Ela não contava as referências completas nem a espera entre os pings: cada bloco cabe entre dois pings do keepalive, e a prova completa tem 9 blocos.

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

Pessoas, empresas e papéis se alternam. Cada bloco usa uma dupla de alunos.

## 3. O que o programa faz
1. **Confere a sessão:** geração conhecida, JSESSIONID diferente em cada módulo, última sonda boa e nenhuma renovação.
2. **Lê cada aluno duas vezes a sós.** Tela que muda sozinha ou alunos parecidos demais: acaba aqui, sem nenhum pedido em paralelo.
3. **Por bloco:** espera um ping, lê as referências, roda os pares, lê as referências de novo e confere a geração e os pings.
4. **Compara tudo o que a tela mostra:** textos, campos, tabelas, títulos e o detalhe com o portador de até 3 vencidos por matrícula. Ficam fora o ViewState e o quadro "Total de Pendências", que o SIAA repete na tela do aluno seguinte mesmo em uso normal.
5. **No fim,** volta o seletor do Acadêmico para Graduação, se a sessão ainda for boa. É o único pedido feito depois de uma parada.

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

- **Piloto aprovado prova pouco:** 5 pares certos ainda admitem até 45 % de falha. Ele serve para ver se o programa funciona no SIAA real, nada mais.
- **Completa aprovada:** até 8,2 % de falha, com 95 % de confiança. Libera só a fase observada: 300 pares em uso real, só para administradores, cada um relido a sós. Com zero erro nos 300, o teto cai para 1 %.
- Depois da prova, observar os dois módulos por 60 min. Uma queda nesse período torna o resultado inconclusivo.

## 6. Como autorizar e rodar
**Condições:** fila do painel pausada, `insights-api` sem uso, uma pessoa acompanhando, fora de 06:30–09:00 e depois de 22:00.

1. **Você** escolhe os alunos e grava um arquivo fora de qualquer repositório. É preciso ao menos duas empresas e um aluno com duas matrículas. Formato: `[{"id": "p1", "matriculas": [{"rgm": "…", "inst": "…", "empresa": "…"}]}, …]`, com `"presencial": true` quando for o caso.
2. **Você** grava a autorização:

```json
{
  "plano": "piloto",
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
4. `python prova_paralela.py real --autorizacao A.json --alunos P.json --registro R.jsonl` pede uma frase digitada no terminal. Sem pessoa no terminal, não roda. A completa pede também `--piloto` com o registro do piloto.
5. Apagar o arquivo de alunos no fim.

**O programa não consegue conferir** se a fila está mesmo pausada: isso depende da frente do painel. Se alguém consultar no meio, a diferença aparece e a prova para.

**Privacidade:** o registro só aceita apelidos (`p1`), vereditos, contagens e tempos. Texto livre, número longo ou endereço é recusado. Os valores viram códigos com chave sorteada na hora e nunca gravada.

## 7. Ensaio
`python prova_paralela.py simulado piloto` ou `simulado completa`, com `--defeito NOME`.

O ensaio passa pelo mesmo código da prova real, por HTTP em `127.0.0.1`.

| Situação injetada | Resultado |
|---|---|
| Nenhum defeito, piloto e completa | aprovada |
| Módulos dividindo o aluno, troca A-B-A nos dois sentidos, nome trocado | reprovada |
| Título duplicado, valores trocados, portador trocado, matrícula trocada | reprovada |
| Título sumido, login no meio, acesso negado, erro 500 | inconclusiva, parada na hora |
| Renovação com a sessão antiga viva ou morta, renovação em curso | inconclusiva |
| Ping que limpa a tela | inconclusiva |
| Ping sem efeito | bloco descartado e refeito; aprovada |
| Pings repetidos, SIAA lento, tela instável, alunos iguais, sessão ou geração duvidosa, coluna ou total diferente | inconclusiva |

Testes: `python -m unittest test_prova.Conteudo`, e o mesmo com `Sessao`, `Limpa`, `Regras`, `Janela` e `Telas`. Podem rodar ao mesmo tempo, em cerca de 1 min.

## 8. O que só a prova real dirá
- Se as telas verdadeiras passam pelo leitor do programa. Ele foi feito pela estrutura conhecida; uma diferença para a prova em vez de virar lista vazia.
- Se o SIAA atende os dois módulos juntos ou põe um na espera do outro. O tempo é medido do nosso lado; a lentidão registrada dá o indício.
- Um valor alheio igual ao da própria pessoa continua invisível. O programa conta em quantas telas isso poderia ocorrer.
