# Testes offline do executor em Linux

Imagem com as mesmas versões do executor implantado: Debian bookworm, Python 3.12, tesseract-ocr 5.3.0-2 + `por` 1:4.1.0-2, opencv-python-headless 5.1.0.95, numpy 2.5.5, pillow 13.0.0, pytesseract 0.3.13. Inclui também as fontes Liberation, que têm as métricas da Arial, e DejaVu.

```sh
docker build -t eduit-testes-executor:local -f linux/testes/Dockerfile .
docker run --rm --init --network none --cpus 4 -v "$PWD":/src:ro eduit-testes-executor:local sh /src/linux/testes/rodar.sh
```

## Dependências explícitas

| dependência | Windows | Linux (esta imagem) |
|---|---|---|
| fonte dos geradores sintéticos (`_fonte_arial`) | `C:\Windows\Fonts\arial.ttf` | Liberation Sans (mesmas métricas). Sem nenhuma das duas o teste **falha**; não é pulado. Dois testes dependem do desenho exato dos glifos da Arial (com a Liberation o OCR lê `5` como `S` e a conta fica `insuficiente`, que é falha segura): `ContaEAvisoSanitizadosTest.test_leitura_simples_recupera_igualdade_exata` e `EscolhaContaIncertaTest.test_captura_sanitizada_confirma_so_o_endereco_inteiro`. Para passarem no Linux é preciso a Arial real (pacote `ttf-mscorefonts-installer`, que exige aceitar a EULA da Microsoft: decisão do responsável). |
| Tesseract + idioma `por` | instalação local | versão fixa da imagem |
| capturas locais privadas (`diagnostico-avd-linux`) | caminho local | ausentes. Os 3 testes já pulam com motivo específico ("captura local ausente"); as versões sanitizadas estão em `canvas_remote/fixtures`. |
| checkout da API (`SIAA_API_REPO`, `SIAA_API_REPO_ANTERIOR`) | variável de ambiente | montar o checkout e passar `-e SIAA_API_REPO=/api` |
| rede | — | `--network none`: nenhum teste deve depender de rede |
| init (PID 1) | — | `--init` é obrigatório: o roteiro `test_ciclo_vida.sh` usa `kill -0`, que considera vivo um zumbi; sem init, os órfãos dos processos simulados não são recolhidos e o teste falha na suíte completa |
| árvore gravável | — | `rodar.sh` copia o checkout para `/app`: os testes gravam diagnósticos e perfis dentro da árvore |
| `xclip` | `powershell` para limpar a área de transferência (**limpa a área de transferência real de quem roda os testes**) | instalado, igual ao executor; sem tela, sai com erro e `check=False` |
| `powershell` | nativo | ausente: `test_prova_producao` (2 testes) testa um script `.ps1` e só roda no Windows; falha com `FileNotFoundError: powershell` |
| OCR do Windows | Tesseract local | `test_aprovar_solicitacao_ocr.LinkSemNaoTest.test_regra_antiga_recusava_a_leitura_da_faixa` afirma que a regra ANTIGA falhava; com o Tesseract da produção Linux ela lê a faixa (a falha histórica da p7 dependia do OCR daquele ambiente). A regra nova passa nos dois |
| tela / navegador | — | não usados: Playwright só como biblioteca; páginas falsas nos testes |

## Desempenho

Os testes de OCR real são CPU-bound. Rode uma suíte por vez (`--cpus` limita) e não junte com outras cargas.
