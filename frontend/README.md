# frontend

Next.js 16 (App Router) and React 19 application. It renders the railway
network with MapLibre GL and animates every active train in the browser from
the trajectories streamed by the gateway: as points at country zoom, and from
street zoom as a three.js model of every locomotive and carriage at real size
([ADR 0008](../docs/adr/0008-maplibre-3d-real-scale-trains.md)).

## How live trains work

```mermaid
flowchart LR
    ws["TrajectoryWebSocketClient<br/>lib/websocket.ts"] -- "snapshot / delta" --> proto["applyTrajectoryMessage<br/>lib/trajectory-protocol.ts"]
    proto --> store["Map&lt;train_id, Trajectory&gt;"]
    store -- "≤ 1 notify per frame" --> map["RailMap<br/>components/Map"]
    raf["requestAnimationFrame"] --> interp["getTrajectoryFrameAt(now)<br/>lib/trajectory-interpolation.ts"]
    map --> interp --> layout["layoutConsist<br/>lib/consist-layout.ts"] --> trains["TrainsLayer3D<br/>three.js custom layer"]
```

1. On connect the client sends the map's bounding box; the gateway answers
   with a `snapshot` of the trains in view, then a `delta` per published
   generation (every 20 s in production). Panning sends `BBOX …` and
   receives a new snapshot.
2. Each trajectory holds ~10 minutes of future `frames`. Every animation
   frame the map finds the two frames around "now" and interpolates
   position, bearing and speed, so trains move smoothly between updates and
   keep moving through a short disconnect.
   From zoom 12.5 each vehicle is placed in metres along the route
   (`lib/route-line.ts` measures a polyline once, then bisects) and drawn
   in 3D; below that, trains are points. A trajectory's `route_coords` is
   only the stretch around its train; `route_window` maps full-route
   fractions into it, and the selected train's whole route is fetched from
   `/api/v1/trains/{id}/route`.
3. The socket reconnects forever with capped, jittered exponential backoff
   and pauses its heartbeat while the tab is hidden.

The protocol is specified in
[`docs/api/asyncapi.yaml`](../docs/api/asyncapi.yaml); the parsing and
state-update logic is pure and unit-tested
(`src/lib/__tests__/trajectory-protocol.test.ts`).

## Station board

Selecting a station opens its board (`TrainInfo/StationInfoSheet.tsx`),
and `#st=<station code>` links straight to it (`hooks/useStationDeepLink.ts`).
`lib/station-board.ts` builds it from the station schedule:

- Times are Bangkok wall-clock, whatever the browser's time zone.
- Services are grouped by **track direction**: the compass bearing towards
  each train's next stop, so trains to Chiang Mai and to Ubon share a card
  while they share the line. Without `next_station` (older API) it falls
  back to one card per destination.
- A running train's trajectory anchors give its expected arrival and
  departure, delay included; anything else is marked as timetable only.
  The board fetches trajectories within ~1.2° of the station itself, since
  the stream only carries the map viewport.
- A line diagram shows trains approaching on each track within the hour,
  and a 24-hour strip per direction shows the day's services.

## API types

The REST types are **generated**, not written by hand:

```bash
npm run generate:types   # docs/api/*.openapi.json → src/types/generated/*.ts
```

`src/types/index.ts` re-exports the generated schemas under domain names
(`Trajectory`, `MapSnapshot`, `StationSchedule`, …). CI regenerates them and
fails if the committed files differ. After changing a backend response
model, run `make openapi` from the repository root.

## Structure

```
src/
├── app/                     routes: map (/), about, open-data, legal pages,
│                            sitemap, robots, manifest, Open Graph image
├── components/
│   ├── Map/                 RailMap (MapLibre), map styles and data,
│   │                        TrainsLayer3D (three.js)
│   ├── Search/              station and train search
│   ├── TrainInfo/           train and station bottom sheets
│   └── ui/                  shadcn-style primitives
├── lib/
│   ├── api/client.ts        axios client for the gateway
│   ├── hooks/               TanStack Query hooks, theme, stream, bottom sheet
│   ├── stores/              Zustand store for the live scene
│   ├── websocket.ts         stream client
│   ├── trajectory-protocol.ts
│   ├── trajectory-interpolation.ts
│   ├── route-line.ts        polyline measured once, queried in metres
│   ├── consist-layout.ts    real-scale vehicle placement along the rail
│   ├── platforms.ts         3D station platforms snapped to the track
│   └── station-board.ts     station board: track directions, live delays
├── messages/{en,th}.json    translations (next-intl, cookie-based locale)
└── types/                   generated API types and domain aliases
```

State is split by kind: **TanStack Query** for request/response data
(topology, schedules, stop sequences), **Zustand** for the live scene
(trajectories, selection, viewport), and `useSyncExternalStore` for the
persisted colour theme, so server and client render the same HTML during
hydration.

## Configuration

Build-time variables (inlined into the bundle; see `.env.example`):

| Variable              | Default                 | Meaning                    |
| --------------------- | ----------------------- | -------------------------- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8002` | gateway REST base URL      |
| `NEXT_PUBLIC_WS_URL`  | `ws://localhost:8002`   | gateway WebSocket base URL |

The basemap needs no key. `npm run dev` and `npm run build` first copy
MapLibre's tile worker to `public/vendor/` (git-ignored).

The production image receives them as Docker build arguments.

## Development

Node.js 22 (`.nvmrc`). The gateway must be reachable at
`NEXT_PUBLIC_API_URL` and allow `http://localhost:3000` in its
`CORS_ORIGINS`; `docker compose up gateway` from the repository root starts
it with everything it needs.

```bash
npm ci
cp .env.example .env.local
npm run dev                  # http://localhost:3000
```

| Script                            | Does                                      |
| --------------------------------- | ----------------------------------------- |
| `npm run lint` / `lint:fix`       | ESLint, zero warnings allowed             |
| `npm run format` / `format:check` | Prettier (with the Tailwind plugin)       |
| `npm run type-check`              | `tsc --noEmit`                            |
| `npm test` / `test:coverage`      | Jest (jsdom)                              |
| `npm run build` / `start`         | production build (`output: 'standalone'`) |
| `npm run generate:types`          | regenerate API types from `docs/api/`     |

`make frontend-check` at the repository root runs the whole gate as CI does.

## Production image

Multi-stage build on `node:22-alpine`: `npm ci --ignore-scripts`, `next
build`, then only the standalone server and static assets are copied into a
non-root runtime image. The app sends security headers (`nosniff`,
`SAMEORIGIN` framing, referrer and permissions policies, HSTS) from
`next.config.js`.
