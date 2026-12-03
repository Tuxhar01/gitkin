# GitKin hosted demo image (Render Free, one service). Build context: the repository root.
#
#   web      node:22-slim        builds frontend/dist
#   demo     python:3.12-slim    installs the pinned runtime requirements, clones the pinned demo repository,
#                                builds the Demo_Store and downloads the ONNX embedding model (no API key)
#   runtime  python:3.12-slim    non-root, no git client, no build tools: venv + backend + store + model + web dist
#
# NOT BUILT HERE: Docker is not installed on the machine that wrote this file, so `docker build` has never run.
# Treat the first Render build as the first test. See DEPLOY_RENDER.md.
#
# Size estimate (unmeasured): store 44 MB + model 87 MB (tarball removed, 166 MB measured before removal as
# model dir) + venv roughly 600 to 900 MB (chromadb, onnxruntime, numpy) + base about 130 MB, so roughly 1 to 1.3 GB.
# Native store build: 431 s, peak RSS 436 MB. Render's Starter build tier has 8 GB RAM, so the build ingest should fit.

# ---------------------------------------------------------------------------
# Stage 1: frontend build
# ---------------------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2: pinned dependencies and the pre-ingested demo store
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS demo
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 \
    ANONYMIZED_TELEMETRY=False
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY backend/requirements-runtime.txt backend/requirements-runtime.txt
RUN pip install --no-cache-dir -r backend/requirements-runtime.txt
COPY backend/ backend/
WORKDIR /app/backend
# The clone path decides repo_id, so it is fixed. No key, token or secret is passed to this step.
RUN python -m tools.build_demo_store \
        --repo-url https://github.com/pallets/itsdangerous.git \
        --sha 672971d66a2ef9f85151e53283113f33d642dabd \
        --workdir /app/demo/repos/itsdangerous \
        --store-dir /app/demo/store \
        --model-cache /app/home \
        --license-id BSD-3-Clause \
    && rm -rf /app/demo/repos \
    && find /app/home -name '*.tar.gz' -delete

# ---------------------------------------------------------------------------
# Stage 3: runtime
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --create-home --home-dir /home/gitkin --shell /usr/sbin/nologin gitkin
COPY --from=demo /opt/venv /opt/venv
WORKDIR /app
COPY --from=demo /app/backend /app/backend
COPY --from=demo /app/demo /app/demo
COPY --from=demo /app/home /app/home
COPY --from=web /build/frontend/dist /app/web
# Writable paths, explicit: the Chroma store (sqlite writes even for reads) and HOME (model cache).
# Everything else stays root-owned and read-only to the gitkin user.
RUN chown -R gitkin:gitkin /app/demo/store /app/home

# Defaults only. Secrets (GROQ_API_KEY, CF_*, DEMO_PASSWORD, DEMO_SESSION_SECRET, DEMO_PUBLIC_ORIGIN)
# are set in the Render dashboard and are never baked into the image.
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOME=/app/home \
    DEMO_MODE=1 \
    DEMO_STORE_DIR=/app/demo/store \
    FRONTEND_DIST=/app/web \
    DEMO_TRUST_PROXY=render \
    ANONYMIZED_TELEMETRY=False \
    GIT_PYTHON_REFRESH=quiet
WORKDIR /app/backend
USER gitkin
EXPOSE 10000
# --no-proxy-headers: uvicorn would otherwise rewrite client.host from X-Forwarded-For for peers in
# --forwarded-allow-ips (default 127.0.0.1). The app reads the header itself under DEMO_TRUST_PROXY=render.
CMD ["sh", "-c", "exec uvicorn serve:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-proxy-headers"]
