# O que acontece quando a adicional não solta a trava

**Decidido em 30/12/2026:** guardião aos 750 s, aviso persistente e **principal nunca sem a trava**. Em rascunho, nunca usado em produção. Com uma conta só, este código não é usado.

## O problema
A principal esperava até 780 s e seguia mesmo com a trava ocupada. A revisão do Codex reproduziu em Linux, aos 781 s. O mesmo acontecia se a pasta das travas falhasse.

## Como ficou
| Momento | O que acontece |
|---|---|
| até 690 s | a prova da adicional tem de acabar. O prazo dela encolhe para isso |
| **750 s** | o guardião suspende a conta, mata tudo o que sobrou, confere e só então solta a trava |
| **780 s** | se ainda não há exclusividade, a principal registra **incidente crítico** e continua esperando |
| depois | a principal só começa com a trava na mão **e** sem `posse.json` de ninguém |

**Guardião (`guardiao.py`).** É o pai do renovador da adicional, no mesmo contêiner. Segura a trava junto com ele. Não usa Docker e não alcança a principal.
- Encontra os descendentes mesmo se mudarem de sessão ou de pai: os órfãos voltam para ele, e todos levam uma marca no ambiente.
- Encerra também o navegador da adicional, que poderia terminar um login já enviado. O contêiner reinicia, com a conta suspensa.
- Usa o relógio do servidor, que conta o tempo em que tudo ficou congelado.

**Posse (`posse.json`).** Existe do momento em que a adicional pega a trava até a prova de que nada sobrou. Se o guardião morrer, o renovador e a prova morrem com ele e o sistema solta a trava, mas a posse fica. A principal não entra até o próximo guardião conferir.

**Aviso (`suspensa.<conta>`).** Gravado em todo encerramento forçado ou interrupção no meio de uma renovação, também depois de reiniciar o servidor. Enquanto existir, a conta não pede trabalho, não abre prova e não lê senha nem código. Só uma pessoa tira:
```
python -m canvas_remote.conta liberar conta2
```
O comando recusa se houver renovação com a trava. Se restou posse, exige também `--conteiner-encerrado`, a declaração de que o contêiner daquela conta foi parado.

**Incidente.** Fica em `renovacao/incidente_vez.json`, no estado da principal, e no log com `CRITICO`, repetido a cada 10 min. Fecha sozinho quando a exclusividade é obtida.

## Falhas testadas, com processos de verdade em Linux
| Falha | Principal | Conta adicional |
|---|---|---|
| Renovador, prova e filhos congelados | entra depois que todos morrem | suspensa |
| Tudo congelado, inclusive o guardião, e depois retomado | espera; entra depois do encerramento | suspensa |
| Guardião morto | não entra, mesmo com a trava livre; entra depois do próximo guardião | suspensa |
| Renovador morto no meio de uma renovação | entra depois da limpeza | suspensa |
| Renovador morto sem renovação | entra | volta sozinha |
| Servidor reiniciado no meio | entra depois da limpeza | suspensa |
| Pasta das travas some | não entra; volta quando a pasta volta | tudo encerrado, suspensa |
| Encerramento normal do contêiner | entra | sem suspensão |
| Filhos que ignoram o pedido de encerrar, mudam de sessão ou perdem o ambiente | entra depois que todos morrem | suspensa |

Limites conferidos: 749 e 750 s com processos de verdade; 779, 780 e 781 s com relógio falso e a trava realmente presa.

## O preço
**Uma falha da conta opcional pode parar a principal até alguém agir.** Foi a escolha: exclusividade acima de disponibilidade. Acontece se:
- o contêiner da adicional ficar congelado;
- o guardião morrer e o contêiner não voltar;
- um processo não morrer nem à força (disco travado);
- a pasta `/var/lib/siaa-vez` ficar inacessível;
- a adicional for removida deixando `posse.json`.

**Para destravar:** parar o contêiner da adicional e rodar `liberar` com `--conteiner-encerrado`. Se a pasta falhou, recuperá-la. Para voltar a uma conta só, tirar `SIAA_VEZ_DIR` da principal.

## O que não está garantido
- **Ninguém é avisado do incidente.** Ele fica no log e no arquivo. A API vê a principal só como ocupada. Levar isso ao WhatsApp exige mudar a API, em outro PR, antes de ativar uma segunda conta.
- **Processo sem marca e sem pai:** se o guardião morrer, um processo que também tenha apagado o próprio ambiente não é encontrado. Nada no executor faz isso. O navegador é procurado à parte.
- **Pasta apagada ou recriada à mão durante uma renovação:** cada lado passa a ver uma trava diferente. O guardião percebe e encerra em cerca de 10 s, mas nesse intervalo as duas podem coincidir.
- **Só no mesmo servidor.** Em VPS diferentes não há o que coordenar.
- **Não testado:** dois contêineres reais com o executor completo, congelamento pelo Docker e uma renovação de verdade.
