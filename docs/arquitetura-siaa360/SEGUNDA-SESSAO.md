# Segunda sessão do SIAA: mesma conta ou outra conta

30/12/2026. Offline: sem login, consulta real ou mudança em produção.

## 1. Resposta
| Caminho | Decisão |
|---|---|
| Acadêmico e Financeiro juntos, nas sessões atuais | **prioridade**; não precisa de login novo |
| Segunda conta autorizada, **na mesma VPS**, em contêineres próprios | **decidido em 30/12**; a conta virá no futuro |
| Levar a segunda conta para outra VPS | possível depois, sem mudar o código |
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

## 3. Segunda conta
```
VPS 1: conta principal -> executor   -> session-api   -> \
                                                          consumidor
       segunda conta   -> executor 2 -> session-api 2 -> /    (depois, se preciso, em outra VPS)
```
Enquanto a segunda não existe, só a primeira linha roda. A comparação com números está em [COMPARACAO.md](COMPARACAO.md), seção 3.

| Falha | A outra conta continua? Mesma VPS | Duas VPS |
|---|---|---|
| Conta bloqueada, MFA ou senha vencida | sim | sim |
| Expiração ou renovação | sim | sim |
| Falta de CPU na renovação | sim, com revezamento | sim |
| Reinício da VPS, limpeza, incidentes como os de 26 e 29/12 | **não** | sim |
| VPS 1 fora | **não** | a sessão sim, **mas o painel roda nela** |
| SIAA, F5 ou Microsoft fora | não | não |

### O que foi preparado, em rascunho
| Ponto | Onde |
|---|---|
| Conjunto da API por conta, desligado; estado para o consumidor; reservas e quarentena | [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139) |
| Executor por conta, dormente; trava contra a conta errada; destino próprio; revezamento | [eduit-insights#140](https://github.com/luanvillasboas14/eduit-insights/pull/140) |
| Cadastrar, ativar, substituir, desativar e mudar de VPS | `docs/CONTAS-SIAA.md`, no primeiro |

Falta: a conta, a autorização da instituição, um consumidor que use as duas e a prova real.

### Se um dia for para outra VPS
Não acessei a máquina. **Falta conferir** plano, sistema, uso atual e se há algo rodando nela.

| Item | Mínimo |
|---|---|
| Memória e CPU | 4 GB e 2 núcleos livres |
| Disco | 20 GB livres |
| Rede | API só por HTTPS, com token próprio. Nenhuma porta de tela remota aberta |
| Segredos | da segunda conta apenas. **Nunca copiar senha, TOTP ou perfil da principal** |
| Vigilância | cada VPS avisa quando a outra some |

## 4. Fontes
- [Microsoft: identidade e login único no Edge](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-security-identity)
- [Microsoft: criação de perfis](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/browseraddprofileenabled), [janela privada](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/inprivatemodeavailability) e [pasta de dados](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-policies/userdatadir)
- [Comunidade F5: limite de sessões por usuário, 2015](https://community.f5.com/kb/technicalarticles/big-ip-apm-max-sessions-per-user-%E2%80%93-enable-users-to-terminate-a-specified-session/278168)
- O relato de MFA e perda de acesso é da operação, em 30/12. Não localizei registro técnico desses episódios.
