# Matriz de cenários do módulo complementar

Contrato v3, seções 6 a 10. Cada linha é um teste com o mesmo código em [test_modelo_transicoes.py](test_modelo_transicoes.py), contra [modelo_transicoes.py](modelo_transicoes.py).

`python -m unittest test_modelo_transicoes`: 40 testes, sem rede e sem SIAA. **Provam as regras, não a API**, que ainda não existe. A API terá de passar pelas mesmas linhas.

Ponto de partida, salvo indicação: g1 publicada na revisão 1, g2 na 2, sem liberação. Trio = `revisao`, `revisao_liberacao`, `revisao_suspensao`.

## Transições
| # | Cenário | Esperado |
|---|---|---|
| C01 | suspender, liberar, publicar | sobe três vezes; a liberação é a do meio |
| **C02** | negativa de g2, depois de g1, já suspenso | `ja_suspenso`, trio 4, –, 4. Liberar vendo a 3: `409 estado_mudou` |
| C03 | a mesma negativa quatro vezes | uma mudança; volta a resposta original |
| C04 | negativa gravada antes da liberação | 409; continua suspenso |
| C05 | liberação gravada antes da negativa | `sem_efeito_liberacao_posterior`; sem sessão até nova coleta |
| C06 | negativa de g3, publicada depois da liberação | suspende |
| C07 | negativa de g1 com g2 publicada, sem liberação | suspende |
| C08 | a mesma negativa reenviada depois da liberação | não suspende; `estado_atual` mostra a liberação |
| C09 | aviso comum de g1; de g2; negativa de g2 | sem efeito; expira; suspende |
| C10 | geração desconhecida | nada muda |
| C11 | publicação depois da suspensão; a mesma coleta depois da liberação | `modulo_suspenso`; `publicacao_atrasada` |
| C12 | publicação do penúltimo trabalho, ou a segunda do mesmo | `publicacao_atrasada` |
| C13 | mesma publicação repetida | resposta original |
| C14 | mesmo id com outro conteúdo, inclusive depois de uma recusa | `409 pedido_conflitante` |
| C15 | liberação repetida depois de nova suspensão | resposta original, `estado_atual` suspenso; não libera |
| C16 | liberar módulo não suspenso | `revisao_liberacao` sobe; a sessão anterior não volta |
| C17 | `inicio_nao_confirmado` depois de publicar; `sem_permissao` com liberação no meio | suspende nos dois |
| C18 | duas falhas seguidas; falha de trabalho anterior à liberação | suspende; não conta |
| C19 | `revisao_vista` ausente, de outro tipo, menor ou maior | 400 ou 409; nada muda |
| C20 | negativa 30 e 31 dias depois de a geração sair; geração atual com 900 dias | suspende; desconhecida; suspende |
| C21 | repetir pedidos já limpos | nenhum efeito |

## Todas as ordens
Os eventos abaixo rodam em **todas as ordens possíveis**, com cada um repetido em seguida. O resultado esperado é calculado à parte, só pela história.

| Eventos | Ordens |
|---|---|
| negativas de g1 e g2, suspensão, tela aberta, liberação, aviso comum | 360 |
| negativas de g1, g2 e g3, suspensão, tela aberta, liberação, início e publicação de coleta | 10.080 |
| negativa de g1, tela aberta, liberação, início, publicação, `sem_permissao`, aviso comum | 840 |

Em cada passo: a `revisao` sobe 1 só se algo mudou; a mesma `revisao` mostra a mesma resposta; só liberar vendo a revisão atual tira a suspensão; sessão anterior à liberação nunca é entregue; repetir não muda nada.

**Regras erradas de propósito são percebidas:** `ja_suspenso` sem subir a revisão, como no adendo; liberar sem comparar; ignorar a liberação ao avaliar a negativa; repetição que conta.

## Gravação, reinício e isolamento
| # | Cenário | Esperado |
|---|---|---|
| D01 | reinício depois de cada mudança | mesmos valores; a contagem continua |
| D02 | queda antes, no meio e depois de gravar, em cada operação | arquivo inteiro; repetir dá um efeito só |
| D03 | arquivo vazio, cortado, alterado, de outra conta ou ausente | 503 em todas; nada gravado por cima |
| D04 | outra conta e outro módulo | nada muda neles |

## Dois ou três processos ao mesmo tempo
| # | Disputa | Esperado |
|---|---|---|
| P01 | publicação e negativa | termina suspenso, sem sessão |
| P02 | liberação e negativa | uma das duas ordens de C04 e C05, nunca mistura |
| P03 | três avisos iguais | uma mudança, duas repetições |
| P04 | duas liberações vendo a mesma revisão | uma vale; a outra recebe 409 |

## Consumidor
| # | Cenário | Esperado |
|---|---|---|
| K01 | campo ausente, tipo errado, estado desconhecido, outra conta, 404 ou 503 | não lê |
| K02 | os mesmos, com bloqueio local | continua bloqueado |
| K03 | resposta mais antiga chega depois | ignorada |
| K04 | mesma `revisao`, conteúdo diferente | recusada |
| K05 | negativa, suspensão, outra negativa, liberação e nova coleta | só volta a ler no fim |
| K06 | aviso nunca chegou e uma pessoa liberou | desbloqueia; o aviso atrasado não suspende |
| K07 | resposta perdida, liberação no meio e reenvio | desbloqueia, mas não lê sem nova coleta |
| K08 | geração desconhecida | para de reenviar; continua bloqueado |

## O que o modelo não cobre
- Prazo do trabalho, agenda, limite de 3 coletas por dia e autenticação das rotas.
- O arquivo do cookie: só a impressão é modelada.
- Volta de cópia de segurança antiga. O salto de 1.000.000 é regra do contrato, sem teste.
- Queda de energia de verdade. As quedas são simuladas em pontos escolhidos da gravação.
- O bloqueio persistente do painel, que é código da outra frente.
