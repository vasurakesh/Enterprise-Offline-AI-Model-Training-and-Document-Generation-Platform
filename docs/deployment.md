# Deployment guide

## 1. Install without internet

On a connected machine:

```
scripts/make-offline-bundle.sh                # or --with-ollama to include the Ollama container
```

Copy the `offline-bundle` folder to the target machine, open a terminal in it, and run:

```
docker load -i images.tar
docker run --rm --user root -v "${PWD}:/out" offline-ai-platform/backend:0.2.0 python scripts/init_env.py --ollama host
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
or keep model exports.

```
docker compose exec -T postgres pg_dump -U platform -Fc -f /tmp/platform.dump platform
docker compose cp postgres:/tmp/platform.dump platform.dump
docker run --rm --user root -v offline-ai-platform_data:/data:ro -v "${PWD}:/out" offline-ai-platform/backend:0.2.0 tar cf /out/data.tar -C /data .
```

To restore on a new machine: install with the same `.env`, then

```
docker compose stop web backend worker model-worker document-worker scheduler
docker compose cp platform.dump postgres:/tmp/platform.dump
docker compose exec -T postgres pg_restore -U platform -d platform --clean --if-exists /tmp/platform.dump
docker run --rm --user root -v offline-ai-platform_data:/data -v "${PWD}:/in:ro" offline-ai-platform/backend:0.2.0 tar xpf /in/data.tar -C /data
docker compose up -d
```

## 7. Upgrade

Make a backup first (section 6). Documents, users and settings are kept, and the database is updated on start.

With the source code, after `git pull`:

```
docker build -t offline-ai-platform/backend:0.2.0 backend
docker build -t offline-ai-platform/documents:0.2.0 --target documents backend
docker build -t offline-ai-platform/web:0.2.0 -f deploy/nginx/Dockerfile .
docker compose up -d
```

Offline: copy the new `offline-bundle` over the old folder, keep your `.env`, and run `docker load -i images.tar` and
`docker compose up -d`. If `.env` sets `PLATFORM_VERSION`, change it to 0.2.0.

## 8. Documents

- **Languages for text recognition.** English is used by default and Hindi is installed too: set
  `OCR_LANGUAGES=eng+hin` in `.env`. For others, build the documents image with
  `--build-arg OCR_PACKAGES="tesseract-ocr-eng tesseract-ocr-fra"`.
- **Speed.** Two documents are read at a time. A scanned page takes one to a few seconds of one processor core. With more
  cores, raise `DOCUMENT_JOB_CONCURRENCY`. Allow `DOCUMENT_MEMORY_GB` of memory for each.
- **Limits.** `MAX_DOCUMENT_MB`, `DOCUMENT_TIMEOUT_MINUTES` and `DOCUMENT_MAX_PAGES` are explained in `.env.example`.

## 9. Problems

| Symptom | What to do |
|---|---|
| "Ollama is not reachable" | Check that Ollama runs. On Linux, see section 2 |
| "Bad Request (400)" on every page | Add the name you typed to `ALLOWED_HOSTS` and run `docker compose up -d` |
| Export with weights is greyed out | Set `OLLAMA_MODELS_PATH` |
| Administrator is locked out | Wait 15 minutes, or run `docker compose exec backend python manage.py changepassword admin` |
| Documents stay at "Waiting" | `docker compose ps document-worker`, then `docker compose logs document-worker` |
| Anything else | `docker compose logs --tail 100 backend worker model-worker document-worker` |
