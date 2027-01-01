# Enterprise Offline AI Platform

A self-hosted platform for managing local language models, organizational knowledge, fine-tuning and
document generation. It runs entirely on your own machines and needs no internet connection once installed.

The platform is built in eight phases. **Phases 1 (foundation),
2 (document intelligence), 3 (retrieval and chat) and 4 (writing styles) are what this repository contains now.**

| Works now | Later phases |
|---|---|
| Sign-in, four roles, departments, audit log | LoRA/QLoRA training (5) |
| Dashboard with live hardware and usage figures | Evaluation, GGUF conversion, deployment (6) |
| Ollama model list, import, clone, customize, compare, export, delete | Document studio (7) |
| Versioned model settings, compatibility check for fine-tuning | Hardening (8) |
| Document repository: 20 file types, folders, OCR, categories, versions | |
| Knowledge bases, with access by department | |
| Search by meaning and exact words, with reranking | |
| AI chat that answers from the documents and cites the page | |
| Connections between documents: references, replaced versions, names, terms | |
| Writing styles learned from your documents, with review, approval and versions | |
| Terminology: approved terms, and suggestions from the documents | |
| Rewriting, drafting and checking texts in a style, with a comparison of the facts | |
| Health checks and an offline installation package | |

## Start it

You need Docker with Compose 2.24 or newer. The commands work in PowerShell and in a Linux or macOS shell.

```
docker build -t offline-ai-platform/backend:0.4.0 backend
docker build -t offline-ai-platform/documents:0.4.0 --target documents backend
docker build -t offline-ai-platform/ai:0.4.0 --target ai backend
docker build -t offline-ai-platform/web:0.4.0 -f deploy/nginx/Dockerfile .
docker pull postgres:17-alpine
docker pull redis:8-alpine
docker pull qdrant/qdrant:v1.21.0-unprivileged
docker run --rm --user root -v "${PWD}:/out" offline-ai-platform/backend:0.4.0 python scripts/init_env.py --ollama host
docker compose up -d
```

The second to last command prints the first administrator password. Open http://localhost:8080 and sign in as `admin`.
`--ollama host` uses the Ollama installed on the machine; `--ollama bundled` runs one in a container.

For documents in Hindi or other languages, add `--build-arg MODELS=multilingual` to the third command.
Already running an earlier phase? See [Upgrade](docs/deployment.md#7-upgrade).

- [Deployment guide](docs/deployment.md): offline installation, Ollama options, GPU, HTTPS, backup
- [Architecture](docs/architecture.md): how the parts fit together, and why
- [API description](docs/openapi.yaml): OpenAPI 3

## Develop

```
# Backend: needs PostgreSQL, Qdrant on port 6333, and for the extraction tests LibreOffice and Tesseract.
# Redis is only needed for background work and live updates.
cd backend
uv sync
export SECRET_KEY=dev DATABASE_URL=postgres://user:password@localhost:5432/db QDRANT_URL=http://localhost:6333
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

The search tests use a predictable stand-in for the embedding model. To test with the real ones, download them
and start the AI service in `backend/`:

```
uv run python -m ai.retrieval.fetch english ../models
MODEL_DIR=../models uv run uvicorn ai.retrieval.server:app --port 8100
AI_SERVICE_TEST_URL=http://localhost:8100 uv run pytest -s tests/test_real_retrieval.py
```

This asks the sample collection 22 questions, and some it can't answer, and prints what was found. Add
`OLLAMA_TEST_URL` and `OLLAMA_TEST_MODEL` and run `tests/test_real_answers.py` to check the answers of a language
model too. `e2e/retrieval.mjs` tests search and chat in a browser. `e2e/styles.mjs` does it for
writing styles, with the letters, reports and minutes that `uv run python -m tests.style_samples ../samples/style` creates.

After an API change, run `python manage.py spectacular --file ../docs/openapi.yaml`.
