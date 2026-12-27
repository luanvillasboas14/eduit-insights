# Confiabilidade: reinício automático, indicadores e riscos (27/12/2026)

Trabalho offline depois da implantação do #135. **Nada mudou em produção:** só leituras. Legenda: **[M]** medido em dados reais,
**[S]** simulado, **[H]** hipótese.

## 1. Reinício automático (#132)

O #132 foi atualizado sobre o executor implantado (`194b072`). A diferença são 4 arquivos. A dependência da API (#133) já está em produção.

**Simulação [S]:** renovador e API reais, com 3 logs reais (login completo, só login local, sessão reaproveitada). O renovador
morre em cada ponto relevante, volta, e o dia segue até a abertura seguinte. Foram 630 quedas em 5 modos: normal, um aviso
perdido, registro local perdido, servidor inteiro fora por 5 min e a mesma queda todo dia.

| Momento da queda | No mesmo dia | Na abertura seguinte |
|---|---|---|
| Antes do login | 1 execução, nada publicado | recupera sozinho |
| Do início ao fim do login | 1 execução, nada publicado | **espera uma pessoa** |
| Login aceito, durante a coleta | 1 execução, nada publicado | recupera sozinho |
| Só o Acadêmico publicado | 1 execução, Acadêmico preservado | recupera sozinho |
| Os dois publicados | 1 execução, os dois valem | normal |

- **Duplicidade: nenhuma.** Nunca houve segunda execução no dia da queda.
- **Trava residual:** 33 de 33 testes de ciclo de vida em Linux, e os ensaios anteriores em contêineres reais continuam válidos
  (os scripts não mudaram).
- **Mesma queda todo dia:** se for sempre antes do login, a API tenta por 6 aberturas e para. Se for durante o login, para no primeiro
  dia. Se for depois do login aceito, tenta uma vez por dia (6 a 7 autenticações em 7 aberturas).

**Defeito encontrado e corrigido no #132.** Com a API fora desde o começo do login, a queda ficava registrada "sem credencial" e a
abertura seguinte autenticava sem revisão. Agora, ao voltar, o renovador reenvia as etapas guardadas no log antes de avisar a
interrupção. Usa só o contrato atual e não inicia prova. Conferido antes e depois com a mesma simulação: 21 de 21 quedas com
credencial não eram registradas; depois, 14 de 14 foram.

**Testes:** 78 suítes do executor no Linux local, 1270 testes. Restam falhas em 3 suítes, idênticas no código implantado: fonte do Windows, PowerShell e versão do Tesseract da imagem de teste.

**Limites**
- A abertura do dia da queda é perdida, mesmo quando a queda foi antes do login.
- O log não é forçado ao disco a cada linha. Numa queda de energia, os últimos segundos podem se perder [H].
- Se a API encerrar a execução antes de o executor voltar, o reenvio é recusado e a lacuna continua.
- Se o Chrome morrer, o Docker religa sem número máximo. Os logins continuam limitados pela API.
- Reboot do servidor real: não comprovado.

## 2. Indicadores das próximas 7 aberturas

`ops/indicadores_aberturas.py` lê cópias e gera a comparação. Não acessa produção. Testes: `ops/test_indicadores_aberturas.py`.

As 7 aberturas são 28, 29, 30 e 31/12, 1, 2 e 4/01. **Copiar os dados em 31/12 e em 4/01**, depois das 23:51, porque a produção
guarda só ~9 dias de eventos, ~12 de sondas e 30 logs.

```
python ops/indicadores_aberturas.py PASTA_DAS_COPIAS --desde 2026-12-18
```

Liberar ou religar o executor não ficam no histórico: informar com `--intervencao AAAA-MM-DD`.

**Linha de base** (completa em `ops/aberturas-antes-do-135.md`):

| Indicador | 17/11 a 26/12, 35 dias [M] | Últimas 7 [M] | Janeiro [S] |
|---|---|---|---|
| Os dois prontos às 08:30 | 29 % | 43 % (3 de 7) | 85,6 % |
| Sucesso na 1ª tentativa | 23 % | 29 % (2 de 7) | – |
| Falhas recuperadas sem pessoa, no dia | 15 % (4 de 27) | 20 % (1 de 5) | – |
| Disponibilidade Acadêmico / Financeiro | 54,4 / 56,8 % | 66,5 / 66,5 % | 88,4 / 82,7 a 85,6 % |
| Minutos indisponíveis por dia, mediana | 515 | 109 | 121 (média) |
| Renovação dos dois, mediana | 264 s | 403 s | – |

- O histórico mistura várias versões, dias com a renovação desligada e correções no meio do caminho. "Últimas 7" é a comparação mais justa.
- Com 7 aberturas, uma falha muda o resultado em 14 pontos: serve para achar problema, não para provar melhora.
- "Exceção TimeoutError" em 22, 23 e 25/12 é a desconexão do Windows App, já investigada.
- **Lacunas:** acerto do OCR não é medido, só tempo e paradas. Envio de credencial por tipo só existe desde 18/12. Sem log, reconexão aparece como "?".

## 3. Riscos para janeiro

| Prioridade | Risco | Evidência | Proposta |
|---|---|---|---|
| **1** | Servidor ou executor cai e o executor não volta | [M] 26 a 27/12: servidor ~9 h fora; executor só voltou à mão | Implantar o #132 depois da leitura da abertura de 28/12 |
| **2** | Falha sem aviso fora do painel | [M] o destino dos alertas é só o painel. 14 dos 23 incidentes ficaram mais de 3 h abertos | Aviso externo para "bloqueada" e "sem sinal", e uma checagem de fora do servidor. Exige decisão |
| **3** | Queda da sessão durante o dia | [M] Acadêmico caiu no mesmo dia em 29 de 48 publicações; Financeiro, em 9 de 30 | Acompanhar pelo analisador; não mudar limites agora |
| **4** | O renovador morre e o contêiner continua "no ar" | [M] o supervisor só avisa no log. Nunca observado; o laço tolera erros. A API abre "sem sinal" em 3 min | Coberto pelo item 2 |
| **5** | Disco | [M] 69 % usado, 62 GB livres; cópias de segurança somam 17 GB em 5 semanas | Sem urgência. Limpeza combinada em janeiro, com lista prévia |

**Verificado, sem ação:** logs do Docker limitados (10 MB × 3); histórico e logs do executor com teto; nenhum processo zumbi; nenhuma falta de
memória ou erro de disco em 3 dias; relógio sincronizado; atualização automática do sistema não reinicia o servidor nem inclui o Docker;
indisponibilidade do SIAA vira pausa, não login. **Causa da queda do servidor em 26/12: desconhecida** (o registro para sem desligamento normal).
