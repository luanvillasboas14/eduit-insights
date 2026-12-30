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

## Janela recomendada: 09:30 às 10:10
Depois da abertura das 07:30 e, pelo uso visto em um dia, antes do movimento do painel. É pouca evidência: conferir a fila na hora.

## Condições na hora. Qualquer "não" adia
1. Abertura concluída e os dois módulos disponíveis há 1 h ou mais.
2. Nenhuma renovação em curso nem episódio aberto.
3. Fila sem consulta em execução nem esperando.
4. Computador na tomada, sem suspensão, com rede estável.
5. Responsável no terminal até o fim, com dois alunos de empresas diferentes, uma matrícula cada.

## Passo a passo
1. **Janela A:** pausar a fila por 30 min. Esperar **PAUSADA**. Se der **OCUPADA**, tentar mais tarde.
2. **Janela B:** `python prova_paralela.py conferir --autorizacao A.json --alunos P.json`. Não consulta nada.
3. O mesmo com `real` e `--registro R.jsonl`. Ele espera o ping, até 10 min, sem tocar no SIAA, e pede a frase.
4. **Digitada a frase, correm os 10 min.**
5. No fim, conferir `empresa_restaurada: true` e só então liberar a fila com ENTER na janela A.
6. Observar os dois módulos por 60 min. Apagar o arquivo de alunos.

A pausa de 30 min cobre 10 de espera, 10 de prova e 10 de recuperação.

## Interromper e recuperar
| Situação | Ação |
|---|---|
| Parar | Ctrl+C uma vez na janela B. O pedido em andamento acaba em até 27 s e a empresa é devolvida |
| `empresa_restaurada: false`, janela fechada ou queda de rede | manter a pausa e rodar `python prova_paralela.py devolver --autorizacao A.json --registro R.jsonl` |
| **PAUSA PERDIDA** na janela A | Ctrl+C na janela B |
| Sessão caiu ou renovação começou | não insistir nem renovar à mão; o automático segue |
| `pedido_sem_resposta: true` | manter a pausa por mais 3 min |

`devolver` só age se o registro for desta autorização e do mesmo dia, e se a sessão ainda for a mesma. Espera 207 s desde o último registro, pede outra frase e faz até 3 pedidos.

## Pausa da fila
O painel não tem botão de pausa. Antes de falar com o SIAA, cada consulta dele pega uma trava no banco. O comando segura essa mesma trava. Não muda código, configuração nem dado.

| Situação | O que acontece |
|---|---|
| Consulta em andamento | avisa **OCUPADA** e sai. Nunca espera nem interrompe |
| Consulta pedida durante a pausa | fica na fila e entra ao liberar, ou desiste pelo prazo do próprio painel |
| ENTER, ou fim do tempo | solta |
| Janela fechada, SSH caído ou computador desligado | o sinal de vida para e a trava se solta em cerca de 20 s |
| Conexão com o banco perdida | avisa **PAUSA PERDIDA**. **A prova não percebe sozinha:** quem acompanha dá Ctrl+C |

- **Ensaiado** com o código da fila do painel e um banco local: esperar, liberar, ocupada e perda do sinal.
- **Não ensaiado** no painel real nem por SSH.
- **Lacuna:** entre a pausa se perder e o Ctrl+C, uma consulta do painel pode coincidir com a prova. Ela apareceria como diferença ou como seletor inesperado, e a prova pararia.

### Código da pausa
Igual ao que será usado, com dois marcadores: `TRAVA_DA_FILA` e `CONTEINER_DO_PAINEL`.

```python
import subprocess, sys

REMOTO = r'''
import sys, threading, time
t = TRAVA_DA_FILA()          # a mesma que cada consulta do painel pega; None se ocupada
if t is None:
    print("OCUPADA: ha uma consulta em andamento. Nada foi pausado.", flush=True); raise SystemExit(1)
print("PAUSADA", flush=True)
fim, sinal = threading.Event(), [time.monotonic()]
def ouvir():
    while sys.stdin.read(1) == ".": sinal[0] = time.monotonic()
    fim.set()
threading.Thread(target=ouvir, daemon=True).start()
limite, perdeu = time.monotonic() + 60 * MINUTOS, False
while not fim.wait(2) and time.monotonic() < min(limite, sinal[0] + 20):
    if not t.viva(): perdeu = True; print("PAUSA PERDIDA: interrompa a prova.", flush=True); break
t.soltar()
print("ENCERRADA COM FALHA" if perdeu else "LIBERADA", flush=True)
'''
CARREGAR = "import sys;n=int(sys.stdin.readline());exec(sys.stdin.read(n))"

def pausar(comando, minutos, esperar=input):
    p = subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    codigo = REMOTO.replace("MINUTOS", str(minutos)); p.stdin.write(f"{len(codigo)}\n{codigo}"); p.stdin.flush()
    primeira = p.stdout.readline().strip(); print(primeira or "Falhou: nada foi pausado.", flush=True)
    if primeira == "PAUSADA":
        import threading
        parou = threading.Event()
        def sinal():
            while not parou.wait(4):
                try: p.stdin.write("."); p.stdin.flush()
                except (OSError, ValueError): return
        s = threading.Thread(target=sinal, daemon=True); s.start()
        threading.Thread(target=lambda: [print(x, end="", flush=True) for x in p.stdout], daemon=True).start()
        try: esperar(f"Fila pausada por ate {minutos} min. ENTER para liberar.\n")
        except (EOFError, KeyboardInterrupt): pass
        parou.set(); s.join()
    p.stdin.close(); return p.wait(timeout=30)

if __name__ == "__main__":
    if len(sys.argv) < 2: raise SystemExit(__doc__)
    alvo, minutos = sys.argv[1], min(30, max(1, int(sys.argv[2]) if len(sys.argv) > 2 else 30))
    remoto = f"docker exec -i CONTEINER_DO_PAINEL python -c '{CARREGAR}'"
    raise SystemExit(pausar(["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", alvo, remoto], minutos))
```

## O que a autorização precisa dizer
Data e horário, commit, dois alunos, até 91 pedidos em 10 min (85 de consulta e até 6 de devolução), a pausa da fila por até 30 min e a recuperação com até 3 pedidos.
