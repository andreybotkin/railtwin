# RailTwin: Thailand Railway Digital Twin

[![Release](https://github.com/andreybotkin/railtwin/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/andreybotkin/railtwin/actions/workflows/release.yml)
[![Release](https://github.com/andreybotkin/railtwin/actions/workflows/release.yml/badge.svg)](https://github.com/andreybotkin/railtwin/actions/workflows/release.yml)
[![CodeQL](https://github.com/andreybotkin/railtwin/actions/workflows/codeql.yml/badge.svg)](https://github.com/andreybotkin/railtwin/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A live map of every scheduled passenger train of the State Railway of
Thailand. Trains move along the real track geometry according to the
timetable, a physics model of acceleration, braking, gradients and speed
limits, and live delays scraped from SRT's tracking service.

**Live:** [rthfi.com](https://rthfi.com) · **API:** [api.rthfi.com/docs](https://api.rthfi.com/docs)

![Thailand Railway Map](docs/screenshot/rthfi_screenshot_v1.png)

## Highlights

- **CQRS read model.** A single leader-elected worker computes trajectories
  and publishes them to Redis; stateless gateways fan them out. No request
  ever runs the simulation.
- **Trajectories, not positions.** Each update carries ten minutes of future
  motion, so browsers animate at 60 fps from one message every 20 s.
- **Viewport-aware WebSocket deltas.** Clients receive only the trains on
  screen, and after the first snapshot only what changed.
- **Contract-first.** OpenAPI and AsyncAPI documents are generated or written
  alongside the code, and the frontend's TypeScript types are generated from
  them; CI fails on drift.
- **Enforced architecture.** Layer contracts (import-linter), `mypy --strict`
  and coverage gates run on every PR; an integration suite runs against a
  real PostGIS.
- **Production hardening.** Images built only in CI, scanned with Trivy and
  kept in GHCR under the commit SHA with an SBOM and build provenance;
  non-root, read-only containers; default-deny NetworkPolicies. PostgreSQL
  and Redis are the cluster platform's shared, backed-up services.

## Architecture at a glance

```mermaid
flowchart LR
    browser([Browser]) --> frontend[frontend<br/>Next.js]
    browser -- "REST, WebSocket" --> gateway[gateway<br/>FastAPI]
    gateway --> redis[(Redis<br/>read model)]
    gateway --> simapi[simulation-api]
    worker[simulation-worker] -- "publish" --> redis
    worker --> pg[(PostgreSQL<br/>PostGIS)]
    simapi --> redis
    collector[raildatacollector] -- "delays" --> redis
    setup[raildbsetup job] --> pg
```

Details: [ARCHITECTURE.md](ARCHITECTURE.md) and the
[decision records](docs/adr/).

| Component | Stack | Docs |
|---|---|---|
| [`frontend/`](frontend/) | Next.js 16, React 19, TypeScript, MapLibre GL, three.js, TanStack Query, Tailwind | [README](frontend/README.md) |
| [`gateway/`](gateway/) | FastAPI, Redis pub/sub, WebSocket | [README](gateway/README.md) |
| [`simulation/`](simulation/) | FastAPI, SQLAlchemy 2 (async), PostGIS, physics model | [README](simulation/README.md) |
| [`raildbsetup/`](raildbsetup/) | Alembic, GeoAlchemy2, KML and timetable importers | [README](raildbsetup/README.md) |
| [`raildatacollector/`](raildatacollector/) | APScheduler, Socket.IO client (aiohttp) | [README](raildatacollector/README.md) |
| [`packages/railtwin-core/`](packages/railtwin-core/) | Shared kernel: settings, ORM, contracts, observability | [README](packages/railtwin-core/README.md) |

## Quick start

Requirements: Docker with Compose v2. That is all for running the stack.

```bash
cp .env.example .env
docker compose up --build        # or: make up
```

The one-shot `raildbsetup` service migrates the database and loads the
reference data (about a minute on first start); the simulation starts once it
has finished.

| URL | What |
|---|---|
| http://localhost:3000 | Map |
| http://localhost:8002/docs | Public API (Swagger UI) |
| ws://localhost:8002/ws/trajectory | Live trajectory stream |

The basemap (OpenFreeMap vector tiles, Esri imagery) needs no API key.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) ≥ 0.13, Node.js 26 LTS (see
`frontend/.nvmrc`), Docker.

```bash
make install          # uv workspace (.venv), frontend deps, pre-commit hooks
make check            # the CI gate
make check-all        # plus the PostGIS integration suites and the frontend build
make help             # all targets
```

| Task | Command |
|---|---|
| Lint and format check | `make lint` |
| Apply formatting | `make format` |
| Type check (strict) | `make typecheck` |
| Layer contracts | `make architecture` |
| Unit tests with coverage gates | `make test` |
| Integration tests on a throwaway PostGIS (Docker) | `make integration` |
| Kubernetes manifests, shell scripts, workflows | `make manifests` |
| Regenerate OpenAPI documents and frontend types | `make openapi` |
| Frontend gate | `make frontend-check` |
| The CI gate | `make check` |
| Everything, before a pull request | `make check-all` |

To run a single service from source against the Compose databases, start
`postgres` and `redis` with `docker compose up -d postgres redis` and follow
that service's README.

Contribution rules (branching, commits, review checklist) are in
[CONTRIBUTING.md](CONTRIBUTING.md); participation follows the
[code of conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately as
described in [SECURITY.md](SECURITY.md).

## API

| Interface | Specification |
|---|---|
| Public REST (gateway) | [`docs/api/gateway.openapi.json`](docs/api/gateway.openapi.json) |
| Internal REST (simulation-api) | [`docs/api/simulation.openapi.json`](docs/api/simulation.openapi.json) |
| Live stream `WS /ws/trajectory` | [`docs/api/asyncapi.yaml`](docs/api/asyncapi.yaml) |

The public API is read-only. Operator endpoints (movement-plan diagnostics,
the collector's manual trigger) are reachable only inside the cluster.

## Deployment

Pushes to `main` run [`release.yml`](.github/workflows/release.yml). It runs
the CI gate, builds each image once, pushes it to GHCR
(`ghcr.io/andreybotkin/railtwin/<component>`) under the full commit SHA, and
scans it with Trivy. Once all five pass, it moves `latest` to that SHA. Then
`./deploy.sh` rolls the K3s cluster onto the `latest` images. Images are never
built on a workstation or in the cluster. A rollback runs the same workflow
by hand with `rollback_to=<sha>`.

```bash
./deploy.sh                   # deploy the latest images from GHCR
./deploy.sh --force-reload    # also rebuild reference data
./deploy.sh --tag <commit>    # emergency pin to an earlier release
```

First-time cluster setup, rollback, data reload and backup restore are
covered in the [runbooks](docs/runbooks/).

## Repository layout

```
.
├── packages/railtwin-core/   shared kernel (Python)
├── simulation/               simulation API and worker
├── gateway/                  public edge
├── raildbsetup/              database setup job and bundled source data
├── raildatacollector/        live delay collector
├── frontend/                 Next.js application
├── k8s/                      kustomize manifests (namespace railway)
├── docs/                     architecture decisions, API specs, runbooks, design notes
├── scripts/                  repository tooling (OpenAPI export, integration run)
├── docker-compose.yaml       local stack
├── deploy.sh                 cluster deployment
└── Makefile                  developer entry points
```

## Data sources

- Railway network and stations: OpenStreetMap contributors (ODbL) and SRT
  public data, curated into the KML extracts in `raildbsetup/railroad/`.
- Timetables: published SRT timetables (`raildbsetup/schedule/raw/`).
- Live delays: SRT train tracking system (`ttsview.railway.co.th`).
- Basemap: © OpenStreetMap contributors, OpenMapTiles, OpenFreeMap; imagery © Esri.

## License

[MIT](LICENSE)
