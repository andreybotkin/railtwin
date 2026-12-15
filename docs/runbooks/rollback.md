# Rollback

The cluster runs the `latest` images, and GHCR also keeps every release
under its commit SHA. A rollback pins every image to the previous SHA. The
next release returns the cluster to `latest`, so fix forward on `main`
before you merge again.

1. Find the previous release:

   ```bash
   gh run list --workflow release.yml --status success --limit 5 \
     --json headSha,displayTitle,createdAt
   ```

   or `git log --first-parent main`.

2. Deploy it:

   ```bash
   ./deploy.sh --tag <previous-sha>
   ```

3. Verify as in [Deploy](deploy.md#checks-after-a-deploy).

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

Take a backup first ([restore runbook](restore-backup.md#take-a-backup-now)).

## Why not `kubectl rollout undo`

After a `latest` deploy the previous ReplicaSet names the same `:latest` tag,
so `rollout undo` would pull the same image again. Use `deploy.sh --tag`.
