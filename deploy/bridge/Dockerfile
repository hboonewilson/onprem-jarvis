# onprem-jarvis bridge: serves web/ and /ws on loopback, talks to the gateway
# and the speech service over loopback. Run with host networking (see compose.yaml).
# Build from the repo root:  docker compose build
# Pinned by digest (Python 3.13.16): a tag can be repointed under us. Update
# with scripts/lock-deps.sh, which prints the current digest.
FROM python:3.13-slim@sha256:70729b46c69b4f1e97c4822c1af3df53a1476cf5ddc6c087c0c10bc3a5678c2f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    BRIDGE_WEB_ROOT=/app/web

WORKDIR /app

# Exact versions with hashes first, then the package itself with no
# resolution of its own, so nothing unpinned can slip in.
COPY requirements/bridge.lock ./requirements/bridge.lock
RUN pip install --require-hashes -r requirements/bridge.lock

COPY pyproject.toml README.md ./
COPY src ./src
# The state directory is created owned by the service account, so a new named volume
# mounted there inherits that ownership.
RUN pip install --no-deps . && useradd --system --uid 10001 onprem-jarvis \
    && install -d -o onprem-jarvis -g onprem-jarvis /var/lib/onprem-jarvis-bridge

COPY web ./web

USER onprem-jarvis
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"BRIDGE_PORT\"]}/healthz', timeout=2)"

CMD ["python", "-m", "onprem_jarvis.bridge"]
