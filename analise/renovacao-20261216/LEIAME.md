# Análise offline: falhas por versão e políticas de renovação (16/12/2026)

Material para revisão independente. Não altera código de produção, política, limites nem frequência de ping.
Todos os números da simulação são **hipotéticos** (saída de um modelo), não previsões.

## Arquivos

| Arquivo | O que é |
|---|---|
| `extrair_etapas.py` | Extração de leitura apenas, no servidor, do histórico da API e dos logs do executor. Gera só estados, etapas e motivos. |
| `etapas_por_execucao.tsv` | Saída sanitizada: 85 execuções, de 16/11 a 16/12. Sem URL, cookie, cURL, ViewState nem dados de alunos. |
| `auditoria_por_versao.py` | Falhas por versão do executor efetivamente implantada, com exercício da etapa e reincidências. |
| `sim_politicas_renovacao.py` | Simulação dos cenários A, B, C e D (premissas no cabeçalho do arquivo). |
| `resultados.md` | Saída das duas análises nesta data. |

## Reproduzir

```
python auditoria_por_versao.py etapas_por_execucao.tsv
python sim_politicas_renovacao.py 20
```

Só biblioteca padrão. A simulação leva cerca de 1 min, com sementes fixas.

## Fatos usados pela simulação (do histórico)

- **Durações de sessão** (publicação até o primeiro 302, de 03/12 a 16/12):
  - Acadêmico: 16 valores;
  - Financeiro: 5 valores, mais longos.
- **Automáticas sem credencial (sessão reaproveitada) que publicaram:** 2 de 19 (de 30/11 a 15/12). Com credencial: 7 de 12.
- **Financeiro desde o #82:** 1 publicação em 5 tentativas (cenário "persistente").
- **Agenda real:** seg–sáb, 07:30–23:51 (America/Sao_Paulo); pings a cada 5–8 min.

## Revisão v2 (17/12): premissas do reaproveitamento

- `sim_politicas_renovacao_v2.py` substitui o `P_REUSO = 2/19` da v1. A v1 fica no repositório só para rastreabilidade.
- `reaproveitamento_reclassificado.tsv`: as 19 execuções que reaproveitaram o portal, por classe e pela versão que corrigiu cada causa.
  - 5 publicaram.
  - 7 tiveram parada de interface ou cópia **já corrigida** depois (#54, #56, #60, #68, #86).
  - **1 tem sessão expirada comprovada** (probe 302, `rn-943c004f`).
  - 6 são indeterminadas.
  - A v1 tratava todas as falhas como 302.
- Com as corrigidas excluídas, a chance de o módulo estar vivo no reaproveitamento fica entre 5/12 e 11/12. Por isso `q_vivo` varia em {0,42; 0,67; 0,92}.
- Estratégia **seletiva** (sem aumentar limites):
  - N0: reentrada sem credencial.
  - N1: login completo na **mesma** execução, uma vez, quando o probe dá 302 ou quando a parada não prova sessão viva.
- Resultado em `resultados_v2_sim.md` (hipotético).
