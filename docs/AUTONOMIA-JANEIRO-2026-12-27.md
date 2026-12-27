# Autonomia e plano definitivo de janeiro (27/12/2026)

Completa a [validação do mesmo dia](VALIDACAO-JANEIRO-2026-12-27.md) e substitui a §6 dela. Horários de Brasília. Única ação em
produção: um `docker start` do executor, autorizado. Tudo o mais foi offline ou só leitura.

## 1. Executor religado

- `docker start` único às 08:17, mesmo contêiner, imagem `313671c5b3b0` e configuração. Antes: travas do próprio contêiner, perfil
  íntegro, nenhuma execução pendente, agenda fechada aos domingos no código (`janela_fechada`), evidências guardadas com hash.
- Chrome, CDP, Xvfb, noVNC (só loopback) e renovador ativos; a API o vê. 11 min observados: ~745 MB, ~2 % de CPU, sem reinício.
- Nenhum login, renovação ou prova.
- **Até o #132 ir ao ar, uma nova queda do servidor deixa o executor parado de novo.**

## 2. Reinício automático (#132, com o #133)

- `restart: "no"` vem da primeira versão (`48e1960`, 10/11), sem motivo registrado. A proibição de `docker start` vem de 13/11, quando o
  supervisor não limpava travas; `04fb45b` (14/11) corrigiu e o roteiro não mudou.
- Escolha: `restart: unless-stopped`. `on-failure` não religa depois de reboot; `always` desfaz uma parada manual.

| Ensaio | Como | Resultado |
|---|---|---|
| Queda abrupta | VM do Docker derrubada sem sincronizar o disco | volta sozinho, limpa travas |
| Reboot normal | Docker reiniciado | encerra em ordem e volta |
| Morte do processo | SIGKILL | volta sozinho |
| Trava residual | X, socket e perfil órfãos | remove só o que é órfão |
| Arquivos corrompidos | registros trocados por bytes nulos | sobe e descarta o registro ilegível |
| API indisponível | sem rede | não pede trabalho com execução pendente |
| Dois executores | mesmo volume | o segundo recusa; assume só quando o primeiro para |
| Parada manual | `docker stop`, depois queda e reboot | continua parado |
| Queda no login, após TOTP, na coleta, com publicação parcial | API real, 7 dias simulados | tabela abaixo |

| Queda em | Execuções em 7 dias, antes | Com o #133 |
|---|---|---|
| Antes do login | 6 (1 por dia) | 6 |
| Login local ou remoto, sem aviso de credencial | 6 | **1** |
| Credencial avisada | 1 | 1 |
| Coleta, login já aceito | 1, esperava uma pessoa | **1 por dia**, recupera sozinho |
| Publicação parcial | no máximo 1 por dia | no máximo 1 por dia |

Não ensaiado: reboot do servidor real. O Docker também religa se o navegador morrer, sem teto de tentativas; o teto de logins é da API.

## 3. Arquivos danificados

- **Origem [C]:** registros acrescentados sem `fsync` nos últimos segundos. O ext4 guardou o tamanho e não o conteúdo. Reproduzido: sem
  `fsync`, bytes nulos; com `fsync`, nenhum.
- **Impacto:** um registro perdido em cada histórico; o próximo ping sai colado à linha danificada. A API ignora as linhas ruins.
- **Outros arquivos:** nenhum outro histórico, JSON ou configuração com dano nos volumes varridos. Dois logs do Docker têm bytes nulos.
  Os bancos fizeram a própria recuperação. Sobrou um temporário inofensivo (`tmpf7hj6p2j.tmp`).
- **Risco futuro:** o histórico de execuções, que diz se há recusa de credencial, era gravado do mesmo jeito. Corrigido no #133.
- O estado da renovação e os cookies já usam gravação atômica com `fsync`.

## 4. Repetição de credenciais

SL/TL = senha e TOTP locais; SR = senha do recurso; SM/TM = senha e TOTP remotos. "Ambos" inclui #128 e #129. "Regras novas" =
#133 e #134, com a classificação técnica ligada. `=` não foi rodado de novo: o código dessas linhas não muda.

**Execuções: máximo em 24 h / total em 7 dias**

| Cenário | Envios por execução (SL/TL/SR/SM/TM) | Produção | Só #130 | Só #131 | Ambos | Ambos + regras novas |
|---|---|---|---|---|---|---|
| Desafio expirado, nova transação, recusa genérica | 1/0/0/0/0 | 3 / 13 | 1 / 1 | 1 / 1 | 1 / 1 | = |
| Idem, senha do recurso rejeitada | 1/1/1/0/0 | 3 / 13 | 1 / 1 | 1 / 1 | 1 / 1 | = |
| Idem, todas enviadas, sem resposta ao TOTP remoto | 1/1/1/1/1 | 3 / 13 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |
| Só a senha local enviada, retorno por host externo | 1/0/0/0/0 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |
| Desconexão persistente do Windows App | 1/1/0/0/0 | 1 / 6 | 1 / 1 | 1 / 6 | 1 / 1 | 2 / 7 |
| TOTP remoto sem confirmação, prazo esgotado | 1/1/1/1/1 | 1 / 6 | 1 / 6 | 1 / 1 | 1 / 1 | = |
| Exceção depois do TOTP remoto | 1/1/1/1/1 | 1 / 6 | 1 / 6 | 1 / 1 | 1 / 1 | 1 / 1 |
| Credencial rejeitada | 1/1/1/1/0 | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 | = |
| Queda no login local, sem aviso | 1/1/0/0/0 | 1 / 6 | 1 / 6 | 1 / 6 | 1 / 6 | 1 / 1 |
| Queda no login remoto, sem aviso | 1/1/1/1/1 | 1 / 6 | 1 / 6 | 1 / 6 | 1 / 6 | 1 / 1 |

Desconexão com as duas opções técnicas ligadas, sem a proteção: (2, 12)

| Pior caso por versão | Exec. 24 h | Exec. 7 d | Senha local 7 d | TOTP local | Senha recurso | Senha remota | TOTP remoto |
|---|---|---|---|---|---|---|---|
| Produção | 3 | 13 | 13 | 13 | 13 | 13 | 13 |
| Só #130 | 1 | 6 | 6 | 6 | 6 | 6 | 6 |
| Só #131 | 1 | 6 | 6 | 6 | 6 | 6 | 6 |
| Ambos | 1 | 6 | 6 | 6 | 6 | 6 | 6 |
| Ambos + regras novas | 2 | 7 | 7 | 7 | 1 | 1 | 1 |

- A última tabela multiplica o pior cenário de cada credencial; não soma cenários.
- **Exceção:** com todas as regras, uma queda depois do login aceito, repetida todos os dias, ainda gera 1 login completo por dia, até 6.
- **Produção, desconexão:** usa o relato real de 22, 23 e 25/12 (`saida_inesperada`, sem etapa).
- **Dependência descoberta:** com o #130 e a classificação técnica **desligada na API**, uma desconexão bloqueia os dias seguintes, pior que
  hoje. A API precisa estar com a opção ligada **antes** do executor novo.
- **Desconexão persistente:** as duas execuções por dia vêm da repetição técnica no episódio herdado. O #134
  (`SIAA_RENOVACAO_TECNICA_UMA_POR_DIA`, desligada) mantém a repetição só no primeiro dia: 12 → 7 em 7 dias. A falha transitória do
  primeiro dia continua recuperada no mesmo dia.

### 4.1 Revisão: progresso remoto com evidência local

Apontada por uma auditoria independente e reproduzida com `Renovador` e API reais, offline
([`ponta_a_ponta.py`](https://github.com/luanvillasboas14/eduit-insights/blob/fix/evidencia-credencial-exec/ops/ponta_a_ponta.py)).
Execuções em 7 dias de falha repetida; a coluna "depois" usa #130 + #131 + #133 + #134 com as duas opções.

| Cenário | Produção | Rascunhos antes | Depois |
|---|---|---|---|
| Desconexão real de 22, 23 e 25/12: tentativas no primeiro dia | 1 | **1, sem recuperar** | 2, recupera |
| Progresso remoto e evidência técnica local, em qualquer ordem | não se aplica | **6** | 1 |
| Idem, com o aviso do remoto perdido na rede | não se aplica | **6** | 1 |
| Senha e TOTP remotos, depois exceção | **6** | 1 | 1 |
| Senha e TOTP remotos, prazo do renovador | 1 | **6** (#133) | 1 |
| Senha local, prazo do renovador | não medido | **6** (#133) | 1 |

- **Alcançável hoje?** Não foi encontrado caminho no executor: a primeira leitura do Edge remoto é registrada logo após a captura que gera o
  progresso `login_remoto`, e ela já excluía a classe. Isso vale por leitura do código e nos 8 logs reais que chegaram ao remoto. A API, porém,
  aceitava a contradição.
- **Causa:** a API só guardava a última etapa. `credenciais_enviadas` e `finalizando` sobrescreviam `login_remoto`.
- **Segundo defeito:** o executor envia `finalizando` antes de todo relato final. No #131 isso barrava a recuperação legítima; no #133
  fazia uma execução incerta passar por autenticada. Os simuladores anteriores não enviavam essa etapa, por isso não apareceu.
- **Correção:** a API guarda todas as etapas vistas, também no histórico; `finalizando` não prova login. O executor não classifica como falha
  do recurso nada que tenha chegado ao progresso remoto, o que cobre o aviso perdido.

## 5. OCR

- **Produção:** 4 vCPUs, sem cota, sem limite de memória, `OMP_THREAD_LIMIT` ausente; ~65 % ocioso, 9 a 12 % de roubo de CPU.
- #128 + #130 contra #128 + #130 + #110, 4 CPUs, 138 capturas de login, menu e Rede:

| Condição | Total sem / com #110 | Rede, mediana | Rede, máximo |
|---|---|---|---|
| Sem carga | 62–69 / 65–73 s | 0,49 / 0,52 s | 3,5 / 4,3 s |
| Carga de ~1,8 CPU | 919 / 109 s | 3,90 / 0,85 s | **104 / 5,9 s** |

- **Decisões diferentes: 0** em 966 leituras (mais 2.484 da rodada anterior). Nenhum falso positivo; mesmas recusas.
- As medianas reais da Rede (2,3 a 5,4 s) parecem o caso com carga [I]. A carga simulada é mais dura que a do servidor; o caso lento teve uma
  rodada completa.
- **Renovações reais, estimativa (teto):** 437 → 345 s, 232 → 190 s, 404 → 307 s com 2,1x, o maior ganho já medido no servidor; com 1,1x, 7 a 17 s.
- **Consulta:** a consulta final é HTTP e não usa OCR. Só foi testado o que está nas capturas.
- Detalhe: [`bench_ocr_110_saida.md`](../ops/bench_ocr_110_saida.md).

## 6. Prova supervisionada: executada às 10:05, com sucesso

Resultado: [`PROVA-CANDIDATO-JANEIRO-2026-12-27.md`](PROVA-CANDIDATO-JANEIRO-2026-12-27.md).

Roteiro em [`ops/prova-128-130`](../ops/prova-128-130): gerar, validar, backup, pré-verificação, executar, acompanhar, encerrar.

| Pacote | Origem | Arquivos | Imports |
|---|---|---|---|
| #128 + #130 | `18842ad` | 218 | 42 de 42 |
| #128 + #130 + #110 | `18842ad` + `fae0cd0` | 219 | 42 de 42 |

- Ensaiado inteiro em contêineres fictícios sem rede: recusa sem backup, com pendência, com trava ocupada e na segunda execução. O ensaio
  corrigiu um erro que impediria a prova de começar. Imports validados na imagem local; o passo 1 repete na imagem de produção.
- As opções existem só no processo da prova; publicação 0; o encerramento confere que o contêiner não mudou.
- **Recomendação: incluir o #110.** Ele não muda decisões, a diferença é um arquivo de código com uma variável, e a prova passa a cobrir
  exatamente o que iria ao ar. O preço é não medir o ganho dele em separado.

## 7. Ordem definitiva

| Passo | O quê | Depende de | Avança se | Volta se |
|---|---|---|---|---|
| 1 | Prova única: #128 + #130 + #110 | autorização | login e 2 coletas 200 | parada nova: não repetir |
| 2 | API: #129 + #131 + #133 + #134, com `CLASSIFICACAO_TECNICA=1` e `TECNICA_UMA_POR_DIA=1` | 1 | pings 200 e 1 abertura normal | diferença → imagem de `9ed4a4c` |
| 3 | Executor: #128 + #130 + #132 + #110, com reconexão, confirmação lenta, classificação e uma thread | 2 | 2 aberturas sem parada nova | parada nova ou incerta → `9039eae` |
| 4 | Prazos C, API e depois executor | 3 | 2 aberturas | estouro novo → desligar |
| — | Extensão F, #106 | VM longa medida em produção | — | — |

Cada deploy fora da agenda, com as imagens atuais preservadas por tag. Volta: executor primeiro, API depois.

**Riscos restantes:** prova real pendente; causa da queda desconhecida, só o provedor confirma; queda no meio do login espera uma pessoa,
por segurança; Office 365 ou SIAA fora do ar continuam sem recuperação própria; servidor único.
