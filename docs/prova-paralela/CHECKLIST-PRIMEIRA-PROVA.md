# Checklist executivo: primeira prova real de Acadêmico e Financeiro

30/12/2026. **Não executada e não autorizada.** Programa no PR 137, commit `e6d7d1d8f6c8e38df222b776bbcbe408ae199126`. O anterior, 883ef4a, **não serve mais**: nele a recuperação não tinha janela própria.
Qualquer commit novo no PR 137 invalida este checklist e a autorização.

**O que a prova responde:** se o SIAA aceita um aluno aberto no Acadêmico e outro no Financeiro, na mesma sessão, sem misturar os dois.
**O que ela não responde:** um par aprovado só mostra que não há falha constante. Ele permite pedir a etapa seguinte; não libera consultas em paralelo.

## 1. Pré-requisitos

### Antes do dia
- [ ] Codex auditou o commit acima, com os testes em Linux. Aqui passaram no Windows; a auditoria anterior valia para o 883ef4a.
- [ ] Texto da seção 7 preenchido e enviado por quem autoriza.
- [ ] Dois alunos escolhidos (seção 2), em arquivo fora de qualquer repositório.
- [ ] Arquivo da pausa preenchido, também fora de repositório.
- [ ] Arquivo de autorização com data, **as duas janelas**, commit e as impressões dos dois arquivos.
- [ ] Frente do painel e administradores avisados do horário e do efeito.
- [ ] Confirmado que nenhum outro sistema usa a sessão, incluindo a `insights-api`.
- [ ] Nenhuma coleta de módulo complementar prevista no dia. A pausa da fila **não** segura o executor.

### Na hora. Um "não" adia a prova
- [ ] Abertura das 07:30 concluída e os dois módulos disponíveis há 1 h ou mais.
- [ ] Nenhuma renovação em curso, episódio aberto ou bloqueio.
- [ ] Fila do painel sem consulta em execução nem esperando.
- [ ] Computador na tomada, sem suspensão, com rede estável.
- [ ] Cópia do código no commit autorizado, sem alteração local.
- [ ] Endereço e token da session-api definidos no terminal pela própria pessoa.
- [ ] `prova_paralela.py conferir` sem impedimentos. Esse modo não consulta o SIAA nem pausa a fila.
- [ ] Responsável no terminal do começo ao fim.

## 2. Como escolher os dois alunos

| Critério | Por quê |
|---|---|
| Obrigatório: uma matrícula cada | o programa recusa mais de uma nesta etapa |
| Obrigatório: empresas diferentes | testa também a troca de empresa |
| Obrigatório: os dois abrem no Acadêmico e na Tesouraria | cada um passa pelos dois módulos |
| Recomendado: os dois com títulos vencidos | sem eles, a prova é mais fraca no Financeiro |
| Recomendado: quantidades diferentes de títulos e disciplinas | uma troca fica evidente |
| Evitar: em atendimento, negociação ou matrícula no dia | os dados podem mudar no meio |
| Evitar: parentes, homônimos ou o mesmo responsável financeiro | dados parecidos confundem a leitura do resultado |

Escolher por consultas que já foram feitas. **Não fazer consulta nova só para escolher.** Matrícula e nome não vão para chat, PR ou repositório: só o arquivo local, apagado no fim.

## 3. Janela recomendada

**Terça-feira, 05/01/2027.**

| Janela | Horário | Serve para |
|---|---|---|
| Prova | **09:30 às 10:10** | `real`. Só começa até as 10:00, porque precisa de 10 min |
| Recuperação | **09:30 às 10:50** | só `devolver`, uma vez. Só começa até as 10:40:43, porque precisa de 557 s |

As duas começam juntas para que a empresa possa ser devolvida logo, se a prova cair cedo. Não rodam ao mesmo tempo: disputam a mesma trava da fila. Se a prova usar o último minuto, ainda sobram 30 min para começar a recuperação. **Depois das 10:50 nada roda**, nem com a mesma autorização.

| Opção | Avaliação |
|---|---|
| **05/01** | **recomendada:** dá tempo de avisar, conferir os arquivos e ver a abertura de janeiro funcionar |
| 31/12 | possível se tudo da seção 1 estiver pronto até 09:00. Véspera de feriado: menos uso, mas menos gente para ajudar |
| 04/01 | não: primeira abertura do ano |
| 06:30 às 09:00 e depois das 22:00 | o programa recusa |

O horário vem depois da abertura e, pelo uso visto em um único dia, antes do movimento do painel. É pouca evidência; por isso a fila é conferida na hora.

## 4. Impacto na operação

| Item | Efeito |
|---|---|
| Painel | consultas ao SIAA mostram "Aguardando na fila"; consultas diretas desistem após 20 s |
| Duração | 1 a 2 min no caso normal; **no máximo 15 min** |
| SIAA | até 91 pedidos em até 10 min: 85 de leitura e 6 para devolver a empresa |
| Sessão | usa a que já está aberta. Nenhum login, MFA ou renovação |
| Renovação automática, pings e agenda | não mudam. Se uma renovação começar, a prova para |
| Dados do SIAA | só leitura. A única mudança é a empresa selecionada na tela, devolvida no fim |

## 5. Interromper e recuperar

| Situação | O que fazer | O que acontece |
|---|---|---|
| Quero parar | Ctrl+C **uma vez** e esperar | o pedido em curso acaba em até 27 s, a empresa é devolvida e a fila é solta |
| Fila ocupada no início | nada | o programa sai sem consultar; a autorização continua valendo na janela |
| Pausa da fila perdida | nada | para sozinho, tenta pausar de novo e devolver a empresa. Resultado inconclusivo |
| `empresa_restaurada: false`, ou janela fechada por engano | rodar `devolver` **uma vez, até as 10:40**, digitando a frase que ele mostra | nova pausa de até 15 min, espera de 207 s e até 3 pedidos |
| `devolver` diz que a execução não foi gasta (fila ocupada, session-api fora, renovação em curso) | tentar de novo dentro da janela | nada foi consultado no SIAA |
| Passou das 10:40 sem devolver | não rodar nem mudar a autorização | avisar administradores para conferirem a empresa selecionada |
| `devolver` não conseguiu | não insistir | avisar administradores para conferirem a empresa selecionada antes de consultar |
| Sessão caiu ou renovação começou | **não** usar Renovar agora nem Liberar | o automático segue; `devolver` não se aplica, porque a sessão já é outra |
| `pedido_sem_resposta: true` | esperar | a fila fica presa por mais 3 min |
| Pedido de MFA, bloqueio ou aviso da conta | parar e não repetir nenhuma etapa | tratar como incidente da conta principal |

**Depois da prova**
- [ ] Resultado com `empresa_restaurada: true` e `pausa: "mantida"`.
- [ ] Uma consulta normal do painel volta a funcionar.
- [ ] Os dois módulos observados por 60 min, sem queda.
- [ ] Arquivo de alunos apagado; registro guardado fora do repositório.

**Leitura do resultado:** *aprovada*, pode-se pedir a próxima etapa; *reprovada*, o paralelismo na mesma sessão para aqui; *inconclusiva*, não vale para nenhum lado. **Nenhuma delas autoriza repetir.**

## 6. Riscos residuais

| Risco | Tamanho | Proteção |
|---|---|---|
| Banco do painel cai com um pedido já enviado: ele pode coincidir por até 27 s com uma consulta do painel | baixo, com efeito possível para o usuário | resultado inconclusivo; fila vazia na hora |
| Pausa nunca ensaiada no painel nem no SSH reais | médio | se não pausar, nada é consultado |
| Processo remoto talvez não sobreviva à queda do SSH: a fila soltaria na hora, e não em 40 s | desconhecido | a prova percebe em até 5 s e para |
| O SIAA pode terminar um pedido que cortamos. A espera de 180 s é suposição | baixo | espera antes de soltar a fila |
| Tela real diferente da simulada | médio | o programa para; resultado inconclusivo |
| Sessão cair durante ou logo depois | baixo, sem medida para este uso | janela longe da abertura e 60 min de observação |
| Empresa ficar trocada | baixo | devolução automática e `devolver` |

## 7. Texto da autorização

Copiar, preencher os espaços e enviar. As duas impressões aparecem no modo `conferir`.

> Autorizo **uma única execução** da primeira prova real entre Acadêmico e Financeiro, plano "par", em **05/01/2027, das 09:30 às 10:10**, com o programa do PR 137 no commit **e6d7d1d8f6c8e38df222b776bbcbe408ae199126**, na sessão já aberta da conta principal.
>
> Autorizo:
> 1. até 85 consultas e até 6 pedidos para devolver a empresa, em até 10 minutos a partir da frase que vou digitar, com os dois alunos do arquivo de impressão **____________**;
> 2. a pausa da fila de consultas do painel por até 15 minutos, com o arquivo de impressão **____________**;
> 3. se a empresa não for devolvida, **uma única execução** da recuperação (`devolver`), **somente entre 09:30 e 10:50 do mesmo dia**, com nova pausa de até 15 minutos, que acaba no máximo às 10:50, e até 3 pedidos.
>
> Confirmo que a insights-api estará sem uso, que os administradores foram avisados e que **____________** estará no terminal do começo ao fim.
>
> **Não autorizo** login, MFA, Renovar agora, Liberar, logout, repetição da prova, outras etapas, mudança de configuração, merge ou deploy. Se qualquer condição do checklist não for atendida, esta autorização perde a validade sem execução.

No momento da prova, a pessoa responsável ainda digita `AUTORIZO PAR 2027-01-05`, em até 30 s. Mudou o dia: mudam a data do texto, a do arquivo e a da frase.

No arquivo de autorização, os horários ficam assim:

```json
"data": "2027-01-05", "inicio": "09:30", "fim": "10:10", "recuperacao_inicio": "09:30", "recuperacao_fim": "10:50"
```
