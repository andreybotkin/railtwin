# raildatacollector

Feeds live delays into the simulation. Every
`DELAYS_UPDATE_INTERVAL_SECONDS` (5 min) it asks the SRT Train Tracking
System (TTS) for the current lateness of every running train and replaces
the `tts:train_delays` snapshot in Redis. The simulation worker applies the
delays to each trajectory on its next tick.

```
app/
├── main.py       app factory, APScheduler job, status and trigger endpoints
├── collector.py  DelayCollector: one run at a time, last outcome, metrics
├── tts.py        Socket.IO client for TTS and the payload parser
└── config.py
```

## Behaviour

- **Source.** TTS exposes live data over Socket.IO; emitting `ttsMain`
  returns every train with its departure and arrival lateness. Departure
  lateness is preferred, arrival lateness is the fallback.
- **Early trains are kept.** Negative delays (running ahead of the
  timetable) are stored, so the map does not show an early train at its
  scheduled position. Trains exactly on time are omitted.
- **Failure handling.** If TTS is unreachable the previous snapshot is kept;
  it carries a 2-hour TTL, so stale delays expire on their own instead of
  living forever. Runs never overlap (`max_instances=1`, plus a lock for
  manual triggers).
- **TLS.** The TTS certificate is verified (`TTS_VERIFY_TLS=true`): the
  delays it serves move trains on the map, so they must not be spoofable.
  If the upstream chain breaks again, runs fail like an unreachable TTS
  (delays expire after their TTL); `TTS_VERIFY_TLS=false` is a stopgap.

The service runs as a single replica with the `Recreate` strategy: two
collectors would only duplicate requests to SRT.

## Endpoints

Internal only, not routed by the ingress.

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/status` | interval, next run, outcome of the last run |
| `POST /api/v1/collect/delays` | run a collection now (202, runs in the background) |
| `GET /health`, `/ready`, `/metrics` | probes; `collector_delay_runs_total{outcome}`, `collector_delayed_trains`, `collector_last_success_timestamp_seconds` |

Alert on `time() - collector_last_success_timestamp_seconds > 3600`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` | delay store |
| `TTS_SERVER_URL` | `https://ttsview.railway.co.th:5000` | Socket.IO endpoint |
| `TTS_ORIGIN` | `https://ttsview.railway.co.th` | `Origin` header expected by TTS |
| `TTS_VERIFY_TLS` | `true` | see above |
| `TTS_CONNECT_TIMEOUT_SECONDS`, `TTS_RESPONSE_TIMEOUT_SECONDS` | `15`, `40` | |
| `TTS_FETCH_SUBTRAIN_DETAILS`, `TTS_SUBTRAIN_CONCURRENCY` | `true`, `8` | `viewSubTrain` stop platforms & delays |
| `TTS_CONSIST_TOKEN` / `TTS_API_TOKEN` | unset | optional authorized bearer token for `trainConsist` |
| `TTS_CONSIST_DIR` | unset | optional directory of `<runhash>.json` exports |
| `DELAYS_UPDATE_INTERVAL_SECONDS` | `300` | at least 30 |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` | |

## Running locally

```bash
docker compose up -d redis
cd raildatacollector
LOG_FORMAT=console uv run uvicorn app.main:app --reload --port 8001
curl -X POST localhost:8001/api/v1/collect/delays
```

## Tests

```bash
uv run pytest --cov     # coverage gate 82 %; TTS is replaced by a fake source
uv run mypy app
```

### Train formations from TTS View v3

The collector reads `train_code`, `started_on` and `runhash` from the same
`ttsMain` snapshot as delays, including on-time services. Ambiguous runs are
skipped. The worker matches the Bangkok departure date even after midnight.
The snapshot expires in Redis after 15 minutes. The train card links to TTS
and labels the catalogue count as estimated when no list is available.

Two optional inputs provide the ordered vehicles.

- Set `TTS_CONSIST_DIR` to a read-only directory of authorized exports. Save
  only the JSON response body of `trainConsist` as `<runhash>.json` using the
  exact qParam from the active qType=21 URL. Do not include cookies, request
  headers or credentials. Remove the file to resume API updates for that run.
- Set `TTS_CONSIST_TOKEN` (or `TTS_API_TOKEN`) via a secret only with authorized SRT API access.
  Without it the collector makes no HTTP requests for formations. Requests
  are sequential, stop on authorization errors, throttling or server errors,
  and have a 90-second batch budget. A browser challenge may still prevent
  API access. The collector does not automate that challenge.

Check the `tts_formations` log fields `runs` and `with_vehicles` separately,
and `tts_live_snapshot_stored` (`trains`, `with_stops`, `cancelled`) for open
TTS v3 state (`tts:live_snapshot:v1`). The API marks plans with `source=plan`.
Other live lists are attributed to `tts`; without live consists, the simulation
uses curated SRT formations (`source=curated`). Vehicle lengths remain catalogue
estimates. The map uses category colours.
