# syntax=docker/dockerfile:1.7
# Simulation image: one image, two processes.
#
#   API     uvicorn app.main:app  (default command, port 8000)
#   worker  python -m app.worker  (port 9100: /health, /ready, /metrics)
#
# Build from the repository root: the service depends on the workspace package
# packages/railtwin-core and on the single workspace lock file.
#
#   docker build -f simulation/Dockerfile -t railtwin-simulation .

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# --------------------------------------------------------------------------- #
# Builder: resolve the locked dependency set into /app/.venv                  #
# --------------------------------------------------------------------------- #
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS builder
COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Third-party dependencies first: this layer is rebuilt only when uv.lock
# changes. uv needs every workspace member's manifest to read the lock file.
COPY pyproject.toml uv.lock ./
COPY packages/railtwin-core/pyproject.toml packages/railtwin-core/
COPY simulation/pyproject.toml simulation/
COPY gateway/pyproject.toml gateway/
COPY raildbsetup/pyproject.toml raildbsetup/
COPY raildatacollector/pyproject.toml raildatacollector/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package railtwin-simulation --no-install-workspace

# Then the workspace code.
COPY packages/railtwin-core packages/railtwin-core
COPY simulation simulation
# Installed as wheels (--no-editable): the runtime image needs only the venv.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package railtwin-simulation --no-editable

# --------------------------------------------------------------------------- #
# Runtime: slim, non-root                                                      #
# --------------------------------------------------------------------------- #
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS runtime
# The venv has all the packages; pip of the base image carries its own vulnerable ones.
RUN python -m pip uninstall -y --root-user-action=ignore pip

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app

COPY --from=builder --chown=app:app /app/.venv /app/.venv

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001:10001

EXPOSE 8000 9100

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
