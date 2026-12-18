# Base de validação visual e comparação de motores

Ferramenta offline. Nada aqui é importado pelo executor (só o contrário: a base usa as regras dele).

| Arquivo | O que faz |
|---|---|
| `construir.py` → `manifesto.json` | 502 amostras rotuladas à mão: id, incidente, componente, caixa, valor esperado, condição, decisão, conjunto |
| `sinteticas.py` | 70 células geradas, 26 delas parecidas com o alvo e erradas (`206`, `304`, `xhr/`...) |
| `ler_motor.py` | lê todas com um motor: `tess_atual`, `tess_otimo`, `paddle`, `easyocr` |
| `comparar.py` | estratégias A a L com a mesma regra de decisão |
| `repetir_listas.py` | decisão da lista inteira: leitura do #103 x camada nova |
| `medir_tempo.py` | início, mediana, p95, CPU e memória, um motor por vez |
| `simular.py` | falhas históricas x regras reais da recuperação |

**Divisão:** por incidente inteiro (nenhuma captura de um incidente aparece nos dois lados).
`desenvolvimento` serve para ajustar; `validacao` só para medir. `inedita` marca a validação que também não
foi usada para desenvolver o #103.

## Reproduzir

Ambientes isolados, fora do repositório e da imagem (Python 3.13, CPU):

```
python -m venv venv-paddle  && venv-paddle/Scripts/pip install paddlepaddle==3.3.1 paddleocr==3.8.0 pytesseract opencv-python-headless
python -m venv venv-easyocr && venv-easyocr/Scripts/pip install easyocr==1.7.2 torch==2.16.0 opencv-python-headless pytesseract
cd mfa_totp_test
OCR_MODELOS=<modelos> python -m visao_base.ler_motor <motor> <res>/<motor>-0.json 0/1
python -m visao_base.comparar <res> comparacao.json
SIAA_VISAO_PADDLE=<modelos>/latin_PP-OCRv5_mobile_rec python -m visao_base.repetir_listas listas.json
```

Modelos oficiais: Paddle `latin_PP-OCRv5_mobile_rec` e `en_PP-OCRv5_mobile_rec` (21 MB); EasyOCR `latin_g2`
e detector (94 MB). Depois de baixados, nada sai da máquina.

## Limites

- Tesseract local 5.4.0; o servidor usa 5.3.0. Repetir a medida no servidor antes de qualquer decisão de produção.
- Poucas células da Rede na validação (21 claras e 6 com texto selecionado). 0 erro em 7 não prova 0 %.
- Não existe captura do incidente de 12/12 (rn-e0d421b8).
- Pontuações de confiança não foram usadas: as escalas dos motores não são comparáveis.
