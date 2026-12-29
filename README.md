# Enterprise Offline AI Platform

A self-hosted platform for managing local language models, organizational knowledge, fine-tuning and
document generation. It runs entirely on your own machines and needs no internet connection once installed.

The platform is built in eight phases. **Phases 1 (foundation) and 2 (document intelligence) are what this repository contains now.**

| Works now | Later phases |
|---|---|
| Sign-in, four roles, departments, audit log | Retrieval with citations, AI chat (3) |
| Dashboard with live hardware and usage figures | Writing-style profiles (4) |
| Ollama model list, import, clone, customize, compare, export, delete | LoRA/QLoRA training (5) |
| Versioned model settings, compatibility check for fine-tuning | Evaluation, GGUF conversion, deployment (6) |
| Document repository: 20 file types, folders, OCR, categories, versions | Document studio (7) |
| Knowledge bases, with access by department | Hardening (8) |
| Health checks and an offline installation package | |

## Start it

You need Docker with Compose 2.24 or newer. The commands work in PowerShell and in a Linux or macOS shell.

```
docker build -t offline-ai-platform/backend:0.2.0 backend
docker build -t offline-ai-platform/documents:0.2.0 --target documents backend
docker build -t offline-ai-platform/web:0.2.0 -f deploy/nginx/Dockerfile .
docker pull postgres:17-alpine
docker pull redis:8-alpine
docker run --rm --user root -v "${PWD}:/out" offline-ai-platform/backend:0.2.0 python scripts/init_env.py --ollama host
docker compose up -d
```

The sixth command prints the first administrator password. Open http://localhost:8080 and sign in as `admin`.
`--ollama host` uses the Ollama installed on the machine; `--ollama bundled` runs one in a container.

Already running phase 1? See [Upgrade](docs/deployment.md#7-upgrade).

- [Deployment guide](docs/deployment.md): offline installation, Ollama options, GPU, HTTPS, backup
- [Architecture](docs/architecture.md): how the parts fit together, and why
- [API description](docs/openapi.yaml): OpenAPI 3

## Develop

```
# Backend: needs PostgreSQL, and for the extraction tests LibreOffice and Tesseract. Redis is only needed for background work and live updates.
cd backend
uv sync
export SECRET_KEY=dev DATABASE_URL=postgres://user:password@localhost:5432/db
uv run pytest
uv run ruff check . && uv run ruff format --check .

# Frontend: `npm run dev` proxies /api and /ws to localhost:8000.
cd frontend
npm ci
npm test && npm run lint && npm run build
```

Set `OLLAMA_TEST_URL`, `OLLAMA_TEST_GGUF` and `OLLAMA_TEST_MODELS_DIR` to include the tests that need a real
Ollama server. `e2e/smoke.mjs` drives a running installation in a browser; use a test installation, because it
creates users and models. `e2e/documents.mjs` does the same for documents, with the sample collection that
`uv run python -m tests.samples ../samples` creates.

After an API change, run `python manage.py spectacular --file ../docs/openapi.yaml`.
