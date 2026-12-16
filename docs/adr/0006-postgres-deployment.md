# 0006. Run PostgreSQL as a single-replica Deployment

- Status: Superseded by [0011](0011-platform-data-services.md)
- Date: 2026-11

## Context

Production is a single-node K3s cluster. PostgreSQL stores reference data
that can be fully regenerated from the bundled source files by
`raildbsetup` in a few minutes; it stores no user data.

## Decision

Run PostGIS as a single-replica `Deployment` with the `Recreate` strategy, one
`PersistentVolumeClaim`, a PodDisruptionBudget, and a nightly `pg_dump`
CronJob that keeps the last seven dumps on its own volume.

## Alternatives considered

- **StatefulSet**: brings stable identities and per-replica volumes, which
  matter for replication. With one replica on one node, it adds nothing.
- **An operator (CloudNativePG)**: the right choice for HA and point-in-time
  recovery, and too much machinery for regenerable data on one node.
- **A managed database**: adds cost and a network hop outside the cluster.

## Consequences

- Simple to operate and to read.
- Downtime during node maintenance or a pod reschedule; acceptable because
  readers are served from Redis and keep working while PostgreSQL is down.
- Moving to a multi-node cluster means revisiting this record (likely
  CloudNativePG).
