# Contrato entre a infraestrutura do SIAA e a frente do módulo complementar

Versão 3, **30/12/2026, não implementada**. A versão 2 teve aceite técnico da frente complementar, com um adendo (commit local c099dc6 dela). Esta versão incorpora os sete itens do adendo e uma correção do Codex. Motivos da arquitetura em [PARECER.md](PARECER.md).

As regras das seções 6 a 9 têm um modelo executável, [modelo_transicoes.py](modelo_transicoes.py), e uma [matriz de cenários](MATRIZ-DE-CENARIOS.md). O modelo **não é a API**.

**Muda em relação ao adendo. Precisa de um novo aceite da frente complementar:**
1. `ja_suspenso` **sobe** `revisao` e `revisao_suspensao` quando a negativa é nova.
2. Resposta repetida traz `repetida` e `estado_atual` (seção 8).
3. `sem_permissao` e `inicio_nao_confirmado` suspendem mesmo que uma pessoa tenha liberado durante a coleta.
4. O bloqueio local e o aviso pendente do painel sobrevivem ao reinício.
5. Entram `conta` e `modulo` na resposta, e os resultados `pedido_conflitante`, `pedido_invalido` e `estado_ocupado`.

## 1. Princípios
1. Acadêmico e Financeiro vêm primeiro. Na dúvida, o complementar não roda.
2. O complementar **nunca** faz login, responde MFA, pede renovação ou sai do portal.
3. Falha dele nunca muda estado, tentativa, orçamento, alerta ou disponibilidade dos essenciais.
4. Desligado, tudo se comporta como hoje.
5. Só leitura. O que grava no SIAA está fora deste contrato.

## 2. Quem faz o quê

| Assunto | Infraestrutura | Frente complementar | Dona da fila do painel |
|---|---|---|---|
| Login, MFA, cofres, renovação, keepalive | **faz** | não toca | não toca |
| API `/complementares`, arquivo e limites | **faz** | revisa | — |
| Executor: laço, travas, prazo, volta ao Início, publicação | **faz** | revisa | — |
| Reconhecer a tela e validar a sessão do módulo | integra e revisa | **faz**, com testes offline | — |
| Configuração privada da tela | monta no servidor | **escreve** | — |
| Leitura dos dados e card no painel | — | **faz** | revisa |
| Turno do complementar na fila | — | pede | **faz** |
| Suspender o complementar | **pode sempre, sem aviso** | pode | pode, no consumo |
| Merge, deploy e provas reais | só com autorização do usuário | idem | idem |

Nenhuma frente altera arquivo da outra. Mudança neste contrato exige aceite das duas.

## 3. Quando pode coletar
Todas as condições, conferidas pela API na hora de entregar o trabalho:
- recurso ligado e módulo sem suspensão;
- última renovação concluída e entregue, **episódio fechado** e os dois essenciais confirmados pelo keepalive depois dela;
- nenhuma execução, pausa ou bloqueio; SIAA disponível;
- agenda aberta, fora de 06:30 às 09:00, a mais de 15 min do fechamento;
- nenhuma prova real marcada para o dia;
- nenhuma tentativa desde a última renovação e menos de 3 no dia.

Na primeira versão não há coleta a pedido. Ela pode entrar depois da fase sem consumidor.

## 4. Coleta no executor
1. O renovador faz a sondagem essencial. Só com resposta `nenhuma` ele chama a sondagem complementar.
2. Pega `prova.lock`. Com segunda conta, tenta a vez **uma vez, sem esperar**. Sem uma delas, desiste.
3. Roda em processo próprio, com login proibido e no modo sem login. O portal precisa aparecer em duas leituras.
4. Entra **só pelo menu**. Nunca por endereço.
5. Copia uma requisição de leitura, valida com uma consulta que não grava e publica.
6. Volta ao Início e confirma.

| Regra | Valor |
|---|---|
| Prazo total, com a volta ao Início | 120 s, 25 s deles reservados para a volta |
| Sinal à API durante a coleta | sondagem essencial a cada 30 s, com `trava_livre=false` |
| Encerramento | pelo renovador e, se ele morrer, por prazo do próprio processo |
| Registros locais | arquivos próprios. Nunca `atual.json` nem `executadas` da renovação |
| Reinício no meio | vira `interrompida`; não refaz |

## 5. Rotas
Desligadas por padrão (404). Mesma autenticação das atuais. `<modulo>` é um nome neutro, definido na configuração.

| Rota | Quem chama | Para quê |
|---|---|---|
| `POST /complementares/executor/sondar` | executor | `aguardar` ou `coletar`, com id, `sequencia` crescente, módulo e prazo |
| `POST /complementares/<modulo>/sessao` | executor | publicar, com `publicacao_id` |
| `POST /complementares/executor/concluir` | executor | resultado; repetir o mesmo não muda nada |
| `GET /complementares/<modulo>` | painel | o estado da seção 6. Sem cookie |
| `GET /complementares/<modulo>/sessao` | painel, já com a vez na fila | o mesmo estado, mais o cookie |
| `POST /complementares/<modulo>/expirada` | painel | avisar sobre a `geracao` usada, com `motivo`: `expirou` ou `acesso_negado` |
| `POST /complementares/<modulo>/suspensao` | administrador | suspender ou liberar, com `pedido_id`; liberar exige `revisao_vista` |

Todas as respostas levam `Cache-Control: no-store`. Estado em arquivo e trava próprios. A API lê o estado da renovação, mas nunca escreve nele por causa do complementar.

### Bloco opcional em `GET /sessao/estado`
```json
"complementares": {
  "<modulo>": {
    "estado": "publicada",
    "pode_tentar": true,
    "geracao": "3f0c…",
    "publicada_em": "2027-01-11T12:40:00Z",
    "motivo": null,
    "conta": "principal",
    "modulo": "<modulo>",
    "revisao": 12,
    "revisao_liberacao": 9,
    "revisao_suspensao": null
  }
}
```
Estados: `nunca_publicada`, `publicada`, `expirada`, `suspensa`. Sem ping, `publicada` **não** quer dizer válida: por isso o campo é `pode_tentar`, e não `pode_iniciar`. Quem não conhece o bloco o ignora. `versao` continua 1.

## 6. Estado e ordem

| Campo | Regra |
|---|---|
| `revisao` | inteiro. Sobe 1 a cada mudança real: publicar, expirar, suspender, **nova ocorrência já suspenso** e liberar. Nunca volta nem se repete |
| `revisao_suspensao` | `revisao` da ocorrência **mais recente** que suspendeu. `null` se não estiver suspenso |
| `revisao_liberacao` | `revisao` da última liberação feita por uma pessoa. `null` se nunca houve. Só a liberação a altera |
| `sequencia` | ordena só os trabalhos entregues ao executor. Uma `sequencia` não é uma `revisao` |

- **A mesma `revisao` é sempre a mesma resposta.** Consumidor que receber duas diferentes com o mesmo número trata como estado desconhecido.
- **Obrigatórios sempre:** `conta`, `modulo`, `estado`, `pode_tentar`, `revisao`, `revisao_liberacao`, `revisao_suspensao`, `geracao`, `publicada_em` e `motivo`. Os que podem ser nulos vêm como `null`, nunca ausentes.

| `estado` | `geracao` e `publicada_em` | `revisao_suspensao` | `pode_tentar` |
|---|---|---|---|
| `nunca_publicada` | nulos | nula | `false` |
| `publicada` | preenchidos | nula | `true` |
| `expirada` | preenchidos | nula | `false` |
| `suspensa` | preenchidos, ou os dois nulos | **preenchida** | `false` |

A resposta é uma fotografia única, tirada dentro da trava. Se não der para montar inteira: 503, nunca uma parte.

## 7. Avisos, suspensão e liberação

### Resultado da coleta (`concluir`)
| Resultado | Efeito |
|---|---|
| `ok` | zera a contagem de falhas |
| `portal_nao_autenticado`, `sessao_expirada`, `indisponivel_siaa` | espera a próxima renovação; não conta como falha |
| `falha_interface`, `prazo`, `interrompida` | conta. Duas seguidas suspendem. Trabalho iniciado antes da última liberação não conta |
| `sem_permissao` | **suspende na primeira** |
| `inicio_nao_confirmado` | **suspende na primeira**, mesmo com a sessão publicada |
| Queda de um essencial em até 60 min | na fase de teste, suspende e registra para análise |

Os dois que suspendem na primeira valem mesmo com liberação no meio: falam do navegador do executor, que os essenciais também usam.

### Aviso do painel (`POST …/expirada`)
**HTTP 200 só quer dizer que o aviso foi lido.** A suspensão é provada por `resultado` igual a `suspensao_aplicada` ou `ja_suspenso`, com `revisao_suspensao`.

| `resultado` | Quando | `revisao` |
|---|---|---|
| `expirada_aplicada` | `expirou`, da geração atual, ainda `publicada` | sobe |
| `suspensao_aplicada` | `acesso_negado` aplicável, módulo não suspenso | sobe |
| `ja_suspenso` | `acesso_negado` aplicável e **novo**, módulo já suspenso | **sobe, e `revisao_suspensao` também** |
| `sem_efeito_geracao_antiga` | `expirou` de geração que não é a atual, já expirada ou de módulo suspenso | não muda |
| `sem_efeito_liberacao_posterior` | `acesso_negado` de geração publicada antes da última liberação | não muda |
| `geracao_desconhecida` | a API não conhece a geração | não muda |

**Negativa aplicável:** a geração foi publicada depois da última liberação, ou nunca houve liberação. Não importa se já existe geração mais nova. Compara-se a `revisao` em que ela foi publicada, nunca a data.

### Liberação
- Só uma pessoa libera, uma vez, em `POST …/suspensao`. Vale para a API e para todos os processos do painel.
- **`revisao_vista` tem de ser igual à `revisao` gravada.** A comparação e a gravação ocorrem dentro da mesma trava. Diferente, para mais ou para menos: `409 estado_mudou`, e nada é liberado.
- A sessão anterior não volta: o estado vira `expirada`, ou `nunca_publicada`, e é preciso uma coleta **iniciada depois** da liberação.
- Módulo não suspenso também pode ser liberado. É o caso da negativa que nunca chegou à API.
- Publicação, coleta, limpeza e reinício nunca liberam.
- O alerta tem tipo próprio e nunca usa o texto de renovação bloqueada.

## 8. Concorrência, repetição e falhas

**Uma operação por vez** por conta e módulo, também entre processos. Ler, decidir e gravar ficam na mesma trava. **A ordem que vale é a da gravação**, não a de chegada nem a do relógio.

| Situação | Quem grava primeiro | Fim |
|---|---|---|
| Negativa e liberação ao mesmo tempo | negativa | a liberação recebe `409 estado_mudou`. Suspenso |
| | liberação | a negativa é de geração anterior: `sem_efeito_liberacao_posterior`. Liberado, mas sem sessão: só uma coleta nova |
| Pessoa abre a tela, chega negativa nova e ela confirma | negativa | `409 estado_mudou`, **mesmo que já estivesse suspenso** |
| Negativa atrasada de geração antiga | sem liberação depois dela | suspende, ou `ja_suspenso` |
| | com liberação depois dela | sem efeito |
| Publicação e suspensão ao mesmo tempo | publicação | publica e em seguida suspende. A sessão deixa de ser entregue |
| | suspensão | `409 modulo_suspenso` |
| Publicação de coleta iniciada antes da liberação, ou que não é a do último trabalho | — | `409 publicacao_atrasada` |

**Limite:** se a sessão foi entregue antes da suspensão, um pedido já enviado ao SIAA não pode ser chamado de volta. Por isso o painel confere o estado de novo antes de cada leitura.

### Repetição
| Pedido | Chave |
|---|---|
| Publicar | `publicacao_id` |
| Suspender e liberar | `pedido_id` |
| Aviso | geração e motivo. `expirou` e `acesso_negado` da mesma geração são avisos diferentes |
| Concluir | trabalho |

- **Mesma chave e mesmo conteúdo:** nada muda, e volta a **resposta original**, com `repetida: true` e `estado_atual`, que traz o estado completo de agora. Vale também para a recusa.
- **Mesma chave e outro conteúdo:** `409 pedido_conflitante`, sem efeito. Uma tentativa nova de liberar leva `pedido_id` novo.
- **Resposta antiga não é estado.** Ela prova o que aquela operação fez. Para decidir se pode ler, vale só `estado_atual`.
- A chave é gravada junto com a mudança e **sobrevive ao reinício**. O conteúdo guardado é a impressão, nunca o cookie.
- `geracao_desconhecida` não é guardada. Avaliar de novo dá a mesma resposta.

### Gravação e estado ilegível
- **Tudo ou nada:** arquivo temporário completo, `fsync`, troca atômica e `fsync` da pasta. Queda antes da troca deixa o estado anterior; depois dela, o novo. Repetir o pedido resolve a dúvida.
- **O cookie é gravado antes, em arquivo da própria geração.** O estado só depois aponta para ele, com a impressão. Cookie sem estado não vale e é apagado na limpeza.
- **Arquivo ausente, cortado, alterado ou de outra conta ou módulo:** `503 estado_ilegivel` em todas as rotas, sem gravar por cima. O arquivo é criado uma vez, na ativação: sumir depois disso é defeito, não primeira vez.
- **Trava ocupada além do prazo:** `503 estado_ocupado`, sem efeito.
- **Conserto só por uma pessoa.** O módulo volta **suspenso**, sem sessão, com `revisao` 1.000.000 acima da maior conhecida. Assim nenhum número já visto se repete.
- Nada disso afeta Acadêmico e Financeiro. O executor trata 503 como `aguardar`.

### Isolamento
Cada conta e módulo tem arquivo, trava, contagem, gerações e pedidos próprios. A conta e o módulo ficam também dentro do arquivo e são conferidos. Geração de um é desconhecida para o outro, e o mesmo `pedido_id` em outra conta é outro pedido. Hoje só existe a conta principal.

### Guarda e limpeza
| O quê | Por quanto tempo |
|---|---|
| Geração, com a `revisao` da publicação e os avisos recebidos | **ao menos 30 dias depois de deixar de ser a atual**. A atual nunca sai |
| Pedidos, publicações e trabalhos | ao menos 30 dias |
| Última `sequencia`, as três revisões e a contagem de falhas | sempre |
| Cookie | só o da geração atual, apagado ao suspender, expirar ou trocar |

- A limpeza não muda a `revisao`.
- **Repetir depois da limpeza é seguro:** liberação antiga recebe `estado_mudou`, publicação antiga recebe `publicacao_atrasada` e negativa antiga recebe `geracao_desconhecida`. Repetir uma **suspensão** tão antiga suspende de novo, que é o lado seguro.
- Negativa pendente por mais de 30 dias pode chegar como `geracao_desconhecida`. O painel continua bloqueado até uma pessoa liberar.

## 9. Cookies
- Arquivo próprio, com as mesmas permissões dos atuais. Nunca em log, tela, PR ou histórico: só a impressão.
- O cookie complementar só vai para o caminho da aplicação dele. O dos essenciais nunca é usado para ele.
- **Contingência manual:** só com sessão tirada do portal que o executor já mantém aberto, com `prova.lock` e autorização. **Nunca de um novo login na conta principal**, em nenhum navegador ou computador.
- Se for confirmado que divide a sessão com Inscrições, só um dos dois é usado por vez.

## 10. Consumo no painel
- Uma operação por vez, na fila única da sessão. Prioridade abaixo do atendimento.
- Antes de cada leitura: estado, vez na fila, estado de novo e cookie com a mesma `geracao`.
- Cada leitura refaz a seleção desde o início e confere o que a tela devolveu. Diferente do pedido, descarta.
- `geracao` ou `revisao` mudou no meio: descarta.
- Expirou: avisa a API e para até a `geracao` mudar. **Não** marca Acadêmico nem Financeiro como expirados.
- Acesso negado: bloqueia na hora, do próprio lado, e avisa a API até ter prova da suspensão. O bloqueio e o aviso pendente **sobrevivem ao reinício** e valem para todos os processos do painel.
- Pedido sem resposta: a sessão espera 180 s. O valor é suposição.
- Uma aprovação da prova Acadêmico × Financeiro não autoriza o complementar em paralelo.

### Na dúvida, não lê e não desbloqueia
| Recebido | Pode ler | Tira o bloqueio |
|---|---|---|
| Campo ausente, tipo errado ou combinação fora da tabela da seção 6 | não | não |
| `estado` ou `resultado` que o consumidor não conhece | não | não |
| 404, 503, outro erro ou sem resposta | não | não |
| Outra conta ou outro módulo | não | não |
| `revisao` menor que a maior já vista | ignora a resposta | não |
| Mesma `revisao` com conteúdo diferente | não | não |
| Completa, `publicada`, sem bloqueio local | **sim** | — |
| Completa, com `revisao_liberacao` maior que a do bloqueio | só se `publicada` | **sim** |

A revisão do bloqueio é a `revisao_suspensao` recebida. Sem ela, é a maior `revisao` vista ao registrar a negativa. `sem_efeito_liberacao_posterior` e `geracao_desconhecida` encerram o reenvio, mas **não** tiram o bloqueio.

## 11. Repositório público
Podem entrar: rotas, estados, prazos e código genérico. **Não podem:** nomes de menu e tela, endereços, campos, capturas e dados do painel. Eles ficam em arquivo privado, montado só para leitura. O executor aceita dele apenas textos de menu e de reconhecimento, com formato conferido; nunca código. Arquivo ausente ou inválido mantém o recurso desligado.

## 12. Aceite antes de ligar

| Teste | Exigido |
|---|---|
| Complementar expira, falha, trava ou é morto | estado da renovação igual, **exceto o bloco `executor`**; nenhum episódio, tentativa ou alerta essencial |
| Tela pede senha ou código, inclusive já preenchidos | zero leituras dos cofres e zero envios |
| Renovação necessária durante a coleta | começa em até 150 s |
| Renovador morre com a coleta viva | a coleta acaba sozinha no prazo e solta a trava |
| Coleta essencial depois de cada tipo de falha | passa, partindo da tela deixada |
| Resposta de `concluir` ou da publicação perdida | reenvio aceito uma vez, sem nova coleta |
| Vez ocupada por outra conta | desiste na hora, sem incidente |
| Acesso negado | uma tentativa e suspensão |
| Recurso desligado | 404; saída e tempos do executor iguais aos de hoje |
| Volta à versão anterior | arquivos novos ignorados |
| Logs, respostas e PR | sem cookie, usuário da conta, tela ou dado pessoal |
| Estado, avisos, liberação, repetição, reinício e consumo | todas as linhas da [matriz de cenários](MATRIZ-DE-CENARIOS.md), refeitas contra a API verdadeira, com dois processos |

## 13. Etapas

| # | Etapa | Dona | Depende de |
|---|---|---|---|
| 1 | Aceite da versão 3 | as duas | revisão do Codex e do usuário |
| 2 | Leitura no painel contra SIAA simulado | complementar | nada |
| 3 | Prova da mesma sessão (PR 137) | infraestrutura | autorização |
| 4 | Modo sem login, em PR próprio, desligado | infraestrutura | 1 |
| 5 | API complementar, desligada | infraestrutura | 1 |
| 6 | **Prova A:** uma leitura real, com sessão do portal já aberto | complementar, com a infraestrutura | 3 e autorização |
| 7 | Coleta no executor, desligada | infraestrutura, com o reconhecimento da outra frente | 4, 5 e 6 |
| 8 | **Prova B:** uma coleta supervisionada e 60 min de observação | as duas | 7 e autorização |
| 9 | Cinco dias úteis sem consumidor | infraestrutura | 8 |
| 10 | Card para administradores | complementar | 9 e autorização |

O PR 140 não está na lista: continua em espera e será adaptado ao executor quando houver segunda conta.

**Critério para parar a frente:** duas quedas de módulo essencial em até 60 min depois de coletas complementares, ou qualquer pedido de MFA ligado a elas. Volta tudo para desligado até a análise.
