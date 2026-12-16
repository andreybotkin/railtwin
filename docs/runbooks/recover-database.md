# Recover the database

RailTwin's PostgreSQL database (`railtwin`) lives in the platform's shared
CloudNativePG cluster (`platform-postgres` in namespace `platform`,
[ADR-0011](../adr/0011-platform-data-services.md)). Its storage, failover
and backups belong to the platform; RailTwin runs no backup job of its own.

## Rebuild from the repository (first choice)

Everything RailTwin keeps in PostgreSQL is reference data built from files
in the `raildbsetup` image: tracks, stations, aliases, timetables and
precomputed movement plans. A lost or corrupted database is rebuilt with:

```bash
./deploy.sh --force-reload
```

The `raildbsetup` Job applies the migrations to an empty database and
reloads everything (about 5 to 10 minutes). When it finishes, it publishes a
new reference-data generation and the workers rebuild their snapshot.

The database and its owner must exist. If the database itself is gone, ask
the platform team to recreate it, or with platform access:

```bash
kubectl -n platform exec platform-postgres-<n> -c postgres -- \
  psql -c 'CREATE DATABASE railtwin OWNER <railtwin-user>'
```

`platform-postgres-<n>` is the primary:
`kubectl -n platform get pods -l cnpg.io/cluster=platform-postgres,role=primary`.

## Restore from platform backups (fallback)

Use the platform's CloudNativePG backup and point-in-time recovery when the
database must return to an exact earlier state. That procedure, and the
access it needs, belong to the platform runbooks.

## Redis

Redis holds only derived state (the read model, delays and the worker
lease). After a Redis loss, the worker rebuilds the snapshot on its next
tick, and the collector refills delays within its polling interval.
Nothing needs restoring.
