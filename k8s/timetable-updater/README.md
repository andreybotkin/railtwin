# timetable-updater

A weekly CronJob that keeps the production timetables current. Every Monday
at 03:00 Asia/Bangkok it downloads every timetable from thaitrainguide.com,
merges the download into the live data, and reloads the data if anything
changed. If the reload makes things worse, it rolls the data back.

The code is [`raildbsetup/scripts/update_timetables.py`](../../raildbsetup/scripts/update_timetables.py).
The job runs in the raildbsetup image, so a timetable passes validation here
exactly when the importer would accept it.

## What one run does

1. Refuse to run while deploy.sh's `raildbsetup` Job is active. Read the
   live timetables from ConfigMap `railtwin-schedule-raw`, and the load
   report of that data from its `railtwin.io/load-report` annotation.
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
4. If nothing changed, stop. If the ConfigMap carries no load report yet
   (first run, or after `apply.sh --reseed`), run a `baseline` reload of the
   live data first to measure one.
5. Copy the live data to `railtwin-schedule-raw-previous`, publish the merge
   and run a reload: a Job `timetable-reload-update-<time>` that runs
   `python -m app all` in the raildbsetup image with the ConfigMap mounted
   at `/schedule-live`, exactly like deploy.sh's Job. raildbsetup prints a
   `setup_report` log line; the updater reads it from the pod log.
6. Compare the report with the baseline:
   - **Regression or failure:** put the previous data (and its report) back
     and run a `rollback` reload. A regression is any of: the load failed, a
     train not loaded, or more validation errors, unresolved stations,
     failed trains, invalid or degraded plans than before. A reload whose
     log has no report counts as a failure.
   - **Success:** store the new report on the ConfigMap.

Simulation is never restarted. raildbsetup bumps the reference-data
generation in Redis after each load, and the workers rebuild from it.

### Where raildbsetup reads timetables

`SCHEDULE_LIVE_DIR` (set to `/schedule-live` in
[`k8s/raildbsetup/job.yaml`](../raildbsetup/job.yaml)) points at the mounted
ConfigMap. When that directory holds `*.json` files they are the timetables;
otherwise raildbsetup falls back to the copy bundled in the image
(`schedule/raw`). The ConfigMap is therefore authoritative once it exists:
deploy.sh only creates it, from the repository, when it is missing, and a
deploy reloads the data the updater last published.

Reload Jobs carry `app.kubernetes.io/name=raildbsetup` (so the
`database-clients` NetworkPolicy lets them reach PostGIS and Redis),
`app.kubernetes.io/managed-by=timetable-updater`, the `tip.io/region=ger`
node affinity, `backoffLimit: 0`, and are deleted 7 days after they finish.

## Monitoring (Loki / Grafana)

Every stdout line is one JSON object with `level` and `event`. Failures
are logged at `level=error`, and the Job ends as failed.

| Event | Level | Meaning |
|---|---|---|
| `timetable_update_started` / `timetable_merge_complete` / `timetable_configmap_updated` | info | progress |
| `timetable_reload_started` / `timetable_reload_finished` | info | a reload Job (`purpose` = `baseline`, `update` or `rollback`) and its outcome |
| `timetable_baseline_measured` | info | the live data had no stored report; one was measured |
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

With a kubectl context for the cluster:

```bash
k8s/timetable-updater/apply.sh            # script ConfigMap, RBAC, policy, CronJob
k8s/timetable-updater/apply.sh --run-now  # and start one run now
k8s/timetable-updater/apply.sh --reseed   # replace the live timetables with the repository copy
kubectl -n railway logs -f job/<job-name>
```

`apply.sh` creates `railtwin-schedule-raw` from `raildbsetup/schedule/raw`
when it is missing, and never overwrites it otherwise. `--reseed` copies the
live ConfigMap to `-previous` and then replaces it with the repository copy,
dropping the stored report, so the next run measures a new baseline. Use it
when the repository gained trains or stations the live data lacks, then run
a deploy or `--run-now` to load it.

Run `apply.sh` again after every change to the script. The script is
mounted from ConfigMap `timetable-updater-script`.

The updater's ServiceAccount may get and update the two timetable
ConfigMaps, create and get Jobs, list pods and read pod logs in `railway`.
Its NetworkPolicy allows the Kubernetes API (6443) and HTTPS to the
internet.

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
```

Then load it by rerunning deploy.sh: its `raildbsetup` Job reads the
ConfigMap. The `jq` step drops the stored report, so the next updater run
measures a new baseline before it publishes anything.
