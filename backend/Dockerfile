# syntax=docker/dockerfile:1
FROM python:3.12-slim AS dependencies
WORKDIR /app
COPY pyproject.toml uv.lock ./
# extra_ca is optional: a CA bundle for build machines behind a TLS-inspecting proxy.
RUN --mount=type=secret,id=extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir --quiet "uv>=0.9,<1" \
    && uv sync --frozen --no-default-groups --no-cache --python /usr/local/bin/python

# The document worker: the same code plus LibreOffice, Tesseract and the document libraries.
# Build it with --target documents. The web server's image leaves them out on purpose.
FROM ubuntu:24.04 AS documents
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8 PATH=/app/.venv/bin:$PATH
# Languages for text recognition, as Ubuntu package names. Set OCR_LANGUAGES in .env to use them.
ARG OCR_PACKAGES="tesseract-ocr-eng tesseract-ocr-hin"
RUN apt-get update -qq \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        python3 tesseract-ocr $OCR_PACKAGES \
        libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
        fonts-liberation fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea fonts-lohit-deva \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home app \
    && mkdir -p /data /imports /ollama-models && chown app:app /data
WORKDIR /app
COPY --from=dependencies /usr/local/bin/uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-default-groups --group documents --no-cache --python /usr/bin/python3
COPY . .
RUN python -m compileall -q ai apps config
USER app
CMD ["celery", "-A", "config", "worker", "-Q", "documents", "--concurrency", "2", "--hostname", "documents@%h"]

FROM python:3.12-slim AS backend
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/app/.venv/bin:$PATH
RUN useradd --uid 10001 --create-home app \
    && mkdir -p /data /imports /ollama-models && chown app:app /data
WORKDIR /app
COPY --from=dependencies /app/.venv .venv
COPY . .
RUN python -m compileall -q ai apps config
USER app
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn config.asgi:application --host 0.0.0.0 --port 8000 --workers ${WEB_WORKERS:-2} --no-server-header --timeout-graceful-shutdown 20"]
