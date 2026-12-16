#!/usr/bin/env bash
# Run the PostGIS integration suites locally (they are not run in CI).
#
#   ./scripts/integration.sh          # throwaway PostGIS container, removed afterwards
#   DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/db ./scripts/integration.sh
#                                     # an existing local database, empty or loaded
#
# The run migrates and loads the database it is given, so a DATABASE_URL that
# does not point at this machine is refused unless INTEGRATION_ALLOW_REMOTE=1.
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
readonly CONTAINER="railtwin-integration-pg-$$"
readonly READY_TIMEOUT_SECONDS=90
# Coverage of each suite when it also runs against the database.
readonly RAILDBSETUP_FAIL_UNDER=53
readonly SIMULATION_FAIL_UNDER=84

export UV_FROZEN=1

log() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

start_database() {
  command -v docker >/dev/null || die "docker is required (or set DATABASE_URL)"
  log "Starting $IMAGE"
  # Port 0 lets Docker pick a free port, so parallel runs and a database
  # already listening on 5432 do not collide.
  docker run --detach --rm --name "$CONTAINER" \
    --env POSTGRES_USER=postgres --env POSTGRES_PASSWORD=postgres \
    --env POSTGRES_DB=railway_db \
    --publish 127.0.0.1:0:5432 "$IMAGE" >/dev/null
  trap 'docker rm --force "$CONTAINER" >/dev/null 2>&1 || true' EXIT

  # Over TCP: during initialisation the image runs a temporary server that
  # listens on the Unix socket only, then restarts it.
  local waited=0
  until docker exec "$CONTAINER" pg_isready --host 127.0.0.1 \
      --username postgres --dbname railway_db >/dev/null 2>&1; do
    if (( waited >= READY_TIMEOUT_SECONDS )); then
      docker logs --tail 30 "$CONTAINER" >&2 || true
      die "PostGIS was not ready after ${READY_TIMEOUT_SECONDS}s"
    fi
    sleep 1
    waited=$((waited + 1))
  done

  local port
  port="$(docker port "$CONTAINER" 5432/tcp | head -n 1 | sed 's/.*://')"
  export DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:$port/railway_db"
  log "PostGIS is ready on 127.0.0.1:$port"
}

check_database_is_local() {
  [[ "${INTEGRATION_ALLOW_REMOTE:-0}" == "1" ]] && return 0
  local host
  host="$(sed -E 's#^[^:]+://([^@/]*@)?(\[[^]]*\]|[^:/?]*).*#\2#' <<<"$DATABASE_URL")"
  # libpq and asyncpg also take the host from the query string (?host=...).
  if [[ "$DATABASE_URL" =~ [?\&]host= ]]; then
    die "DATABASE_URL sets the host in its query string; set INTEGRATION_ALLOW_REMOTE=1 if that is intended."
  fi
  if [[ "$host" == "localhost" || "$host" == "[::1]" || "$host" =~ ^127(\.[0-9]{1,3}){3}$ ]]; then
    return 0
  fi
  die "DATABASE_URL points at '${host:-a Unix socket}'; this run writes to the database. Set INTEGRATION_ALLOW_REMOTE=1 to allow it."
}

if [[ -z "${DATABASE_URL:-}" ]]; then
  start_database
else
  check_database_is_local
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
