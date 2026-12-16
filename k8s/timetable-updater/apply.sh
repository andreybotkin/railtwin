#!/usr/bin/env bash
# Install or update the weekly timetable updater in the current kubectl context.
#   k8s/timetable-updater/apply.sh             # install / update
#   k8s/timetable-updater/apply.sh --run-now   # and start one run immediately
set -Eeuo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
script="${here}/../../raildbsetup/scripts/update_timetables.py"
ns=railway

kubectl -n "$ns" get configmap railtwin-schedule-raw >/dev/null \
  || { echo "error: ConfigMap $ns/railtwin-schedule-raw is missing (see README.md)" >&2; exit 1; }

kubectl -n "$ns" create configmap timetable-updater-script \
  --from-file=update_timetables.py="$script" --dry-run=client -o yaml \
  | kubectl apply -f -
kubectl apply -f "$here/rbac.yaml" -f "$here/networkpolicy.yaml" -f "$here/cronjob.yaml"

if [[ "${1:-}" == "--run-now" ]]; then
  job="timetable-updater-manual-$(date +%s)"
  kubectl -n "$ns" create job "$job" --from=cronjob/timetable-updater
  echo "started job/$job; follow with: kubectl -n $ns logs -f job/$job"
fi
