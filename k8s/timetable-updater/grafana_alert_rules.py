"""Create or update the Grafana alert rules for the timetable updater.

Idempotent: replaces folder RAILTWIN / group railtwin-timetables as a whole.
Run on a host with kubectl access to the cluster, with Grafana port-forwarded:

    kubectl -n platform port-forward svc/grafana 31998:80 &
    python3 k8s/timetable-updater/grafana_alert_rules.py [--receiver "<contact point>"]

Without --receiver the rules follow Grafana's default notification policy.
Admin credentials come from Secret platform/grafana-admin; the Loki datasource
UID is looked up by name. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import urllib.error
import urllib.request
from typing import Any

GRAFANA_URL = "http://127.0.0.1:31998"
FOLDER_TITLE = "RAILTWIN"
FOLDER_UID = "railtwin"
GROUP = "railtwin-timetables"
RUNBOOK = "k8s/timetable-updater/README.md"
SELECTOR = '{namespace="railway", container="timetable-updater"}'
LABELS = {"project": "railtwin", "component": "timetable-updater"}


def read_secret(key: str) -> str:
    """One key of Secret platform/grafana-admin, decoded."""
    encoded = subprocess.run(
        [
            "kubectl",
            "-n",
            "platform",
            "get",
            "secret",
            "grafana-admin",
            "-o",
            f"jsonpath={{.data.{key}}}",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return base64.b64decode(encoded).decode()


class Grafana:
    """A minimal client for the Grafana HTTP API."""

    def __init__(self, base_url: str, user: str, password: str) -> None:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self._base_url = base_url
        self._headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            # Keep the rules editable in the UI.
            "X-Disable-Provenance": "true",
        }

    def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(  # noqa: S310 - fixed local URL
            self._base_url + path, method=method, data=data, headers=self._headers
        )
        try:
            with urllib.request.urlopen(request) as response:  # noqa: S310
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()[:800]


def query(loki_uid: str, expr: str, operator: str, threshold: float) -> list[dict]:
    """A Loki instant query, reduced to its last value, compared to a threshold."""
    return [
        {
            "refId": "A",
            "queryType": "instant",
            "relativeTimeRange": {"from": 600, "to": 0},
            "datasourceUid": loki_uid,
            "model": {
                "editorMode": "code",
                "expr": expr,
                "queryType": "instant",
                "instant": True,
                "refId": "A",
            },
        },
        {
            "refId": "B",
            "queryType": "",
            "relativeTimeRange": {"from": 0, "to": 0},
            "datasourceUid": "__expr__",
            "model": {
                "type": "reduce",
                "expression": "A",
                "reducer": "last",
                "refId": "B",
            },
        },
        {
            "refId": "C",
            "queryType": "",
            "relativeTimeRange": {"from": 0, "to": 0},
            "datasourceUid": "__expr__",
            "model": {
                "type": "threshold",
                "expression": "B",
                "refId": "C",
                "conditions": [
                    {"evaluator": {"type": operator, "params": [threshold]}}
                ],
            },
        },
    ]


def build_rules(loki_uid: str) -> list[dict]:
    errors = (
        f'sum by (event) (count_over_time({SELECTOR} | json | level="error" [1h]))'
        " or vector(0)"
    )
    successes = (
        f"sum(count_over_time({SELECTOR}"
        ' |~ `"event": "timetable_update_(succeeded|no_changes)"` [8d]))'
        " or vector(0)"
    )
    return [
        {
            "uid": "railtwin-timetable-update-error",
            "title": "RailTwin: timetable update failed",
            "condition": "C",
            "data": query(loki_uid, errors, "gt", 0),
            "noDataState": "OK",
            "execErrState": "KeepLast",
            "for": "0s",
            "labels": {**LABELS, "severity": "critical"},
            "annotations": {
                "summary": "RailTwin timetable update: {{ $labels.event }}",
                "description": (
                    "CronJob railway/timetable-updater logged an error "
                    "({{ $labels.event }}). timetable_update_failed: nothing was "
                    "published; timetable_update_rolled_back: the new data was "
                    "rolled back; timetable_update_rollback_failed: the rollback "
                    "failed and a person must step in. "
                    f'Logs: {SELECTOR} | json | level="error". Runbook: {RUNBOOK}'
                ),
            },
        },
        {
            "uid": "railtwin-timetable-update-stale",
            "title": "RailTwin: timetable not updated for 8 days",
            "condition": "C",
            "data": query(loki_uid, successes, "lt", 1),
            "noDataState": "Alerting",
            "execErrState": "KeepLast",
            "for": "0s",
            "labels": {**LABELS, "severity": "warning"},
            "annotations": {
                "summary": (
                    "RailTwin: the weekly timetable update has not succeeded for 8 days"
                ),
                "description": (
                    "No timetable_update_succeeded / timetable_update_no_changes "
                    "events for 8 days. Check `kubectl -n railway get "
                    "cronjob,jobs,pods -l app.kubernetes.io/name=timetable-updater` "
                    f"and the Kubernetes events in Loki. Runbook: {RUNBOOK}"
                ),
            },
        },
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="RailTwin timetable alert rules")
    parser.add_argument("--receiver", help="contact point for these rules")
    args = parser.parse_args()

    grafana = Grafana(
        GRAFANA_URL, read_secret("admin-user"), read_secret("admin-password")
    )

    _, sources = grafana.call("GET", "/api/datasources")
    loki_uid = next(
        source["uid"]
        for source in sources
        if source["type"] == "loki" and source["name"] == "Loki"
    )

    _, folders = grafana.call("GET", "/api/folders")
    folder = next((f for f in folders if f["title"] == FOLDER_TITLE), None)
    if folder is None:
        status, folder = grafana.call(
            "POST", "/api/folders", {"title": FOLDER_TITLE, "uid": FOLDER_UID}
        )
        print("folder", status)

    rules = build_rules(loki_uid)
    if args.receiver:
        for rule in rules:
            rule["notification_settings"] = {"receiver": args.receiver}

    path = f"/api/v1/provisioning/folder/{folder['uid']}/rule-groups/{GROUP}"
    group = {"title": GROUP, "folderUid": folder["uid"], "interval": 300}
    status, body = grafana.call("PUT", path, {**group, "rules": rules})
    print("group", status, body if status >= 300 else "")

    _, stored = grafana.call("GET", path)
    if isinstance(stored, dict):
        for rule in stored.get("rules", []):
            print(rule["title"], rule.get("notification_settings"))
    else:
        print(stored)


if __name__ == "__main__":
    main()
