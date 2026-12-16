# 0011. Use the platform's shared PostgreSQL and Redis

- Status: Accepted
- Date: 2026-12
- Supersedes: [0006](0006-postgres-deployment.md)

## Context

[ADR-0006](0006-postgres-deployment.md) ran PostgreSQL (and Redis) as
single-replica Deployments in the `railway` namespace, with a nightly
`pg_dump` CronJob. The production cluster, however, already provides both
as shared services in its `platform` namespace: a CloudNativePG cluster
(`platform-postgres`, with failover and backups) and a Redis instance.
RailTwin has always used those in production through `ExternalName`
services, so the manifests in the repository described data stores that
were never deployed. The cluster also spans several regions, and only the
`ger` nodes reach the platform services and resolve in-cluster names
reliably.

## Decision

- RailTwin deploys no database, cache, backup job or other system service
  of its own. `k8s/platform/services.yaml` maps `postgres-service` and
  `redis-service` to `platform-postgres-rw.platform` and
  `redis-service.platform`.
- RailTwin owns its database (`railtwin`), its schema (Alembic migrations
  run by the `raildbsetup` Job) and its Redis keys
  (`railtwin_core.redis_keys`), nothing else.
- NetworkPolicies allow egress only to the platform's PostgreSQL pods
  (`cnpg.io/cluster: platform-postgres`) and Redis pods.
- Every RailTwin Deployment and Job requires a `tip.io/region=ger` node
  (a kustomize patch in `k8s/patches/`).
- Local development keeps its own PostgreSQL and Redis containers in
  `docker-compose.yaml`.

## Consequences

- Storage, failover, upgrades and backups of the data stores are the
  platform's responsibility; the repository has no PVCs, PDBs or backup
  CronJob for them.
- RailTwin's PostgreSQL data is reference data that `raildbsetup` rebuilds
  from the repository (`deploy.sh --force-reload`). Redis holds only
  derived state. A restore from platform backups is the slower fallback.
- Redis is shared: every key stays under RailTwin's documented key space,
  and nothing may flush the database.
- The region requirement ties the manifests to this cluster; another
  cluster changes the patch, not the workloads.
