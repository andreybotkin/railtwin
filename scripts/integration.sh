#!/usr/bin/env bash
# Run the PostGIS integration suites locally (they are not run in CI).
#
#   ./scripts/integration.sh          # throwaway PostGIS container, removed afterwards
#   DATABASE_URL=postgresql+asyncpg://... ./scripts/integration.sh
#                                     # an existing, empty or already loaded database
#
# Steps: migrate and check the schema against the ORM models, run the full
# reference-data load (`python -m app all`), then run the raildbsetup and
# simulation suites, unit and integration tests together, with coverage gates
# higher than the unit-only ratchets in pyproject.toml. The integration tests
# themselves write only inside transactions that are rolled back.

set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly ROOT
readonly IMAGE="postgis/postgis:18-3.6"
readonly CONTAINER="railtwin-integration-pg"
readonly PORT="${INTEGRATION_PG_PORT:-55442}"
# Coverage of each suite when it also runs against the database.
readonly RAILDBSETUP_FAIL_UNDER=53
readonly SIMULATION_FAIL_UNDER=84

export UV_FROZEN=1

log() { printf '\n==> %s\n' "$*"; }

if [[ -z "${DATABASE_URL:-}" ]]; then
  command -v docker >/dev/null || { echo "error: docker is required" >&2; exit 1; }
  log "Starting $IMAGE on 127.0.0.1:$PORT"
  docker run --detach --rm --name "$CONTAINER" \
    --env POSTGRES_USER=postgres --env POSTGRES_PASSWORD=postgres \
    --env POSTGRES_DB=railway_db \
    --publish "127.0.0.1:$PORT:5432" "$IMAGE" >/dev/null
  trap 'docker rm --force "$CONTAINER" >/dev/null' EXIT
  for _ in $(seq 60); do
    docker exec "$CONTAINER" pg_isready --username postgres --dbname railway_db \
      >/dev/null 2>&1 && break
    sleep 1
  done
  export DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:$PORT/railway_db"
fi

cd "$ROOT/raildbsetup"
log "Migrations apply cleanly and match the ORM models"
uv run python -m app migrate
uv run python -m app check

log "Full reference-data load"
uv run python -m app all

log "raildbsetup tests (unit + integration)"
uv run pytest -q --cov --cov-fail-under="$RAILDBSETUP_FAIL_UNDER"

cd "$ROOT/simulation"
log "simulation tests (unit + integration)"
uv run pytest -q --cov --cov-fail-under="$SIMULATION_FAIL_UNDER"

log "Integration suites passed"
