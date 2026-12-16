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
