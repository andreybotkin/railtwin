# 0002. Share contracts through a `railtwin-core` shared kernel

- Status: Accepted
- Date: 2026-11

## Context

Five Python services exchange data through PostgreSQL and Redis, yet each
carried its own settings and logging modules, and the contracts between them
existed only as copies:

- the gateway re-declared the Redis key names and the trajectory payload
  schemas that the simulation wrote;
- the ORM models lived in the simulation package, while `raildbsetup`, which
  owns the schema, migrated it with hand-written DDL and no model metadata,
  so a model could drift from the real schema without any check failing.

## Decision

Create `packages/railtwin-core`, a workspace package installed into every
service, holding **only what more than one service must agree on**:

- the Redis key-space (`redis_keys`) and the delay store;
- the wire contracts (`contracts`): Pydantic models that are also the source
  of the OpenAPI schemas the frontend types are generated from;
- the ORM models (`db`, optional extra), migrated by `raildbsetup`;
- settings, logging, metrics and health-check building blocks.

Heavy dependencies are optional extras (`db`, `web`) so, for example, the
gateway image ships no database driver. The kernel must not import service
code (import-linter contract).

## Alternatives considered

- **Copying code per service**: the status quo, with no check against drift.
- **Generating Python models from a schema (OpenAPI or JSON Schema)**: adds a
  build step for a team of one and moves the source of truth away from
  type-checked code.
- **A monolith**: would remove the problem, but the processes really have
  different scaling and failure profiles (a CPU-bound worker, a fan-out edge,
  a batch job).

## Consequences

- A contract change is one commit, type-checked across all consumers, and CI
  flags the regenerated OpenAPI documents.
- Alembic now migrates against the shared models, and `python -m app check`
  fails CI when models and migrations disagree.
- Services are no longer independently deployable *in theory*; in practice
  they already were not, because they share a database and a key-space.
- The kernel must stay small; anything used by one service belongs in that
  service.
