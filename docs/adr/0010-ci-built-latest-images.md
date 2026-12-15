# 0010. Build images only in CI, deploy `:latest` from GHCR, keep CI lean

- Status: Accepted
- Date: 2026-12
- Supersedes: [0007](0007-immutable-image-deploys.md) (the deploy tag only;
  setup still runs as a Job)

## Context

[ADR-0007](0007-immutable-image-deploys.md) pinned every deploy to a commit
SHA. In practice the cluster is always meant to run the newest build of
`main`, and GHCR already keeps every SHA-tagged build. Pinning added a
render step and a manifest diff to every release without changing what ran.

The repository is public and serves as a reference project. Its GitHub
Actions minutes are a budget: every pull request used to run eight jobs,
including a PostGIS integration job, five image builds that were thrown away,
and three CodeQL analyses.

## Decision

- **Images are built only in GitHub Actions** (`release.yml`, on `main`),
  scanned with Trivy and pushed to `ghcr.io/<owner>/railtwin/<component>`
  with two tags: the commit SHA and `latest`. Nobody builds production images
  on a workstation or in the cluster.
- **The cluster runs `latest`.** Application containers use
  `imagePullPolicy: Always`. `deploy.sh` applies the manifests, waits for the
  `raildbsetup` Job (migrations first), then restarts the application
  Deployments so they pull the new images.
- **SHA tags are the rollback path.** `deploy.sh --tag <sha>` pins every
  image to an earlier build; the next release returns the cluster to
  `latest`.
- **CI runs only the gate that protects `main`**, in two jobs (billing rounds
  each job up to a minute): lint, types, architecture contracts, unit tests
  with coverage gates, manifest/script/workflow checks, and the frontend
  checks. Every step is a `make` target.
- **Slower checks run locally before a pull request** (`make check-all`): the
  PostGIS integration suites with their own coverage gates, and the frontend
  production build. CodeQL runs on `main` and weekly, not on every pull
  request. Documentation-only changes run neither CI nor a release.
  Dependabot opens monthly, grouped updates.

## Consequences

- What runs is "the newest successful release". The exact commit is in the
  image's `org.opencontainers.image.revision` label and in the release run.
  `kubectl get deploy -o wide` no longer shows it.
- A pod rescheduled between releases pulls the same `latest` digest. Only a
  new release moves `latest`, and releases are serialised (`concurrency:
  release`).
- `kubectl rollout undo` cannot roll back a `latest` deploy, because the
  previous ReplicaSet names the same tag. Use `deploy.sh --tag <sha>`.
- Integration regressions are caught locally, not by CI. CONTRIBUTING.md
  makes `make check-all` part of the workflow, and `release.yml` still gates
  images on the CI job.
- Schema migrations must still stay backward compatible with the previous
  release (expand / contract), as before.
