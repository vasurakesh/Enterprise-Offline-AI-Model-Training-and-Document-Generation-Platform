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

## Left out on purpose

- **Qdrant, an orchestration service and a training service** arrive with the phases that use them. The dashboard
  names those figures as planned instead of showing zeros.
- **Tailwind CSS**: Ant Design covers the interface, and two styling systems would overlap.
- **A separate frontend container**: Nginx serves the built files itself.

## Known limits

- The prompt endpoint `POST /api/v1/models/{id}/generate/` streams JSON lines and is not in `openapi.yaml`. Its body
  is `{"prompt": "...", "system_prompt": "...", "parameters": {}}`; only model administrators may send the last two.
- Split GGUF files must be merged before import.
- Departments exist, but there is nothing to restrict by department until documents arrive in phase 2.
