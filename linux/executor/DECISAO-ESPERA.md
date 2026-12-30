# Decisão pendente: o que a principal faz depois de 780 s

**Nada foi alterado.** Este texto apresenta as opções. Não há pressa: a segunda conta não existe, e com uma conta só este código não é usado.

## O problema
A principal espera a adicional por até 780 s. Se a trava continuar ocupada, ela segue mesmo assim. A revisão do Codex reproduziu em Linux: aos 781 s a principal é autorizada **com a trava ainda presa**. Portanto a exclusividade vale por 780 s, e não sempre.

Pelos prazos do código, a adicional acaba em até 734 s. Para passar de 780, algo tem de estar com defeito:

| Quem segura a trava | Está usando CPU ou fazendo login? |
|---|---|
| Renovador travado, prova já encerrada | não |
| Renovador morto e prova viva, que perdeu quem a encerraria | **sim** |
| Contêiner congelado ou disco parado | não, mas volta se descongelar |

O prejuízo de duas renovações juntas é de CPU (pico de 3,5 dos 4 núcleos): lentidão e risco de falha depois da senha enviada. Não mistura as contas, que têm perfil, segredos e destino separados.

## Alternativas
| | Exclusividade | A principal pode ficar presa? | Custo |
|---|---|---|---|
| **1. Seguir após 780 s** (hoje) | até 780 s | não | nenhum |
| **2. Esperar sempre** | total | **sim**, por defeito de uma conta opcional | nenhum |
| **3. Guardião na adicional** | cobre os defeitos de processo | não | pequeno |
| **4. Aviso de tomada** | a adicional que voltar para antes do próximo passo | não | pequeno |
| **5. A principal derruba o contêiner da outra** | total | não | exige acesso ao Docker do servidor: risco maior que o problema |
| **6. Limitar mais a CPU da adicional** | nenhuma, só reduz o prejuízo | não | renovação mais lenta, risco de estourar o prazo |

**3. Guardião:** um processo mínimo, do próprio sistema (`timeout`), segura a trava junto com a prova e a encerra à força aos 750 s. O renovador deixa de segurá-la. Assim ela não depende de o renovador estar bem.

**4. Aviso de tomada:** ao desistir de esperar, a principal grava um aviso. A adicional o confere antes de pedir trabalho, de abrir o navegador e de enviar credencial. Vendo o aviso, encerra, e só volta a renovar depois que uma pessoa liberar.

## Ensaio do guardião em Linux, com limite de 4 s
| Defeito | Trava depois do limite |
|---|---|
| Hoje: renovador congelado, sem guardião | **continua presa** |
| Renovador congelado | livre |
| Renovador morto | livre |
| Prova que ignora o pedido de encerrar | livre |
| Prova congelada | livre |
| Processo filho que fugiu do grupo levando a trava | **continua presa** |

O último caso exige que a prova não passe a trava adiante, o que precisa virar teste. É um ensaio do mecanismo, não do executor.

## Recomendação: 3 + 4
1. A adicional é encerrada aos 750 s, antes de a principal desistir de esperar. Com processos defeituosos, a trava fica livre e **a exclusividade se mantém**.
2. Se aos 780 s ainda estiver presa, resta o contêiner congelado, que não gasta CPU. A principal grava o aviso, registra o alerta e segue.
3. Se o contêiner voltar, o guardião já venceu e o aviso impede o próximo passo.

**O que continua sem garantia:** entre voltar e ser encerrado, pode haver um instante com as duas ativas. Garantia total só com a opção 2, que deixa a conta opcional parar a principal, ou com a 5.

**Para decidir:** aceitar esse resto em troca de a principal nunca parar. Se sim, implemento 3 + 4 neste PR, ainda em rascunho.
