# Rollback

The cluster runs the `latest` images. GHCR also keeps every release under
its full commit SHA, so a rollback points `latest` back at an earlier SHA,
without a rebuild. The next release from `main` moves `latest` forward
again, so fix forward on `main` before you merge again.

1. Find the release to return to (the full SHA):

   ```bash
   gh run list --workflow release.yml --status success --limit 5 \
     --json headSha,displayTitle,createdAt
   ```

2. Run the *Release* workflow by hand with `rollback_to` set to that SHA:

   ```bash
   gh workflow run release.yml -f rollback_to=<full-sha>
   ```

   It skips CI and the builds, checks that all five images exist for that
   SHA, moves every `latest` tag to it and runs `deploy.sh`. Everything that
   pulls `latest` afterwards gets the restored release, including the weekly
   timetable updater (`raildbsetup:latest`).

3. Verify as in [Deploy](deploy.md#checks-after-a-deploy).

### When GitHub Actions is unavailable

Pin the Deployments directly from a machine with cluster access:

```bash
./deploy.sh --tag <sha>    # a full SHA, or a short one git can resolve
```

This leaves `latest` on the bad release. A plain `./deploy.sh`, a re-run of
the deploy job or the timetable updater would pull it again, so run the
workflow rollback above as soon as Actions is back.

## Database migrations

`deploy.sh` never downgrades the schema. Migrations are written to be
backward compatible with the previous release (add columns and tables first,
remove them one release later), so the older code runs against the newer
schema.

If a migration itself is the problem and has to be reverted:

```bash
kubectl -n railway run raildbsetup-downgrade --rm -it --restart=Never \
  --image=ghcr.io/andreybotkin/railtwin/raildbsetup:<current-sha> \
  --overrides='{"spec":{"imagePullSecrets":[{"name":"ghcr-registry-secret"}]}}' \
  --env="DATABASE_URL=$(kubectl -n railway get secret raildbsetup-secrets -o jsonpath='{.data.DATABASE_URL}' | base64 -d)" \
  -- alembic downgrade -1
```

The data itself can always be rebuilt ([recover the database](recover-database.md)); for anything else, make sure the platform has a recent backup first.

## Why not `kubectl rollout undo`

After a `latest` deploy the previous ReplicaSet names the same `:latest` tag,
so `rollout undo` would pull the same image again. Use the workflow rollback.
