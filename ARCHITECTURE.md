# Architecture

RailTwin is a digital twin of the State Railway of Thailand network. It
simulates every scheduled passenger train between its timetabled stops with a
longitudinal physics model, then streams the result to a map in the browser.

This document describes the system as it is built. The reasoning behind the
larger decisions is recorded in [Architecture Decision Records](docs/adr/).

- [1. Context](#1-context)
- [2. Containers](#2-containers)
- [3. Data flow](#3-data-flow)
- [4. Redis read model](#4-redis-read-model)
- [5. Code organisation](#5-code-organisation)
- [6. Simulation pipeline](#6-simulation-pipeline)
- [7. Deployment](#7-deployment)
- [8. Delivery pipeline](#8-delivery-pipeline)
- [9. Cross-cutting concerns](#9-cross-cutting-concerns)
- [10. Known limitations](#10-known-limitations)

## 1. Context

```mermaid
flowchart LR
    user([Passenger / visitor<br/>web or mobile browser])
    srt[(SRT train tracking<br/>ttsview.railway.co.th)]
    tiles[(OpenFreeMap vector tiles,<br/>Esri imagery)]
    railtwin[[RailTwin]]

    user -- "HTTPS, WSS" --> railtwin
    user -- "map tiles" --> tiles
    railtwin -- "polls live delays" --> srt
```

Static inputs (railway KML extracts, station KML, curated timetables) are
bundled in the `raildbsetup` image and loaded into PostgreSQL by a job; the
only live external input is the SRT delay feed.

## 2. Containers

```mermaid
flowchart TB
    browser([Browser])

    subgraph public["Public edge (Traefik ingress)"]
        frontend["frontend<br/><small>Next.js 16, React 19,<br/>MapLibre GL, three.js</small>"]
        gateway["gateway<br/><small>FastAPI: REST + /ws/trajectory</small>"]
    end

    subgraph internal["Cluster-internal"]
        simapi["simulation-api<br/><small>FastAPI, read-only queries</small>"]
        worker["simulation-worker<br/><small>leader-elected publisher</small>"]
        collector["raildatacollector<br/><small>APScheduler, SRT delays</small>"]
        setup["raildbsetup<br/><small>Job: migrate + load + plan</small>"]
        redis[("Redis<br/><small>read model, pub/sub, locks</small>")]
        pg[("PostgreSQL + PostGIS<br/><small>source of truth</small>")]
    end

    browser --> frontend
    browser --> gateway
    gateway -- "reads trajectories, map" --> redis
    gateway -- "proxies reference GETs" --> simapi
    simapi -- "reference snapshot" --> redis
    simapi -- "movement-plan diagnostics" --> pg
    worker -- "reads reference data" --> pg
    worker -- "publishes generations" --> redis
    collector -- "writes delays" --> redis
    setup -- "schema, reference data, plans" --> pg
    setup -- "bumps generation" --> redis
```

| Container | Role | Scales | Talks to |
|---|---|---|---|
| `frontend` | Server-rendered shell, client-side map; interpolates train positions at 60 fps between frames | horizontally | gateway (browser side) |
| `gateway` | The only public API. Serves the Redis read model, fans out live trajectories over WebSocket, proxies an allow-list of reference GETs | horizontally | Redis, simulation-api |
| `simulation-api` | Read-only REST over stations, routes, trains, schedules, timetables, network and movement-plan diagnostics | horizontally (HPA 1–3) | Redis, PostgreSQL |
| `simulation-worker` | Recomputes every active trajectory each `PUBLISH_INTERVAL_SECONDS` and publishes it | 1 active (leader lease) | PostgreSQL, Redis |
| `raildatacollector` | Polls the SRT tracking service for delays every 5 min | 1 (`Recreate`) | SRT, Redis |
| `raildbsetup` | Idempotent job: Alembic migrations, KML import, topology graph, timetables, precomputed movement plans | run to completion | PostgreSQL, Redis |
| PostgreSQL + PostGIS | Source of truth for reference data and plans; the platform's shared CloudNativePG cluster | platform-managed | — |
| Redis | Read model, pub/sub notifications, leader lease, delays; the platform's shared Redis | platform-managed | — |

The split follows **CQRS**: one writer (`simulation-worker`) owns the live
read model, any number of readers (`gateway`, `simulation-api`) serve it. No
request path ever runs the simulation. See
[ADR-0001](docs/adr/0001-redis-read-model.md) and
[ADR-0003](docs/adr/0003-simulation-api-worker-split.md).

## 3. Data flow

### Write path: one publisher tick

```mermaid
sequenceDiagram
    autonumber
    participant W as simulation-worker (leader)
    participant R as Redis
    participant P as PostgreSQL
    participant G as gateway (every replica)
    participant B as Browser

    W->>R: renew leader lease (CAS Lua)
    W->>R: GET reference-data generation
    alt generation changed or snapshot missing
        W->>P: load stations, routes, trains, schedules, plans
        W->>R: write snapshot into a new slot sim:ref:v1:data:{slot}:*
        W->>R: SET sim:ref:v1:active {slot} GET; EXPIRE old slot 120 s
    end
    W->>R: GET tts:train_delays
    W->>W: build trajectories (physics, LegCache)
    W->>R: MULTI: train:trajectories:latest, train:trajectory:{id},<br/>train:stopsequence:{id}, train:route:{id} (when changed), map:* ; EXEC
    W->>R: PUBLISH railtwin:trajectories:updated
    R-->>G: notification
    G->>R: GET train:trajectories:latest (once per process)
    G->>B: delta {updated, deleted} per session, viewport-filtered
```

### Read path

- **Live positions.** The browser opens `WS /ws/trajectory?bbox=…`, receives
  a `snapshot`, then one `delta` per generation. Each trajectory carries
  `frames` for the next ten minutes, so the client animates smoothly between
  20-second publications and survives a missed message. Protocol:
  [`docs/api/asyncapi.yaml`](docs/api/asyncapi.yaml).
- **Map topology.** `GET /api/v1/map/topology` returns stations, the track
  network and metadata in one payload (`Cache-Control: max-age=300`, gzip).
- **Reference data.** `GET /api/v1/{stations|routes|trains|schedules|timetables|network}/…`
  on the gateway is proxied to `simulation-api`, which answers from the
  Redis snapshot. Movement-plan diagnostics are deliberately *not* on the
  allow-list.

### Reference-data refresh

`raildbsetup` bumps `system:reference-data:generation` after every successful
load. Workers compare it with the generation they loaded on every tick and
rebuild the snapshot under `system:locks:reference-data-rebuild`, so a data
fix is live within one tick and without a restart
([ADR-0004](docs/adr/0004-reference-data-generation.md)).

## 4. Redis read model

All keys, TTLs and channels are defined once in
[`railtwin_core.redis_keys`](packages/railtwin-core/src/railtwin_core/redis_keys.py);
payload shapes are Pydantic models in
[`railtwin_core.contracts`](packages/railtwin-core/src/railtwin_core/contracts/).

| Key / channel | Writer | Readers | Content |
|---|---|---|---|
| `train:trajectories:latest` | worker | gateway | `list[Trajectory]`, all active trains |
| `train:trajectory:{id}` | worker | gateway | one `Trajectory` |
| `train:stopsequence:{id}` | worker | gateway | `list[StopSequenceItem]` |
| `train:route:{id}` | worker | gateway | `TrainRoute`, the whole route polyline; rewritten only when it changes, TTL 1 h |
| `map:stations:all`, `map:network_edges:all`, `system:topology:metadata` | worker | gateway | map payloads |
| `sim:ref:v1:active`, `sim:ref:v1:data:{slot}:*` | worker | simulation-api, worker | reference-data snapshot; a reload writes a new slot and then switches the pointer, the old slot expires after 120 s |
| `system:reference-data:generation` | raildbsetup | worker | load marker |
| `tts:train_delays` | collector | worker | `{train_number: minutes}`, TTL 2 h |
| `system:locks:simulation-worker-leader` | worker | worker | leader lease (`SET NX PX`) |
| `railtwin:trajectories:updated` (channel) | worker | gateway | generation timestamp |

Redis holds only derived state: after data loss the worker rebuilds the
snapshot from PostgreSQL on its next tick, so Redis runs without persistence
guarantees.

## 5. Code organisation

A single **uv workspace** (one `uv.lock`) holds five Python packages and the
Next.js frontend:

```
packages/railtwin-core/   shared kernel: settings, ORM models, Redis keys,
                          wire contracts, logging/metrics/health
simulation/               app.main (API) and app.worker (publisher)
gateway/                  public edge
raildbsetup/              setup CLI (python -m app <command>)
raildatacollector/        delay collector
frontend/                 Next.js app; API types generated from docs/api/
```

`railtwin-core` is the **shared kernel** ([ADR-0002](docs/adr/0002-shared-kernel.md)):
it holds exactly what two or more services must agree on and nothing else.
Every service package is named `app`, so services cannot import each other
by accident; the shared kernel never imports `app`.

Layering is enforced by [import-linter](https://import-linter.readthedocs.io/)
in CI:

| Package | Layers (outer → inner) |
|---|---|
| simulation | `main \| worker` → `api` → `services` → `repositories \| schemas` → `domain` |
| raildbsetup | `cli` → `application` → `infrastructure` → `domain` |

### Contracts

- REST: the FastAPI apps are the source of truth. `scripts/export_openapi.py`
  writes [`docs/api/*.openapi.json`](docs/api/); the frontend generates its
  TypeScript types from them (`npm run generate:types`). CI fails if either
  the documents or the generated types drift.
- WebSocket: [`docs/api/asyncapi.yaml`](docs/api/asyncapi.yaml), with the
  trajectory schema referenced from the gateway OpenAPI document.
- Response models subclass `WireModel`, which marks defaulted fields as
  required in the *serialization* schema, so generated TypeScript types are
  not needlessly optional.

## 6. Simulation pipeline

For each train with a run in progress (or about to start):

1. **Route geometry.** The station sequence is resolved on the topology graph
   built by `raildbsetup` (`station_graph` geometry); a straight-line chain of
   stations is the fallback.
2. **Stops.** Each timetabled station is projected onto the route polyline,
   giving a monotonic chainage per stop.
3. **Legs.** Every stop-to-stop leg is solved by
   [`train_physics`](simulation/app/domain/physics/train_physics.py): a
   speed-limit- and grade-aware acceleration / cruise / braking profile that
   meets the timetabled dwell and arrival times, adjusted by the live delay.
4. **Frames.** The profile is sampled every `TRAJECTORY_STEP_SECONDS` over
   `TRAJECTORY_LOOKAHEAD_SECONDS` into positions, bearings, speeds and
   elevations.

Two caches keep a full tick (every train running or about to depart) at ~2.6 s (5.5 s cold) against a 20 s
budget:

- `geodesy.Polyline` precomputes cumulative distances once per route, so
  each interpolation is a binary search instead of a full scan.
- `train_physics.LegCache`, an LRU keyed by the leg's inputs and the track
  profile fingerprint, skips re-solving legs that did not change between ticks.

Precomputed **movement plans** (`planned_train_runs`,
`planned_movement_segments`) are an alternative fast path behind
`MOVEMENT_PLAN_RUNTIME_ENABLED`; see
[docs/precomputed-movement-plan.md](docs/precomputed-movement-plan.md). The
physics model is described in
[docs/physics-simulation.md](docs/physics-simulation.md).

## 7. Deployment

Production runs in namespace `railway` of a multi-region **K3s** cluster,
assembled with **kustomize** (`k8s/kustomization.yaml`). Every workload is
scheduled on the cluster's `ger` nodes. PostgreSQL and Redis are not part of
the application: it uses the shared services of the `platform` namespace
([ADR-0011](docs/adr/0011-platform-data-services.md)).

```
railway
├── frontend            Deployment + Service + PDB, Ingress rthfi.com / www
├── gateway             Deployment + Service + PDB, Ingress api.rthfi.com
├── simulation-api      Deployment + Service + HPA (1–3)
├── simulation-worker   Deployment (leader lease, :9100 health/metrics)
├── raildatacollector   Deployment (Recreate)
├── raildbsetup         Job, recreated on every deploy
├── postgres-service    ExternalName -> platform-postgres-rw.platform (CloudNativePG)
├── redis-service       ExternalName -> redis-service.platform
└── NetworkPolicies     default deny, one allow-list per workload; egress to
                        the platform's PostgreSQL and Redis pods only
```

- **Images from CI only.** `release.yml` pushes
  `ghcr.io/…/railtwin/<component>` under the commit SHA and moves `latest`
  once all five have passed their scan. The cluster runs `latest`
  (`imagePullPolicy: Always`). A rollback moves `latest` back with the
  workflow's `rollback_to` input
  ([ADR-0010](docs/adr/0010-ci-built-latest-images.md)).
- **Setup as a Job.** `raildbsetup` is idempotent and runs on every deploy;
  `deploy.sh` fails the release if it fails. Application pods roll out in
  parallel and keep serving the previous data until the job publishes a new
  reference-data generation.
- **Pod baseline.** Non-root UID, read-only root filesystem, all capabilities
  dropped, `RuntimeDefault` seccomp, no service-account token, resource
  requests and limits, liveness / readiness probes on `/health` / `/ready`.
- **Platform data services.** The database, its backups and upgrades belong
  to the platform team's CloudNativePG cluster; RailTwin owns only its
  schema (Alembic) and data, which `raildbsetup` can rebuild from the
  repository at any time
  ([ADR-0011](docs/adr/0011-platform-data-services.md)).

Operational procedures are in [docs/runbooks/](docs/runbooks/).

## 8. Delivery pipeline

```mermaid
flowchart LR
    local["Local, before a PR:<br/>make check-all<br/>(integration on PostGIS,<br/>next build)"] -.-> pr
    pr[Pull request] --> ci
    main[Push to main] --> ci
    subgraph ci["ci.yml (reusable, 2 jobs)"]
        py["ruff, OpenAPI drift, gitleaks,<br/>mypy --strict, import-linter,<br/>pytest + coverage gates,<br/>kubeconform, shellcheck, actionlint"]
        fe["generated types, eslint,<br/>prettier, tsc, jest + coverage gates"]
    end
    ci --> images["build images in Actions<br/>Trivy (CRITICAL)<br/>push :sha + SBOM, provenance"]
    images --> promote["all five pushed:<br/>move :latest to :sha"]
    promote --> deploy["deploy.sh: pull :latest<br/>(environment: production)"]
    deploy --> notify[Telegram]
```

GitHub Actions minutes are treated as a budget. CI runs only the gate that
protects `main`, in two jobs, and every step is a `make` target. The
PostGIS integration suites and the frontend production build run locally
(`make check-all`); images are built once, on `main`. Documentation-only
changes run neither CI nor a release. Actions are pinned by commit SHA and
kept current by monthly, grouped Dependabot updates, which also cover the uv,
npm and Docker ecosystems. CodeQL scans Python, TypeScript and the workflows
on `main` and weekly.

## 9. Cross-cutting concerns

| Concern | Implementation |
|---|---|
| Configuration | `pydantic-settings` classes per service on top of `railtwin_core.settings`; 12-factor environment variables |
| Logging | `structlog`, JSON in clusters, console locally; every request carries an `X-Request-ID` |
| Metrics | Prometheus `/metrics` on every HTTP process (request latency, publisher tick duration and outcome, WebSocket sessions, active trains) |
| Health | `/health` (liveness, no dependencies) and `/ready` (dependencies reachable; for the worker: the leader is still publishing) |
| Security | Read-only public API; CORS allow-list; per-client token-bucket rate limit; WebSocket connection cap; security headers and a nonce-based Content-Security-Policy on the frontend; secrets only in Kubernetes Secrets; gitleaks and Trivy in CI |
| Performance | gzip on the gateway; viewport filtering and per-session deltas on the WebSocket; one Redis read and one JSON parse per generation per gateway process |

## 10. Known limitations

- **Trajectory payload size.** Frames now dominate it: with `route_coords`
  cut to a window ([ADR 0009](docs/adr/0009-trajectory-route-window.md)) a
  full snapshot of 39 trains is ~1.0 MB raw / ~130 KB gzipped, down from
  ~3.9 MB / ~1.07 MB. Sampling frames more sparsely would be the next step.
- **Movement plans are unused today.** Every train currently resolves
  `station_graph` geometry, which the plan replay does not cover, so the
  worker always takes the physics path even with
  `MOVEMENT_PLAN_RUNTIME_ENABLED=true`.
- **Shared data stores.** PostgreSQL and Redis are shared with other
  platform tenants. RailTwin's data is reference data plus derived state, so
  the recovery story is a reload (`deploy.sh --force-reload`); the platform's
  CloudNativePG backups cover the rest.
- **The CSP keeps `'unsafe-inline'` for styles.** React renders `style`
  attributes, and MapLibre labels are styled inline. Scripts are
  nonce-only (`frontend/src/proxy.ts`, `frontend/src/lib/csp.ts`).
