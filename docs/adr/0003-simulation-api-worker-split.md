# 0003. Split the simulation into an API and a leader-elected worker

- Status: Accepted
- Date: 2026-11

## Context

The simulation service served HTTP and, behind a feature flag, ran the
position publish loop inside the same process. Nothing prevented two
replicas from publishing, so the HorizontalPodAutoscaler was pinned to
`minReplicas: 1, maxReplicas: 1`: the API could not scale, and every tick
(several seconds of CPU) competed with request handling on the same event
loop.

## Decision

Build two processes from one image:

- `simulation-api` (`uvicorn app.main:app`) serves read-only queries and can
  be scaled freely;
- `simulation-worker` (`python -m app.worker`) runs the publish loop and
  exposes only health and metrics.

The worker additionally holds a Redis **leader lease**: a `SET NX PX` key with
a random token, renewed and released by compare-and-set Lua scripts. Only
the holder publishes, so a rolling update or an accidental scale-up cannot
produce two writers. The lease TTL is at least two publish intervals.

## Consequences

- API latency is independent of simulation load, and the HPA can scale the
  API (1–3 replicas).
- "Exactly one publisher" holds even with several worker pods, and a standby
  takes over within one lease TTL if the leader dies.
- Two Deployments to operate instead of one, and a lease to reason about.
  The worker's `/ready` fails when the leader has stopped publishing, which
  makes a stalled simulation visible.
