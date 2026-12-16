# 0004. Propagate reference-data reloads with a generation marker

- Status: Accepted
- Date: 2026-11

## Context

The worker caches reference data (stations, routes, trains, timetables,
plans) as a Redis snapshot so that a tick does not query PostgreSQL. When
`raildbsetup` loads corrected data, that snapshot has to be rebuilt. Before
this decision the deploy script restarted the simulation after every data
job, which coupled the job to the consumer and did nothing for data loaded
by hand.

## Decision

After every successful data command, `raildbsetup` writes the current time
to `system:reference-data:generation`. The worker stores the generation it
loaded and compares it on every tick; on a mismatch, or if the snapshot is
missing (for example after a Redis restart), it rebuilds the snapshot under
`system:locks:reference-data-rebuild`.

## Consequences

- New reference data is live within one tick, without restarts and however
  it was loaded.
- The job does not need to know who consumes the data.
- Publishing the marker is best effort: if Redis is unreachable when the job
  finishes, the data is still committed and the next worker restart picks it
  up. The job logs a warning in that case.
