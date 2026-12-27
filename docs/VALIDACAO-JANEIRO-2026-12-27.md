# Validação final do pacote de janeiro (27/12/2026; nada implantado)

Marcas: **[C]** comprovado, **[I]** inferido, **[H]** hipótese. Horários de Brasília.

## Situação

- **Urgente:** o servidor caiu de verdade em 26/12 às ~22:51 e voltou em 27/12 às 07:50. A API voltou sozinha;
  **o executor não** (`restart: "no"`). Sem ele não há renovação na abertura de segunda, 28/12, 07:30 [C].
- **A prova supervisionada não foi feita.** Ela roda dentro do contêiner do executor, que está parado, e religá-lo é uma
  mudança em produção fora da autorização.
- A revisão adversarial achou repetição indevida de credencial, **já possível no código implantado**. Corrigida em
  rascunho: #130 (executor) e #131 (API).
- O #110 reduz o tempo de OCR sem mudar nenhuma decisão em 2.484 leituras.

## 1. Queda do servidor

| Verificação | Resultado |
|---|---|
| Última escrita em disco | 26/12 22:51:08 [C] |
| Boot atual | 27/12 07:50:27; ~9 h fora [C] |
| Desligamento limpo | não: diário "uncleanly shut down", nenhuma mensagem de desligamento [C] |
| OOM desde 20/12 | nenhum [C] |
| Última hora antes da queda | CPU ~68 % ociosa, carga ~0,9 em 4 CPUs, 8,9 GB disponíveis, E/S baixa, roubo de CPU 7 a 9 % [C] |
| Disco | 67 %, inodes 5 % [C] |
| Causa | não registrada no servidor. Compatível com parada no provedor ou travamento da VM [I]; só o painel do provedor confirma |

- **Relação com as suítes:** nenhuma encontrada. As do servidor terminaram ~3 h antes; as locais começaram depois.
- **Dano:** duas linhas de bytes nulos (`conexao_eventos.jsonl` e `keepalive_history.tsv`). O código implantado as ignora:
  3.002 eventos lidos em produção. O próximo registro do histórico pode sair colado à linha danificada. JSONs de estado
  válidos; nenhuma execução aberta.
- **Religar o executor:** a trava do perfil bate com o dono registrado, nenhum contêiner usa o volume e o branch do deploy
  segue em `9039eae` [C]. Um ensaio local com os mesmos scripts (SIGKILL e `docker start`) subiu Xvfb, navegador e CDP
  sem intervenção [C, local]. A proibição de `docker start` no roteiro é anterior a essa limpeza de travas.
- **Lacuna para janeiro:** toda queda do servidor deixa o executor parado até alguém agir. Avaliar `restart: unless-stopped`
  em PR próprio.

## 2. Validação do pacote

- SHAs iguais aos testados: #128 `343cf6d`, #129 `22ea516`.
- **Compose real** (`docker compose config`, valores fictícios): 32 combinações no executor e 128 na API, 0 erros. Padrão igual
  à produção, com as opções novas vazias ou 0; publicação 0 em todas. O teste de Compose rodou, sem ser pulado.

| Suíte, árvore completa | Módulos | Testes | Falhas |
|---|---|---|---|
| API produção / integrada / integrada + #131 | 34 / 39 / 40 | 737 / 806 / 819 | 0 / 0 / 0 |
| API: testes da produção no código integrado | 34 | 737 | 0 |
| Executor produção / integrado / integrado + #130 | 67 / 75 / 76 | 1.084 / 1.261 / 1.272 | 6 / 6 / 6 |
| Executor: testes da produção no código integrado | 66 | 1.084 | 6 + 4 explicadas abaixo |

- **As 6 falhas** da produção e do integrado são as mesmas: 2 exigem PowerShell (passam no Windows), 3 dependem da versão do
  Tesseract da imagem local, 1 é de tempo sob carga. Na suíte do #130 a de tempo passou e
  `test_area_que_mudou_antes_do_clique_cancela` oscilou: o clique é cancelado e só ocorre após nova captura confirmada.
- **As 4 do teste cruzado:** 2 passaram isoladas nos três códigos (carga de CPU). As outras 2 são mudança intencional: se a API
  já encerrou a execução, a prova nem é criada.

## 3. Repetição técnica

Execuções em 7 dias sem pessoa, simuladas com o código real da API:

| Cenário | Antes | Com #130 e #131 |
|---|---|---|
| Desafio expirado, nova transação, credencial recusada | até 13 | 1 |
| Retorno "comprovado" por página de erro ou outro host | até 12 | 1 |
| TOTP remoto enviado, sem confirmação, tempo esgotado | 6 | 1 |
| Credencial rejeitada | 1 | 1 |
| Exceção depois do TOTP remoto | 6 | 1 (precisa das duas; só com o #131 continua 6) |
| Desconexão persistente, duas opções ligadas | 12 | **12** (decisão pendente) |

- O #131 sozinho já protege o executor implantado no primeiro cenário [C].
- **Envios por execução:** no máximo 1 de cada credencial (senha e TOTP locais, senha do recurso, senha e TOTP remotos). Nenhum
  caminho testado enviou a mesma duas vezes na mesma execução.
- **Limites:** 3 execuções por episódio, 5 sem sucesso, 2 por dia herdado. Não mudaram.
- **Custo das correções:** parada no login remoto com credencial sem confirmação passa a esperar uma pessoa.
- **Não coberto:** Windows App real, sinais reais no Linux, frequência real do desafio expirado.

## 4. OCR (#110)

138 capturas, 2 repetições por configuração, imagem do executor sem rede.
Tabela completa: [`bench_ocr_threads_saida.md`](../ops/bench_ocr_threads_saida.md).

| CPUs | Total, padrão → 1 thread | Rede: mediana | Rede: p95 | Rede: máximo |
|---|---|---|---|---|
| 1 | 718 → 218 s | 3,77 → 0,85 s | 14,6 → 5,2 s | 16,7 → 7,6 s |
| 2 | 436 → 273 s | 1,88 → 1,14 s | 13,0 → 5,4 s | 16,5 → 6,4 s |
| 4 | 308 → 312 s | 1,22 → 1,20 s | 6,7 → 7,6 s | 8,3 → 8,7 s |

- **Decisões diferentes: 0.** Falsos positivos: 0. Em cada configuração, 262 de 276 certas e 14 recusas, as mesmas em todas.
- CPU por leitura da Rede cai de 5,3–6,3 para 1,5–2,2 s. Memória igual (~256 MB).
- Limite: as configurações de cada lote rodaram em paralelo no mesmo PC; valem as razões, não os tempos absolutos.
- **Execução completa:** OCR é 35 a 46 % de três renovações reais. Economia **estimada, teto**: 7 a 17 s com a menor aceleração
  já medida no servidor (1,1x), 30 a 69 s com 1,6x. A folga da mais lenta passa de 43 para 59 a 109 s.
- **Prazos:** o #110 reduz a necessidade do **C**, mas não o substitui: central sem C, Financeiro 82,7 → 85,6 %; com C, 89,6 %
  [H: evita metade dos cortes]. **Não muda a F**, que cobre espera da VM.
- Conflita com o #128 só em `linux/executor/compose.yml`. Não foi incorporado.

## 5. Prova supervisionada: não executada

| Condição | Estado |
|---|---|
| Servidor saudável | sim, desde 07:50 |
| Executor no ar | **não** |
| Pacote com `src`, 217 arquivos, manifesto igual ao Git | pronto |
| Imports isolados, sem rede | 42 de 42 |
| Publicação zero, URL vazia | conferido no pacote |
| Scripts de estado, cópias, execução única e rollback | prontos; recusam segunda execução |

**Não comprovado em ambiente real:** o login completo com o pacote integrado, a reconexão, a confirmação lenta da Rede, a classificação
técnica, os prazos C e a extensão F.

## 6. Recomendação para janeiro

**Ainda não implantar.** Falta a prova real, e a classificação técnica não deve ser ligada sem #130 e #131.

| Ordem | Passo | Avança se | Volta se |
|---|---|---|---|
| 0 | Religar o executor atual, antes de segunda 07:30 | CDP e renovador ativos | não subir: não insistir |
| 1 | Prova única, de preferência do #128 **com** o #130 (código que iria ao ar; exige nova autorização) | login e 2 coletas 200 | parada nova: não repetir |
| 2 | API #129 + #131, opções novas desligadas | 1 abertura normal | diferença → `9ed4a4c` |
| 3 | Executor #128 + #130: reconexão, confirmação lenta e classificação | 2 aberturas sem parada nova | parada nova ou incerta → `9039eae` |
| 4 | API: classificação técnica | repete só onde esperado | repetição em caso protegido → desligar |
| 5 | #110 | tempos de Rede menores, decisões iguais | recusa nova → retirar a variável |
| 6 | Prazos C | 2 aberturas | estouro novo → desligar |
| — | Extensão F e #106 | só com VM longa medida em produção | — |

Estimativas da simulação, sem pessoa, cenário central (Acadêmico / Financeiro): configuração C 88,4 / 82,7 %; com prazos C
89,6 / 89,6 %. **Não medem** quedas do servidor nem o custo das correções #130/#131.

**Decisões pendentes:** religar o executor; qual SHA vai à prova; limitar ou não a desconexão persistente (hoje 2 execuções por dia).
