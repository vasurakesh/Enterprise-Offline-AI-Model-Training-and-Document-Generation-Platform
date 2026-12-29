#!/usr/bin/env bash
# Builds everything needed to install on a machine with no internet connection.
# Run it on a connected machine with Docker. The result is the folder offline-bundle/.
#   scripts/make-offline-bundle.sh [--with-ollama]
# For a build machine behind a TLS-inspecting proxy, set EXTRA_CA to its CA bundle.
set -euo pipefail
cd "$(dirname "$0")/.."

with_ollama=false
case "${1:-}" in
  "") ;;
  --with-ollama) with_ollama=true ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

export PLATFORM_VERSION="${PLATFORM_VERSION:-0.2.0}"
ollama_version="${OLLAMA_VERSION:-0.40.26}"
out=offline-bundle
if [ -e "$out" ]; then
  echo "$out already exists. Move or delete it first." >&2
  exit 1
fi

build_args=()
[ -n "${EXTRA_CA:-}" ] && build_args+=(--secret "id=extra_ca,src=$EXTRA_CA")
[ -n "${BUILD_NETWORK:-}" ] && build_args+=(--network "$BUILD_NETWORK")
[ -n "${HTTPS_PROXY:-}" ] && build_args+=(--build-arg "HTTPS_PROXY=$HTTPS_PROXY")

backend="offline-ai-platform/backend:$PLATFORM_VERSION"
documents="offline-ai-platform/documents:$PLATFORM_VERSION"
web="offline-ai-platform/web:$PLATFORM_VERSION"
docker build "${build_args[@]}" -t "$backend" backend
docker build "${build_args[@]}" -t "$documents" --target documents backend
docker build "${build_args[@]}" -t "$web" -f deploy/nginx/Dockerfile .

images=("$backend" "$documents" "$web")
for image in postgres:17-alpine redis:8-alpine; do
  docker pull "$image"
  images+=("$image")
done
if $with_ollama; then
  docker pull "ollama/ollama:$ollama_version"
  images+=("ollama/ollama:$ollama_version")
fi

mkdir -p "$out/imports" "$out/deploy/nginx"
echo "Saving images. This can take several minutes."
docker save "${images[@]}" -o "$out/images.tar"
cp compose*.yaml .env.example README.md "$out/"
cp -r docs "$out/"
cp deploy/nginx/https.conf "$out/deploy/nginx/"
cp imports/README.md "$out/imports/"
(cd "$out" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
echo "Done: $out ($(du -sh "$out" | cut -f1)). Copy the folder and follow docs/deployment.md."
