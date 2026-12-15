# Deploy

## Routine release

Merging to `main` deploys automatically (`release.yml`). Images are built
only in GitHub Actions and pushed to GHCR as
`ghcr.io/<owner>/railtwin/<component>`, tagged with the commit SHA and
`latest`. The cluster runs `latest` with `imagePullPolicy: Always`. To deploy
by hand:

```bash
./deploy.sh                 # the newest images in GHCR
./deploy.sh --tag <git-sha> # one specific build (see rollback.md)
```

The script recreates the `raildbsetup` job, applies the manifests, waits for
the job (migrations come first), restarts the application Deployments so they
pull the new `latest` images, waits for every rollout, and prints pod state,
events and logs if anything fails.

## Reloading reference data

The setup job is idempotent and, by default, leaves loaded data alone. When a
release ships corrected KML, station aliases or timetables, replace the data:

```bash
./deploy.sh --force-reload
```

or, from GitHub, run the *Release* workflow manually with `force_reload`
checked.

The job publishes a new reference-data generation when it finishes; workers
rebuild their snapshot on the next tick. No restart is needed.

## Checks after a deploy

```bash
kubectl -n railway logs job/raildbsetup --tail=40       # issue summary at the end
kubectl -n railway logs deploy/simulation-worker --tail=5 | grep tick_completed
curl -fsS https://api.rthfi.com/ready
```

A healthy worker logs a `tick_completed` event with `"published": true`
every 20 s and a `duration_ms` well below 20 000.
