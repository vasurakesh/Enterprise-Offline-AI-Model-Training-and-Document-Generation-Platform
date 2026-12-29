"""Writes .env with fresh secrets. Runs inside the backend image, so it works the same on Windows
and Linux:

    docker run --rm --user root -v "${PWD}:/out" offline-ai-platform/backend:0.1.0 \
        python scripts/init_env.py --ollama host
"""

import argparse
import os
import secrets
from pathlib import Path

parser = argparse.ArgumentParser(description="Creates .env with new secrets")
parser.add_argument("--ollama", choices=["host", "bundled"], default="host")
parser.add_argument("--models-path", default="", help="Ollama's model folder on this machine, for exports")
parser.add_argument("--gpu", action="store_true", help="NVIDIA GPU with the NVIDIA Container Toolkit")
parser.add_argument("--host", action="append", default=[], help="Name users will open (repeatable)")
parser.add_argument("--output", default="/out")
args = parser.parse_args()

target = Path(args.output) / ".env"
files = ["compose.yaml", f"compose.ollama-{args.ollama}.yaml"]
if args.gpu:
    files.append("compose.gpu.yaml")
    if args.ollama == "bundled":
        files.append("compose.ollama-bundled-gpu.yaml")
hosts = ["localhost", "127.0.0.1", *args.host]
password = secrets.token_urlsafe(15)
text = f"""\
# Created by init_env.py. Keep this file private and back it up: it holds the platform's secrets.
# Every setting is described in .env.example.
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE={":".join(files)}

SECRET_KEY={secrets.token_urlsafe(50)}
POSTGRES_PASSWORD={secrets.token_urlsafe(24)}

# Used once, to create the first administrator.
ADMIN_USERNAME=admin
ADMIN_PASSWORD={password}

ALLOWED_HOSTS={",".join(hosts)}
HTTP_BIND=127.0.0.1
HTTP_PORT=8080
"""
if args.models_path:
    # Compose reads single-quoted values literally; forward slashes work on Windows too.
    path = args.models_path.replace("\\", "/")
    text += f"\nOLLAMA_MODELS_PATH='{path}'\n"

try:
    with target.open("x", newline="\n") as output:
        output.write(text)
except FileExistsError:
    raise SystemExit(".env already exists. Nothing was changed.") from None
owner = target.parent.stat()
os.chown(target, owner.st_uid, owner.st_gid)
target.chmod(0o600)
print(f"Wrote .env. First sign-in: admin / {password}")
