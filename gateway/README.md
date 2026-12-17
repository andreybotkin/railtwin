# gateway

The only public HTTP and WebSocket surface of RailTwin. It is stateless and
read-only: it serves the Redis read model published by `simulation-worker`,
fans live trajectories out to browsers, and proxies an allow-list of
reference-data requests to `simulation-api`.

```
app/
├── main.py         app factory, lifespan, routes
├── broadcaster.py  one Redis read per generation, shared by all sessions
├── streams.py      /ws/trajectory session: snapshot → deltas → keepalive
├── viewport.py     bbox parsing and padded viewport filtering
├── read_model.py   Redis reads (raw JSON bytes, no re-parsing)
├── proxy.py        allow-listed reverse proxy to simulation-api
└── rate_limit.py   per-client token bucket (pure ASGI middleware)
```

## Endpoints

OpenAPI: [`docs/api/gateway.openapi.json`](../docs/api/gateway.openapi.json),
WebSocket: [`docs/api/asyncapi.yaml`](../docs/api/asyncapi.yaml).

| Endpoint | Source | Notes |
|---|---|---|
| `GET /api/v1/map/topology` | Redis | stations, track network, metadata; `Cache-Control: max-age=300` |
| `GET /api/v1/trains/trajectories?bbox=` | Redis | active trajectories, optionally viewport-filtered |
| `GET /api/v1/trains/{id}/trajectory` | Redis | one trajectory |
| `GET /api/v1/trains/{id}/stopsequence` | Redis | passed / current / upcoming stops |
| `GET /api/v1/trains/{id}/route` | Redis | the whole route polyline (trajectories carry only a window); `Cache-Control: max-age=300` |
| `GET /api/v1/system/topology` | Redis | topology metadata |
| `GET /api/v1/{stations,routes,trains,schedules,timetables,network}/…` | simulation-api | allow-listed proxy; anything else is 404 |
| `WS /ws/trajectory?bbox=` | Redis | live stream, see below |
| `GET /health`, `/ready`, `/metrics` | — | probes, Prometheus |

## Live stream

```mermaid
sequenceDiagram
    participant W as simulation-worker
    participant R as Redis
    participant B as Broadcaster (1 per process)
    participant S as Session (1 per socket)
    participant C as Browser

    C->>S: connect ?bbox=…
    S->>C: snapshot (trains in padded bbox)
    W->>R: PUBLISH railtwin:trajectories:updated
    R-->>B: notification
    B->>R: GET train:trajectories:latest
    B-->>S: new Generation (each trajectory serialised once, per-train versions)
    S->>C: delta {updated, deleted}
    C->>S: BBOX … (map moved)
    S->>C: snapshot
```

- The **broadcaster** subscribes to the update channel and also refreshes
  every `TRAJECTORY_REFRESH_INTERVAL_SECONDS` in case a notification is
  missed. Redis load, JSON parsing and serialisation are O(1) per generation,
  not O(clients): a `Generation` holds every trajectory as a ready JSON
  fragment, and sessions and `GET /trains/trajectories` only join fragments
  (500 viewport snapshots of 300 trains: 0.17 s instead of 13.5 s).
- Each **session** remembers the version of every train it has sent, so a
  `delta` carries only trains whose trajectory changed in its viewport.
- The viewport is padded (`VIEWPORT_BUFFER_RATIO`, at least
  `VIEWPORT_MIN_BUFFER_DEGREES`) so trains entering the screen are already
  known.
- Over `WS_MAX_CONNECTIONS`, or `WS_MAX_CONNECTIONS_PER_CLIENT` from one IP,
  the socket is closed with 1013 (try again later); an invalid bbox closes it
  with 1008, a client message over 256 characters with 1009.
- Viewport changes are coalesced into at most one snapshot per
  `WS_MIN_SNAPSHOT_INTERVAL_SECONDS`, using the last `BBOX` sent.
- A client that does not take a frame within `WS_SEND_TIMEOUT_SECONDS` is
  closed with 1013 instead of growing a send buffer.
  `gateway_ws_closed_by_server_total{reason}` counts these closures.

## Protection

- **Read-only.** No write endpoint exists; the proxy forwards only `GET` on
  public resources, rejects `..` and `//`, and forwards a fixed set of
  request headers plus `X-Request-ID`.
- **Rate limiting.** A token bucket per client address
  (`RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_BURST`); WebSockets and probes are
  exempt. Behind the ingress, set `FORWARDED_ALLOW_IPS` so uvicorn takes the
  client address from `X-Forwarded-For`.
- **CORS** is limited to `CORS_ORIGINS`; responses over `GZIP_MINIMUM_SIZE`
  bytes are gzip-compressed.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` | read model |
| `SIMULATION_URL` | `http://simulation:8000` | upstream for proxied requests |
| `UPSTREAM_TIMEOUT_SECONDS` | `10` | proxy timeout |
| `CORS_ORIGINS` | `http://localhost:3000` | JSON list or CSV |
| `TRAJECTORY_REFRESH_INTERVAL_SECONDS` | `10` | broadcaster safety-net refresh |
| `WS_KEEPALIVE_INTERVAL_SECONDS` | `30` | idle keepalive |
| `WS_MAX_CONNECTIONS` | `2000` | per process |
| `WS_MAX_CONNECTIONS_PER_CLIENT` | `20` | per client IP, per process |
| `WS_MIN_SNAPSHOT_INTERVAL_SECONDS` | `0.5` | snapshot throttle on viewport changes |
| `WS_SEND_TIMEOUT_SECONDS` | `10` | slow-consumer cut-off |
| `VIEWPORT_BUFFER_RATIO`, `VIEWPORT_MIN_BUFFER_DEGREES` | `0.1`, `0.05` | viewport padding |
| `GZIP_MINIMUM_SIZE` | `1024` | bytes |
| `RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_BURST` | `120`, `60` | per client, per replica |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | uvicorn: proxies trusted for `X-Forwarded-For` |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` | |

## Running locally

```bash
# PostgreSQL, Redis, the setup job and the worker (which fills Redis):
docker compose up -d simulation-worker
# simulation-api from source on :8000 (see ../simulation/README.md), then:
cd gateway
SIMULATION_URL=http://localhost:8000 LOG_FORMAT=console \
  uv run uvicorn app.main:app --reload --port 8002
```

Without `simulation-api` everything except the proxied reference endpoints
still works, because those are the only requests the gateway forwards.

## Tests

```bash
uv run pytest --cov     # coverage gate 90 %
uv run mypy app
```
