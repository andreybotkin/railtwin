# First-time setup

Goal: an empty K3s cluster serving RailTwin at `rthfi.com` and
`api.rthfi.com`.

## Prerequisites

- K3s with Traefik (bundled).
- The platform services RailTwin uses
  ([ADR-0011](../adr/0011-platform-data-services.md)): the CloudNativePG
  cluster `platform-postgres` and `redis-service` in namespace `platform`.
  Ask the platform team for a database `railtwin` and a user that owns it;
  PostGIS must be available in that database.
- A cert-manager `ClusterIssuer` matching the one referenced in
  `k8s/frontend/ingress.yaml` (`letsencrypt-prod`), and DNS for both hosts
  pointing at the cluster's ingress.
- Nodes labelled `tip.io/region=ger`: every RailTwin workload requires one
  (`k8s/patches/`).
- `kubectl` within one minor version of the cluster (kustomize built in); `yq` only for `--force-reload`.

## 1. Secrets

Secrets are never committed. Create them from the templates; the
`secrets.yaml` files are git-ignored.

```bash
kubectl apply -f k8s/namespace.yaml
for component in raildbsetup simulation raildatacollector; do
  cp "k8s/$component/secrets.yaml.example" "k8s/$component/secrets.yaml"
done
$EDITOR k8s/*/secrets.yaml   # the platform database user in every DATABASE_URL
```

Image pull secret for GHCR (a token with `read:packages`):

```bash
kubectl -n railway create secret docker-registry ghcr-registry-secret \
  --docker-server=ghcr.io --docker-username=<github-user> --docker-password=<token>
```

`deploy.sh` applies any local `k8s/*/secrets.yaml` and refuses to continue
while `ghcr-registry-secret`, `raildbsetup-secrets` or `simulation-secrets`
is missing.

## 2. First deploy

```bash
./deploy.sh   # the latest images that release.yml pushed to GHCR
```

The first run creates the workloads and runs the `raildbsetup` job
(migrations into the platform database and the full data load, about 5–10
minutes).
The worker publishes its first generation one tick after the job finishes.

## 3. Continuous deployment

In the GitHub repository:

| Setting | Value |
|---|---|
| Environment `production` | add required reviewers if releases should be approved |
| Secret `KUBECONFIG` | base64-encoded kubeconfig of a user allowed to manage the `railway` namespace |
| Secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | release notifications (optional) |

From then on every push to `main` runs CI, builds and scans the images, and
deploys the commit.

## 4. Verify

```bash
kubectl -n railway get pods
curl -fsS https://api.rthfi.com/ready
curl -fsS 'https://api.rthfi.com/api/v1/trains/trajectories' | head -c 300
```

Open <https://rthfi.com>: trains should appear within one publish interval
(20 s) of the worker becoming ready.
