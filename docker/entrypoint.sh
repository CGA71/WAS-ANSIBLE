#!/usr/bin/env bash
# docker/compose.yml only: the SSH keys, then the command asked for.
set -euo pipefail
if [ -d /ssh ]; then
    mkdir -p ~/.ssh
    cp -r /ssh/. ~/.ssh/
    chmod -R u+rwX,go-rwx ~/.ssh
fi
# The mounted checkout belongs to another account: git refuses it otherwise.
git config --global --add safe.directory /work
exec "$@"
