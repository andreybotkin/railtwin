# 0001. Serve live data from a Redis read model (CQRS)

- Status: Accepted
- Date: 2026-11

## Context

Every active train's position depends on its timetable, live delay, route
geometry and a physics solve for each leg: seconds of CPU per pass over the
network. Doing that work on a request path would make API latency grow with
the number of trains and repeat the same computation in every replica.

The data changes on a clock, not on user input: the simulation advances in
fixed ticks and nothing a visitor does changes a train's position.

## Decision

Separate the write side from the read side.

- A single writer, the simulation worker, recomputes every trajectory once
  per tick and writes the results to well-known Redis keys
  (`railtwin_core.redis_keys`), then publishes a notification on
  `railtwin:trajectories:updated`.
- Readers (gateway replicas, the simulation API) serve those keys as stored,
  without recomputation and, where they only forward data, without parsing
  it.
- Redis holds derived state only. PostgreSQL remains the source of truth, and
  the worker rebuilds everything in Redis from it.

## Consequences

- Read latency and cost no longer depend on the simulation; gateways scale
  horizontally and need no database access.
- Data is at most one tick old (20 s). Trajectories carry future frames, so
  clients do not see the staleness.
- Redis becomes a runtime dependency of every read; losing it degrades the
  site until the worker's next tick refills it, and needs no restore.
- The key-space and payload shapes are a contract between processes, so they
  live in the shared kernel ([0002](0002-shared-kernel.md)).
