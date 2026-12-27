# Executor de janeiro: implantado em 27/12/2026

Resultado em `docs/IMPLANTACAO-EXECUTOR-JANEIRO-2026-12-27.md`. Abaixo, o roteiro usado.

PR #135, SHA `a6254b2` = #128 + #130 + #110. Código igual ao da prova supervisionada de 27/12. Exige a API do #134, já no ar.

**Comprovado:** 260 testes dos módulos alterados e 26 imports na imagem de produção; ensaio com a API nova; precheck, backup e simulação da volta no servidor.
**Não comprovado:** Reconectar real, confirmação lenta real e o renovador novo em produção.
**Fora do pacote:** #132. Sem ele, o executor não religa sozinho depois de um reinício do servidor.

1. `1-precheck.sh`; `2-backup.sh`.
2. `3-ensaiar-imagem.sh <pacote.tar>` (`git archive` do SHA): constrói sem trocar o serviço. numpy e OpenCV não têm versão fixa; se algo mudar, parar.
3. `/root/renov.py suspender`.
4. Merge do #135 em `feat/executor-linux`, com `--match-head-commit`.
5. Environment de `siaa-executor-linux`, só acrescentar: `SIAA_RECONEXAO_WINDOWS_APP=1`, `SIAA_REDE_CONFIRMACAO_LENTA=1`,
   `SIAA_RENOVACAO_CLASSIFICACAO_TECNICA=1`, `SIAA_OCR_UMA_THREAD=1`.
6. Um deploy. `4-conferir.sh`: tudo OK. `/root/renov.py retomar`.

O deploy recria o contêiner: o navegador fecha e a próxima renovação deve fazer login completo.

**Voltar:** `/root/renov.py suspender`; `5-voltar.sh`; `5-voltar.sh --aplicar`; `/root/renov.py retomar`; reverter o merge.
Voltar se: o contêiner reiniciar, o navegador não responder, houver relato recusado pela API, nova tentativa depois de recusa ou
resultado incerto, ou duas aberturas seguidas com uma parada que não existia antes.
