# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Search finds every timetabled train, not only those on the line. A train
  off the line opens a planned-movement card: origin and destination, times,
  journey length, service days, the next departures and the full timetable,
  with its route and stops drawn on the map. Backed by the new
  `GET /api/v1/timetables` (catalogue: service days, next departure,
  running-now by the timetable) and `GET /api/v1/timetables/{train_id}`
  (stops with positions and distances, the track, coming departures), served
  from the reference snapshot in Redis and proxied by the gateway.
- PostGIS integration tests for the timetable load (idempotent reload,
  rejected loads leave the timetable intact, alias integrity) and for the full
  Redis reference snapshot; unit tests for the simulation worker.
- Frontend component tests with Testing Library (info sheet, direction card,
  map view controls) and Jest coverage thresholds.
- `make integration` (throwaway PostGIS via Docker), `make manifests`
  (kustomize, kubeconform, shellcheck, actionlint) and `make check-all`.
- `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue and pull request templates,
  `CODEOWNERS`, `.editorconfig` and `.gitattributes`; OCI labels on the
  published images.
- Published images carry an SBOM and build provenance.
- Frontend `/healthz` endpoint for the container and Kubernetes probes,
  which used to render the whole map page.
- 51 timetables that the timetable tools never requested: northern
  ordinary and commuter trains (51/52, 201–212, 301–318, 401–410),
  northeastern 339–341 and southern 261/262, 351–356, 909–950 and
  1115–1132. 179 trains in all, up from 128. 41 halts on the northern line
  that these trains serve were added to the station KML, with coordinates
  from OpenStreetMap, and four timetable spellings became aliases.
- Route `Chiang Mai (via Lop Buri)` in `route_extensions.kml`: the Northern
  main line through Lop Buri city (Ban Pa Wai, Lop Buri, Tha Khae), which
  ordinary and commuter trains use. Long-distance trains keep the bypass
  route via Lop Buri 2 (Tha Wung).

- raildbsetup reads timetables from `SCHEDULE_LIVE_DIR` (ConfigMap
  `railtwin-schedule-raw` in production) and falls back to the bundled copy.
  `schedules`, `plans` and `all` log a `setup_report` line with the load
  results.

### Fixed

- The timetable tools found trains only inside fixed number ranges, so every
  train outside them was skipped without a warning, train 201 among them.
  `update_timetables.py` and `fetch_timetables.py` now read the trains listed
  on thaitrainguide.com's line pages. They also ask for every train already
  loaded, and keep the old ranges as a fallback. When the line pages list no
  trains, the updater logs `timetable_index_unavailable`.
- Station `Lopburi` sat on the bypass, on top of Lop Buri 2 (Tha Wung), 6 km
  from the real station in the city. It now has the city station's
  OpenStreetMap coordinates.
- Fuzzy station matching accepted namesakes hundreds of kilometres away when
  the timetable named a halt missing from the station KML (`Mae Thiap` became
  `Mae Tha`). A fuzzy match, or an alias learned from one, must now be within
  reach of the previous stop in the time the timetable gives. Names that
  share only a common place-name prefix are compared on the rest of the name.
- Curated aliases whose target was missing from
  `thai_railway_stations_full.json`'s own station list were dropped without
  a warning, even when the target was in the station KML.
- The updater strips revision dates that upstream appends to some times
  (`08:05 (13-08-2025)`). A file that crashes the importer's parser is now
  rejected as invalid, without aborting the run.

### Changed

- GitHub Actions minutes: CI runs only on `main`, inside the release, as
  one job instead of two; pull requests and branches run none. CodeQL runs
  weekly and on demand instead of on every push.
- The deploy SSH targets (`DEPLOY_SSH_HOSTS`) are a secret, masked host by
  host and never printed by the workflow.
- The release workflow reaches the Kubernetes API through an SSH tunnel to a
  control-plane node (`DEPLOY_SSH_KEY`, `DEPLOY_SSH_KNOWN_HOSTS`,
  `DEPLOY_SSH_HOSTS`), since the API listens only on the private network.
  Deploys had failed since 2026-12-16 on the unreachable public endpoint in
  the `KUBECONFIG` secret.
- The `timetable-updater` CronJob is ported to the 2.x layout and no longer
  suspended. It reloads through a `raildbsetup` Job with the live ConfigMap
  mounted, reads the `setup_report` from the Job log, keeps the last report
  as the ConfigMap annotation `railtwin.io/load-report`, and on a regression
  restores the previous data and reloads again. Simulation workers follow
  the reference-data generation, so nothing is restarted. deploy.sh and
  `apply.sh` create the ConfigMap when it is missing; `apply.sh --reseed`
  replaces it with the repository copy.

- Images are built only in GitHub Actions and deployed as `:latest` from GHCR
  with `imagePullPolicy: Always`; `deploy.sh --tag <sha>` remains the
  rollback path ([ADR-0010](docs/adr/0010-ci-built-latest-images.md)).
- CI is reduced to two jobs that guard `main`. Integration tests and the
  frontend build run locally, CodeQL runs on `main` and weekly, and
  documentation-only changes skip CI and releases. Dependabot runs monthly.
- Python coverage ratchets raised: simulation 74, gateway 90,
  raildatacollector 82, raildbsetup 48, railtwin-core 55.
- Grafana alert rules for the timetable updater are worded in English.
- `release.yml` builds each image once, scans the pushed digest, and moves
  `latest` only after every image has passed and only while the commit is
  still the head of `main`. A failed build or a re-run of an old run can no
  longer leave the registry with a mix of releases or move `latest`
  backwards.
- Rollback is a manual run of the Release workflow with `rollback_to=<sha>`,
  which also re-points `latest`. `deploy.sh --tag` stays as the emergency
  path; it now accepts short SHAs (expanded with git) and stops at once when
  the setup Job cannot pull its image.
- Kubernetes: the frontend runs with a read-only root filesystem; PostgreSQL
  and Redis run with the runtime's default seccomp profile, no privilege
  escalation and only the capabilities their entrypoints need.
- `make integration` picks a free port and waits for PostGIS over TCP with a
  timeout.
- `make frontend-types-check` also fails on new, uncommitted generated files.

- Kubernetes uses the platform's shared PostgreSQL (CloudNativePG) and Redis
  through `ExternalName` services instead of deploying its own; the
  PostgreSQL and Redis Deployments, PVCs, PDBs and the backup CronJob are
  gone, and NetworkPolicies allow egress to the platform pods only
  ([ADR-0011](docs/adr/0011-platform-data-services.md)).
- Every Deployment and Job requires a `tip.io/region=ger` node.
- Python 3.15 for every service, CI and image (`requires-python >= 3.15`);
  all Python and npm dependencies refreshed to their latest compatible
  releases (Next.js 16.5.2, among others).
- The gateway and the tests use `httpx2`, the successor of `httpx` that
  Starlette's `TestClient` now requires.
- Tooling: kustomize 5.8.3, kubeconform 0.8.0 (validating against
  Kubernetes 1.37 schemas), shellcheck 0.12.0, and kubectl 1.37 in the
  deploy job, within the supported skew of the 1.37 cluster.

### Security

- Forks run CI but never publish images or deploy.
- `make integration` refuses a `DATABASE_URL` that points away from this
  machine, including a host given in the query string.

### Fixed

- The ingress named a cert-manager `ClusterIssuer` (`letsencrypt-alm`) that
  does not exist in the production cluster; it is `letsencrypt-prod`.
- A moderate ReDoS advisory in a dev-only `semver` (npm audit fix).
- `typescript` is back on 6.x: TypeScript 7 has no JavaScript API, so the
  type generator and ESLint failed after a Dependabot bump. Dependabot now
  skips its major updates; type checking stays on TypeScript 7.
- `deploy.sh` no longer pipes into `grep -q` under `pipefail` (SC2337), which
  could miss an image-pull failure.
- A gateway test gave the trajectory broadcaster only 2 s to warm up, which
  failed on a slow CI runner; it now allows 10 s and says why it failed.
- The map attribution named CARTO tiles; the basemap is OpenFreeMap.
- Removed the unused `NEXT_PUBLIC_CARTO_API_KEY` from `.env.example`.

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
