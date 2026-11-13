FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SIAA_SESSION_PUBLISH=0 \
    SIAA_STATE_DIR=/estado \
    SIAA_PROFILE_DIR=/perfil \
    SIAA_SECRET_DIR=/segredos \
    DISPLAY=:99

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        tesseract-ocr-por \
        xvfb \
        x11vnc \
        novnc \
        websockify \
        xclip \
        fonts-liberation \
        ca-certificates \
        libatomic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements.txt
COPY mfa_totp_test/requirements-canvas-remote.txt mfa_totp_test/requirements-canvas-remote.txt
RUN pip install --no-cache-dir \
        -r requirements.txt \
        -r mfa_totp_test/requirements-canvas-remote.txt \
    && playwright install --with-deps chromium

COPY src src
COPY mfa_totp_test mfa_totp_test
COPY linux/executor linux/executor
RUN chmod +x linux/executor/*.sh \
    && mkdir -p /estado /perfil /segredos

WORKDIR /app/mfa_totp_test
ENV PYTHONPATH=/app/mfa_totp_test:/app
CMD ["sh", "/app/linux/executor/entrypoint.sh"]
