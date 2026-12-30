# Comparação das arquiteturas

30/12/2026. Resultado **simulado**, com o protótipo `sessoes_prototipo.py`. Nenhum número daqui foi medido com duas sessões reais.

## 1. Decisão e ordem
**Decidido em 30/12:** duas contas diferentes, em contêineres separados, começando na **mesma VPS** (E1). A segunda conta virá no futuro; até lá tudo funciona com uma. O código está em rascunho: API em [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139), executor em [eduit-insights#140](https://github.com/luanvillasboas14/eduit-insights/pull/140).

1. **B: Acadêmico e Financeiro juntos.** Quase dobra a capacidade sem login novo. Investigação separada, depende da [prova real](https://github.com/luanvillasboas14/eduit-insights/pull/137).
2. **E1: segunda conta, mesma VPS.** Continua atendendo se a conta principal travar.
3. **E2: levar a segunda conta para outra VPS,** quando a queda do servidor justificar o custo. Não exige mudar o código.
4. **C e D, na mesma conta: descartadas.**

## 2. Capacidade
Consultas por hora com atraso de até 30 s em 95 % dos casos ([README](README.md), seção 6).

| Arquitetura | Capacidade | Se leituras juntas atrasarem 30 %* | Precisa de |
|---|---|---|---|
| A. Hoje | 91 | 26 | – |
| **B. Acadêmico e Financeiro juntos** | **175** | 66 | prova real |
| C. Duas sessões, mesma conta | 237 | 110 | descartada |
| D. C com módulos juntos | 421 | 138 | descartada |
| **E1 ou E2. Segunda conta** | **237** | 110 | conta autorizada |
| E1 ou E2 com módulos juntos | 421 | 138 | as duas |

*Esta coluna usa atraso de até 10 s. Na mesma régua e sem lentidão: A 26, B 79, C e E 150, D e E com módulos 207.

E1 e E2 empatam porque a consulta é só HTTP: o tempo é gasto no SIAA, não na VPS. O simulador não inclui disputa de CPU durante uma renovação.

## 3. Falhas
80 consultas por hora, 10 h, seis dias sorteados. **Atraso em 95 % dos casos / minutos por dia sem conseguir uma consulta completa.**

| Arquitetura | Dia normal | Dia instável | Conta principal bloqueada 1 h | Servidor principal fora 1 h** | Se um login derrubar a outra sessão | Só a primeira conta existe |
|---|---|---|---|---|---|---|
| A. Hoje | 25 s / 4 | 53 s / 23 | 46 min / 67 | 42 min / 64 | igual | igual |
| B | 15 s / 4 | 27 s / 23 | 43 min / 67 | 39 min / 64 | igual | igual |
| C | 0 s / 0 | 4 s / 0 | 43 min / 69 | 37 min / 61 | **11 min / 56** | 25 s / 4 |
| D | 0 s / 0 | 0 s / 0 | 41 min / 63 | 35 min / 61 | **7 min / 56** | 15 s / 4 |
| **E1. Mesma VPS** | 0 s / 0 | 4 s / 0 | **6 s / 2** | **37 min / 61** | igual | **25 s / 4** |
| E1 com módulos | 0 s / 0 | 0 s / 0 | 0 s / 1 | 35 min / 61 | igual | 15 s / 4 |
| **E2. Duas VPS** | 0 s / 0 | 4 s / 0 | **6 s / 2** | **5 s / 1** | igual | 25 s / 4 |
| E2 com módulos | 0 s / 0 | 0 s / 0 | 0 s / 1 | 0 s / 1 | igual | 15 s / 4 |

**Só vale se o painel e o gestor também estiverem fora da VPS 1. Hoje o painel roda nela, então na prática E2 ganha pouco nessa coluna.

- **E1 protege contra conta bloqueada e sessão expirada. Não protege contra a queda do servidor.**
- **Sem a segunda conta, E1 é igual a hoje.** Nada piora enquanto ela não chega.
- **B não melhora a disponibilidade.** Só a fila anda mais rápido.
- **Com 200 consultas por hora,** A chega a 2 min de atraso, B a 31 s, E1 e E2 a 13 s, com módulos juntos a 4 s.
- **"Dia instável"** usa a taxa de quedas de 01 a 15/12; o normal, a de novembro.

### Mesma VPS ou duas
| | E1. Mesma VPS | E2. Duas VPS |
|---|---|---|
| Memória | +0,9 GB parado, até +3,6 GB se renovarem juntas; há 10,1 GB disponíveis | 4 GB livres na segunda |
| CPU | renovações juntas: média 2,0, pico 3,5 de 4 núcleos. **Precisam revezar** | independentes |
| Volumes, perfis, credenciais, portas | separados por contêiner | separados por máquina |
| Rede | interna entre as APIs; publicação por HTTPS | HTTPS |
| Reinício ou limpeza do servidor | **para as duas** | para uma |
| Renovação | 07:30 e 07:40, com revezamento | 07:30 e 07:40 |
| Operação | um servidor | dois para atualizar e vigiar |

## 4. O protótipo
Administra as sessões em memória, com dados fictícios. 46 testes, com 12 consultas disputando duas sessões enquanto elas expiram e renovam.

| Função | Regra |
|---|---|
| Seleção | a sessão válida menos ocupada; uma consulta em andamento não troca |
| Reserva exclusiva | uma por sessão, ou uma por módulo |
| Liberação | só quem tem a reserva solta; repetir não atinge a próxima |
| Renovação | espera até 30 s quem está lendo; uma por conta e uma por servidor de cada vez |
| Geração | mudou durante a leitura: descarta. Notícia de uma sessão antiga não derruba a nova |
| Sessão caiu, servidor saiu ou confirmação venceu | a reserva para de valer para pedir e para entregar |
| Pedido sem resposta | quarentena de 180 s, que nem a renovação encerra |
| Limite de login | três por hora **por conta**, somando as sessões dela |
| Credencial recusada | trava a conta até uma pessoa liberar; a outra conta segue |
| Mesma conta em duas sessões | recusada; só o ensaio pode ligar |

### Defeito achado na revisão do Codex, corrigido
Depois de `expirou()`, a reserva existente continuava podendo pedir e entregar. Reproduzido. O mesmo acontecia com servidor fora, conta bloqueada e confirmação vencida. Agora a reserva guarda a geração e a contagem de quedas, e confere as duas em cada passo. Antes da correção, 21 dos testes novos falhavam.

### Tempo esgotado não encerra o pedido no SIAA
Quando o nosso lado desiste, o SIAA pode continuar processando e trocar o aluno **depois** que outra consulta pegou a sessão. Por isso:
- cada pedido tem um número, e só a resposta com esse número o encerra. Repetida ou atrasada não muda nada;
- soltar ou vencer a reserva com pedido aberto põe a sessão em quarentena, ou só o módulo, quando a reserva é por módulo;
- os 180 s são **suposição**: três vezes o maior tempo de espera do cliente atual, 60 s. Ninguém mediu quanto o SIAA leva.

### Achado que vale para a fila atual
**Uma reserva com prazo não basta.** Se um pedido ao SIAA demora mais que o prazo, outra consulta pega a vez e o pedido atrasado troca o aluno dela. A geração não muda e a consulta entrega a pessoa errada.

O protótipo reproduz o caso e o evita com uma regra: **antes de cada pedido, conferir se o tempo máximo dele cabe no prazo da reserva.** Entrou no contrato como exigência. Não verifiquei se a fila do painel tem essa situação; é uma pergunta para a revisão dela.

## 5. Riscos
| Risco | Onde | Resposta |
|---|---|---|
| Mistura de alunos | B e as com módulos | prova real, releitura em uso e volta automática ao modo atual |
| MFA ou perda da conta principal | C e D | não usar |
| Subir o segundo executor com a conta principal | E1 e E2 | trava implementada em [eduit-insights#140](https://github.com/luanvillasboas14/eduit-insights/pull/140), sem uso real |
| Queda ou limpeza da VPS para as duas contas | E1 | aceito por ora; E2 resolve |
| Quedas ao mesmo tempo nas duas sessões | E1 e E2 | não sabemos a frequência; o ganho real pode ser menor. Medir em 5 dias sem uso |
| SIAA mais lento com leituras juntas | todas menos A | medir na prova; os ganhos caem mais da metade em alguns casos |
| Mais um servidor para cuidar | E2 | vigilância cruzada e a mesma versão nas duas |

## 6. Limites
- Quedas independentes entre as duas sessões são suposição. Os dois módulos já caem juntos mais do que o acaso explica.
- A simulação de falhas não inclui cadastro, disciplinas nem lotes; por isso os atrasos são menores que os da seção 2.
- O protótipo guarda tudo em memória. A versão de [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139) guarda em arquivo, e ninguém a usa ainda.
- Para refazer a tabela: `python comparar.py 80`, cerca de 15 s.
