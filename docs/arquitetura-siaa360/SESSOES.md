# Capacidade das sessões do SIAA

29/12/2026. Offline: sem login, consulta real ou mudança em produção. Histórico usado: 16/11 a 27/12.

## 1. Resposta

| Pergunta | Resposta | Grau |
|---|---|---|
| Uma conta pode ter duas sessões independentes no **mesmo módulo**? | Não sabemos. Nada do que vimos impede, nada comprova | Lacuna |
| Um login novo derruba o **outro módulo**, já vivo? | Não de imediato: 23 de 23 continuaram vivos | Comprovado no histórico |
| Dois executores podem usar a mesma conta ao mesmo tempo? | Não é seguro: o Windows App leva os dois à mesma área remota | Documentado pela Microsoft |
| Acesso remoto concorrente na mesma conta já deu problema? | **Sim:** novos pedidos de MFA e dificuldade de acesso, várias vezes | Relato da operação, 30/12; sem registro técnico guardado |
| Dois conjuntos completos, com contas diferentes, ficam isolados? | Sim, do nosso lado | Comprovado offline |
| O servidor atual comporta mais sessões? | Memória para até 4 no total; CPU só com renovações em horários separados | Calculado |

**Recomendação:**
1. **Acadêmico e Financeiro juntos, com as sessões que já existem.** Não precisa de login novo. É a prioridade.
2. **Segunda conta autorizada, com um conjunto completo,** começando na mesma VPS (decidido em 30/12).
3. **Duas sessões na mesma conta: só em ensaio offline.** A estabilidade da conta principal vem antes de qualquer ganho.

## 2. O que diz a regra da instituição

Não temos nenhum texto sobre sessões simultâneas ou uso automatizado. Ausência de bloqueio técnico não é autorização.

**Perguntas para a TI da instituição:**
1. A conta usada pela automação pode ficar com mais de uma sessão aberta no SIAA? Quantas?
2. Podemos receber uma segunda conta, própria para a automação, só com leitura de Consulta Acadêmica e Tesouraria?
3. Existe limite de sessões por usuário no portal, no F5 ou nos módulos? Ao passar dele, a sessão nova é recusada ou a antiga cai?
4. Qual é o tempo máximo de uma sessão, com e sem uso?
5. Há limite de pedidos por minuto que devemos respeitar?
6. Existe API ou relatório oficial para consultas em lote?

## 3. Um login novo invalida a sessão anterior?

### Por camada
| Camada | O que se sabe | Efeito de um segundo login |
|---|---|---|
| Microsoft Entra | A documentação lista as causas de revogação: troca ou redefinição de senha, revogação pelo usuário ou administrador, saída. Login novo não está na lista. Não achei limite de sessões simultâneas | Não deve derrubar. A instituição pode ter regra própria |
| Windows App (Azure Virtual Desktop) | Quem já tem sessão no conjunto de máquinas volta para ela ao conectar de novo | **Dois executores disputariam o mesmo Edge remoto** |
| F5, na entrada do SIAA | Existe um limite por usuário, ajustável. O padrão do fabricante é sem limite. O valor usado aqui é desconhecido | Desconhecido |
| Portal do SIAA | Logins novos não derrubaram os módulos vivos | Ver abaixo |
| Módulos (JSESSIONID) | Cada módulo tem o seu, e cada um guarda um aluno aberto | Um cookie copiado é a **mesma** sessão. Só um login em outro navegador isolado pode criar outra |

Fontes: [Microsoft, sessões no Azure Virtual Desktop](https://learn.microsoft.com/en-us/azure/virtual-desktop/configure-host-pool-load-balancing); [Microsoft, revogação de tokens](https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens); [Microsoft, duração de sessões](https://learn.microsoft.com/en-us/entra/identity/conditional-access/concept-session-lifetime); [F5, limite de sessões por usuário](https://techdocs.f5.com/kb/en-us/products/big-ip_apm/manuals/product/apm-network-access-13-0-0/11.html).

### O experimento que já aconteceu
Em algumas renovações o executor fez login para um módulo enquanto o outro seguia vivo e não foi trocado. O keepalive continuou sondando esse outro.

| Situação | Casos | Vivo na primeira sonda | Vivo 55 min ou mais | Quedas em 1 h | Esperadas pela taxa normal |
|---|---|---|---|---|---|
| Login com credencial; Acadêmico vivo | 8 | 8 | 5 | 3 | 1,2 |
| Login com credencial; Financeiro vivo | 15 | 15 | 14 | 1 | 0,5 |
| Sem credencial; Acadêmico vivo | 5 | 5 | 3 | 2 | 0,8 |
| Sem credencial; Financeiro vivo | 16 | 15 | 15 | 1 | 0,6 |

- Em 18 casos o log comprova a senha enviada ao próprio SIAA: 18 vivos na primeira sonda, e um deles por mais 11,8 h.
- **O módulo não depende do login que o criou.** Um login novo da mesma conta não o encerrou.
- **Há um sinal fraco de quedas a mais na hora seguinte:** 7 contra 3,1 esperadas (p = 0,04). Aparece com e sem credencial, então aponta mais para a navegação do executor do que para o login. São poucos casos.

### O que isso não prova
- **Que logins novos são seguros para a conta.** O histórico mostra que o outro módulo sobreviveu, em execuções seguidas de um único executor. A operação relata MFA e dificuldade de acesso quando há acessos **concorrentes**. São situações diferentes, e o relato pesa mais: o prejuízo seria a conta principal.
- **Duas sessões do mesmo módulo.** Quando um módulo vivo é trocado, o keepalive passa a sondar só a versão nova. A antiga nunca mais foi observada.
- **Uso ao mesmo tempo.** Os casos são de sobrevivência, não de consultas simultâneas.

Para fechar a lacuna é preciso um login real a mais, com autorização. Protocolo na seção 7.

## 4. Arquitetura com várias sessões

Uma **sessão de infraestrutura** é um conjunto completo e separado:

```
conta autorizada -> executor (perfil, segredos, estado) -> session-api + keepalive + alertas (volume, token) -> consumidor
```

### Isolamento
| O que | Hoje | Por sessão |
|---|---|---|
| Cookies, histórico, renovação, agenda e travas | um volume | um volume cada |
| Token de acesso | um | um cada; o de uma é recusado na outra |
| Navegador, perfil e segredos | um executor | um executor cada |
| Aluno aberto no SIAA | por JSESSIONID | por JSESSIONID, um por módulo |

`ensaio_duas_sessoes.py` sobe duas session-api completas com cookies falsos e sem rede externa. Passaram as 7 verificações: cookie próprio, token recusado na outra, renovação pedida só em uma, trabalho entregue só ao executor dela, estado da outra intacto, queda de uma sem efeito na outra e nenhum arquivo cruzado.

Separar por instância é melhor do que pôr várias sessões em uma session-api. O código guarda estado em arquivos com nome fixo; misturar sessões exigiria mudar todas as gravações e criaria uma falha comum.

### Renovação individual
- Cada session-api mantém agenda, episódio, limites e bloqueio próprios. Nada muda nas regras de autenticação.
- **Horários separados:** a principal continua às 07:30; a segunda às 07:40; depois 07:50 e 08:00. A renovação leva 3,8 min na mediana, 6,1 no p90 e 8,0 no máximo.
- No meio do dia, duas podem cair juntas. Com 2 sessões isso é aceitável. Com 3 ou mais, é preciso uma trava de servidor: um executor em renovação por vez.
- Se um dia houver duas sessões da **mesma conta**, os limites de login têm de ser contados por conta, não por instância. Sem isso, os limites dobrariam na prática.

### Distribuição
A infraestrutura **informa** o estado de cada sessão; o consumidor escolhe e garante o uso exclusivo. Regra sugerida: a sessão válida menos ocupada, sem trocar no meio de uma consulta.
Só pode haver um consumidor por sessão. A `insights-api` usa os mesmos cookies: ou continua sem uso, ou passa pela mesma trava.

### Falhas
| Falha | Afeta | O que acontece |
|---|---|---|
| Expiração de um módulo | esse módulo, nessa sessão | renova sozinho; as outras atendem |
| Login recusado ou bloqueado | essa conta | para e espera uma pessoa; as outras atendem |
| Executor ou session-api fora | essa sessão | as outras atendem |
| Servidor, rede ou SIAA fora | **todas** | ter mais sessões não ajuda |

Os módulos caem juntos mais do que o acaso explica (4 de 9 quedas do Financeiro), logo existe causa comum no SIAA. Duas sessões não dividem a indisponibilidade pela metade, e o ganho real só será conhecido medindo.

### CPU e memória
Leitura única em 29/12, sem renovação em curso, e medição da renovação de 27/12:

| Peça | Parada | Renovando |
|---|---|---|
| Executor | 0,66 a 0,75 GB; 2 a 15 % de um núcleo | até 2,06 GB; 0,98 núcleo em média, pico de 1,77 |
| session-api, keepalive e alertas | 0,11 GB; perto de zero | igual |

O servidor tem 4 núcleos, 15,6 GB e 10,1 GB disponíveis.

| Sessões no total | Memória a mais, paradas | Se todas renovarem juntas: memória a mais | CPU: média / soma dos picos |
|---|---|---|---|
| 2 | 0,9 GB | 3,6 GB | 2,0 / 3,5 de 4 |
| 3 | 1,7 GB | 5,7 GB | 2,9 / 5,3 de 4 |
| 4 | 2,6 GB | 7,9 GB | 3,9 / 7,1 de 4 |

- **O limite é a CPU na renovação.** Com falta de CPU, a leitura de tela já ficou várias vezes mais lenta. Por isso os horários separados são obrigatórios a partir de 3 sessões e recomendados com 2.
- O disco não preocupa: a imagem é compartilhada e há 65 GB livres.
- Cada sessão também dobra os pings ao SIAA: um por módulo a cada 5 a 8 min.

### O que falta no código para a segunda conta
| Ponto | Situação |
|---|---|
| Conta e link do recurso | já vêm da configuração |
| Endereço de publicação no executor | fixo no código; precisa aceitar uma lista fechada |
| Pasta de segredos, portas 5056, 5057 e 6080, nome na rede interna | fixos nos Compose; precisam variar por instância |
| `insights-api` | não deve subir na segunda instância |
| Trava de renovação por servidor | não existe; só necessária com 3 ou mais |
| Estado para o consumidor | parcial; ver [CONTRATO-SESSOES.md](CONTRATO-SESSOES.md) |

Em 30/12 isso foi preparado em rascunho, desligado: [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139) e [eduit-insights#140](https://github.com/luanvillasboas14/eduit-insights/pull/140). A trava de renovação por servidor entrou já com duas contas.

## 5. Uma ou mais contas

| | Uma conta, uma sessão (hoje) | Uma conta, duas sessões | Duas contas |
|---|---|---|---|
| Autorização | existente | não será pedida: só ensaio offline | precisa ser pedida |
| Comprovação técnica | sim | falta o mesmo módulo | falta a prova com a conta nova |
| Montagem | pronta | dois perfis isolados no mesmo Edge remoto; o executor não faz isso | repetição do conjunto atual |
| Conta bloqueada | para tudo | **para tudo** | a outra atende |
| Logins por dia, por conta | 1 ou mais | o dobro | igual a hoje |

## 6. Alternativas

| Opção | Ganho simulado* | Risco | Decisão |
|---|---|---|---|
| Continuar com uma sessão | 91 consultas/h | fila longa em horário cheio | manter até a próxima etapa |
| Acadêmico e Financeiro juntos | 175 | mistura, se a prova falhar | provar primeiro |
| **Segunda conta** | 237 | mais uma automação para operar | **recomendada** |
| Segunda conta e módulos juntos | 421 | soma dos dois | depois das duas provas |
| Mesma conta, duas sessões | 237, se funcionar | MFA e perda de acesso já relatados; um bloqueio para as duas | **só ensaio offline** |
| Copiar cookies ou trocar o JSESSIONID à mão | nenhum | mistura de alunos | descartada |
| Dois executores com a mesma conta | nenhum | disputa da mesma tela remota | descartada |
| API ou relatório oficial | não medido | depende da instituição | pedir junto, para lotes |

*Consultas por hora com atraso de até 30 s em 95 % dos casos, no modo conferência. Detalhe em [README.md](README.md), seção 6.

## 7. Ordem recomendada

1. **Fazer a prova Acadêmico + Financeiro** ([protocolo](PROVA-PARALELISMO.md)). Não precisa de login novo.
2. **Enviar as perguntas à instituição** e pedir a segunda conta. A pergunta 1 serve só para conhecer a regra, não para usar duas sessões na conta principal.
3. **Publicar o estado das sessões** conforme o contrato, com uma sessão só. Não muda o comportamento atual.
4. **Com a conta aprovada:** montar o conjunto desligado, fazer um login supervisionado, observar 5 dias sem consumidor e então rodar a prova no mesmo módulo com duas sessões.
5. **Terceira e quarta sessões** só com necessidade medida e com a trava de renovação.

**Duas sessões na mesma conta: sem prova real.** A versão anterior deste documento trazia um roteiro com um login a mais em um perfil isolado. Ele foi retirado em 30/12, depois do relato de MFA e perda de acesso com acessos concorrentes.

## 8. Limites
- O histórico é de uma conta só e de um período instável do Acadêmico.
- O consumo parado é uma leitura única; o da renovação vem de uma execução.
- A regra do Windows App vem da documentação. A configuração da instituição pode ser diferente.
- Os valores do F5 e das políticas da instituição são desconhecidos.
