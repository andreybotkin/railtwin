"""Create or update the Grafana alert rules for the timetable updater.

Idempotent: replaces folder RAILTWIN / group railtwin-timetables as a whole.
Run on a host with kubectl access to the cluster, with Grafana port-forwarded:

    kubectl -n platform port-forward svc/grafana 31998:80 &
    python3 k8s/timetable-updater/grafana_alert_rules.py [--receiver "<contact point>"]

Without --receiver the rules follow Grafana's default notification policy.
Admin credentials come from Secret platform/grafana-admin; the Loki datasource
UID is looked up by name.
"""

import argparse
import base64
import json
import subprocess
import urllib.error
import urllib.request

def secret(key):
    out = subprocess.run(["kubectl", "-n", "platform", "get", "secret", "grafana-admin",
                          "-o", f"jsonpath={{.data.{key}}}"], capture_output=True, text=True, check=True).stdout
    return base64.b64decode(out).decode()

AUTH = "Basic " + base64.b64encode(f"{secret('admin-user')}:{secret('admin-password')}".encode()).decode()
BASE = "http://127.0.0.1:31998"
SEL = '{namespace="railway", container="timetable-updater"}'

def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": AUTH, "Content-Type": "application/json", "X-Disable-Provenance": "true"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:800]

def data(expr, op, threshold):
    return [
        {"refId": "A", "queryType": "instant", "relativeTimeRange": {"from": 600, "to": 0}, "datasourceUid": LOKI,
         "model": {"editorMode": "code", "expr": expr, "queryType": "instant", "instant": True, "refId": "A"}},
        {"refId": "B", "queryType": "", "relativeTimeRange": {"from": 0, "to": 0}, "datasourceUid": "__expr__",
         "model": {"type": "reduce", "expression": "A", "reducer": "last", "refId": "B"}},
        {"refId": "C", "queryType": "", "relativeTimeRange": {"from": 0, "to": 0}, "datasourceUid": "__expr__",
         "model": {"type": "threshold", "expression": "B", "refId": "C",
                   "conditions": [{"evaluator": {"type": op, "params": [threshold]}}]}},
    ]

parser = argparse.ArgumentParser(description="RailTwin timetable alert rules")
parser.add_argument("--receiver", help="contact point for these rules")
args = parser.parse_args()

_, sources = call("GET", "/api/datasources")
LOKI = next(d["uid"] for d in sources if d["type"] == "loki" and d["name"] == "Loki")

status, folders = call("GET", "/api/folders")
folder = next((f for f in folders if f["title"] == "RAILTWIN"), None)
if folder is None:
    status, folder = call("POST", "/api/folders", {"title": "RAILTWIN", "uid": "railtwin"})
    print("folder", status)
fuid = folder["uid"]

rules = [
    {
        "uid": "railtwin-timetable-update-error",
        "title": "RailTwin: сбой обновления расписания",
        "condition": "C",
        "data": data(f'sum by (event) (count_over_time({SEL} | json | level="error" [1h])) or vector(0)', "gt", 0),
        "noDataState": "OK", "execErrState": "KeepLast", "for": "0s",
        "labels": {"project": "railtwin", "component": "timetable-updater", "severity": "critical"},
        "annotations": {
            "summary": "Обновление расписания RailTwin: {{ $labels.event }}",
            "description": (
                "CronJob railway/timetable-updater записал ошибку ({{ $labels.event }}). "
                "timetable_update_failed: ничего не опубликовано; timetable_update_rolled_back: новые данные откатены; "
                "timetable_update_rollback_failed: откат не удался, нужен человек. "
                f'Логи: {SEL} | json | level="error". Runbook: k8s/timetable-updater/README.md'
            ),
        },
    },
    {
        "uid": "railtwin-timetable-update-stale",
        "title": "RailTwin: расписание не обновлялось 8 дней",
        "condition": "C",
        "data": data(f'sum(count_over_time({SEL} |~ `"event": "timetable_update_(succeeded|no_changes)"` [8d])) or vector(0)', "lt", 1),
        "noDataState": "Alerting", "execErrState": "KeepLast", "for": "0s",
        "labels": {"project": "railtwin", "component": "timetable-updater", "severity": "warning"},
        "annotations": {
            "summary": "RailTwin: еженедельное обновление расписания не завершалось успешно 8 дней",
            "description": (
                "Нет событий timetable_update_succeeded / timetable_update_no_changes за 8 дней. "
                "Проверьте: kubectl -n railway get cronjob,jobs,pods -l app.kubernetes.io/name=timetable-updater "
                "и события Kubernetes в Loki. Runbook: k8s/timetable-updater/README.md"
            ),
        },
    },
]
if args.receiver:
    for rule in rules:
        rule["notification_settings"] = {"receiver": args.receiver}
group = {"title": "railtwin-timetables", "folderUid": fuid, "interval": 300, "rules": rules}
status, body = call("PUT", f"/api/v1/provisioning/folder/{fuid}/rule-groups/railtwin-timetables", group)
print("group", status, body if status >= 300 else "")
status, got = call("GET", f"/api/v1/provisioning/folder/{fuid}/rule-groups/railtwin-timetables")
print([ (r["title"], r.get("notification_settings")) for r in got.get("rules", [])] if isinstance(got, dict) else got)
