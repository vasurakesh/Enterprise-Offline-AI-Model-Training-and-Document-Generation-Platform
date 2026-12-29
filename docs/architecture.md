# Architecture

```mermaid
flowchart LR
  B[Browser] -->|HTTP, WebSocket| N[web: Nginx + React build]
  N --> D[backend: Django, ASGI]
  D --> P[(PostgreSQL)]
  D --> R[(Redis)]
  D --> O[Ollama]
  R --> W[worker: short tasks]
  R --> M[model-worker: imports]
  R --> X[document-worker: text extraction, OCR]
  X --> P
  S[scheduler] --> R
  W --> P
  M --> P
  W --> O
  M --> O
```

## Code layout

| Path | Holds |
|---|---|
| `backend/ai` | Ollama client, file-format readers, compatibility rules. No Django imports, so the training and retrieval services of later phases can reuse it |
| `backend/ai/documents` | Readers for each file type, OCR, classification rules, and the process that runs them |
| `backend/apps/documents` | Documents, versions, categories, knowledge bases, and in `access.py` who may see what |
| `backend/apps/accounts` | Users, roles, permissions, departments, sign-in |
| `backend/apps/audit` | The audit log |
| `backend/apps/model_registry` | Models, versions, imports, exports, prompt streaming |
| `backend/apps/monitoring` | Dashboard figures, hardware readings, health checks, live events |
| `frontend/src` | React, TypeScript, Ant Design |

Views validate and check access. The work is in `registry.py`, `importing.py` and `packaging.py`, which background
tasks use too.

## Decisions

**Two kinds of model.** Ollama runs GGUF files, usually quantized. LoRA training needs a Hugging Face checkpoint
in safetensors format. The registry keeps them apart as *runtime* models and *checkpoints*, and `ai/compatibility.py`
explains what a model still needs. An Ollama model is never offered as a training base.

**Checkpoints are not sent to Ollama.** In Ollama 0.40, importing safetensors needs its MLX runtime, which
the standard Linux image does not have; it answers "MLX runtime is not available". Checkpoints are therefore stored for training,
and converting them to GGUF belongs to phase 6.

**Settings are versioned in the platform.** Each save adds an immutable version, and the newest is sent with every
prompt. "Build a custom model" writes settings into Ollama itself, for use outside the platform.

**Every answer has a length limit.** Without one, Ollama can generate forever and block other users. The default
is 4,096 tokens (`DEFAULT_MAX_OUTPUT_TOKENS`).

**Sessions, not tokens.** The interface and the API share one address, so an HttpOnly session cookie with CSRF
protection is simpler and safer than tokens in the browser, and ends at once when an account is disabled.

**Access is denied by default.** Each view names the capability it needs, a view that names none is closed, and a
test checks that all of them do. Roles are rows in the database, seeded from `accounts/capabilities.py`.

**Files are untrusted.** Pickle weights are refused, Python files in model folders are dropped, headers are checked
against the file size, and packages are unpacked only against their own checksum list.

**Offline is enforced, not assumed.** The database, queue, scheduler and bundled Ollama have no route out. The
content security policy stops the browser from loading anything from another address. When the host's own Ollama is used,
the backend and workers join a second network to reach it, which on a connected machine could also reach
the internet; the platform's code makes no such requests.

## Documents

```mermaid
flowchart LR
  U[Upload] --> C[Check type, size, duplicate] --> Q[Queue] --> E[Extract in a separate process]
  E --> S[Structure: headings, lists, tables, pages] --> K[Classify, find reference and date] --> D[(Blocks)]
```

**One result for every format.** Each reader produces the same blocks: heading, paragraph, list item, table, image or
note, with page and section. Phase 3 can build passages and citations from them without knowing the format.

**One place decides access.** `documents/access.py` is the only code that says who sees a document. Lists, files,
page pictures, counts and knowledge bases all start from it, and retrieval has to as well. A knowledge base never widens
access: a reader sees only the documents in it that they could open anyway. A duplicate is only reported
when the uploader can see the other copy.

**Uploaded files are opened in isolation.** The web server only checks signatures. Reading happens in the document
worker, which has no network route except to the database and the queue. Each file gets its own process with a time and
memory limit and without the platform's secrets. LibreOffice runs with macros and linked files turned off. Browsers
receive page pictures or a download, never the original for display.

**Page numbers of Word files** come from laying the file out with LibreOffice, so they can differ slightly from Word.

**Classification uses editable phrases, not a language model.** It works without a model, gives the same answer each time
and can show its evidence. A person's choice always wins, also after processing again.

**A new version replaces the old one only after it was read successfully.** Earlier versions stay available.

**Passages for search are not cut yet.** Their best size depends on the embedding model, so that step, embeddings and
both indexes belong to phase 3.

## Left out on purpose

- **Apache Tika, Unstructured and Pandas**: PyMuPDF, python-docx, openpyxl, python-pptx and LibreOffice cover every
  required format and keep more structure. Tika would add a Java server.
- **Qdrant, an orchestration service and a training service** arrive with the phases that use them. The dashboard
  names those figures as planned instead of showing zeros.
- **Tailwind CSS**: Ant Design covers the interface, and two styling systems would overlap.
- **A separate frontend container**: Nginx serves the built files itself.

## Known limits

- The prompt endpoint `POST /api/v1/models/{id}/generate/` streams JSON lines and is not in `openapi.yaml`. Its body
  is `{"prompt": "...", "system_prompt": "...", "parameters": {}}`; only model administrators may send the last two.
- Split GGUF files must be merged before import.
- Tables are found in PDFs only when they have drawn lines. In scans, tables are read as plain text.
- An Excel file written by a program and never opened in Excel has no saved results, so its formulas are shown instead.
- Text files must be UTF-8, UTF-16 or Windows-1252.
- PyMuPDF is licensed under the AGPL or a commercial licence. Using it inside the organization is fine; giving the
  platform to others, or offering it to outside users over a network, needs a look at those terms.
