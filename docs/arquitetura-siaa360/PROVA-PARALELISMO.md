# Prova controlada: Acadêmico e Financeiro ao mesmo tempo

Protocolo. **Não executado.** Precisa de autorização para data, hora e alunos.

**Pergunta:** na mesma sessão, uma leitura no Acadêmico e outra no Financeiro, ao mesmo tempo, trazem sempre o dado da pessoa certa?

## 1. Condições
| Item | Exigência |
|---|---|
| Sessão | os dois módulos válidos na última sonda; nenhuma renovação em curso ou marcada |
| Painel | fila vazia e pausada pela frente do painel; a prova segura a mesma trava |
| `insights-api` | sem chamadas, conferido antes e depois |
| Horário | fora do pico e longe da abertura das 07:30 |
| Alunos | 4, escolhidos por você: ao menos 3 títulos cada, valores e vencimentos diferentes, empresas diferentes, um presencial |
| Ações | só leitura. Sem login, renovação, saída, mudança de agenda ou de pings |
| Presença | uma pessoa acompanhando do começo ao fim |

## 2. Roteiro
Cada bloco leva cerca de 1 min e começa logo depois de um ping, porque o keepalive usa a mesma sessão.

1. **Referência antes:** cada aluno do bloco, em cada módulo, a sós.
2. **5 pares simultâneos.** O disparo é sincronizado pedido a pedido.
3. **Referência depois:** igual ao passo 1. Serve também de referência inicial do bloco seguinte.

| Prova | Acadêmico | Financeiro | Pares |
|---|---|---|---|
| A, abertura com abertura | pessoa 1 abrindo | pessoa 2 abrindo | 7 |
| A, busca durante leitura | pessoa 1 buscando | títulos da pessoa 2 | 7 |
| A, leitura durante abertura | matrícula da pessoa 1 | pessoa 2 abrindo | 6 |
| A2, pior caso | busca sem empresa e volta do seletor | títulos da pessoa 2 | 10 |
| B, uso real | conferência das empresas da pessoa 1 | débitos da mesma pessoa 1 | 5 |

Os papéis das pessoas se invertem a cada par. São 35 pares, perto de 460 pedidos em 10 a 15 min. É um ritmo menor que o de consultas seguidas no painel hoje.
Na prova B a pessoa é a mesma; o bloco precisa das referências de uma segunda pessoa para o detector ter com o que comparar.

## 3. Como detectar a mistura
Conferir o nome antes e depois **não basta**: na troca 1 → 2 → 1, as duas conferências veem a pessoa 1 e os títulos são da pessoa 2.

A prova compara o **conteúdo** com leituras feitas a sós (`detector_mistura.py`):

| Veredito | Significa | Ação |
|---|---|---|
| `igual` | tudo igual às referências, com seleção e leitura realmente simultâneas | conta a favor |
| `mistura` | há valor de outra pessoa da prova | **parar** |
| `associacao` | os títulos são os certos, mas em outra matrícula, instituição, empresa ou portador | **parar** |
| `divergente` | há valor que não é de ninguém da prova, ou um título repetido a mais | **parar** |
| `incompleta` | faltou dado, inclusive uma cópia de um título repetido | **parar** |
| `mudou_no_siaa` | a referência mudou entre antes e depois | **parar** |
| `nao_discrimina` | os alunos são parecidos demais: a troca não apareceria | **parar** e trocar os alunos |
| `sem_sobreposicao` | faltou a combinação de seleção e leitura exigida pela prova | refazer; não testou nada |

- **Cada página lida** também tem a identidade conferida, quando a mostra.
- **Quantidade:** dois títulos idênticos contam como dois. Uma cópia a mais ou a menos aparece.
- **Vínculo:** cada título leva matrícula, instituição, empresa e portador.
- **Tempo:** só contam pedidos de seleção (abrir aluno, trocar empresa, buscar) e de leitura. O mais curto dos dois precisa ficar ao menos metade dentro do outro, por no mínimo 20 ms. Abrir uma tela qualquer ao mesmo tempo não vale.
- **Dados:** os valores viram códigos com uma chave sorteada na hora e nunca gravada. O registro guarda só vereditos, contagens e tempos.
- **O detector foi testado:** em 6 mil sorteios com seis tipos de defeito, acusou todos e não acusou nenhuma leitura certa. Também cobre a troca 1 → 2 → 1, parcelas iguais, lista vazia, terceira pessoa e pagamento durante a prova.

**O que ele não vê:** um valor alheio igual ao da própria pessoa. Por isso os alunos precisam ser diferentes. O tempo é medido no nosso lado: que o SIAA atendeu os dois pedidos juntos é indício, não prova.

## 4. Parar na hora
- qualquer veredito diferente de `igual` e `sem_sobreposicao`;
- tela de login, redirecionamento, 403 ou 5xx;
- tempo de resposta acima do dobro da referência em 3 pares;
- ping, renovação ou consulta de terceiros dentro de um bloco: descartar o bloco; na segunda vez, parar.

Ao parar: nenhuma nova leitura, soltar a trava e avisar. Não há o que desfazer, porque a prova só lê. Antes de liberar o painel, abrir uma busca acadêmica com empresa e conferir que a tela ficou normal.

## 5. Resultado
| Resultado | Condição |
|---|---|
| **Aprovada** | 35 pares `igual`; lentidão até 30 %; nenhum módulo cai na prova nem nos 60 min seguintes |
| **Reprovada** | qualquer `mistura`, `associacao` ou `divergente` |
| **Inconclusiva** | qualquer outro caso, inclusive queda de sessão: pode ser coincidência, e repetir exige nova autorização |

**O que a aprovação garante:** 35 pares sem erro ainda admitem até 8,2 % de falha, com 95 % de confiança. Ela libera só a fase observada: 300 pares em uso real, restritos a administradores, cada um relido a sós e comparado. Com zero erro nos 300, o teto cai para 1 %.

## 6. Quem faz o quê
| Parte | Responsável |
|---|---|
| Autorizar e escolher alunos | você |
| Pausar a fila e ceder a trava | frente do painel |
| Programa da prova, registro e parada | infraestrutura, em PR próprio antes da prova |

O programa que faz as leituras reais ainda não existe. Só o detector está pronto.
