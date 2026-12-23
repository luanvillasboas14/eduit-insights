# Checkpoint 23/12: fila de suítes e replays no servidor

## Estado ao encerrar (14:42 UTC)

- **PRs em rascunho:**

  | PR | Conteúdo | Commit |
  |---|---|---|
  | #118 | reconexão | `5d09013` |
  | #120 | API C | `6e6ac52` |
  | #121 | executor C | `c9c4d7d` |
  | #122 | API F | `c1160e9` |
  | #123 | executor F | `be1ba7f` |
  | #119 | proposta e replays | este commit |

- **Integração local:** ramo `local/integracao-118-117-c-f` (`d3ed122`), **não publicado**. Junta o
  #117, o #118 e os prazos C e F, com os conflitos de `renovador.py` e `compose.yml` resolvidos à
  mão. Os testes direcionados passaram: 342 OK.
- **Fila em `<servidor>`:** roda sozinha, com o supervisor `/root/fila/supervisor.sh` (`setsid`,
  pai = PID 1).
  - **Ordem:**
    1. suíte base `9039eae`, já em execução desde 14:14 UTC, com limite às 17:14 UTC;
    2. suíte `f`, com o #123 (que contém o #118 e o #121);
    3. suíte `integ`, com o ramo local de integração;
    4. replay completo (`replay_prazos_abertura.py`, seções 1 a 5);
    5. replay de integração da F (`replay_integracao_f.py`).
  - **Isolamento:** cada etapa roda num contêiner `--rm` da imagem implantada do executor, com
    `--network none`, `--cpus 1`, `--memory 1g` e `nice 10`. Os únicos volumes são
    `/root/tlin/<lado>` e `/root/rlin`, montados somente leitura. Não há volume de produção.
  - **Timeouts:** 3 h por suíte (`timeout` dentro e fora do contêiner, mais `docker rm -f` no fim)
    e 30 min por replay. Uma falha não interrompe as etapas seguintes.

## Recuperar os resultados

```sh
ssh root@<servidor> 'cat /root/fila/supervisor.log; cat /root/fila/RESUMO.txt; ls /root/fila/*.rc'
```

| Arquivo | Conteúdo |
|---|---|
| `/root/fila/todos.fim` | fila concluída |
| `/root/fila/RESUMO.txt` | resumo |
| `/root/fila/<etapa>.rc` e `/root/fila/<etapa>.fim` | código de saída e marcador por etapa |
| `/root/tlin/{base,f,integ}.out` | saída das suítes |
| `/root/tlin/{base,f,integ}.rc` | código de saída das suítes |
| `/root/rlin/{full,f}.md`, `.err`, `.rc` | saída, erros e código dos replays |

O código 124 indica timeout.

## Continuar na próxima sessão

1. **Comparar as falhas das suítes.**
   - Listar as falhas de cada uma:
     `grep -E "\.\.\. (FAIL|ERROR)" /root/tlin/<lado>.out | sort`.
   - **Critério:** nenhuma falha em `f` ou `integ` que não exista na `base`.
   - Falhas já esperadas na base:
     - `OSError: cannot open resource`: fonte do Windows ausente na imagem;
     - `test_aprovar_solicitacao_ocr.LinkSemNaoTest`: falha também no #118 local.
2. **Copiar as saídas dos replays** para o #119:
   - `/root/rlin/full.md` vai para `ops/replay_prazos_abertura_saida.md`, com o cabeçalho de
     origem;
   - `/root/rlin/f.md` vai para `ops/replay_integracao_f_saida.md`.
   - Na imagem Linux deve aparecer SIGINT antes de SIGTERM.
3. **Atualizar as descrições:** #119 e #123 com os números das suítes Linux, e #121/#122/#123 com
   a referência à proposta.
4. **Limpar o servidor:** `/root/tlin`, `/root/rlin`, `/root/fila` e `/root/tapi`, depois de olhar o
   conteúdo. Não há contêiner a remover: são todos `--rm`.
5. **Limpar os worktrees locais:** `eduit-prazos-c-api`, `eduit-prazos-c-exec`, `eduit-ext-api`,
   `eduit-ext-exec` e `eduit-integ`.

Sem merge, deploy, prova real, Renovar ou Liberar. A ordem segura de implantação está em
`PROPOSTA-PRAZOS-ABERTURA.md`, seção "Ordem segura de implantação".
