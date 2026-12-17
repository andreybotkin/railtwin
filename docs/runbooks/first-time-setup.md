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
| Secret `KUBECONFIG` | base64-encoded kubeconfig of the `github-deployer` ServiceAccount (below); its server address is replaced by the tunnel |
| Secret `DEPLOY_SSH_KEY` | private key of the tunnel-only SSH user (below) |
| Secret `DEPLOY_SSH_KNOWN_HOSTS` | `ssh-keyscan -t ed25519` lines of every host in `DEPLOY_SSH_HOSTS` |
| Secret `DEPLOY_SSH_HOSTS` | space-separated `user@host` control-plane nodes, tried in order, e.g. `kube-tunnel@<node-1> kube-tunnel@<node-2>`; a secret, so the node addresses stay out of logs and settings |
| Secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | release notifications (optional) |

The Kubernetes API listens only on the private network, so the deploy job
opens an SSH tunnel to a control-plane node and points the kubeconfig at
`https://127.0.0.1:16443` (k3s certificates include `127.0.0.1`, so the
server address in the `KUBECONFIG` secret does not matter). The SSH user
can forward to the local API and do nothing else. On each node in
`DEPLOY_SSH_HOSTS`:

```bash
useradd --system --create-home --shell /usr/sbin/nologin kube-tunnel
install -d -m 700 -o kube-tunnel -g kube-tunnel ~kube-tunnel/.ssh
echo 'restrict,port-forwarding,permitopen="127.0.0.1:6443",command="/bin/false" ssh-ed25519 AAAA… github-deploy' \
  > ~kube-tunnel/.ssh/authorized_keys
chown kube-tunnel: ~kube-tunnel/.ssh/authorized_keys
chmod 600 ~kube-tunnel/.ssh/authorized_keys
```

Generate the key once with `ssh-keygen -t ed25519 -N '' -C github-deploy -f deploy_key`,
store `deploy_key` as `DEPLOY_SSH_KEY`, and delete the local copy. sshd must
allow TCP forwarding for the user (the Ubuntu default) and port 22 must stay
reachable from GitHub's runners.

The deploy job authenticates as ServiceAccount `github-deployer`
([`k8s/ci/github-deployer.yaml`](../../k8s/ci/github-deployer.yaml)): the
`admin` role in `railway`, Traefik middlewares, and get/patch on the
namespace itself, nothing cluster-wide. As a cluster admin, on a node:

```bash
kubectl apply -f k8s/ci/github-deployer.yaml
token="$(kubectl -n railway get secret github-deployer-token -o jsonpath='{.data.token}' | base64 -d)"
ca="$(kubectl config view --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
cat > github-deployer.kubeconfig <<EOF
apiVersion: v1
kind: Config
clusters: [{name: railtwin, cluster: {server: "https://127.0.0.1:16443", certificate-authority-data: "$ca"}}]
users: [{name: github-deployer, user: {token: "$token"}}]
contexts: [{name: railtwin, context: {cluster: railtwin, user: github-deployer, namespace: railway}}]
current-context: railtwin
EOF
base64 -w0 github-deployer.kubeconfig | gh secret set KUBECONFIG
shred -u github-deployer.kubeconfig
```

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
