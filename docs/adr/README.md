# Architecture Decision Records

Short records of decisions that shaped the system: the context, what was
decided, and what it costs. Format: [MADR](https://adr.github.io/madr/),
trimmed. A superseded record stays in place with its status updated.

| # | Decision | Status |
|---|---|---|
| [0001](0001-redis-read-model.md) | Serve live data from a Redis read model (CQRS) | Accepted |
| [0002](0002-shared-kernel.md) | Share contracts through a `railtwin-core` shared kernel | Accepted |
| [0003](0003-simulation-api-worker-split.md) | Split the simulation into an API and a leader-elected worker | Accepted |
| [0004](0004-reference-data-generation.md) | Propagate reference-data reloads with a generation marker | Accepted |
| [0005](0005-leaflet-map-renderer.md) | Render the map with Leaflet instead of MapLibre GL | Superseded by 0008 |
| [0006](0006-postgres-deployment.md) | Run PostgreSQL as a single-replica Deployment | Superseded by 0011 |
| [0007](0007-immutable-image-deploys.md) | Deploy immutable SHA-tagged images; setup runs as a Job | Superseded by 0010 (deploy tag) |
| [0008](0008-maplibre-3d-real-scale-trains.md) | Render the map with MapLibre GL and real-scale 3D trains | Accepted |
| [0009](0009-trajectory-route-window.md) | Send each trajectory a window of its route, the whole route apart | Accepted |
| [0010](0010-ci-built-latest-images.md) | Build images only in CI, deploy `:latest` from GHCR, keep CI lean | Accepted |
| [0011](0011-platform-data-services.md) | Use the platform's shared PostgreSQL and Redis | Accepted |

New record: copy the most similar one, take the next number, add it here.
