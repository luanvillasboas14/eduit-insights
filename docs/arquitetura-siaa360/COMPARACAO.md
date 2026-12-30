# Comparação das arquiteturas

30/12/2026. Resultado **simulado**, com o protótipo `sessoes_prototipo.py`. Nenhum número daqui foi medido com duas sessões reais.

## 1. Ordem recomendada
1. **B: Acadêmico e Financeiro juntos.** Quase dobra a capacidade sem login novo. Depende da [prova real](PROVA-PARALELISMO.md).
2. **E: segunda conta, segunda VPS.** É a única opção que continua atendendo se a conta principal travar. Depende da instituição.
3. **E com módulos juntos,** quando as duas anteriores estiverem aprovadas.
4. **C e D, na mesma conta: não usar.** Ganham velocidade em dia normal e perdem tudo no dia em que a conta trava.

## 2. Capacidade
Consultas por hora com atraso de até 30 s em 95 % dos casos ([README](README.md), seção 6).

| Arquitetura | Capacidade | Se leituras juntas atrasarem 30 %* | Precisa de |
|---|---|---|---|
| A. Hoje | 91 | 26 | – |
| **B. Acadêmico e Financeiro juntos** | **175** | 66 | prova real |
| C. Duas sessões, mesma conta | 237 | 110 | não usar |
| D. C com módulos juntos | 421 | 138 | não usar |
| **E. Segunda conta, segunda VPS** | **237** | 110 | conta autorizada |
| E com módulos juntos | 421 | 138 | as duas |

*Esta coluna usa atraso de até 10 s. Na mesma régua e sem lentidão: A 26, B 79, C e E 150, D e E com módulos 207.

## 3. Falhas
80 consultas por hora, 10 h, seis dias sorteados. **Atraso em 95 % dos casos / minutos por dia sem conseguir uma consulta completa.**

| Arquitetura | Dia normal | Dia instável | Conta principal bloqueada 1 h | Servidor principal fora 1 h** | Se um login derrubar a outra sessão |
|---|---|---|---|---|---|
| A. Hoje | 25 s / 4 | 53 s / 23 | 46 min / 67 | 42 min / 64 | igual |
| B | 15 s / 4 | 27 s / 23 | 43 min / 67 | 39 min / 64 | igual |
| C | 0 s / 0 | 4 s / 0 | 43 min / 69 | 37 min / 61 | **11 min / 56** |
| D | 0 s / 0 | 0 s / 0 | 41 min / 63 | 35 min / 61 | **7 min / 56** |
| **E** | 0 s / 0 | 4 s / 0 | **6 s / 2** | **5 s / 1** | igual |
| E com módulos | 0 s / 0 | 0 s / 0 | 0 s / 1 | 0 s / 1 | igual |

**Só vale se o painel também estiver fora da VPS 1. Hoje ele roda nela.

- **B não melhora a disponibilidade.** Uma queda para o atendimento como hoje; só a fila anda mais rápido.
- **O bloqueio da conta é o que separa C de E.** A segunda sessão da mesma conta não ajuda em nada nesse dia.
- **"Dia instável"** usa a taxa de quedas de 01 a 15/12; o normal, a de novembro.

## 4. O protótipo
Administra as sessões em memória, com dados fictícios. 26 testes, com 12 consultas disputando duas sessões enquanto elas expiram e renovam.

| Função | Regra |
|---|---|
| Seleção | a sessão válida menos ocupada; uma consulta em andamento não troca |
| Reserva exclusiva | uma por sessão, ou uma por módulo |
| Liberação | só quem tem a reserva solta; repetir não atinge a próxima |
| Renovação | espera até 30 s quem está lendo; uma por conta e uma por servidor de cada vez |
| Geração | mudou durante a leitura: descarta. Notícia de uma sessão antiga não derruba a nova |
| Limite de login | três por hora **por conta**, somando as sessões dela |
| Credencial recusada | trava a conta até uma pessoa liberar; a outra conta segue |
| Mesma conta em duas sessões | recusada; só o ensaio pode ligar |

### Achado que vale para a fila atual
**Uma reserva com prazo não basta.** Se um pedido ao SIAA demora mais que o prazo, outra consulta pega a vez e o pedido atrasado troca o aluno dela. A geração não muda e a consulta entrega a pessoa errada.

O protótipo reproduz o caso e o evita com uma regra: **antes de cada pedido, conferir se o tempo máximo dele cabe no prazo da reserva.** Entrou no contrato como exigência. Não verifiquei se a fila do painel tem essa situação; é uma pergunta para a revisão dela.

## 5. Riscos
| Risco | Onde | Resposta |
|---|---|---|
| Mistura de alunos | B e E com módulos | prova real, releitura em uso e volta automática ao modo atual |
| MFA ou perda da conta principal | C e D | não usar |
| Subir a segunda VPS com a conta principal | E | trava descrita em [SEGUNDA-SESSAO.md](SEGUNDA-SESSAO.md) |
| Quedas ao mesmo tempo nas duas sessões | E | não sabemos a frequência; o ganho real pode ser menor. Medir em 5 dias sem uso |
| SIAA mais lento com leituras juntas | todas menos A | medir na prova; os ganhos caem mais da metade em alguns casos |
| Mais um servidor para cuidar | E | vigilância cruzada e a mesma versão nas duas |

## 6. Limites
- Quedas independentes entre as duas sessões são suposição. Os dois módulos já caem juntos mais do que o acaso explica.
- A simulação de falhas não inclui cadastro, disciplinas nem lotes; por isso os atrasos são menores que os da seção 2.
- O protótipo guarda tudo em memória. Em produção as reservas precisam estar no banco do painel.
- Para refazer a tabela: `python comparar.py 80`, cerca de 15 s.
