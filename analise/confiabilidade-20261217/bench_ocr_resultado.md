| componente | versão | n | total ms mediana | p90 | p95 | OCR % do total | chamadas OCR (mediana) | repetidas (mediana) | px por decisão (mediana, Mpx) | RSS máx MB |
|---|---|---|---|---|---|---|---|---|---|---|
| aviso_pagina | candidato | 9 | 305 | 371 | 372 | 90% | 1 | 0 | 3.38 | 176 |
| filtro_evidencia | candidato | 3 | 2807 | 2811 | 2811 | 97% | 3 | 0 | 16.03 | 176 |
| filtro_evidencia | implantado | 3 | 2904 | 3140 | 3170 | 96% | 3 | 0 | 16.03 | 173 |
| login_observar | candidato | 36 | 1015 | 1503 | 1890 | 95% | 2 | 0 | 6.72 | 176 |
| login_observar | implantado | 36 | 1058 | 1577 | 1793 | 95% | 2 | 0 | 6.72 | 173 |
| menu_decisao | candidato | 96 | 968 | 1456 | 1586 | 94% | 10 | 0 | 0.39 | 146 |
| menu_decisao | implantado | 60 | 565 | 623 | 643 | 96% | 2 | 0 | 1.03 | 141 |
| rede_lista | candidato | 12 | 505 | 566 | 590 | 96% | 1 | 0 | 1.36 | 165 |
| rede_lista | implantado | 12 | 506 | 581 | 596 | 97% | 1 | 0 | 1.36 | 149 |

## Chamadores de OCR (total de chamadas em todas as repetições)

- aviso_pagina / candidato: _ocr_from_tesseract_gray 9
- filtro_evidencia / candidato: _ocr_from_tesseract_gray 9
- filtro_evidencia / implantado: _ocr_from_tesseract_gray 9
- login_observar / candidato: _ocr_from_tesseract_gray 69
- login_observar / implantado: _ocr_from_tesseract_gray 69
- menu_decisao / candidato: _ocr_from_tesseract_gray 972
- menu_decisao / implantado: _ocr_from_tesseract_gray 132
- rede_lista / candidato: _ocr_from_tesseract_gray 12
- rede_lista / implantado: _ocr_from_tesseract_gray 12
