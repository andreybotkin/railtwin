# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.0] - 2026-12

Architecture overhaul: a CQRS read model, a shared kernel, contract-first
APIs and a hardened delivery pipeline. See [ARCHITECTURE.md](ARCHITECTURE.md)
and the [decision records](docs/adr/).

### Added

- `packages/railtwin-core` shared kernel: settings, Redis key-space, wire
  contracts, ORM models and observability, used by every service.
- `simulation-worker` process with a Redis leader lease; publishes every
  generation in one transaction and notifies gateways over pub/sub.
- Reference-data generation marker: data reloads go live without restarts.
- Viewport-aware WebSocket protocol (`snapshot`, batched `delta`,
  `keepalive`) specified in `docs/api/asyncapi.yaml`.
- Generated OpenAPI documents (`docs/api/`) and frontend types generated from
  them, with drift checks in CI.
- Prometheus `/metrics`, request ids and structured JSON logs in every
  service; `/health` and `/ready` probes with dependency checks.
- Gateway rate limiting, connection cap, allow-listed reference proxy and gzip.
- `raildbsetup` command-line interface (`python -m app <command>`) and an
  Alembic drift check against the shared models.
- Kubernetes: NetworkPolicies (default deny), PodDisruptionBudgets, nightly
  PostgreSQL backups, pod security baseline, HPA for the simulation API.
- CI: mypy `--strict`, import-linter layer contracts, coverage gates,
  PostGIS integration tests, kubeconform, shellcheck, gitleaks, Trivy,
  CodeQL, Dependabot; actions pinned by SHA.
- ADRs, runbooks, CONTRIBUTING and per-service documentation.

### Changed

- The simulation is split into `simulation-api` (read-only, scalable) and
  `simulation-worker` (single publisher).
- Trajectory computation reuses route polylines (`geo_utils.Polyline`) and
  solved legs (`train_physics.LegCache`): a full tick dropped from ~15 s to
  ~2.6 s.
- `raildbsetup` runs as a Kubernetes Job on every deploy instead of a
  long-lived Deployment.
- Releases deploy immutable SHA-tagged images (`deploy.sh --tag`); rollback
  is a redeploy of an earlier SHA.
- Docker images build from the workspace lock file with uv, run as a non-root
  user and carry health checks; the frontend lock file targets npm 10.
- The frontend theme is read through `useSyncExternalStore`, fixing a React
  hydration mismatch.

### Removed

- Unused MapLibre map layers, schedule panel, vehicle icon and wagon
  placement modules, and 19 unused frontend dependencies.
- Per-service copies of configuration, logging and Redis payload code.
- The `raildbsetup` HTTP API and the `rebuild-reference-data.sh` script
  (replaced by the Job and `deploy.sh --force-reload`).
- `WS_HEARTBEAT_INTERVAL` (replaced by `WS_KEEPALIVE_INTERVAL_SECONDS`).

## [1.0.0] - 2026-04-26

### Added

- Initial release of Thailand Railway Digital Twin
- Interactive map visualization with Leaflet
- Real-time train position tracking via WebSocket
- RESTful API for stations, routes, trains, and schedules
- Train simulation based on actual SRT schedules
- 35 railway stations across Thailand
- 5 main railway lines (Northern, Northeastern, Southern, Eastern)
- 16 active trains with schedules
- Dark/Light mode support
- Responsive design for mobile and desktop
- Docker Compose for local development
- Kubernetes manifests for K3s deployment
- GitHub Actions CI/CD pipeline
- Comprehensive API documentation (OpenAPI/Swagger)
- Database migrations with Alembic
- PostGIS support for geospatial queries

### Technical Stack

- Backend: FastAPI, SQLAlchemy 2.0, Pydantic V2
- Frontend: Next.js 16, TypeScript, Tailwind CSS
- Database: PostgreSQL 15 with PostGIS
- Infrastructure: K3s, Docker, GitHub Actions
