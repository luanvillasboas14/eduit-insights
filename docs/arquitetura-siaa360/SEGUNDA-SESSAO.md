# Segunda sessão do SIAA: mesma conta ou outra conta

30/12/2026. Offline: sem login, consulta real ou mudança em produção.

## 1. Resposta
| Caminho | Decisão |
|---|---|
| Acadêmico e Financeiro juntos, nas sessões atuais | **prioridade**; não precisa de login novo |
| Segunda conta autorizada em segunda VPS | **o caminho para duas sessões**, depois da autorização da instituição |
| Dois perfis do Edge na mesma conta | **não fazer na prática**; só ensaio offline |

**O motivo principal é a experiência da operação:** acessos remotos concorrentes na mesma conta já causaram novos pedidos de MFA e dificuldade de acesso, várias vezes. A conta principal não pode correr esse risco.

## 2. Um executor com dois perfis do Edge, na mesma conta
| Pergunta | Resposta | Grau |
|---|---|---|
| Dois perfis separam os cookies? | Sim, cada perfil tem os seus | Comportamento normal do navegador; não verificado na máquina remota |
| Isso garante duas sessões do SIAA? | **Não.** Cookies diferentes mostram só que há dois identificadores. É preciso abrir pessoas diferentes em cada um e reler | Não comprovado |
| Os perfis dividem o login da Microsoft? | O Edge usa o login do Windows no perfil em que a pessoa entrou com a conta. Um perfil sem conta tende a pedir login próprio | Documentado para o perfil com conta; o resto é dedução |
| E o MFA? | Em 30/06, um Edge separado pediu MFA **a cada abertura** e a sessão durou pouco | Observado neste projeto (AGENTS.md) |
| A sessão nova derruba a antiga? | Desconhecido no mesmo módulo. Se o F5 limitar sessões por usuário, um teste de 2015 da comunidade do fabricante viu cair a **mais antiga** | Não comprovado |
| Dá para renovar uma de cada vez? | Do nosso lado sim. Cada renovação continua sendo mais um acesso com a mesma conta | Testado no protótipo |
| Os limites de login são por conta? | Têm de ser. Contar por sessão dobraria as tentativas | Regra do protótipo |
| Empresa, aluno e tela ficam separados? | Só se forem duas sessões de verdade no SIAA | Não comprovado |
| Se uma expirar, a outra segue? | Na expiração simples, sim. Se a **conta** travar, param as duas | Simulado |
| A instituição permite? | Não temos regra escrita. As políticas do Edge podem proibir perfil novo, janela privada ou outra pasta de dados | Desconhecido |

**O executor também não está pronto para isso.** Ele lê a tela por imagem e supõe uma janela do Edge. Com duas, um clique poderia ir para a janela errada, inclusive ao digitar a senha. Seria um código novo na parte mais delicada do sistema.

### Criar as duas em sequência e usar depois em paralelo
A ideia evita dois acessos remotos **ao mesmo tempo**, e o uso posterior seria só por HTTP. Mesmo assim não resolve:
- o segundo login acontece com a primeira sessão viva, que é a situação relatada como problema;
- cada queda pede novo login. No simulador, os logins automáticos passam de 0,8 para 1,7 por dia normal, e de 4,7 para 9,3 em dia instável;
- se um login derrubar a mesma tela da outra sessão, uma renovação provoca a seguinte. No simulador isso leva a 11 logins por dia e quase 1 h sem atendimento, pior do que hoje.

### O que seria preciso para reconsiderar
Autorização escrita da instituição, uma conta que **não** seja a principal e nova decisão sua. Até lá não há roteiro de prova real.

## 3. Segunda conta em segunda VPS
```
VPS 1: conta principal -> executor 1 -> session-api 1 -> \
                                                          painel (fila e reservas)
VPS 2: segunda conta   -> executor 2 -> session-api 2 -> /
```

### O que fica separado
| Falha | A outra sessão continua? |
|---|---|
| Conta bloqueada, MFA ou senha vencida | sim |
| Expiração ou renovação | sim |
| Reinício da VPS ou limpeza diária | sim, se não ocorrerem juntos |
| Falta de CPU na renovação | sim |
| **VPS 1 fora** | a sessão sim, **mas o painel roda nela**: o atendimento para do mesmo jeito |
| Provedor com problema geral | não |
| SIAA, F5 ou Microsoft fora | não |

**A segunda VPS não protege o painel.** Para sobreviver à queda da VPS 1, o painel também precisaria rodar em outro lugar. Isso é decisão da frente dele.

### Uma VPS ou duas
| | Segunda conta na mesma VPS | Segunda conta na segunda VPS |
|---|---|---|
| CPU | as renovações não podem coincidir | independentes |
| Incidentes de 26 e 29/12 | param as duas | para uma |
| Operação | um servidor | dois para atualizar, vigiar e copiar |
| Rede | interna | internet: exige HTTPS |

### Requisitos da segunda VPS
Não acessei a máquina. **Falta conferir** plano, sistema, uso atual, região e se há algo rodando nela.

| Item | Mínimo |
|---|---|
| Memória | 4 GB livres. O executor chega a 2,06 GB na renovação; API e keepalive usam 0,11 GB |
| CPU | 2 núcleos livres. O pico medido foi 1,77 |
| Disco | 20 GB livres para imagens, volumes e cópias |
| Rede | API só por HTTPS, com token próprio e acesso restrito ao endereço do painel. Nenhuma porta de tela remota aberta |
| Segredos | da segunda conta apenas. **Nunca copiar senha, TOTP ou perfil da principal** |
| Proteção | executor com `keep=true` e reinício controlado, como no #132 |
| Horário | abertura às 07:40, separada da principal |
| Manutenção | outro horário de limpeza e, se possível, outra região do provedor |
| Vigilância | cada VPS avisa quando a outra some |

### Trava contra o erro mais perigoso
Subir a segunda VPS com a conta principal por engano criaria o acesso concorrente que queremos evitar. O executor precisa:
1. recusar iniciar se a conta não for a daquela instalação;
2. nunca trocar de conta sozinho, nem quando a dele falhar;
3. publicar só na session-api da própria VPS.

### O que muda no código (nada implementado)
| Ponto | Hoje |
|---|---|
| Endereço de publicação | fixo no executor; precisa de uma lista fechada |
| Conta esperada por instalação | vem da configuração, sem a trava acima |
| Rota de estado para o painel | proposta em [CONTRATO-SESSOES.md](CONTRATO-SESSOES.md) |
| Painel | precisa aceitar duas sessões e uma reserva por via; é da frente do painel |

## 4. Fontes
- [Microsoft: identidade e login único no Edge](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-security-identity)
- [Microsoft: criação de perfis](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/browseraddprofileenabled), [janela privada](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/inprivatemodeavailability) e [pasta de dados](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/userdatadir)
- [Comunidade F5: limite de sessões por usuário, 2015](https://community.f5.com/kb/technicalarticles/big-ip-apm-max-sessions-per-user-%E2%80%93-enable-users-to-terminate-a-specified-session/278168)
- O relato de MFA e perda de acesso é da operação, em 30/12. Não localizei registro técnico desses episódios.
