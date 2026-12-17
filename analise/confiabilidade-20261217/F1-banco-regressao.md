# F1 — Banco histórico de regressão (17/12/2026)

## Inventário e deduplicação

- **Servidor:** estado do executor e `/var/lib/siaa-retencao`. São 196 arquivos de imagem, 108 conteúdos únicos (md5), 36 MB. Foram copiados **uma vez** para uma pasta local privada; nada foi publicado.
- **Repositório (#93):** 64 fixtures em `canvas_remote/fixtures/*`.
- **Catálogo (`catalogo.tsv`, só metadados):** 103 imagens únicas, organizadas por execução/incidente, módulo, etapa, versão implantada na data do arquivo, origem e dimensões.
  - Origem: 100 **sanitizadas** (recortes do executor), 2 **reconstruídas/fixture** e 1 **original não sanitizada** (`rede-bruta-nao-sanitizada.png`). Essa última ficou só local e não foi avaliada nem publicada.
  - Etapas: `menu_observacao` 32, `rede` 14, `login` 11, `tela` 10, `devtools` 7, `menu_parada` 6, `formulario_recusa` 3 (+3 cópias), além de `copia`, `filtro`, `aviso` e outras.

## Método (`regressao_offline.py`, `comparar_regressao.py`)

- Imagem de testes local `linux/testes/Dockerfile` (branch `infra/testes-linux`), com as mesmas versões do executor, rodando em `--network none`.
- Cada captura compatível é recolocada na tela 1919×838 na mesma posição em que foi gravada (**reconstrução**). As funções reais rodam em duas versões:
  - **implantada:** `c67a769` (#86);
  - **candidato #93:** `4e95ae4`.
- **Menu:** primeiro clique de `open_consulta` com a tela estática, por clique real (`click_shot`) ou por página simulada.
  - O alvo é conferido por um OCR **independente** só da faixa clicada.
  - O esperado vem de outro OCR independente do recorte inteiro: se o filho do módulo está visível.
  - Três casos em que o OCR do verificador falhou (rótulo realçado em azul) foram **conferidos visualmente** e estão em `rotulos_manuais.tsv`.
- **Recusa do formulário:** menu com o filho visível, clique e a página igual ao recorte.
- **Rede:** `ler_lista` + `avaliar_requisicoes_buscar`, com rótulos em `rotulos_rede.tsv` (2 conferidos visualmente).
- **Limite:** uma captura decide **uma etapa**. Não prova a execução inteira. Sequências de várias telas ficam com os testes reconstruídos do #88.

## Resultado (57 avaliações em 52 capturas)

| etapa | implantada | #93 | capturas |
|---|---|---|---|
| menu (observação inicial) | correto | correto | 32 |
| menu (paradas históricas; módulo desconhecido testado nos dois) | correto | correto | 10 |
| menu, parada rn-f8180c08 (Financeiro, "item de consulta ausente") | **FN** (para de novo) | correto (clica "Consultas" do Financeiro) | 1 |
| formulário ausente com aviso "Funcionalidade indisponível" (rn-58fdeaab, rn-9beb54ba) | **classe errada** (`formulario ausente`) | correto (`modulo_indisponivel` → reabertura única) | 2 |
| formulário ausente na aba Início (rn-643e1b9e) | inconclusivo | inconclusivo | 1 |
| Rede (tipo não XHR ×4, nome não exato, ok, 302, quantidade 1 ×4) | correto | correto | 11 |

- **Falsos positivos (clique ou aceitação errados):** **0** nas duas versões.
- **Falsos negativos:** 1 na implantada (rn-f8180c08), 0 no #93.
- **Falhas históricas ainda reproduzíveis por código:**
  - **#93:** 0 das 8 falhas de código que têm captura compatível (4 tipo não XHR, 1 nome não exato, 1 item de consulta ausente, 2 classes do aviso).
  - **Implantada:** 3 (o item de consulta ausente e as 2 classes do aviso). As de tipo não XHR e nome não exato já estão corrigidas na implantada (#82/#86).
- **Falhas externas** (módulo indisponível, 302, página com aviso): continuam ocorrendo, e as duas versões **recusam corretamente** (5 capturas).
- **Não avaliado automaticamente nesta rodada:** login (11), telas (10), DevTools (7), cópia (2). O código de login, cópia e DevTools é **idêntico** nas duas versões (o #93 só altera menu e formulário), e não há rótulos independentes.

## Reuso

```
docker build -t eduit-testes-executor:local -f linux/testes/Dockerfile .            # branch infra/testes-linux
python catalogar.py <banco>/raiz <manifesto.tsv> > catalogo.tsv                      # na imagem
python regressao_offline.py <codigo> <banco>/raiz catalogo.tsv decisoes-<versao>.jsonl  # por versão
python comparar_regressao.py <dir_saida>                                             # tabela final
```
