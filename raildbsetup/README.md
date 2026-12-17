# raildbsetup

Owns the PostgreSQL schema and the reference data. It runs to completion as a
Kubernetes Job on every deploy (and as a one-shot Compose service locally):
apply migrations, import the railway network and stations, build the
topology graph, load timetables and precompute movement plans.

Every step is **idempotent**: re-running the job leaves existing data alone
unless `--force` is given. That matters because the PostgreSQL volume
outlives the images: a new image may ship corrected source data that has to
replace what is already loaded.

## Commands

```bash
python -m app <command> [--force]
```

| Command | Does |
|---|---|
| `all` | everything below, in order (the image's default command) |
| `migrate` | `alembic upgrade head` |
| `railroad` | import routes and stations from the KML extracts |
| `topology` | rebuild the rail network graph (nodes, edges, route edge sequences) |
| `schedules` | load timetables from `schedule/raw/*.json` in one transaction: rolled back whole when route assignment fails or more than `SCHEDULE_MAX_FAILED_RATIO` of the trains fail to save |
| `plans` | precompute movement plans for every scheduled run |
| `check` | fail if the ORM models and the migrations have drifted (CI) |

The exit code is the contract: `0` when the requested steps succeeded, `1`
otherwise. Migrations and the railroad import are prerequisites and abort
the run; topology and movement plans are derived data, so their failure is
reported but does not block the timetable import.

After a successful data command the job writes a new value to
`system:reference-data:generation` in Redis. Simulation workers compare it on
every tick and rebuild their snapshot, so new data goes live without a
restart ([ADR-0004](../docs/adr/0004-reference-data-generation.md)).

## Source data

Bundled in the image; paths are configurable to test a new extract without a
rebuild.

| Path | Content |
|---|---|
| `railroad/arc/thailand_railways_combined.kml` | track geometry |
| `railroad/route_extensions.kml` | curated additions to the track geometry |
| `railroad/20260428Thai_railway_stations.kml` | station coordinates (single source of truth) |
| `railroad/arc/thai_railway_stations_full.json` | timetable-name aliases for stations (no coordinates) |
| `schedule/raw/*.json` | one timetable per train |

In production the timetables come from ConfigMap `railtwin-schedule-raw`,
mounted at `SCHEDULE_LIVE_DIR`; the bundled `schedule/raw` is used only
while that directory holds no `*.json`. A weekly CronJob keeps the
ConfigMap current from thaitrainguide.com, reloads through a raildbsetup
Job, and rolls back on a regression:
[`scripts/update_timetables.py`](scripts/update_timetables.py),
[`k8s/timetable-updater/`](../k8s/timetable-updater/README.md). The station
names in these files are curated, and a raw re-fetch with
`scripts/fetch_timetables.py` overwrites them. Refresh the repository copy
with `update_timetables.py --local-dir schedule/raw --output-dir schedule/raw`
instead.

## Topology

The rail network is stored as a **station-only graph**:

1. every station within `TOPOLOGY_SNAP_DISTANCE_M` (500 m) of a track becomes
   a node. Geometry wins over the route-type labels in the source data,
   which are often wrong; a 2 km radius produced false matches across
   parallel branches;
2. consecutive stations along a route are joined by an edge whose geometry
   is the track segment between them, in both directions;
3. each route's station order is stored as a `route_edges` sequence, and
   connected components are computed and written to `topology_metadata`.

The simulation resolves train paths on this graph (`station_graph`
geometry).

## Layers

Enforced by import-linter:

```
app.cli              argument parsing, exit codes, generation bump
app.application      SetupRunner and one use case per step
app.infrastructure   KML / JSON parsers, SQLAlchemy repositories
app.domain           entities, repository interfaces, pure services
```

The rules for loading timetables are in pure domain code, tested without a
database. `app.domain.schedule.station_matching` (`StationCatalog`) maps a
timetable stop name to a station. It tries the exact name first, then the
curated or learned aliases, then a fuzzy match. Ties go to the station on the
train's line that is nearest the previous stop. A fuzzy match, or an alias
learned from one, must lie within reach of the previous stop: 160 km/h for
the minutes between the two stops, plus 5 km. Two names that share only a
common place-name prefix (`Nong Tao`, `Nong Don`) are compared on the rest of
the name. A halt missing from the station KML therefore stays unresolved and
shows up in the report. Without these rules it resolved to a namesake
hundreds of kilometres away.
`app.domain.schedule.route_binding` binds stops to the stations of the assigned
route. The SQL repository only loads the catalog and stores the aliases it
learns.

## Migrations

Alembic lives in this package (`alembic.ini`, `alembic/versions/`); the
models it migrates are the shared ORM models in
`railtwin_core.db`.

```bash
cd raildbsetup
uv run alembic revision --autogenerate -m "add something"
uv run python -m app migrate
uv run python -m app check      # what `make integration` runs against a fresh PostGIS
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5432/railway_db` | target database |
| `REDIS_URL` | `redis://localhost:6379/0` | for the generation bump (best effort) |
| `DB_CONNECT_ATTEMPTS`, `DB_CONNECT_DELAY_SECONDS` | `30`, `2` | wait for PostgreSQL at start |
| `MIN_ROUTES_EXPECTED`, `MIN_STATIONS_EXPECTED`, `MIN_TRAINS_EXPECTED` | `1`, `10`, `1` | an import below these is treated as a broken extract |
| `SCHEDULE_MAX_FAILED_RATIO` | `0.05` | share of trains allowed to fail before the schedule load is rolled back |
| `TOPOLOGY_SNAP_DISTANCE_M` | `500` | station-to-track snapping radius |
| `TOPOLOGY_ROUTE_MATCH_DISTANCE_M` | `25` | route-to-track matching tolerance |
| `KML_LOCAL_PATH`, `STATIONS_KML_PATH`, `ROUTE_EXTENSIONS_KML_PATH`, `STATION_ALIASES_PATH`, `SCHEDULE_RAW_DIR` | bundled files | source data overrides |
| `SCHEDULE_LIVE_DIR` | unset | live timetables (the mounted ConfigMap); used instead of `SCHEDULE_RAW_DIR` when it holds `*.json` |

## Running locally

```bash
docker compose up -d postgres redis
cd raildbsetup
uv run python -m app all
```

## Tests

```bash
uv run pytest --cov     # unit tests, coverage gate 48 %
uv run mypy app && uv run lint-imports
```

`make integration` (from the repository root) starts a throwaway PostGIS,
runs `migrate`, `check` and `all` against it, then the test suites of this
package and of simulation, integration tests included. The integration tests
in `tests/integration/` reload the timetable inside a rolled-back transaction.
They check that a reload is idempotent, that a rejected load leaves the
previous timetable in place, and that every station alias resolves. It runs
locally, not in CI.
