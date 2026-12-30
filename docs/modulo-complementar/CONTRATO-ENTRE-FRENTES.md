# Contrato entre a infraestrutura do SIAA e a frente do módulo complementar

Versão 2, **proposta de 30/12/2026, não implementada**. Substitui a versão 1 da frente complementar depois do aceite das duas. Motivos em [PARECER.md](PARECER.md).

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
| `POST /complementares/executor/sondar` | executor | `aguardar` ou `coletar`, com id, módulo e prazo |
| `POST /complementares/<modulo>/sessao` | executor | publicar, com `publicacao_id` |
| `POST /complementares/executor/concluir` | executor | resultado; repetir o mesmo não muda nada |
| `GET /complementares/<modulo>` | painel | estado, idade, `geracao` e motivo. Sem cookie |
| `GET /complementares/<modulo>/sessao` | painel, já com a vez na fila | cookie e `geracao` |
| `POST /complementares/<modulo>/expirada` | painel | avisar que a `geracao` usada expirou |
| `POST /complementares/<modulo>/suspensao` | administrador | suspender ou liberar |

Estado em arquivo e trava próprios. A API lê o estado da renovação, mas nunca escreve nele por causa do complementar.

### Bloco opcional em `GET /sessao/estado`
```json
"complementares": {
  "<modulo>": {
    "estado": "publicada",
    "pode_tentar": true,
    "geracao": "3f0c…",
    "publicada_em": "2027-01-11T12:40:00Z",
    "motivo": null
  }
}
```
Estados: `nunca_publicada`, `publicada`, `expirada`, `suspensa`. Sem ping, `publicada` **não** quer dizer válida: por isso o campo é `pode_tentar`, e não `pode_iniciar`. Quem não conhece o bloco o ignora. `versao` continua 1.

## 6. Resultados e suspensão

| Resultado | Efeito |
|---|---|
| `ok` | publica; zera a contagem de falhas |
| `portal_nao_autenticado`, `sessao_expirada`, `indisponivel_siaa` | espera a próxima renovação; não conta como falha |
| `falha_interface`, `prazo`, `interrompida` | conta. Duas seguidas suspendem |
| `sem_permissao` | **suspende na primeira** |
| `inicio_nao_confirmado` | **suspende na primeira**, mesmo com a sessão publicada |
| Queda de um essencial em até 60 min | na fase de teste, suspende e registra para análise |

Só uma pessoa libera. O alerta tem tipo próprio e nunca usa o texto de renovação bloqueada.

## 7. Cookies
- Arquivo próprio, com as mesmas permissões dos atuais. Nunca em log, tela, PR ou histórico: só a impressão.
- O cookie complementar só vai para o caminho da aplicação dele. O dos essenciais nunca é usado para ele.
- **Contingência manual:** só com sessão tirada do portal que o executor já mantém aberto, com `prova.lock` e autorização. **Nunca de um novo login na conta principal**, em nenhum navegador ou computador.
- Se for confirmado que divide a sessão com Inscrições, só um dos dois é usado por vez.

## 8. Consumo no painel
- Uma operação por vez, na fila única da sessão. Prioridade abaixo do atendimento.
- Antes de cada leitura: estado, vez na fila, estado de novo e cookie com a mesma `geracao`.
- Cada leitura refaz a seleção desde o início e confere o que a tela devolveu. Diferente do pedido, descarta.
- `geracao` mudou no meio: descarta.
- Expirou: avisa a API e para até a `geracao` mudar. **Não** marca Acadêmico nem Financeiro como expirados.
- Pedido sem resposta: a sessão espera 180 s. O valor é suposição.
- Uma aprovação da prova Acadêmico × Financeiro não autoriza o complementar em paralelo.

## 9. Repositório público
Podem entrar: rotas, estados, prazos e código genérico. **Não podem:** nomes de menu e tela, endereços, campos, capturas e dados do painel. Eles ficam em arquivo privado, montado só para leitura. O executor aceita dele apenas textos de menu e de reconhecimento, com formato conferido; nunca código. Arquivo ausente ou inválido mantém o recurso desligado.

## 10. Aceite antes de ligar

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
| Logs, respostas e PR | sem cookie, conta, tela ou dado pessoal |

## 11. Etapas

| # | Etapa | Dona | Depende de |
|---|---|---|---|
| 1 | Aceite deste contrato | as duas | revisão do Codex e do usuário |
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
