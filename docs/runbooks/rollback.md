# Rollback

Every release is an immutable image set tagged with its commit SHA, so a
rollback is a deploy of the previous SHA.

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

## Kubernetes-native alternative

For a single misbehaving Deployment, `kubectl -n railway rollout undo
deployment/<name>` returns to its previous ReplicaSet immediately. Follow it
with a proper `deploy.sh` of the previous SHA so the manifests and the
cluster agree again.
