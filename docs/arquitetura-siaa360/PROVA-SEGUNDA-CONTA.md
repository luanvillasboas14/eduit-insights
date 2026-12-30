# Prova real: segunda conta

Roteiro. **Não executado.** Cada etapa precisa de autorização própria.
Não toca na conta principal: nenhuma etapa faz login, renova ou muda algo nela.

## Antes de tudo
| Exigência | Quem |
|---|---|
| Segunda conta autorizada por escrito, só com Consulta Acadêmica e Tesouraria | instituição |
| Memória e CPU da VPS conferidas no dia; se for outra VPS, também o que já roda nela | você e infraestrutura |
| [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139) e [eduit-insights#140](https://github.com/luanvillasboas14/eduit-insights/pull/140) revisados e implantados | infraestrutura e Codex |

## Etapas
| Etapa | O que se faz | Passa se | Para se |
|---|---|---|---|
| 1. Montagem desligada | subir a session-api e o executor sem segredos e com renovação desligada | API responde só com o token dela; token da principal é recusado | qualquer porta aberta além do HTTPS |
| 2. Trava de conta | configurar de propósito uma conta fictícia diferente da esperada | o executor recusa antes de abrir o navegador | ele tenta entrar |
| 3. Um login supervisionado | **uma** execução com a segunda conta, publicação ligada só na API dela | dois módulos publicados; a principal sem queda por 60 min | MFA inesperado, conta divergente ou recusa: não repetir |
| 4. Observação | 5 dias úteis, sem nenhuma consulta; renovações 07:30 e 07:40 sem coincidir | sem aumento de quedas na principal; quedas da segunda registradas | duas quedas da principal em um dia |
| 5. Isolamento | 20 pares no mesmo módulo, uma pessoa em cada sessão, com referências a sós | 20 pares iguais, com seleção e leitura simultâneas | qualquer divergência |
| 6. Uso observado | 300 pares só para administradores, cada um relido | zero divergência | uma divergência |

## O que a etapa 5 precisa provar
Cookies diferentes não bastam. Em cada par:
1. a sessão 1 abre a pessoa 1 e a sessão 2 abre a pessoa 2, no mesmo módulo;
2. a sessão 1 é relida **sem abrir de novo** e continua na pessoa 1;
3. a sessão 2 troca de empresa e a sessão 1 mantém a dela;
4. títulos, valores, portadores e matrículas são iguais às leituras a sós.

O detector atual serve. O programa da prova Acadêmico e Financeiro compara módulos diferentes e **ainda precisa ser adaptado** para duas sessões no mesmo módulo.

## Como voltar
O painel tira a segunda sessão da configuração. Depois, a segunda conta é desativada nos dois serviços dela. Nada muda na principal.

## O que aprovar libera
- Etapa 5: até 14 % de falha, com 95 % de confiança. Só libera a etapa 6.
- Etapa 6: até 1 %. Libera uma consulta por sessão. Módulos juntos na segunda sessão exigem também a prova Acadêmico e Financeiro nela.
