#!/usr/bin/env bash
# Build the work image and test it. Needs Docker with buildx, or Podman, and
# internet access for the build only.
#
#   bash docker/build.sh                 build, test
#   bash docker/build.sh --save          and write build/<image>.tar.gz with its
#                                        SHA-256, to carry to a site that has no
#                                        internet: docker load -i <file>
#
# WORK_IMAGE   name and tag, was-evolution-work:1.0
# BASE_IMAGE   docker.io/library/python:3.11-slim, or its copy in a local registry
# ENGINE       docker or podman; by default docker when it has buildx, else podman
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
IMAGE="${WORK_IMAGE:-was-evolution-work:1.0}"
SAVE=no
case "${1:-}" in
    "") ;;
    --save) SAVE=yes ;;
    *) echo "usage: bash docker/build.sh [--save]"; exit 2 ;;
esac
if [ -z "${ENGINE:-}" ]; then
    # The Dockerfile mounts ci/offline during the build: BuildKit or Podman.
    if docker buildx version > /dev/null 2>&1; then ENGINE=docker
    elif command -v podman > /dev/null; then ENGINE=podman
    else echo "FAIL: neither docker with buildx nor podman on this machine"; exit 1; fi
fi
# Podman names a local image localhost/<name>: the full name keeps
# was-evolution-work:1.0 the same once loaded in Docker.
case "$IMAGE" in */*) ;; *) [ "$ENGINE" = docker ] || IMAGE="docker.io/library/$IMAGE" ;; esac

# Git Bash on Windows: a Windows path for the mount, /work left as it is.
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"

echo "== build $IMAGE, with $ENGINE"
DOCKER_BUILDKIT=1 "$ENGINE" build --platform linux/amd64 \
    --build-arg "BASE_IMAGE=${BASE_IMAGE:-docker.io/library/python:3.11-slim}" \
    -f docker/Dockerfile -t "$IMAGE" .

echo "== test $IMAGE, no network"
"$ENGINE" run --rm --platform linux/amd64 --network none -v "$ROOT:/work" \
    -e ANSIBLE_CONFIG=/work/ansible.cfg \
    -e ANSIBLE_COLLECTIONS_PATH=/work:/usr/share/ansible/collections \
    -e ANSIBLE_ROLES_PATH=/work/ansible_collections/wasevo/websphere/roles \
    -e CHECK_LOGS=/tmp/check-logs \
    "$IMAGE" bash docker/test-image.sh

if [ "$SAVE" = yes ]; then
    mkdir -p build
    file="$(printf '%s' "${IMAGE#docker.io/library/}" | tr '/:' '--').tar.gz"
    echo "== save build/$file"
    "$ENGINE" save "$IMAGE" | gzip > "build/$file"
    (cd build && sha256sum "$file" > "$file.sha256" && cat "$file.sha256")
fi
echo "== done: $IMAGE"
