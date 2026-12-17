# F8 — Ambiente de testes reproduzível em Linux

- **Branch:** `infra/testes-linux`, a partir do #93 `4e95ae4`, commits `d0aaf65` e `83b4a87`. Nenhum PR foi alterado.
- **Imagem:** `linux/testes/Dockerfile`, com as mesmas versões do executor implantado (Debian bookworm, Python 3.12, Tesseract 5.3.0-2 + `por` 4.1.0, OpenCV 5.1.0.95, numpy 2.5.5, Pillow 13.0.0), mais as fontes Liberation/DejaVu e o `xclip`.
- **Execução:** `linux/testes/rodar.sh`, com `--init` e `--network none`, sobre uma cópia gravável do checkout. O comando está no `LEIAME.md`.

## Resultado da suíte do #93 (1.070 testes, ~9,5 min com `--cpus 6`)

| rodada | falhas + erros | causas |
|---|---|---|
| 1 — checkout somente leitura, imagem original | 2 + 12 | fonte do Windows (6), árvore somente leitura (4), `xclip` (1), `powershell` (2), OCR do Windows (1) |
| 2 — cópia gravável, fonte portável, `xclip` | 4 + 2 | roteiro de shell (só na suíte completa), glifos da Arial (2), `powershell` (2), OCR do Windows (1) |
| 3 — + `--init` | **3 + 2** | glifos da Arial (2), `powershell` (2), OCR do Windows (1) |

## Causas e tratamento

Nenhum teste removido, nenhuma asserção alterada, nenhum skip novo.

| causa | testes | tratamento |
|---|---|---|
| `C:\Windows\Fonts\arial.ttf` fixo nos geradores sintéticos | 6 | `_fonte_arial`: Arial, senão Liberation Sans; sem nenhuma, **falha** com mensagem clara. 4 passam. |
| glifos da Arial | 2 | com a Liberation, o OCR lê `aluno50` como `alunoS0` → conta `insuficiente` (**falha segura**: sem confirmação falsa). Para passar no Linux é preciso a Arial real (`ttf-mscorefonts-installer`, **exige aceitar a EULA da Microsoft: decisão sua**). |
| testes gravam dentro da árvore (`canvas_remote/diagnostics`, perfis) | 4 | `rodar.sh` copia o checkout para uma área gravável. **Higiene:** o ideal é os testes usarem diretório temporário. |
| zumbis sem init (`kill -0` vê zumbi como vivo) | 1 roteiro (5 cenários) | `docker run --init`. Passava isolado e falhava na suíte completa. |
| `xclip` ausente | 1 | instalado, igual ao executor. **Higiene:** no Windows, esse teste **limpa a área de transferência real** de quem roda. |
| `powershell` | 2 (`test_prova_producao`) | testes de um script `.ps1`, legitimamente só para Windows. Falham com `FileNotFoundError` explícito. |
| OCR do Windows | 1 (`test_regra_antiga_recusava_a_leitura_da_faixa`) | a asserção afirma que a regra **antiga** falhava. Com o Tesseract da produção Linux, ela lê a faixa: a falha histórica da p7 dependia do OCR daquele ambiente. A regra nova passa nos dois ambientes. |
| skips existentes (12) | — | já específicos ("captura local ausente", `SIAA_API_REPO`, `SIAA_API_REPO_ANTERIOR`); mantidos. |

**Dependência de rede:** nenhuma. A suíte inteira roda com `--network none`.
