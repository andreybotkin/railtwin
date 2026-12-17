# Live data: from SRT delays to moving trains

How real-time information enters RailTwin and reaches the browser. The
static side (network geometry, stations, timetables) is loaded by
`raildbsetup` and described in its [README](../raildbsetup/README.md).

```mermaid
flowchart LR
    tts[(SRT TTS<br/>Socket.IO)] -- "ttsMain, every 5 min" --> collector[raildatacollector]
    collector -- "tts:train_delays (TTL 2 h)" --> redis[(Redis)]
    redis -- "delays" --> worker[simulation-worker]
    worker -- "trajectories, every 20 s" --> redis
    redis --> gateway
    gateway -- "WS snapshot / delta" --> browser[Browser]
    browser -- "60 fps interpolation" --> map[MapLibre map]
```

## 1. Source: the SRT Train Tracking System

SRT publishes live running information at
[ttsview.railway.co.th](https://ttsview.railway.co.th). The public pages are
useful for checking a single train by hand:

| Page | URL pattern |
|---|---|
| Live position and lateness | `https://ttsview.railway.co.th/searchresult_2023.php?trainno=<n>&lang=eng` |
| History for a given day | `…/searchresult_2023.php?trainno=<n>&date=<dd-mm-yyyy>&lang=eng` |
| Timetable (Thai) | `https://ttsview.railway.co.th/TimeTable-for-TTS.php?TrainNo=<n>` |

The pages are fed by a Socket.IO endpoint (`https://ttsview.railway.co.th:5000`)
and REST endpoints under `/ttsAPI/public/`:

- `ttsMain` returns every train currently running with its departure and arrival
  lateness, rolling-stock subtype (`code_en`/`code_th`, `train_sub_type_id`),
  delay cause (`delay_cause_en`/`delay_cause_th`), diversion / short-turn flags
  and `runhash`.
- `viewSubTrain(runhash)` returns per-stop actual/estimated times, platforms
  and boarding gates.
- `GET /ttsAPI/public/network-status` returns active cancellations
  (`cancel_trains`).
- `GET /ttsAPI/public/trainConsist?qParam=<runhash>` returns the car-by-car
  formation, but is protected by Cloudflare Turnstile and requires an authorized
  bearer token (`TTS_CONSIST_TOKEN` / `TTS_API_TOKEN`); RailTwin does not bypass
  Turnstile and falls back to curated SRT formations derived from timetable
  metadata and `train_sub_type_id` when live consists are unavailable.

## 2. Collection

[`raildatacollector`](../raildatacollector/README.md) calls `ttsMain`
every five minutes and converts the answer into
`{train_number: delay_minutes}`:

- departure lateness is preferred, arrival lateness is the fallback;
- trains running early keep their **negative** delay;
- trains exactly on time are omitted, so the snapshot stays small.

The snapshot replaces `tts:train_delays` with a two-hour TTL, while the full
open TTS v3 state (cancellations, subtypes, delay causes, diversions and
per-stop platforms/gates/delays) is written to `tts:live_snapshot:v1` and
active `runhash` / car-by-car formations to `tts:formations:v1` (15-minute TTL).
When TTS is unreachable the previous snapshot stays in place and simply expires
if the outage lasts, after which trains fall back to the timetable and curated
SRT consists.

## 3. Applying delays in the simulation

On every tick the worker reads the snapshot once
(`railtwin_core.delays.DelayStore`) and looks each train up by its public
number. A delay of *d* minutes shifts the train's remaining timetable by *d*:

- **Activity window.** A train is simulated if "now" falls inside its
  timetable window widened by the delay, so a late train keeps running past
  its scheduled arrival and an early train appears before its scheduled
  departure.
- **Position.** Arrival and departure times are shifted before the physics
  solve, so the train is placed where its delayed schedule says it is, with
  realistic acceleration and braking around stops.
- **Stop sequence.** Each stop carries its timetabled times, the delay and a
  `PASSED` / `BOARDING` / `PENDING` state based on the delayed times.

The delay applies uniformly to the rest of the run: TTS reports one lateness
figure per train, not per stop.

## 4. Delivery

The worker writes the trajectories to Redis and notifies the gateways, which
push them to browsers over `WS /ws/trajectory`
([protocol](api/asyncapi.yaml), [gateway README](../gateway/README.md)):

1. on connect, a `snapshot` of the trains in the client's padded viewport;
2. per generation, one `delta` with changed trajectories and removed ids;
3. after `BBOX …` (the map moved) or `RESET`, a fresh `snapshot`;
4. a `keepalive` after 30 s of silence.

Each trajectory carries the next ten minutes of motion as `frames` sampled
every ten seconds (time, position, bearing, speed, grade, speed limit and
status); the delay travels in the trajectory metadata and the stop sequence.

## 5. Rendering

The browser never waits for the server to move a train
([frontend README](../frontend/README.md)):

- `TrajectoryWebSocketClient` keeps a `Map<train_id, Trajectory>` and notifies
  subscribers at most once per animation frame;
- on every `requestAnimationFrame` the map finds the two frames around "now"
  and interpolates position and bearing linearly (`getTrajectoryFrameAt`);
- markers are coloured by train type, and the info sheet shows the live delay
  and the stop timeline.

Because every message carries minutes of future motion, a dropped connection
is invisible to the user for as long as the reconnect takes.

## Limitations

- TTS delays arrive at the collector interval; a train that recovers time mid-run
  is corrected on the next collection.
- Trains are matched by public train number. A number that TTS and the
  timetables spell differently gets no live delay or cancellation.
- Live car-by-car formations from `trainConsist` require an authorized token
  (`TTS_CONSIST_TOKEN` / `TTS_API_TOKEN`) or exported JSON files
  (`TTS_CONSIST_DIR`); without them, RailTwin renders curated SRT formations by
  train number, rolling-stock metadata and live subtype.
