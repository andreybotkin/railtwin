# railtwin-core

The **shared kernel** of the RailTwin services: the things two or more
services must agree on, and nothing else
([ADR-0002](../../docs/adr/0002-shared-kernel.md)). It is a workspace member,
installed into each service image; it is not published.

| Module | Content | Used by |
|---|---|---|
| `settings` | `ServiceSettings` (service name, environment, log level / format, `REDIS_URL`), `CorsSettingsMixin`, JSON-or-CSV list parsing | all services |
| `redis_keys` | every Redis key, TTL and pub/sub channel, with the key-space layout in the module docstring | all services |
| `contracts` | Pydantic wire models: `Trajectory`, `TrajectoryFrame`, `StopSequenceItem`, `MapSnapshot`, GeoJSON types, WebSocket messages | simulation, gateway; the frontend via OpenAPI codegen |
| `delays` | `DelayStore`, the `tts:train_delays` reader and writer | raildatacollector (writes), simulation (reads) |
| `db` | SQLAlchemy 2 ORM models (PostGIS via GeoAlchemy2), async engine and session factory | simulation, raildbsetup |
| `observability` | structlog configuration, request-id and access-log middleware, Prometheus `/metrics`, `/health` + `/ready` router | all HTTP processes |

## Optional dependencies

The base package needs only Pydantic, redis-py and structlog. Heavier
dependencies are extras, so the gateway image carries no database driver:

| Extra | Adds | Installed by |
|---|---|---|
| `db` | SQLAlchemy, GeoAlchemy2, asyncpg | simulation, raildbsetup |
| `web` | FastAPI, prometheus-client | simulation, gateway, raildatacollector |

## Rules

- **No service code.** The kernel never imports `app` (an import-linter
  contract in the simulation package checks this).
- **Contracts are versioned by the OpenAPI documents.** Changing a model in
  `contracts` changes `docs/api/*.openapi.json`; run `make openapi` and
  commit the regenerated documents and frontend types together with the
  change.
- **`WireModel` for responses.** Response models subclass `WireModel`, which
  marks defaulted fields as required in the serialization schema; they are
  always present on the wire, so generated TypeScript types should not be
  optional.
- **Schema changes need a migration.** The ORM models here are migrated by
  Alembic in `raildbsetup`; `python -m app check` fails CI if they drift.

## Tests

```bash
cd packages/railtwin-core
uv run pytest --cov     # coverage gate 55 %
uv run mypy src
```
