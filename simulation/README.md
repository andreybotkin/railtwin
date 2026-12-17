# simulation

The simulation package builds **two processes from one image**:

| Process | Entry point | Port | Replicas | Role |
|---|---|---|---|---|
| `simulation-api` | `uvicorn app.main:app` | 8000 | 1–3 (HPA) | Read-only REST over reference data and movement-plan diagnostics |
| `simulation-worker` | `python -m app.worker` | 9100 | 1 active | Computes and publishes every active trajectory each tick |

Splitting them keeps request latency independent of the simulation's CPU
bursts and makes "exactly one publisher" a deployment property rather than a
code path ([ADR-0003](../docs/adr/0003-simulation-api-worker-split.md)).

## Worker

Every `PUBLISH_INTERVAL_SECONDS` the worker:

1. renews its Redis **leader lease** (`SET NX PX` plus compare-and-set Lua
   renew and release scripts). Standby replicas keep polling and take over
   within one lease TTL;
2. makes sure the **reference snapshot** (`sim:ref:v1:*`) exists and matches
   the generation `raildbsetup` last published, rebuilding it from PostgreSQL
   under a lock otherwise. A rebuild writes into a fresh slot
   (`sim:ref:v1:data:{slot}:*`) and switches the `sim:ref:v1:active` pointer
   only when the slot is complete, so readers keep the previous snapshot during
   the load and after a failed one;
3. runs the `TrajectoryEngine` for every train that is running or about to
   depart, applying live delays from `tts:train_delays`;
4. writes trajectories, stop sequences and map payloads in one Redis
   transaction and announces the generation on
   `railtwin:trajectories:updated`.

`/ready` fails when the leader has not published for three intervals, which
makes a stalled simulation visible in `kubectl get pods` and to alerting
without restarting a process that may only be waiting for PostgreSQL. A tick
that hangs stops renewing the lease, so any standby replica takes over.

### Trajectory engine

```
app/domain/                     pure: no Redis, SQL or web framework (import-linter)
├── geometry/
│   ├── geodesy.py              Polyline (cumulative distances, bisection lookup)
│   ├── train_route.py          station sequence → polyline on the topology graph
│   └── route_window.py         the slice of a route a trajectory carries
├── timetable/clock.py          Bangkok wall-clock minutes, stop times
├── physics/train_physics.py    TrackProfile, leg solver, LegCache (LRU)
├── trajectory/
│   ├── schedule_builder.py     route → stops → legs → frames for one train
│   └── plan_builder.py         replay of precomputed plans (optional fast path)
├── consist.py, reference.py, movement_plan.py
app/repositories/reference_snapshot/   PostgreSQL → Redis snapshot (keys, payloads,
                                       loader with atomic slot switch, reader)
app/services/                   orchestration over the read model
├── simulation.py               TrajectoryEngine: selects runs, owns the LegCache
├── publisher.py                ReadModelPublisher: one tick, Redis writes
└── leader.py                   LeaderLease
```

A full tick (every train running or about to depart) takes ~5.5 s the first time and ~2.6 s after
that, against a 20 s budget. Two structures make that possible:

- `geodesy.Polyline` computes cumulative segment lengths once per route;
  `point_at(fraction)` is a binary search.
- `train_physics.LegCache` memoises solved legs by
  `(start, end, duration, consist, track fingerprint)`. Infeasible legs are
  cached too, so a bad timetable entry costs one solve, not one per tick.

The physics model is documented in
[docs/physics-simulation.md](../docs/physics-simulation.md), movement plans in
[docs/precomputed-movement-plan.md](../docs/precomputed-movement-plan.md).

## API

OpenAPI: [`docs/api/simulation.openapi.json`](../docs/api/simulation.openapi.json)
(Swagger UI at `/docs` when running).

| Prefix | Content |
|---|---|
| `/api/v1/stations` | list, details, `search?q=`, `nearby?lat=&lon=` |
| `/api/v1/routes` | routes with geometry and station order |
| `/api/v1/trains` | trains and consist data |
| `/api/v1/schedules` | timetables by train or station, upcoming departures |
| `/api/v1/timetables` | planned movement of every train, running now or not: catalogue with service days and next departure; per train its stops, track and coming departures |
| `/api/v1/network` | topology graph: nodes, edges, metadata, route edge sequences |
| `/api/v1/movement-plans` | diagnostics (summary, warnings, problems); internal only |
| `/health`, `/ready`, `/metrics` | probes and Prometheus metrics |

Reference endpoints answer from the Redis snapshot; only movement-plan
diagnostics query PostgreSQL. The service is not exposed publicly: the
gateway proxies an allow-list of the reference endpoints.

## Layers

Enforced by import-linter (`uv run lint-imports`):

```
app.main | app.worker   process wiring (lifespan, dependency construction)
app.api                 FastAPI routers, dependencies
app.services            use cases and the simulation
app.repositories        SQLAlchemy queries      app.schemas   response models
app.domain              plain dataclasses, no I/O
```

## Configuration

| Variable | Default | Used by | Meaning |
|---|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5432/railway_db` | both | PostgreSQL DSN |
| `REDIS_URL` | `redis://localhost:6379/0` | both | Redis |
| `CORS_ORIGINS` | `http://localhost:3000` | api | JSON list or CSV |
| `PUBLISH_INTERVAL_SECONDS` | `20` | worker | tick period (≥ 5) |
| `TRAJECTORY_LOOKAHEAD_SECONDS` | `600` | worker | future motion per trajectory |
| `TRAJECTORY_STEP_SECONDS` | `10` | worker | frame spacing |
| `LEADER_LOCK_TTL_SECONDS` | `30` | worker | lease TTL (at least 2 × interval is used) |
| `WORKER_HTTP_PORT` | `9100` | worker | health and metrics port |
| `MOVEMENT_PLAN_RUNTIME_ENABLED` | `false` | worker | replay precomputed plans when available |
| `MOVEMENT_PLAN_FALLBACK_ENABLED` | `true` | worker | fall back to physics when no valid plan exists |
| `MOVEMENT_PLAN_DIAGNOSTICS_ENABLED` | `true` | api | serve `/api/v1/movement-plans` (404 when off) |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `5`, `5` | both | SQLAlchemy pool |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` | both | `console` for local development |

## Running locally

```bash
docker compose up -d postgres redis
docker compose run --rm raildbsetup          # schema and reference data

cd simulation
export DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/railway_db
export LOG_FORMAT=console
uv run python -m app.worker                  # terminal 1
uv run uvicorn app.main:app --reload         # terminal 2, http://localhost:8000/docs
```

## Tests

```bash
uv run pytest --cov                          # unit tests, coverage gate 74 %
DATABASE_URL=… uv run pytest -m integration  # against a loaded PostGIS
uv run mypy app && uv run lint-imports
```
