# Deployment guide

## 1. Install without internet

On a connected machine:

```
scripts/make-offline-bundle.sh                # add --with-ollama to include the Ollama container
```

The bundle contains the search models for English. Add `--multilingual` for documents in Hindi and about 100 other
languages; they need about 750 MB more.

Copy the `offline-bundle` folder to the target machine, open a terminal in it, and run:

```
docker load -i images.tar
docker run --rm --user root -v "${PWD}:/out" offline-ai-platform/backend:0.4.0 python scripts/init_env.py --ollama host
docker compose up -d
docker compose exec backend python manage.py healthcheck
```

On Linux, `sha256sum -c SHA256SUMS` checks the copy first. Compose is set to never download images, so a
missing one gives an error instead of a network request. The last command checks every service and exits with
an error if a required one fails. The first minute can show a warning for the background worker.

The second command writes `.env` with new secrets and prints the administrator password, which must be changed at
the first sign-in. Useful options:

| Option | Effect |
|---|---|
| `--ollama host` / `bundled` | Use the installed Ollama, or run one in a container |
| `--models-path "C:/Users/you/.ollama/models"` | Lets the platform export model weights |
| `--gpu` | Shows NVIDIA GPU figures, and gives the bundled Ollama the GPU |
| `--host server.example` | Accepts this name in the address bar. Repeat for more names. Section 4 opens the network |

## 2. Ollama

**Installed on the machine (default).** The containers reach it at `host.docker.internal:11434`. With Docker
Desktop on Windows or macOS this normally works as is. On Linux, Ollama listens only on 127.0.0.1, so let it
listen on Docker's bridge: set `OLLAMA_HOST=0.0.0.0` for the Ollama service and block port 11434 from other
machines with the firewall, because Ollama has no sign-in of its own.

**In a container.** Ollama then has no route to the internet. Load models through **Models > Import**.

The model list refreshes every minute. New models are inactive until an administrator activates them.

**Exports.** Ollama's API can't hand out weights, so the platform reads them from Ollama's model folder. Set
`OLLAMA_MODELS_PATH` in `.env`:

- Windows: `C:/Users/you/.ollama/models`
- Linux service: `/usr/share/ollama/.ollama/models`
- Bundled: nothing to set

The folder is mounted read-only for the platform. Without it, everything else works and only exports with
weights are off.

## 3. Hardware

Without a GPU, models run on the CPU. That works, but expect a few tokens per second for a 7B model, and use
small quantized models. For NVIDIA GPUs in containers, install the NVIDIA Container Toolkit (Linux) or use Docker
Desktop with WSL 2 (Windows). Under Docker Desktop, the CPU and memory figures describe Docker's virtual machine.

The search models run on the processor and need up to 1 GB of memory (2.5 GB for the multilingual ones). On four processor
cores, a search takes about one second, and twenty at the same moment take up to ten. The
language model needs the most: plan at least 16 GB for the whole platform with a 7B model.

## 4. Other people on the network

By default only the machine itself can connect. Before you open it to a network, turn on HTTPS, because
passwords would otherwise travel unencrypted:

1. Put `tls.crt` and `tls.key` from your organization's CA in `certs/`.
2. In `.env`, add `:compose.https.yaml` to `COMPOSE_FILE`, set `HTTPS_ENABLED=true` and `HTTP_BIND=0.0.0.0`, and
   list the server's name in `ALLOWED_HOSTS`.
3. Run `docker compose up -d`. HTTPS is on port 8443 (`HTTPS_PORT`).

## 5. Large model files

Copy them to the `imports` folder (`MODEL_IMPORT_PATH`) and choose **Import > From the server's import folder**.
Browser uploads work for any size up to `MAX_UPLOAD_GB` and survive short connection losses.

## 6. Backup and restore

Back up `.env`, the database, and the `data` volume (documents and imported checkpoints). Back up Ollama's model folder too,
or keep model exports. The vector database needs no backup: after a restore, the index is built again by itself.

```
docker compose exec -T postgres pg_dump -U platform -Fc -f /tmp/platform.dump platform
docker compose cp postgres:/tmp/platform.dump platform.dump
docker run --rm --user root -v offline-ai-platform_data:/data:ro -v "${PWD}:/out" offline-ai-platform/backend:0.4.0 tar cf /out/data.tar -C /data .
```

To restore on a new machine: install with the same `.env`, then

```
docker compose stop web backend worker model-worker document-worker index-worker scheduler
docker compose cp platform.dump postgres:/tmp/platform.dump
docker compose exec -T postgres pg_restore -U platform -d platform --clean --if-exists /tmp/platform.dump
docker run --rm --user root -v offline-ai-platform_data:/data -v "${PWD}:/in:ro" offline-ai-platform/backend:0.4.0 tar xpf /in/data.tar -C /data
docker compose up -d
```

## 7. Upgrade

Make a backup first (section 6). Documents, users and settings are kept, and the database is updated on start.

With the source code, after `git pull`:

```
docker build -t offline-ai-platform/backend:0.4.0 backend
docker build -t offline-ai-platform/documents:0.4.0 --target documents backend
docker build -t offline-ai-platform/ai:0.4.0 --target ai backend
docker build -t offline-ai-platform/web:0.4.0 -f deploy/nginx/Dockerfile .
docker pull qdrant/qdrant:v1.21.0-unprivileged
docker compose up -d
```

Offline: copy the new `offline-bundle` over the old folder, keep your `.env`, and run `docker load -i images.tar` and
`docker compose up -d`. If `.env` sets `PLATFORM_VERSION`, change it to 0.4.0.

Coming from phase 3, AI administrators and department administrators get the new right to manage writing styles, and existing
documents are searched for terms in the background. Writing styles start empty: open **Writing styles** and choose a category.

Coming from phase 2, existing documents become searchable by themselves, starting within a minute. **System health** shows
the progress.

## 8. Documents

- **Languages for text recognition.** English is used by default and Hindi is installed too: set
  `OCR_LANGUAGES=eng+hin` in `.env`. For others, build the documents image with
  `--build-arg OCR_PACKAGES="tesseract-ocr-eng tesseract-ocr-fra"`.
- **Speed.** Two documents are read at a time. A scanned page takes one to a few seconds of one processor core. With more
  cores, raise `DOCUMENT_JOB_CONCURRENCY`. Allow `DOCUMENT_MEMORY_GB` of memory for each.
- **Limits.** `MAX_DOCUMENT_MB`, `DOCUMENT_TIMEOUT_MINUTES` and `DOCUMENT_MAX_PAGES` are explained in `.env.example`.

## 9. Search and chat

- **Language model.** Chat uses the default model, or the one a user chooses. A model with 7B parameters or more follows the
  sources much better than smaller ones.
- **How much the model reads.** `ANSWER_CONTEXT_TOKENS` (8192) sets the room for sources and question. A context
  length that is set on the model itself wins. More needs more memory and time.
- **Other languages.** Build the AI image with `--build-arg MODELS=multilingual`, then run `docker compose up -d`.
  All documents are indexed again by themselves, because the vectors of two models can't be mixed.
- **Your own models.** Mount a folder with `embedding` and `reranker` at `/models` of the AI service. Each holds
  `model.onnx`, `tokenizer.json` and `spec.json`; `ai/retrieval/catalog.py` shows the fields.
- **Building the index again.** **System health > Search index > Build again**. Nothing is lost by it.

## 10. Writing styles

- **Good documents make good rules.** Choose 5 to 30 documents that are written as future ones should be. Fewer than three
  show the habits of one author. The **Documents** tab names those that don't fit.
- **Review the draft.** Turn off what is chance, correct what is wrong, and approve. Until then nobody writes with it.
- **Choosing the style by itself** works for styles with a document category. The text, or the kind of document that the
  instruction names, decides.
- **Language model.** A model with 7B parameters or more keeps the meaning better. **Only check** needs no model.

## 11. Problems

| Symptom | What to do |
|---|---|
| "Ollama is not reachable" | Check that Ollama runs. On Linux, see section 2 |
| "Bad Request (400)" on every page | Add the name you typed to `ALLOWED_HOSTS` and run `docker compose up -d` |
| Export with weights is greyed out | Set `OLLAMA_MODELS_PATH` |
| Administrator is locked out | Wait 15 minutes, or run `docker compose exec backend python manage.py changepassword admin` |
| Documents stay at "Waiting" | `docker compose ps document-worker`, then `docker compose logs document-worker` |
| Documents stay at "Being prepared" in search | **System health** names the service that fails. `docker compose logs index-worker ai-service qdrant` |
| Chat says the documents lack the information, but they have it | Try **Search** with the same words. If it is found there, turn on **Search thoroughly**, or choose the document |
| An analysis stays at "Waiting" | `docker compose ps index-worker`, then `docker compose logs index-worker`. A lost one starts again after two minutes |
| A rewritten text misses parts of the style | Press **Improve again**, or use a larger model. The report shows which rules are missing |
| Answers are slow | The model decides the speed. Use a smaller one, a GPU, or a lower `ANSWER_CONTEXT_TOKENS` |
| Anything else | `docker compose logs --tail 100 backend worker model-worker document-worker index-worker ai-service` |
