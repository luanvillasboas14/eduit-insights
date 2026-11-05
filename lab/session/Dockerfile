FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt

COPY src ./src
COPY lab/session/mock_siaa.py ./lab/session/mock_siaa.py

RUN mkdir -p /app/cookies
