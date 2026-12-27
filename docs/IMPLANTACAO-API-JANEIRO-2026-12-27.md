# API de janeiro em produção (27/12/2026, horários de Brasília)

`main` = `9e577a0`, merge do #134 (`990ea19`), árvore igual à testada (`0b561586`). Contém #129, #131 e #133. Executor, agenda e OCR não mudaram.

| Hora | Passo | Resultado |
|---|---|---|
| ~11:30 | Conferência, backup, volta simulada | OK. `/var/lib/siaa-retencao/pre-api-janeiro`, imagens `pre-janeiro` |
| 11:33 | Renovação suspensa, merge, duas opções | Demais opções intactas |
| 11:34 a 11:35 | Um deploy | Quatro contêineres da API recriados; nenhum outro mudou |
| 11:35 | Conferência | Hashes, opções, estado, histórico, sessões e agenda iguais ao esperado; painel com consulta completa |
| 11:35:53 | Renovação religada | Executor atual já sonda a API nova |

Ligadas: `CLASSIFICACAO_TECNICA`, `TECNICA_UMA_POR_DIA` e as anteriores. Desligadas: prazos C e extensão F.

## Combinação testada antes: API nova + executor `9039eae`

Código real das duas pontas pelo ciclo completo do renovador, quatro dias de falha repetida (`ops/combinacao_api_executor.py`).
Cada número é a quantidade de execuções no dia.

| Caso | API anterior | API nova |
|---|---|---|
| Abertura normal com login completo; sessão reaproveitada | 1, conclui | igual |
| Desconexões de 22, 23 e 25/12, logs reais inteiros | 1, 1, 1, 1 | igual |
| Coleta não concluída de 26/12 | 2, 2, 2, 2 | igual |
| Exceção depois da senha ou do TOTP remoto | 1, 1, 1, 1 | **1, 0, 0, 0** |
| Tempo esgotado depois do TOTP remoto | 1, 1, 1, 1 | **1, 0, 0, 0** |
| Recusa explícita: seis casos | 1, 0, 0, 0 | igual |
| 13 cenários do #116, em dois dias | — | idênticos |

Nenhum caso repete mais. O zero espera uma pessoa: menos autonomia, em troca de não reenviar credencial de destino desconhecido.

| Melhoria | Com o executor atual |
|---|---|
| Não repetir credencial de destino desconhecido | **já vale** |
| Histórico gravado com segurança contra queda do servidor | **já vale** |
| Queda depois do login aceito não bloqueia | **já vale** |
| Classificação técnica e segunda tentativa no mesmo dia após desconexão | só com o novo |
| Limite de uma repetição técnica por dia | ligado, mas só tem o que limitar com o novo |
| Reconectar, confirmação lenta e OCR com uma thread | só com o novo |

## Segunda, 28/12, 07:30

> Atualização às 12:41: o executor novo entrou em produção. Vale a tabela de `IMPLANTACAO-EXECUTOR-JANEIRO-2026-12-27.md`; a linha da desconexão abaixo descreve o executor antigo.

**Habilitada.** Numa cópia do estado real: 07:29, nada; 07:30:20, com as sessões expiradas, `renovar` Acadêmico e Financeiro.
Tudo roda no servidor. Nada depende de computador ligado.

| Se acontecer | O que o sistema faz sozinho | Precisa de pessoa |
|---|---|---|
| Abertura normal | Publica os dois módulos; prazo máximo de 8 min por tentativa | não |
| Falha de coleta depois do login | Repete no mesmo dia, dentro do limite | não, salvo se repetir |
| **Desconexão do Windows App** (22, 23 e 25/12) | Para; nova tentativa só na abertura de terça | **sim, para ter sessão na segunda** |
| Recusa ou dúvida de credencial | Para | sim |
| **Servidor reiniciar** | A API volta sozinha; **o executor não** | **sim** |

### Acompanhar

Um comando, só leitura, às 07:45 e às 08:30:

`ssh root@<servidor> bash /root/implantacao-api-janeiro/5-acompanhar-abertura.sh`

Pelo painel, sem computador: página da Conexão SIAA, com Acadêmico e Financeiro válidos.

### Voltar a API somente se

1. session-api, keepalive ou alertas parados ou reiniciando, ou erro no registro da session-api;
2. às 07:45, sessão expirada, executor disponível, renovação ligada e nenhuma execução criada;
3. mais de três execuções automáticas no dia;
4. nova execução automática depois de recusa ou resultado incerto;
5. painel sem ler a disponibilidade, com a session-api no ar.

O comando verifica 1 a 4. Não são motivo: desconexão, falha de coleta ou SIAA fora do ar, que já ocorriam antes.

Volta: `/root/renov.py suspender`, `4-voltar.sh`, `4-voltar.sh --aplicar`, `/root/renov.py retomar`, em `/root/implantacao-api-janeiro`.
Não volta sozinha. Nunca durante uma execução.
