# Deploy

## Routine release

Merging to `main` deploys automatically (`release.yml`). To deploy by hand,
for example a commit that is already built:

```bash
./deploy.sh --tag <git-sha>
```

The script pins every image to the tag, recreates the `raildbsetup` job,
applies the manifests, waits for the job and every rollout, and prints pod
state, events and logs if anything fails.

Images must exist in GHCR for that SHA; they are pushed by the `images` job of
`release.yml`.

## Reloading reference data

The setup job is idempotent and, by default, leaves loaded data alone. When a
release ships corrected KML, station aliases or timetables, replace the data:

```bash
./deploy.sh --tag <git-sha> --force-reload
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
