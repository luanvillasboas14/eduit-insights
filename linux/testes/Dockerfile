# Imagem de TESTES offline do executor (sem navegador, sem rede em execução).
# Espelha as versões da imagem implantada do executor (verificadas em 17/12/2026 no contêiner):
#   Debian bookworm, Python 3.12, tesseract-ocr 5.3.0-2, tesseract-ocr-por 1:4.1.0-2,
#   opencv-python-headless 5.1.0.95, numpy 2.5.5, pillow 13.0.0, pytesseract 0.3.13.
# Uso: ver linux/testes/LEIAME.md. Roda com --network none.
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SIAA_SESSION_PUBLISH=0 \
    PYTHONPATH=/app/mfa_totp_test:/app LANG=C.UTF-8 TZ=UTC
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr=5.3.0-2 tesseract-ocr-por fonts-liberation fonts-dejavu-core ca-certificates xclip \
    && rm -rf /var/lib/apt/lists/*
COPY linux/testes/requirements-testes.txt /tmp/requirements-testes.txt
RUN pip install --no-cache-dir -r /tmp/requirements-testes.txt
WORKDIR /app/mfa_totp_test
