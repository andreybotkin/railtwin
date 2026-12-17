# timetable-updater

A weekly CronJob that keeps the production timetables current. Every Monday
at 03:00 Asia/Bangkok it downloads every timetable from thaitrainguide.com,
merges the download into the live data, and reloads the data if anything
changed. If the reload makes things worse, it rolls the data back.

> **Suspended.** The CronJob ships with `suspend: true` until it is ported
> to the 2.x layout described below.
>
> **Layout.** This CronJob drives the 1.x production layout: a long-running
> `deployment/raildbsetup` that reloads on start, and a single
> `deployment/simulation`. That layout still runs in production. It is
> applied with [`apply.sh`](apply.sh), not with `k8s/kustomization.yaml`, and
> `deploy.sh` does not touch it. Rolling out the 2.x layout (the
> `raildbsetup` Job, simulation API and worker) means porting steps 6 and 7
> to recreating the Job; workers then pick up the new reference-data
> generation without a restart.

The code is [`raildbsetup/scripts/update_timetables.py`](../../raildbsetup/scripts/update_timetables.py).
The job runs in the raildbsetup image, so a timetable passes validation here
exactly when the importer would accept it.

## What one run does

1. Read the live timetables from ConfigMap `railtwin-schedule-raw`. Read the
   last load report from `raildbsetup` at `GET /api/v1/setup/status`.
2. Download from thaitrainguide.com every train that the line pages
   (`northern.html`, … linked from the index) list, every train already live,
   and the old fixed number ranges as a fallback. Times annotated with a
   revision date (`08:05 (13-08-2025)`) are reduced to the time. Stop without
   changing anything if:
   - upstream returns fewer than 90 % of the live trains;
   - more than 10 % of the requests fail;
   - more than 10 trains disappear.
3. Merge the download into the live data:
   - Times and new stops come from upstream.
   - **Station names stay ours.** The repository disambiguates names that
     upstream publishes ambiguously, for example `Tha Chang South` and
     `Tha Chang Northeast`, or `Khlong Sai (Surat Thani)`. A new train or a
     new stop takes the curated name that upstream's name maps to on the
     same line.
   - If a train's new timetable fails validation (upstream sometimes
     publishes times that run backwards), the train keeps its previous
     version and the run logs a warning.
   - A train is removed only when upstream answers 404 for it.
4. If nothing changed, stop.
5. Copy the live data to `railtwin-schedule-raw-previous` and publish the
   merge.
6. Restart `raildbsetup`, which reloads schedules and movement plans on
   start. Then compare its report with the report from before the update.
7. Check the report:
   - **Regression or failure:** put the previous data back and restart
     `raildbsetup` again. Simulation is not touched. A regression is any of:
     a train not loaded, a validation error, an unresolved station, or more
     invalid or degraded plans than before.
   - **Success:** restart `simulation`, which copies reference data to
     Redis only on start.

This flow targets the current production layout, where `raildbsetup` and
`simulation` run as Deployments and the raildbsetup pod mounts
`railtwin-schedule-raw` over `/app/schedule/raw`. The repository's 2.x layout
(`k8s/raildbsetup/job.yaml`) mounts no ConfigMap. When production moves to
2.x, the reload step has to change, and the job must mount the ConfigMap.

## Monitoring (Loki / Grafana)

Every stdout line is one JSON object with `level` and `event`. Failures
are logged at `level=error`, and the Job ends as failed.

| Event | Level | Meaning |
|---|---|---|
| `timetable_update_succeeded` | info | new data published and loaded |
| `timetable_update_no_changes` | info | upstream had nothing new |
| `timetable_fetch_complete` | info | counts: `indexed` (listed on the line pages), `found`, `errors`, `missing_pages` |
| `timetable_index_unavailable` | warning | the line pages listed no trains; only known trains and the fixed ranges were fetched |
| `timetable_upstream_invalid_kept_previous` | warning | upstream timetable invalid, previous version kept |
| `timetable_upstream_invalid_new_skipped` / `timetable_removed_upstream` / `timetable_upstream_unreachable_kept_previous` | warning | see the event name |
| `timetable_update_failed` | error | run aborted, nothing published (or an unexpected error) |
| `timetable_update_regression` | error | new data made the load worse; rollback follows |
| `timetable_update_rolled_back` | error | previous data restored |
| `timetable_update_rollback_failed` | error | **restore failed, needs a human** |

All errors:

```logql
{namespace="railway", container="timetable-updater"} | json | level="error"
```

Alert when no run finished cleanly for eight days. This also catches a job
that never started, for example because of an image pull failure:

```logql
absent_over_time({namespace="railway", container="timetable-updater"}
  |~ `"event": "timetable_update_(succeeded|no_changes)"` [8d])
```

Kubernetes events, such as a failed Job or a pull error, also reach Loki
through Alloy's `kubernetes_events` source.

Grafana alert rules for both queries live in folder `RAILTWIN`, group
`railtwin-timetables`, evaluated every 5 minutes:

| Rule | Fires when | Severity |
|---|---|---|
| RailTwin: timetable update failed | any `level=error` line in the last hour; label `event` says which | critical |
| RailTwin: timetable not updated for 8 days | no `succeeded` / `no_changes` event for 8 days (Loki keeps 14) | warning |

They are created by [`grafana_alert_rules.py`](grafana_alert_rules.py), which
is idempotent. Pass `--receiver "<contact point>"` to route the rules to a
contact point; without it they follow the default notification policy.

## Install / update

The live ConfigMap must already exist and be mounted into raildbsetup:

```bash
kubectl -n railway create configmap railtwin-schedule-raw \
  --from-file=raildbsetup/schedule/raw
# + volume `schedule-raw` (configMap railtwin-schedule-raw) mounted read-only
#   at /app/schedule/raw in deployment/raildbsetup
```

Then, with a kubectl context for the cluster:

```bash
k8s/timetable-updater/apply.sh            # script ConfigMap, RBAC, policy, CronJob
k8s/timetable-updater/apply.sh --run-now  # and start one run now
kubectl -n railway logs -f job/<job-name>
```

Run `apply.sh` again after every change to the script. The script is
mounted from ConfigMap `timetable-updater-script`.

## Running it by hand

Merge against a directory, with no cluster involved:

```bash
cd raildbsetup
uv run python scripts/update_timetables.py --local-dir schedule/raw --output-dir /tmp/merged
```

This is also how to refresh the repository's copy:
`--output-dir schedule/raw` writes the merge back in place.

## Manual rollback

```bash
kubectl -n railway get configmap railtwin-schedule-raw-previous -o json \
  | jq '.metadata = {name: "railtwin-schedule-raw"}' \
  | kubectl -n railway replace -f -
kubectl -n railway rollout restart deployment/raildbsetup
# after the reload finishes:
kubectl -n railway rollout restart deployment/simulation
```
