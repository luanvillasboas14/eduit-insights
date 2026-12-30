# Executor de uma conta adicional

30/12/2026. **Não implantado.** O executor principal continua em `compose.yml`, com o mesmo comportamento.
O procedimento completo (API, cadastro, ativação, troca, mudança de VPS) está em `docs/CONTAS-SIAA.md`, na `main`. Aqui fica só a parte do executor.

## O que ele exige para sair do estado dormente
Dormente = contêiner parado em `sleep`: sem navegador, API, login ou reinício em série. O motivo aparece no log, sem a conta.

| Exigência | Onde |
|---|---|
| `COMPOSE_PROFILES=conta` | Environment; sem isso nem existe contêiner |
| `SIAA_CONTA_ID` curto, diferente de `principal` | Environment |
| `SIAA_CONTA_ATIVA=1` | Environment |
| `SIAA_AVD_URL` e `SIAA_LOGIN_ACCOUNT` **da conta adicional** | Environment |
| `conta_esperada` igual à conta configurada | segredos |
| `contas_proibidas` com ao menos a principal, e sem a conta configurada | segredos |
| `destino_publicacao`: HTTPS da API desta conta, diferente da principal | segredos |

A mesma conferência roda de novo no renovador e em toda prova. Trocar a variável por engano para a conta principal não abre o navegador.

## Preparar os segredos
Pasta `/var/lib/siaa-contas/<id>/segredos`, dono root, arquivos 600.

| Arquivo | Conteúdo |
|---|---|
| `senha`, `totp` | da conta adicional. **Nunca copiar os da principal** |
| `session_token` | o token da API desta conta |
| `destino_publicacao` | o endereço HTTPS da API desta conta |
| `conta_esperada` | impressão da conta adicional |
| `contas_proibidas` | impressões das outras contas, uma por linha |

A impressão é um sha256 do e-mail em minúsculas. Para gerar sem mostrar o e-mail, dentro do contêiner de cada conta:
```
printf %s "$SIAA_LOGIN_ACCOUNT" | tr 'A-Z' 'a-z' | sha256sum | cut -d' ' -f1
```

## Uma renovação por vez
Na mesma VPS, os dois executores montam `/var/lib/siaa-vez`. Só um renova de cada vez, qualquer que tenha começado primeiro. **Ninguém começa sem a trava, nem a principal.** O que acontece quando algo falha está em [DECISAO-ESPERA.md](DECISAO-ESPERA.md).

| | Principal | Adicional |
|---|---|---|
| Outra conta renovando | espera, com preferência: nenhum adicional começa antes dela | não pede trabalho |
| Durante a espera | dá sinal à API como ocupado, a cada 55 s no máximo. Sem alerta | igual, a cada 30 s |
| Entra quando a outra termina | em até 1 s se estiver no meio da espera; no pior caso, 30 s | no ciclo seguinte |
| Limite | aos **780 s** registra incidente crítico e **continua esperando** | aos **750 s** é encerrada à força e fica suspensa |
| Pasta com defeito | não renova e registra incidente | não renova e registra |
| Renovador morre com a prova rodando | a trava continua presa até a prova acabar | o guardião encerra tudo, confere, solta a trava e suspende a conta |
| Suspensa | não se aplica | não renova até uma pessoa rodar `python -m canvas_remote.conta liberar <id>` |
| Prova iniciada por uma pessoa | recusa se a outra estiver renovando | igual, e só por `python -m canvas_remote.guardiao prova …` |

**Com uma conta só, nada muda.** Sem `SIAA_VEZ_DIR`, o executor principal nem olha para a pasta. O adicional, por sua vez, não renova enquanto a principal não participar.

### Por que esperar antes de pedir trabalho
Os prazos da API só começam quando ela entrega a execução: 90 s para o primeiro sinal, 120 s entre sinais e 600 s no total (780 s nos prazos C). Esperar **depois** disso gastaria a tentativa. Esperando **antes**, nada corre e nada é gasto.

| Alternativa | Por que não |
|---|---|
| A principal espera com a execução já entregue | perde a execução em 90 s |
| Interromper o adicional no meio | pode cortar o MFA da outra conta; cancelamentos repetidos bloqueiam a conta |
| Só horários diferentes | não cobre renovações por queda, no meio do dia |
| Principal nunca espera (versão anterior) | as duas renovavam juntas |

### Quanto a principal pode atrasar
Pelas durações já medidas de uma renovação: 3,8 min na mediana, 6,1 no p90 e 8,0 no máximo. Pelo prazo do código, até cerca de 12 min com os prazos C. Só acontece se a outra já tiver começado.

- **Abertura das 07:30:** por isso a adicional abre às 07:40. Uma nova tentativa da principal depois disso ainda pode encontrar a adicional no meio.
- **"Renovar agora"** pedido durante a espera é cancelado pela API depois de 10 min sem ser atendido. Basta pedir de novo.
- **O painel** mostra o executor da principal como ocupado enquanto espera.
- **Falha da adicional:** se ela travar de um jeito que o guardião não resolva, a principal fica parada até alguém agir. Hoje ninguém é avisado além do log.
- **A prova da adicional** tem até 690 s, e não 720, para acabar antes do guardião. A extensão de prazo fica desligada nela.

## Recursos e portas
Limite de 2 núcleos e 3 GB. Tela remota só em `127.0.0.1`, porta 6081 (`SIAA_CONTA_NOVNC` muda). O principal usa 6080.
