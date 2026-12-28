#!/usr/bin/env bash
# Regenerate the dependency locks in requirements/ from pyproject.toml.
#
#   scripts/lock-deps.sh            pin the newest versions pyproject allows
#
# Upgrading is deliberate: run the full checks and rebuild the bridge after,
# and commit the locks with the reason. Also prints the current digest of the
# bridge base image, to paste into deploy/bridge/Dockerfile when updating it.
set -euo pipefail
cd "$(dirname "$0")/.."

# These two interpreter versions are the contract. requirements/bridge.lock
# must match deploy/bridge/Dockerfile's base image (3.13); host.lock must
# match the venv the runbooks and CI build (3.14). A lock installed on any
# other version fails on hashes, not on a readable message.
uv pip compile pyproject.toml --extra bridge --python-version 3.13 \
  --generate-hashes --no-header --quiet -o requirements/bridge.lock
uv pip compile pyproject.toml --extra speech --extra bridge --extra dev --python-version 3.14 \
  --generate-hashes --no-header --quiet -o requirements/host.lock
echo "Locked: $(grep -c '==' requirements/bridge.lock) bridge, $(grep -c '==' requirements/host.lock) host packages."

docker pull -q python:3.13-slim >/dev/null
echo "python:3.13-slim is now $(docker image inspect python:3.13-slim --format '{{index .RepoDigests 0}}')"
