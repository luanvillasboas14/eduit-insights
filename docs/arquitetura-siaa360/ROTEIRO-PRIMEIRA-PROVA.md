# Roteiro da primeira prova real (um par)

Versão para auditoria. **Nada aqui foi executado.** Endereços, nomes de contêiner e a chamada interna da trava do painel, que é um projeto privado, foram trocados por marcadores. O protocolo está em [PROVA-PARALELISMO.md](PROVA-PARALELISMO.md).

## Produção em 30/12/2026, conferida só por leitura
| Item | Situação |
|---|---|
| Acadêmico e Financeiro | disponíveis, com sessões separadas |
| Renovação | nenhuma em curso |
| Leitura da session-api pelo próprio programa | funcionou, sem tocar no SIAA. Foi feita antes de `pedido_isolado.py`; a leitura de agora só foi testada em servidor local |
| Pings do keepalive | a cada 5 a 8 min, os dois módulos juntos |

**Tem de ser conferido de novo na hora.** Esse estado muda.

## Janela recomendada: 09:30 às 10:10. Recuperação: 09:30 às 10:50
Depois da abertura das 07:30 e, pelo uso visto em um dia, antes do movimento do painel. É pouca evidência: conferir a fila na hora.

## Condições na hora. Qualquer "não" adia
1. Abertura concluída e os dois módulos disponíveis há 1 h ou mais.
2. Nenhuma renovação em curso nem episódio aberto.
3. Fila sem consulta em execução nem esperando.
4. Computador na tomada, sem suspensão, com rede estável.
5. Responsável no terminal até o fim, com dois alunos de empresas diferentes, uma matrícula cada.

## Passo a passo
Uma janela só. A própria prova pausa a fila, acompanha a pausa e a solta no fim.

1. `python prova_paralela.py conferir --autorizacao A.json --alunos P.json --pausa F.json`. Não consulta nada nem pausa a fila.
2. O mesmo com `real` e `--registro R.jsonl`. Ele espera o ping, até 10 min, sem tocar no SIAA nem na fila, e pede a frase.
3. **Digitada a frase, correm os 10 min.** A primeira coisa é pausar a fila. Se ela estiver em uso, o programa sai: nada foi consultado e a autorização continua valendo.
4. No fim, a fila é solta sozinha. Conferir `empresa_restaurada: true` e `pausa: "mantida"`.
5. Observar os dois módulos por 60 min. Apagar o arquivo de alunos.

A pausa dura no máximo 15 min: 10 de prova, até 3 de espera final e folga. No caso normal, 1 a 2 min.

**Arquivos autorizados.** Cada um é lido uma vez; a impressão e o conteúdo saem dos mesmos bytes, e só esse conteúdo é usado. Depois da frase e antes de pausar a fila, todos são relidos. Se algum mudou ou sumiu, nada é pausado nem consultado. Vale também para `devolver`, incluindo o registro.

## Interromper e recuperar
| Situação | O que acontece | O que fazer |
|---|---|---|
| Parar | Ctrl+C uma vez: o pedido em andamento acaba em até 27 s, a empresa é devolvida e a fila é solta | nada |
| Pausa perdida | a prova para sozinha, tenta pausar de novo e só então devolve a empresa. Resultado **inconclusivo** | nada |
| `empresa_restaurada: false` ou janela fechada | a fila volta ao normal em até cerca de 40 s | `python prova_paralela.py devolver --autorizacao A.json --pausa F.json --registro R.jsonl` |
| Sessão caiu ou renovação começou | a empresa não é devolvida: a sessão já é outra | não insistir nem renovar à mão; o automático segue |
| `pedido_sem_resposta: true` | a fila fica presa por mais 3 min antes de ser solta | esperar |

`devolver` tem **janela própria** na autorização (`recuperacao_inicio` e `recuperacao_fim`) e roda **uma vez**. Só age com o mesmo commit, com o registro desta autorização e se a sessão ainda for a mesma. Recusa se faltarem menos de 557 s para o fim da janela, porque não caberia inteiro. Com o fim às 10:50, a última hora para começar é 10:40:43. Pede outra frase, **pausa a fila de novo**, espera 207 s desde o último registro e faz até 3 pedidos. Sem conseguir a pausa, não pede nada e não gasta a execução.

## Pausa da fila (`pausa_fila.py`)
O painel não tem botão de pausa. Antes de falar com o SIAA, cada consulta dele pega uma trava no banco, que dura enquanto a conexão durar. A prova segura essa mesma trava. Não muda código, configuração nem dado do painel.

**Antes de cada pedido ao SIAA, a prova pergunta se a trava ainda é nossa.** A ponta remota só responde depois de consultar o banco. Resposta antiga não serve, e sem resposta em 5 s a pausa conta como perdida. A mesma pergunta é feita depois da última consulta e depois da devolução.

**Perdeu uma vez, a prova é inconclusiva**, mesmo com todas as telas certas ou com uma diferença encontrada: outra consulta pode ter mexido na sessão.

| O que falha | Como a prova percebe | O que acontece com a trava |
|---|---|---|
| Conexão com o banco | a resposta seguinte diz que se perdeu | solta na hora; outra consulta pode entrar |
| SSH ou rede | a conexão fecha, o envio falha (`BrokenPipeError`) ou a resposta não chega em 5 s | a ponta remota segura por 40 s e solta |
| Janela fechada ou programa morto | os pedidos morrem junto | igual: 40 s |
| Este programa congela | sem sinal de vida | igual: 40 s |
| Tempo da pausa | a consulta para antes, com os 397 s da devolução garantidos | solta no prazo |

Os 40 s existem para cobrir o último pedido, que pode levar 27 s, mais os 5 s da confirmação.

**Retomar:** a cada 10 s, enquanto ainda couber uma devolução inteira nos 600 s. Os tetos não mudam: 85 pedidos de consulta e 6 de devolução.

**Retomar não renova os 15 min:** eles contam da primeira tentativa de pausar, com quantas retomadas houver. A pausa retomada recebe só o que sobrou, e sem tempo para uma devolução inteira ela nem é tentada. 20 s ficam de fora para cobrir a conexão, então o tempo útil é de 14 min 40 s. O comando `devolver` é outra execução, com outra frase: tem os próprios 15 min, cortados no fim da janela de recuperação.

### Risco que resta
- **Pedido já enviado quando o banco cai.** Ele não pode ser chamado de volta. Por até 27 s pode coincidir com uma consulta do painel. O resultado sai inconclusivo, mas a consulta do painel pode ter sido afetada.
- **SIAA terminando um pedido que cortamos.** Com a janela fechada, a fila só fica presa por 40 s, não por 3 min.
- **Reinício do contêiner do painel** solta a trava na hora, como a queda do banco.

**Proposta, não implementada:** para fechar o primeiro caso, o painel teria de respeitar uma pausa com prazo gravada no banco, que sobrevivesse à queda da conexão. Muda o código do painel e depende de decisão. **Não é necessária para a primeira prova.**

### O que foi ensaiado
- **Prova inteira contra o SIAA simulado, com um painel que disputa a trava de verdade:** queda do banco, do SSH, silêncio da ponta remota, expiração, `BrokenPipeError`, sinal de vida parado e programa morto. Com a pausa caindo na leitura a sós, nos dois módulos juntos, na última resposta, em cada pedido da devolução e na espera de 180 s.
- **Trava real de Postgres, em contêiner local:** conexão derrubada pelo servidor, conexão cortada, fila ocupada e liberação.
- **Não ensaiado:** o painel real, o SSH real e se o processo dentro do contêiner sobrevive à queda do SSH. Se não sobreviver, a trava se solta na hora, em vez de em 40 s.

### Arquivo da pausa
Fica fora de qualquer repositório, e a impressão dele entra na autorização. `CARREGAR`, `TRAVA_DA_FILA`, `CONTEINER_DO_PAINEL` e `USUARIO@SERVIDOR` são marcadores; o primeiro é trocado pelo programa.

```json
{
  "comando": ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "USUARIO@SERVIDOR",
              "docker exec -i CONTEINER_DO_PAINEL python -c 'CARREGAR'"],
  "trava": "def TRAVA_DA_FILA(): ...  # a mesma trava das consultas; None se ocupada; objeto com viva() e soltar()"
}
```

O código dos dois lados está em `pausa_fila.py`, sem partes ocultas além dessa função.

## O que a autorização precisa dizer
Data, as duas janelas (prova e recuperação), commit, dois alunos, a impressão do arquivo da pausa, até 91 pedidos em 10 min (85 de consulta e até 6 de devolução), a pausa da fila por até 15 min e uma única recuperação, com nova pausa e até 3 pedidos.
