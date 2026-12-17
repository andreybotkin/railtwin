#!/usr/bin/env bash
# Deploy RailTwin to the Kubernetes cluster of the current kubectl context.
#
#   ./deploy.sh                      # deploy the newest images from GHCR (CI does this)
#   ./deploy.sh --force-reload       # also reload all reference data
#   ./deploy.sh --tag <commit>       # pin one earlier release (emergency rollback)
#
# release.yml pushes every image as ghcr.io/andreybotkin/railtwin/<component>
# under the full commit SHA, and moves "latest" once all five are pushed.
# --tag takes a full SHA, or any commit name git can resolve here (a short
# SHA, a tag). The preferred rollback is the Release workflow's `rollback_to`
# input, which also moves "latest" (docs/runbooks/rollback.md). Steps:
#   1. check prerequisites (namespace, pre-provisioned secrets) and seed the
#      live timetables (ConfigMap railtwin-schedule-raw) if they are missing;
#   2. remove objects that earlier versions created and this one replaces;
#   3. render k8s/ with kustomize (tag "latest", or every image pinned to --tag);
#   4. replace the raildbsetup Job (Jobs are immutable) and apply everything;
#   5. wait for the Job (migrations + reference data);
#   6. with "latest", restart the application Deployments so they pull the new
#      images (imagePullPolicy: Always); a pinned tag rolls out by itself;
#   7. wait for every rollout.
# On failure the script prints pod state, events and recent logs.

set -Eeuo pipefail

readonly NAMESPACE="railway"
readonly REGISTRY="${REGISTRY:-ghcr.io/andreybotkin/railtwin}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT
readonly REQUIRED_SECRETS=(ghcr-registry-secret raildbsetup-secrets simulation-secrets)
# PostgreSQL and Redis belong to the platform namespace; nothing here
# deploys or restarts them.
readonly DEPLOYMENTS=(simulation-worker simulation-api gateway raildatacollector frontend)
# Objects of the 1.x layout that 2.x replaced (safe to delete repeatedly).
readonly LEGACY_OBJECTS=(
  deployment/simulation hpa/simulation-hpa
  deployment/raildbsetup service/raildbsetup-service
  pdb/postgres-pdb pdb/redis-pdb networkpolicy/railway-network-policy
  networkpolicy/railway-egress-platform-postgres
)

tag="latest"
force_reload=false

usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; }
log() { printf '\n==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag) tag="${2:?--tag needs a value}"; shift 2 ;;
    --force-reload) force_reload=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown argument: $1" ;;
  esac
done

# Images are tagged with the full SHA only, so expand short names with git
# and refuse anything else: a missing tag would leave the setup Job in
# ImagePullBackOff.
if [[ "$tag" != "latest" && ! "$tag" =~ ^[0-9a-f]{40}$ ]]; then
  resolved="$(git -C "$ROOT" rev-parse --verify --quiet "$tag^{commit}" 2>/dev/null)" \
    || die "--tag must be \"latest\", a full commit SHA, or a commit git can resolve here: $tag"
  tag="$resolved"
fi
readonly tag

kube() { kubectl --namespace "$NAMESPACE" "$@"; }

diagnose() {
  log "Deployment failed; cluster state follows"
  kube get pods -o wide || true
  kube get events --sort-by=.lastTimestamp | tail -40 || true
  kube logs job/raildbsetup --tail=100 2>/dev/null || true
  for deployment in "${DEPLOYMENTS[@]}"; do
    kube logs "deployment/$deployment" --tail=30 --all-containers 2>/dev/null \
      | sed "s/^/[$deployment] /" || true
  done
}
trap 'diagnose' ERR

wait_for_job() {
  local job="$1" timeout_seconds="$2" waited=0
  while (( waited < timeout_seconds )); do
    if [[ "$(kube get "job/$job" -o jsonpath='{.status.succeeded}')" == "1" ]]; then
      return 0
    fi
    if [[ "$(kube get "job/$job" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}')" == "True" ]]; then
      printf 'error: job/%s failed\n' "$job" >&2
      return 1
    fi
    # An image that cannot be pulled never fails the Job; stop waiting.
    local reasons
    reasons="$(kube get pods --selector "job-name=$job" \
      -o jsonpath='{.items[*].status.containerStatuses[*].state.waiting.reason}' || true)"
    if [[ "$reasons" =~ ErrImagePull|ImagePullBackOff|InvalidImageName ]]; then
      printf 'error: job/%s cannot pull its image (tag %s)\n' "$job" "$tag" >&2
      return 1
    fi
    sleep 10
    waited=$((waited + 10))
  done
  printf 'error: job/%s did not finish within %ss\n' "$job" "$timeout_seconds" >&2
  return 1
}

command -v kubectl >/dev/null || die "kubectl is required"
if $force_reload; then command -v yq >/dev/null || die "--force-reload needs yq (mikefarah/yq)"; fi

log "Namespace and secrets"
kubectl apply -f "$ROOT/k8s/namespace.yaml"
for manifest in "$ROOT"/k8s/*/secrets.yaml; do
  [[ -f "$manifest" ]] && kubectl apply -f "$manifest"
done
for secret in "${REQUIRED_SECRETS[@]}"; do
  kube get "secret/$secret" >/dev/null 2>&1 \
    || die "secret $NAMESPACE/$secret is missing (see k8s/*/secrets.yaml.example)"
done

# The setup Job loads the timetables from this ConfigMap, which the weekly
# timetable-updater owns (k8s/timetable-updater/). Seed it on a first deploy;
# never overwrite it here, or a deploy would undo the latest update.
if ! kube get configmap/railtwin-schedule-raw >/dev/null 2>&1; then
  log "Seeding ConfigMap railtwin-schedule-raw from the repository"
  kube create configmap railtwin-schedule-raw \
    --from-file="$ROOT/raildbsetup/schedule/raw"
fi

log "Removing objects replaced by this release"
kube delete --ignore-not-found "${LEGACY_OBJECTS[@]}"

log "Rendering manifests for tag $tag"
rendered="$(mktemp)"
trap 'rm -f "$rendered"' EXIT
kubectl kustomize "$ROOT/k8s" | sed -E "s#(image: ${REGISTRY}/[a-z-]+):latest#\1:${tag}#" > "$rendered"
if $force_reload; then
  yq -i '(select(.kind == "Job" and .metadata.name == "raildbsetup")
          | .spec.template.spec.containers[0].args) = ["all", "--force"]' "$rendered"
fi

log "Applying"
kube delete job/raildbsetup --ignore-not-found --wait=true
kubectl apply -f "$rendered"

log "Waiting for migrations and reference data (job/raildbsetup)"
wait_for_job raildbsetup 3600

if [[ "$tag" == "latest" ]]; then
  log "Restarting the application on the new images (after migrations)"
  for deployment in "${DEPLOYMENTS[@]}"; do
    kube rollout restart "deployment/$deployment"
  done
fi

log "Waiting for rollouts"
for deployment in "${DEPLOYMENTS[@]}"; do
  kube rollout status "deployment/$deployment" --timeout=10m
done

log "Deployed $tag"
kube get pods -o wide
