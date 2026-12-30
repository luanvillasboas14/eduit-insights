# SIAA 360: consultas simultâneas e prioridades

29/12/2026. Investigação offline. Nenhuma consulta real, deploy ou mudança em sessão, fila ou código do painel.
A fila e o painel são de outra frente. As seções 4 e 5 são subsídio para ela; este repositório cuida só das sessões.

| Documento | Conteúdo |
|---|---|
| Este | consultas simultâneas, prioridades e capacidade |
| [SESSOES.md](SESSOES.md) | uma ou mais contas, logins novos, várias sessões, consumo e recomendação |
| [PROVA-PARALELISMO.md](PROVA-PARALELISMO.md) | protocolo da prova entre Acadêmico e Financeiro |
| [CONTRATO-SESSOES.md](CONTRATO-SESSOES.md) | o que a infraestrutura vai oferecer ao painel |
| [COMPARACAO.md](COMPARACAO.md) | as cinco arquiteturas: capacidade, falhas e riscos |
| [SEGUNDA-SESSAO.md](SEGUNDA-SESSAO.md) | por que não duas sessões na mesma conta; segunda conta na mesma VPS ou em outra |
| [PROVA-SEGUNDA-CONTA.md](PROVA-SEGUNDA-CONTA.md) | roteiro da prova com a segunda conta |

## 1. Resposta

| Quantas ao mesmo tempo | Na sessão atual | Com mais sessões do SIAA |
|---|---|---|
| 2 | **Só uma no Acadêmico e outra no Financeiro.** Falta prova real | Sim, 2 sessões |
| 3 ou 4 | **Não** | Sim, uma sessão por consulta simultânea |

Duas leituras no **mesmo módulo** da mesma sessão nunca são seguras. O SIAA guarda um aluno aberto por módulo, no servidor.

**Recomendação, nesta ordem:**
1. Corrigir as prioridades da fila. Não depende do SIAA e evita um defeito que campanhas vão disparar (seção 4).
2. Separar a vez por módulo, depois da prova real A. Exige mexer na fila e na consulta, não só ligar uma opção (seção 5).
3. Pedir à instituição uma segunda conta do SIAA. É o que leva a 50 consultores ou mais.

## 2. A sessão compartilhada

| Pergunta | Resposta | Evidência | Grau |
|---|---|---|---|
| Clientes HTTP separados com os mesmos cookies são isolados? | **Não** | Cada busca de 29/12 usou um cliente novo, e a tela abriu na empresa que o cliente anterior deixou | Comprovado no SIAA real |
| A matrícula aberta vaza entre clientes? | **Sim** | Matriz pedida para uma matrícula voltou com 64 linhas; o certo eram 10 (28/12) | Comprovado no SIAA real |
| O ViewState separa as consultas? | **Não** | Com a mesma tela, a troca de empresa é ignorada, com o ViewState original ou o atualizado | Comprovado no SIAA real |
| O cliente consegue uma sessão nova sozinho? | **Não** | O cabeçalho Cookie é fixo: um JSESSIONID novo vindo do servidor é ignorado  | Comprovado offline |
| O contexto de empresa é compartilhado? | **Sim** | Busca sem empresa deixou a tela quebrada para todo o painel | Comprovado no SIAA real |
| Acadêmico e Financeiro têm estados separados? | **Sim** | Cada um tem o próprio JSESSIONID, e cada um reabriu na sua última empresa, sem seguir o outro | Comprovado em sequência |
| Os dois aceitam pedidos ao mesmo tempo? | Provável | Nunca foi exercitado | **Depende da prova A** |

### Os casos pedidos
| Combinação simultânea, na mesma sessão | Seguro? |
|---|---|
| Alunos diferentes, mesmo módulo | Não |
| Graduação e pós, ou empresas diferentes, mesmo módulo | Não: o seletor de empresa é um só |
| EAD e presencial, mesmo módulo | Não. É o pior caso: a busca sem empresa muda a tela de todos |
| Duas matrículas da mesma pessoa, mesmo módulo | Não: foi o caso das 64 linhas |
| Acadêmico de um aluno e Financeiro de outro | Provável; prova A |
| Qualquer combinação em sessões com logins separados | Esperado; prova C |

### A conferência de identidade não basta
O código confere o aluno antes e depois de ler. Isso barra "A, depois B". Não barra "A, depois B, depois A": a leitura traz os títulos de B e a conferência final vê A. Reproduzido com o código real de leitura e SIAA simulado.

Com a trava desligada de propósito (SIAA simulado, uma de três rodadas):

| Cenário | Certas | Incompletas | Dado de outra pessoa |
|---|---|---|---|
| 2 pessoas, mesma sessão | 50 de 50 | 0 | 0 |
| 3 pessoas, mesma sessão | 62 de 75 | 13 | 0 |
| 4 pessoas, mesma sessão | 56 de 100 | 44 | 0 |
| 4 consultas de 2 pessoas, mesma sessão | 91 de 100 | 7 | **2** |
| 4 pessoas, 4 sessões | 100 de 100 | 0 | 0 |

O número varia: 2, 1 e 0 leituras erradas em 100, em três rodadas. Nas sessões separadas o acerto é por construção do simulador.
Com a trava real ligada, a mesma carga deu 240 de 240 certas. A trava é a proteção; a conferência é a segunda barreira.
**Hoje a trava impede isso dentro do painel.** A exceção é perder a conexão do banco no meio de uma leitura: o painel só percebe em até 5 s. Fora da trava ficam o keepalive e a `insights-api`, que não teve nenhuma chamada nas 72 h verificadas em 28/12.

## 3. Paralelismo dentro de uma consulta

| Etapas | Ganho | Situação |
|---|---|---|
| Conferência nas cinco empresas (Acadêmico) junto com os débitos (Financeiro) | 3,7 s de 14,8 s, 25 % | Depende da prova A |
| Vencidos, a vencer e pagos juntos, com o aluno já aberto | 0,2 s de 3,0 s na matrícula medida | Não compensa |
| Duas matrículas da pessoa na Tesouraria | nenhum | Proibido: um aluno aberto por vez |

Abrir a Tesouraria leva 61 % do tempo do Financeiro (3,3 de 5,4 s, uma consulta medida página a página). É o gargalo de cada consulta e não se divide.
Encerrar o modo de conferência das empresas, quando homologado, dá os mesmos 25 % sem concorrência nenhuma.

## 4. Defeito latente nas prioridades atuais

Na fila do painel, cada minuto de espera sobe o pedido um nível. Depois de 2 minutos, um pedido de lote vale como atendimento e, por ser mais antigo, passa na frente.
O lote de hoje pede um aluno por vez e não sofre com isso. Uma campanha que coloque muitos pedidos na fila sofre:

| 30 atendimentos por hora, 1 sessão | Atraso médio | P95 | Máximo |
|---|---|---|---|
| Lote de hoje, fila atual | 1,8 s | 10,8 s | 28 s |
| Campanha com 60 na fila, **atual** | 27 s | 12 s | 863 s |
| Campanha com 60 na fila, nova | 1,6 s | 13 s | 27 s |
| Campanha com 300 na fila, **atual** | 432 s | 3.449 s | 4.466 s |
| Campanha com 300 na fila, nova | 3,1 s | 20 s | 40 s |

Hoje o painel aceita 60 consultas em andamento (12 por pessoa), então o caso de 300 só ocorre se a campanha usar a fila por outro caminho, como o lote usa.
A ordem errada foi confirmada na função real da fila. Os tempos são simulados.
**Até corrigir, nenhuma IA proativa ou campanha deve pôr muitos pedidos de uma vez na fila.**

## 5. Arquitetura proposta

### Vias
Uma via é (sessão, módulo) e atende uma operação por vez. A concorrência é a lista de sessões e a chave "por módulo", ambas por configuração. A fila já aceita várias sessões; falta a trava por módulo.
Uma consulta fica na mesma sessão do começo ao fim, na menos carregada.

**Separar por módulo não é só trocar a chave da trava.** O código atual precisa mudar em quatro pontos:

| Hoje | Problema se os módulos andarem juntos | Mudança |
|---|---|---|
| A marca "tela sem empresa" vale para a sessão, e todo turno novo tenta arrumá-la | Um turno só do Financeiro trocaria o seletor no meio da busca de outra pessoa (confirmado em teste) | Só turno do Acadêmico lê e arruma a marca |
| A consulta roda inteira em um turno | Não há como soltar um módulo e pegar o outro | Dividir em passos: Acadêmico, Financeiro, conferência |
| O Financeiro pergunta a empresa ao Acadêmico quando a Tesouraria não abre | Usaria o Acadêmico sem ter a vez | Soltar o Financeiro, pedir a vez do Acadêmico e voltar |
| A expiração marca a sessão inteira | Queda de um módulo tiraria os dois | Estado por módulo |

### Classes
| Classe | Quem | Regra |
|---|---|---|
| P0 | renovação e manutenção | fecha só a sessão dela; quem está lendo termina antes |
| P1 | consultor e IA em atendimento | primeiro, exceto a cota abaixo; pode usar todas as vias |
| P2 | consultas administrativas | depois do P1 |
| P3 | IA proativa e campanhas | deixa uma via livre para o P1 |
| P4 | lotes | igual ao P3, por último |

- **Nenhuma classe fica parada:** P2 a P4 com mais de 2 min de espera ganham uma vez por minuto, em rodízio entre as classes e sem ocupar a via reservada. A cota é do sistema, não de cada pedido; por isso mil pedidos velhos não atropelam o atendimento. Garante que cada classe ande, não um prazo para cada pedido.
- **Com uma sessão só não há reserva possível.** Um P3 já iniciado segura o P1 por até uma consulta inteira. Por isso o P3 deve ser cortado em passos curtos, um por matrícula.
- **P0 e o keepalive:** hoje a fila não enxerga nenhum dos dois. Proposta: a session-api avisa "vou renovar" e o painel para de iniciar consultas naquela sessão. É mudança nos dois projetos; o contrato está em [CONTRATO-SESSOES.md](CONTRATO-SESSOES.md). Não altera agenda, pings nem limites de login.

### Reaproveitar consultas iguais
- Chave: finalidade, pessoa, matrícula, seções e perfil de acesso. Nunca só o CPF.
- Só leitura completa é reaproveitada. "Atualizar" lê de novo.
- Se um atendente pede o que uma campanha já espera, o pedido sobe para P1.

| Finalidade | Validade sugerida, a confirmar |
|---|---|
| Atendimento | 2 min, como hoje |
| Antes de negociar ou cobrar | sem reaproveitar |
| Contatos, disciplinas e documentos | 30 min |
| Campanha e IA proativa | 24 h, com a data à vista |

### Lotes e reinício
- Tabela própria de itens (aguardando, executando, feito, falhou), com prazo de posse. Se o processo cair, o item volta à espera; na terceira falha, para.
- Pausar impede novos itens e deixa o atual terminar.
- Atendimento perdido no reinício é pedido de novo pela tela, como hoje. Resultado com dado de aluno não vai para o banco.

### Limite de pedidos ao SIAA
Teto de operações por minuto e por sessão, com 30 % guardados para P0 e P1. O SIAA não publica limite, então o valor inicial deve ser o ritmo que já ocorre hoje. Pausa automática dos lotes se a latência dobrar ou surgirem erros 5xx.

### Alternativas
| Opção | Resolve | Custo e risco |
|---|---|---|
| Sessão atual, vez por módulo | de 1,9 a 3 vezes o ritmo atual | mudança média, nos quatro pontos acima; prova A |
| **Segunda conta do SIAA** | 2 simultâneas em qualquer módulo | pedido à instituição; ver [SESSOES.md](SESSOES.md) |
| Segundo login da mesma conta | igual, se o SIAA aceitar | **só ensaio offline:** a operação já teve MFA e perda de acesso; ver [SESSOES.md](SESSOES.md) |
| Copiar cookies ou forçar outro JSESSIONID | não resolve | descartado: não isola, e abrir módulo por endereço já derrubou a sessão |
| API ou relatório oficial | a melhor para P3 e P4 | depende da instituição |

## 6. Capacidade simulada

O simulador reproduz o anterior, que usava o código real da fila, com diferença de até 3 %.
Consulta no modo de conferência (padrão da busca global), mais cadastro e metade com disciplinas.

**Todos clicam no mesmo instante.** Segundos até o resultado, média / P95:

| Processamentos | 5 usuários | 10 | 20 | 50 | 100 |
|---|---|---|---|---|---|
| 1, hoje | 56 / 86 | 90 / 159 | 164 / 291 | 386 / 711 | 756 / 1.407 |
| 2, Acad. e Fin. na mesma sessão | 42 / 60 | 64 / 111 | 113 / 197 | 265 / 474 | 519 / 938 |
| 2 sessões | 30 / 44 | 48 / 81 | 85 / 149 | 196 / 360 | 381 / 706 |
| 2 sessões, por módulo (até 4) | 25 / 40 | 35 / 70 | 60 / 116 | 135 / 266 | 263 / 522 |
| 3 sessões | 22 / 30 | 34 / 64 | 59 / 101 | 133 / 246 | 256 / 470 |
| 4 sessões | 20 / 28 | 28 / 54 | 46 / 82 | 101 / 186 | 194 / 356 |

**Chegadas ao acaso.** Consultas por hora que mantêm o P95 de atraso em até 10 s (entre parênteses, até 30 s):

| Processamentos | Modo conferência | Só global | Se cada leitura junta atrasar as outras 30 % (conferência, 10 s) |
|---|---|---|---|
| 1, hoje | 26 (91) | 41 (116) | 26 |
| 2, Acad. e Fin. na mesma sessão | 79 (175) | 66 (179) | 66 |
| 2 sessões | 150 (237) | 204 (318) | 110 |
| 2 sessões, por módulo (até 4) | 207 (421) | 204 (433) | 138 |
| 3 sessões | 287 (427) | 396 (523) | 175 |
| 4 sessões | 461 (589) | 586 (764) | 219 |

Com 30 % das consultas reaproveitadas, a sessão atual passa de 26 para 38 por hora, e duas sessões, de 150 para 207.
No modo só global, separar por módulo ajuda pouco: quase todo o tempo é da Tesouraria.

**Consultores.** Supondo 4 consultas por hora cada um; o ritmo real ainda não foi medido:

| Consultores | Consultas por hora | Para atraso de até 30 s no P95 | Para até 10 s |
|---|---|---|---|
| 20 | 80 | 1 sessão, no limite | 2 sessões |
| 50 | 200 | 2 sessões | 2 por módulo, no limite, ou 3 |
| 100 | 400 | 2 por módulo ou 3, no limite | 4 sessões |

Antes de 50 consultores a própria fila precisa mudar: hoje ela aceita 60 consultas em andamento no painel inteiro, e cada pedido que espera pergunta ao banco a cada 0,4 s, sob uma trava única (100 esperando são 250 transações por segundo).

## 7. O que está comprovado

| Comprovado | Simulado | Depende de teste real |
|---|---|---|
| Sessão guarda um aluno e uma empresa por módulo | Capacidade, espera e P95 | Acadêmico e Financeiro ao mesmo tempo |
| Clientes separados não isolam | Efeito de campanha no atendimento | Quanto o SIAA desacelera com leituras juntas |
| A trava atual impede mistura dentro do painel (teste offline) | Frequência das misturas sem trava | Duas sessões vivas, com contas diferentes |
| Pedido velho de lote passa na frente | Ganho do reaproveitamento | Ritmo real de uso por consultor |

## 8. Prova real e liberação

O protocolo completo está em [PROVA-PARALELISMO.md](PROVA-PARALELISMO.md).

### Critérios para liberar cada nível
| Nível | Libera | Exige |
|---|---|---|
| 0 | Política nova, 1 por vez | testes da fila e PR aprovado |
| 1 | Acadêmico e Financeiro juntos | provas A, A2 e B; depois 300 pares em uso real só para administradores, cada um **relido sozinho em seguida** e comparado, sem divergência (falha até 1 %, com 95 % de confiança). Sem a releitura, uma troca A-B-A passaria calada |
| 2 | 2 sessões | nível 0, segunda conta, prova C (20 pares no mesmo módulo, uma pessoa em cada sessão), 5 dias sem aumento de quedas |
| 3 e 4 | 3 ou 4 sessões | uma semana no nível anterior; P95 de atraso acima de 10 s que justifique; lentidão do SIAA até 30 % |

**Volta automática ao nível 0:** uma divergência de identidade ou na releitura, ou duas quedas de sessão em um dia. O nível deve ficar no banco, lido a cada vez; em variável de ambiente, voltar exigiria reiniciar o painel.

## 9. Limites deste estudo
- Os tempos vêm de poucas consultas: cinco pessoas em 28/12 e oito em 29/12, uma medição por caso.
- A divisão entre os módulos foi medida em 28/12 e é estimada para a busca global.
- A chegada de consultas e o ritmo por consultor são hipóteses.
- O keepalive não está no simulador.

## 10. Revisão independente
Outro modelo (Claude Sonnet) tentou refutar o estudo, sem ver o raciocínio que levou a ele.

- **Confirmou:** o defeito de prioridade, o furo A-B-A no código real e a conta de confiança das provas. Não achou caminho para o A-B-A com a trava saudável.
- **Corrigido por causa dele:** a separação por módulo parecia mudança pequena; a linha "2 sessões, por módulo" estava errada, porque toda consulta caía na primeira sessão; o protótipo deixava lote ocupar a via reservada e a renovação futura parar o atendimento; faltavam a releitura e a prova A2.

## Arquivos
| Arquivo | Para quê |
|---|---|
| `politica_fila.py`, `test_politica.py` | protótipo das regras P0 a P4, só para a simulação |
| `simulador.py` | capacidade, rajada, prioridade e sensibilidade |
| `detector_mistura.py`, `test_detector.py` | decide se uma leitura da prova trouxe dado de outra pessoa |
| `ensaio_duas_sessoes.py` | duas session-api isoladas, sem rede externa: `python ensaio_duas_sessoes.py ../..` |
| `../../ops/logins_e_sessoes.py` | efeito de logins novos sobre sessões vivas |
| `sessoes_prototipo.py`, `test_sessoes.py` | protótipo: seleção, reserva, renovação e geração de várias sessões |
| `comparar.py` | arquiteturas A a E com quedas, bloqueio de conta e servidor fora |

Os ensaios que usam o código do painel não estão aqui, porque aquele repositório é privado. Por isso os números da seção 2 não podem ser refeitos só com este repositório.
