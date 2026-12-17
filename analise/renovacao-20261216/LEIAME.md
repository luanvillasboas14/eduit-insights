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

## Revisão v3 (17/12): só evidência observável na decisão

- **Problema confirmado na v2:** o gatilho do N1 lia `not vivo[m]`, que é o estado real do simulador.
  - O resultado equivalia a uma regra observável ("probe 302 ou parada indeterminada leva ao N1") só porque a v2 supunha que um módulo expirado nunca aparece como "interface com sessão viva".
- **Correção na v3 (`sim_politicas_renovacao_v3.py`):** cada parte ficou separada.
  - Estado real: `vivo`, que o executor não vê.
  - Evidência: `observar()`, a única função que lê o estado real.
  - Decisão: `decidir_n1(evidências)`.
  - Matriz de confusão por módulo pendente: VP, FP (N1 com o módulo vivo), FN (expirado sem N1) e VN.
  - O erro de evidência `ERRO_EXP` vale 0 ou 0,2 na seletiva.
- **Reconciliação "5 sondas 302" × "1 expiração comprovada":**
  - Das 5 sondas 302 do relatório anterior (rn-8dea7652, rn-4ce04875, rn-0afbe92d, rn-abe8fc2b, rn-943c004f), 4 copiaram uma linha **antiga** da Rede. Esse foi o motivo do #56 e do #60 (`rede_limpa.py`).
  - O 302 dessas 4 veio de um cookie antigo e não informa nada sobre a sessão corrente: o estado é **desconhecido**, não expirado.
  - A v2 as tinha excluído do denominador. A v3 usa os limites honestos 5/19 a 18/19, ou seja, `q_vivo` ∈ {0,26; 0,5; 0,75; 0,95}.
- **Resultado (`resultados_v3_sim.md`, política A, hipotético):** as conclusões da v2 se mantêm.
  - A seletiva fica igual ou acima de "sempre autenticar" em disponibilidade.
  - Usa cerca de 15–24 autenticações automáticas por semana, contra cerca de 27–28 em "sempre".
  - O ganho sobre o cego cai de cerca de 20 p.p. (`q_vivo` 0,26) para cerca de 1–2 p.p. (`q_vivo` 0,95).
  - Com `ERRO_EXP` = 0,2, os FN custam 1–3 p.p. no Acadêmico quando `q_vivo` é baixo.
