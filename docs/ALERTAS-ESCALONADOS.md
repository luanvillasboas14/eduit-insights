# Alertas escalonados (proposta, desligada por padrão)

Código: `src/alertas_escalonados.py` (regras) e `src/alertas.py` (ciclo, nível, congelamento e
recuperação). Testes: `tests/test_alertas_escalonados.py` (transporte simulado; nenhum envio real).

Liga com `SIAA_ALERTAS_ESCALONADOS=1` no serviço `alertas`. Sem essa variável, o serviço se comporta
exatamente como hoje: mesmas condições, mensagens e `GET /alertas`. O transporte continua sendo só o
log; o painel puxa `GET /alertas`. Nada aqui consulta o SIAA.

## Tipos e limites (configuráveis)

| Tipo | Quando abre | Nível | Variável (padrão) |
|---|---|---|---|
| `modulo_indisponivel` | estado `expirada`/`indisponivel`/`inconclusiva`/`atualizacao_manual` por N min **de agenda aberta e sem pausa** | aviso | `SIAA_ESC_MODULO_MIN` (15) |
| `episodio` | episódio aberto há N min | atenção | `SIAA_ESC_EPISODIO_MIN` (30) |
| `episodio` (mesmo incidente) | orçamento automático esgotado (`execucoes >= limite`) | crítico | — |
| `recorrencia` | o módulo cai de novo (`expirada`/`indisponivel`) até N min depois de se recuperar de uma queda que alertou | atenção | `SIAA_ESC_RECORRENCIA_MIN` (60) |
| `execucao_pendente` | execução criada e não assumida pelo executor há N min | atenção | `SIAA_ESC_PENDENTE_MIN` (5) |
| `execucao_prazo` | execução ativa além de N s desde o início | crítico | `SIAA_ESC_PRAZO_S` (600) |
| `renovacao_suspensa` | renovação suspensa por N min de agenda aberta | aviso | `SIAA_ESC_SUSPENSA_MIN` (240) |
| recuperação | evento `recuperado` dos tipos acima, só com evidência positiva | — | `SIAA_ESC_RECUPERACAO` (1) |

`SIAA_ESC_DESLIGADOS=recorrencia,execucao_pendente` desliga tipos individuais. O alerta de sinal do
executor (`executor`, `SIAA_ALERTA_EXECUTOR_MAX_S`) e o de falha/bloqueio (`renovacao`) continuam
como estão.

## Regras de deduplicação, identidade e agenda

- **Identidade**:
  - Cada incidente tem a referência dos próprios dados:
    - módulo: a última confirmação válida antes da queda;
    - episódio: o `desde`;
    - execução: o `criada_em`;
    - suspensão: o `atualizada_em`.
  - Mesma queda = mesma `ocorrencia`, inclusive depois de reinício ou perda de `alertas_estado.json`. Nesse caso a abertura é reenviada com o mesmo `id_entrega`, e o painel deduplica.
- **Escalonamento**:
  - O episódio sobe de nível sem trocar de ocorrência.
  - Cada subida envia um único `escalado` (`id_entrega` por nível). Nível nunca desce, e não há novo aviso se o orçamento for liberado.
- **Sem duplicação**:
  - Uma queda recorrente não gera também o aviso de indisponível.
  - Dois módulos caídos geram dois incidentes, um por módulo.
- **Agenda e pausas intencionais**:
  - O tempo só conta com a agenda aberta, sem pausa manual e sem pausa por indisponibilidade.
  - Nesses estados, e com `desatualizada`/`sem_dados`, o incidente congela: não abre, não sobe e não fecha.
  - Na reabertura da agenda o tempo da noite não conta. Um ciclo perdido conta no máximo dois intervalos.
- **Recuperação confirmada**:
  - Só fecha com evidência positiva: módulo `valida`, episódio encerrado, execução encerrada, suspensão retirada.
  - Fonte ilegível nunca fecha. Os módulos usam a fonte própria `status_publico`.
- **Desligar a proposta** com incidentes abertos: eles somem sem aviso de recuperação.

## Limitações

- Perder a memória (`escalonados` em `alertas_estado.json`) reinicia a contagem de tempo e esquece as recuperações recentes. Isso atrasa uma abertura e pode perder uma recorrência; nunca duplica.
- O serviço não detecta a própria queda (como hoje; `avaliado_em` exposto).
- Proposta sem prova em produção: ligar exige deploy do serviço `alertas` e a variável no Compose.
