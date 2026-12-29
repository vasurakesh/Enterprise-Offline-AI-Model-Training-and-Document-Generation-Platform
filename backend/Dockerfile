# syntax=docker/dockerfile:1
FROM python:3.12-slim AS dependencies
WORKDIR /app
COPY pyproject.toml uv.lock ./
# extra_ca is optional: a CA bundle for build machines behind a TLS-inspecting proxy.
RUN --mount=type=secret,id=extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir --quiet "uv>=0.9,<1" \
    && uv sync --frozen --no-dev --no-cache --python /usr/local/bin/python

FROM python:3.12-slim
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
