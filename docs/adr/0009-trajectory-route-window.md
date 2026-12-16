# 0009. Send each trajectory a window of its route, the whole route apart

- Status: Accepted
- Date: 2026-12

## Context

Every trajectory carried its train's whole route polyline in
`route_coords`, thousands of points, and every publish sent all of them to
every browser: a snapshot of 39 trains was ~3.9 MB raw / ~1.07 MB gzipped,
93 % of it route points. Over a slow link the REST snapshot took ~30 s.

The client uses little of it. Placing the carriages of a train
([ADR 0008](0008-maplibre-3d-real-scale-trains.md)) needs the track from the
train's tail to where its last frame puts the head, a few kilometres. Only
two things want the whole route: highlighting the selected train's route and
placing its stops on the map, and both concern one train.

## Decision

- `route_coords` is the stretch of route the frames cover, padded either way
  by the consist length plus 1 km, so a train whose next update is late
  still has track to run on. It is cut where `Polyline.point_at` puts the
  ends, so a fraction maps linearly into it.
- `route_window = (start, end)` gives the `geom_fraction` of the full route
  at both ends. The client places the head at
  `(geom_fraction - start) / (end - start)` of the window. `route_length_m`,
  `geom_fraction` and `head_distance_m` keep their full-route meaning.
- Each anchor carries the `lon`/`lat` of its stop, so stops need no route.
- The worker publishes the whole route per train under `train:route:{id}`
  (`TrainRoute`), rewritten only when it changes and otherwise just given a
  fresh TTL; the gateway serves it at `GET /api/v1/trains/{id}/route`. The
  frontend fetches it for the selected train only.
- The worker keeps each train's measured route across ticks, so a route is
  measured once rather than on every tick.

## Consequences

- A snapshot is ~1.0 MB raw / ~130 KB gzipped (−73 % raw, −88 % gzipped);
  route points fall from ~132 000 to ~2 000. Frames are now the bulk.
- Compatible one way only. A new client reads an older server's trajectory
  as a window that is the whole route (`route_window` defaults to `(0, 1)`,
  anchor coordinates are optional). An old client does not: it applies a
  full-route fraction to the window and misplaces its trains. Ship the
  frontend with the worker and gateway; a tab still running the old bundle
  is wrong until it reloads.
- Selecting a train costs one more request, cached for minutes.
