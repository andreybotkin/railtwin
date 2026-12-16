# Runbooks

Operational procedures for the production cluster (K3s, namespace
`railway`). Every procedure assumes `kubectl` points at the cluster and the
working directory is the repository root.

| Runbook | When |
|---|---|
| [First-time setup](first-time-setup.md) | new cluster, or rebuilding one from scratch |
| [Deploy](deploy.md) | routine releases, reloading reference data |
| [Rollback](rollback.md) | a release misbehaves |
| [Recover the database](recover-database.md) | lost or corrupted database |
| [Troubleshooting](troubleshooting.md) | trains not moving, stale delays, failing job |

Quick status:

```bash
kubectl -n railway get pods,jobs -o wide
kubectl -n railway get deploy -o custom-columns=NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image
```
