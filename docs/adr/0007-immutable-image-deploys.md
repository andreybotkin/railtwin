# 0007. Deploy immutable SHA-tagged images; setup runs as a Job

- Status: Superseded by [0010](0010-ci-built-latest-images.md) for the
  deploy tag; setup still runs as a Job
- Date: 2026-11

## Context

Deployments used to reference `:latest` and force rollouts with
`kubectl rollout restart`. What was running could not be told from the
manifests, a node could pull a newer image during an unrelated reschedule,
and a rollback meant rebuilding. Database setup ran as a long-lived
Deployment that did its work at start-up and then idled.

## Decision

- CI pushes every image as `ghcr.io/…/railtwin/<component>:<git-sha>` (plus
  `:latest` for convenience only). `deploy.sh --tag <sha>` renders the
  kustomize overlay with that tag, so the cluster state names the exact
  commit.
- `raildbsetup` is a `Job`, deleted and recreated on every deploy (Jobs are
  immutable). It is idempotent, and `deploy.sh` waits for it and fails the
  release if it fails.
- Rollback is a redeploy of an earlier SHA (see the
  [rollback runbook](../runbooks/rollback.md)).

## Consequences

- Reproducible, auditable deploys; `kubectl get deploy -o wide` shows the
  commit.
- A failed setup job fails the release visibly (with logs from the trap).
  Application pods roll out in parallel and keep serving the previous data,
  so migrations must be compatible with the running release.
- Old images must be retained in GHCR long enough to roll back to them.
- Schema migrations must stay backward compatible with the previous release
  for a rollback to be safe (expand / contract).
