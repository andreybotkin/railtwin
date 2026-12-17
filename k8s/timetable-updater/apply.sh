#!/usr/bin/env bash
# Install or update the weekly timetable updater in the current kubectl context.
#   k8s/timetable-updater/apply.sh             # install / update
#   k8s/timetable-updater/apply.sh --reseed    # and replace the live timetables
#                                              # with the repository's copy
#   k8s/timetable-updater/apply.sh --run-now   # and start one run now
# --reseed keeps the current timetables in railtwin-schedule-raw-previous and
# drops the stored load report, so the next run measures a new baseline. The
# data goes live with the next deploy or updater run.
set -Eeuo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="${here}/../.."
script="${root}/raildbsetup/scripts/update_timetables.py"
raw="${root}/raildbsetup/schedule/raw"
ns=railway
reseed=false
run_now=false
for arg in "$@"; do
  case "$arg" in
    --reseed) reseed=true ;;
    --run-now) run_now=true ;;
    *) echo "usage: $0 [--reseed] [--run-now]" >&2; exit 2 ;;
  esac
done

kubectl -n "$ns" create configmap timetable-updater-script \
  --from-file=update_timetables.py="$script" --dry-run=client -o yaml \
  | kubectl apply -f -
kubectl apply -f "$here/rbac.yaml" -f "$here/networkpolicy.yaml" -f "$here/cronjob.yaml"

# `create | replace`, not `apply`: the timetables exceed the size of the
# last-applied annotation that `apply` would add.
live_cm() {
  kubectl -n "$ns" create configmap railtwin-schedule-raw --from-file="$raw" \
    --dry-run=client -o yaml
}
if ! kubectl -n "$ns" get configmap railtwin-schedule-raw >/dev/null 2>&1; then
  echo "creating ConfigMap railtwin-schedule-raw from $raw"
  live_cm | kubectl create -f -
elif $reseed; then
  echo "saving the live timetables to railtwin-schedule-raw-previous"
  kubectl -n "$ns" get configmap railtwin-schedule-raw -o json \
    | jq '{apiVersion, kind, data, metadata: {name: "railtwin-schedule-raw-previous",
           namespace: .metadata.namespace, labels: .metadata.labels}}' \
    | kubectl replace -f -
  echo "replacing railtwin-schedule-raw with $raw"
  live_cm | kubectl replace -f -
fi

if $run_now; then
  job="timetable-updater-manual-$(date +%s)"
  kubectl -n "$ns" create job "$job" --from=cronjob/timetable-updater
  echo "started job/$job; follow with: kubectl -n $ns logs -f job/$job"
fi
