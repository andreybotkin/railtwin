"""Weekly timetable updater: thaitrainguide.com → ConfigMap → raildbsetup reload.

Runs as the ``timetable-updater`` CronJob in the raildbsetup image (it imports
the importer's own parser, so a timetable is accepted here exactly when the
import would accept it). Standard library only, apart from ``app``.

One run:

1. read the timetables live in production from ConfigMap ``railtwin-schedule-raw``
   and the load report of that data from its ``railtwin.io/load-report``
   annotation; refuse to run while deploy.sh's ``raildbsetup`` Job runs;
2. download every timetable from thaitrainguide.com: every train listed on
   the upstream line pages, every train we already have, and the fixed
   number ranges as a fallback should the line pages change;
3. merge: take times and new stops from upstream but keep our station names
   (the repository disambiguates names such as ``Tha Chang South`` that
   upstream publishes ambiguously); keep the previous version of any train
   whose new timetable fails validation; drop a train only when upstream
   answers 404 for it;
4. if nothing changed, stop. Without a stored report, first run a
   ``baseline`` reload of the live data to get one;
5. save the live data to ``railtwin-schedule-raw-previous``, publish the
   merge and run a reload Job (raildbsetup ``all`` with the ConfigMap
   mounted, like the deploy Job). It prints a ``setup_report`` log line,
   which is compared with the baseline;
6. on a regression restore the previous data and reload again; on success
   store the new report on the ConfigMap. Simulation workers pick the new
   data up by themselves: raildbsetup bumps the reference-data generation.

Every line on stdout is one JSON object with ``level`` and ``event``; failures
are ``level=error`` and the process exits 1. In Grafana (Loki)::

    {namespace="railway", container="timetable-updater"} | json | level="error"

Without Kubernetes, ``--local-dir`` merges against a directory and writes the
result to ``--output-dir`` (nothing is reloaded)::

    uv run python scripts/update_timetables.py \\
        --local-dir schedule/raw --output-dir /tmp/merged
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import ssl
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib import error, parse, request

SERVICE = "timetable-updater"
BASE_URL = "https://www.thaitrainguide.com/timetable"
USER_AGENT = "railtwin-timetable-updater/1.0 (+https://rthfi.com)"

# The index page lists the line pages (``<option value="northern.html">``);
# each line page lists its trains (``file: "northern/train201.json"``).
_LINE_PAGE_RE = re.compile(r"""value=["']([a-z]+(?:_[a-z]+)*)\.html["']""")
_TRAIN_FILE_RE = re.compile(r"""["']([a-z]+(?:_[a-z]+)*)/train(\d+)\.json["']""")
_FILENAME_RE = re.compile(r"^([a-z]+(?:_[a-z]+)*)_train(\d+)\.json$")
# Upstream sometimes annotates a time with the date it was revised:
# "08:05 (13-08-2025)". The importer accepts only the time.
_ANNOTATED_TIME_RE = re.compile(r"^\s*(\d{1,2}:\d{2})\s*\([^)]*\)\s*$")

# Fallback only: trains are discovered from the line pages. These ranges keep
# the update working, for the trains they cover, if the pages change format.
PROBE_RANGES: dict[str, list[tuple[int, int]]] = {
    "northern": [(1, 50), (101, 170)],
    "northeastern": [(1, 90), (101, 250), (400, 460)],
    "southern": [(31, 90), (167, 260), (420, 490)],
    "eastern": [(270, 300), (360, 400), (990, 999)],
    "western": [(1, 30), (420, 440)],
}

FETCH_WORKERS = 8
FETCH_TIMEOUT_S = 20
FETCH_ATTEMPTS = 3
# Refuse to publish when upstream looks broken rather than updated.
MIN_UPSTREAM_FRACTION = 0.9
MAX_FETCH_ERROR_FRACTION = 0.1
MAX_REMOVED_TRAINS = 10
CONFIGMAP_MAX_BYTES = 1_000_000
JOB_POLL_S = 10

Validator = Callable[[str, str], list[str]]


class UpdateError(Exception):
    """A failure that ends the run; ``context`` goes into the log line."""

    def __init__(self, reason: str, **context: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.context = context


def log(level: str, event: str, **fields: Any) -> None:
    record = {
        "timestamp": datetime.now(tz=UTC).isoformat(),
        "level": level,
        "service": SERVICE,
        "event": event,
        **fields,
    }
    sys.stdout.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


# ──────────────────────────────────────────────────────────────────────────── #
# Upstream                                                                      #
# ──────────────────────────────────────────────────────────────────────────── #


Target = tuple[str, int]  # (line, train number)


@dataclass
class Index:
    """Trains listed on the upstream line pages."""

    trains: set[Target] = field(default_factory=set)
    lines: list[str] = field(default_factory=list)  # line pages read
    missing: list[str] = field(default_factory=list)  # line pages answering 404
    errors: dict[str, str] = field(default_factory=dict)  # page -> reason

    def summary(self) -> dict[str, Any]:
        return {
            "indexed": len(self.trains),
            "lines": self.lines,
            "missing_pages": self.missing,
            "page_errors": self.errors,
        }


@dataclass
class Upstream:
    files: dict[str, str] = field(default_factory=dict)  # filename -> JSON text
    errors: dict[str, str] = field(default_factory=dict)  # filename -> reason
    probed: int = 0
    index: Index = field(default_factory=Index)


def _get(url: str) -> tuple[str | None, str | None]:
    """Return (body or None if 404, error or None), retrying transient failures."""
    last_error = ""
    for attempt in range(FETCH_ATTEMPTS):
        req = request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
        try:
            with request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:  # noqa: S310
                return resp.read().decode("utf-8"), None
        except error.HTTPError as exc:
            if exc.code == 404:
                return None, None
            last_error = f"HTTP {exc.code}"
        except (OSError, ValueError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(2**attempt)
    return None, last_error


def _fetch_one(line: str, number: int) -> tuple[str, str | None, str | None]:
    """Return (filename, text or None if absent, error or None)."""
    filename = f"{line}_train{number}.json"
    body, err = _get(f"{BASE_URL}/{line}/train{number}.json")
    if body is None:
        return filename, None, err
    try:
        raw = json.loads(body)
    except ValueError as exc:
        return filename, None, f"{type(exc).__name__}: {exc}"
    if not isinstance(raw, dict) or not raw.get("timetable"):
        return filename, None, None
    normalize_times(raw)
    return filename, json.dumps(raw, ensure_ascii=False, indent=2) + "\n", None


def normalize_times(train: dict[str, Any]) -> None:
    """Strip revision-date notes from stop times, in place."""
    for stop in train.get("timetable", []):
        if not isinstance(stop, dict):
            continue
        for key in ("arrival", "departure"):
            value = stop.get(key)
            if isinstance(value, str) and (m := _ANNOTATED_TIME_RE.match(value)):
                stop[key] = m.group(1)


def parse_line_pages(index_html: str) -> list[str]:
    """Line page names (``northern``) linked from the upstream index page."""
    return list(dict.fromkeys(_LINE_PAGE_RE.findall(index_html)))


def parse_train_files(line_html: str) -> set[Target]:
    """Trains a line page lists, as (line, number)."""
    return {(line, int(n)) for line, n in _TRAIN_FILE_RE.findall(line_html)}


def discover_index() -> Index:
    """Read the upstream line pages; a failure here is logged, not fatal."""
    index = Index()
    body, err = _get(f"{BASE_URL}/")
    if err is not None:
        index.errors["index"] = err
    pages = list(dict.fromkeys([*parse_line_pages(body or ""), *PROBE_RANGES]))
    for page in pages:
        body, err = _get(f"{BASE_URL}/{page}.html")
        if err is not None:
            index.errors[page] = err
        elif body is None:
            index.missing.append(page)
        else:
            index.lines.append(page)
            index.trains |= parse_train_files(body)
    return index


def _probe_targets() -> set[Target]:
    return {
        (line, n)
        for line, ranges in PROBE_RANGES.items()
        for lo, hi in ranges
        for n in range(lo, hi + 1)
    }


def _known_targets(filenames: Iterable[str]) -> set[Target]:
    targets: set[Target] = set()
    for name in filenames:
        m = _FILENAME_RE.match(name)
        if m:
            targets.add((m.group(1), int(m.group(2))))
    return targets


def fetch_upstream(known: Iterable[str] = ()) -> Upstream:
    """Download every train upstream lists, every ``known`` file and the ranges.

    ``known`` are the filenames we already have: a train is dropped only when
    upstream answers 404 for it, so every one of them must be asked for even
    when the line pages no longer list it.
    """
    index = discover_index()
    targets = sorted(index.trains | _probe_targets() | _known_targets(known))
    result = Upstream(probed=len(targets), index=index)
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        for filename, text, err in pool.map(lambda t: _fetch_one(*t), targets):
            if text is not None:
                result.files[filename] = text
            elif err is not None:
                result.errors[filename] = err
    return result


def log_fetch(upstream: Upstream) -> None:
    index = upstream.index
    if not index.trains:
        log(
            "warning",
            "timetable_index_unavailable",
            reason="no trains found on the upstream line pages; "
            "new trains outside the fixed ranges will be missed",
            **index.summary(),
        )
    log(
        "info",
        "timetable_fetch_complete",
        found=len(upstream.files),
        errors=len(upstream.errors),
        probed=upstream.probed,
        **index.summary(),
    )


# ──────────────────────────────────────────────────────────────────────────── #
# Merge                                                                         #
# ──────────────────────────────────────────────────────────────────────────── #


@dataclass
class MergeResult:
    files: dict[str, str] = field(default_factory=dict)
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept_previous: dict[str, list[str]] = field(default_factory=dict)
    kept_unreachable: list[str] = field(default_factory=list)
    skipped_new: dict[str, list[str]] = field(default_factory=dict)

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.changed or self.removed)

    def summary(self) -> dict[str, Any]:
        return {
            "trains": len(self.files),
            "added": self.added,
            "changed": self.changed,
            "removed": self.removed,
            "kept_previous": sorted(self.kept_previous),
            "kept_unreachable": self.kept_unreachable,
            "skipped_new": sorted(self.skipped_new),
        }


Aliases = dict[tuple[str, str], str]  # (line, upstream name) -> our name


def _line(filename: str) -> str:
    return filename.rsplit("_train", 1)[0]


def _stations(train: dict[str, Any]) -> list[str]:
    return [str(s.get("station", "")) for s in train.get("timetable", [])]


def _stop_times(stop: dict[str, Any]) -> tuple[Any, Any]:
    return stop.get("arrival"), stop.get("departure")


def _aligned_pairs(
    current: dict[str, Any], new: dict[str, Any], *, include_equal: bool = False
) -> list[tuple[int, int]]:
    """Pairs (old index, new index) of the same stop.

    Stops are aligned by name. Inside a block that differs, a run of equal
    length on both sides is a rename; otherwise a stop is matched to the old
    stop with exactly the same arrival and departure. Stops whose name did not
    change are included only with ``include_equal``.
    """
    old_names, new_names = _stations(current), _stations(new)
    old_stops, new_stops = current.get("timetable", []), new.get("timetable", [])
    pairs: list[tuple[int, int]] = []
    matcher = difflib.SequenceMatcher(None, old_names, new_names, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal" and include_equal:
            pairs.extend(zip(range(i1, i2), range(j1, j2), strict=True))
        if op != "replace":
            continue
        if i2 - i1 == j2 - j1:
            pairs.extend(zip(range(i1, i2), range(j1, j2), strict=True))
            continue
        by_time = {_stop_times(old_stops[i]): i for i in range(i1, i2)}
        for j in range(j1, j2):
            i = by_time.pop(_stop_times(new_stops[j]), None)
            if i is not None:
                pairs.append((i, j))
    return pairs


def learn_aliases(current: dict[str, str], upstream: dict[str, str]) -> Aliases:
    """Upstream name -> our curated name per line, from trains present in both.

    A name that maps to more than one curated name on the same line is left out.
    """
    seen: dict[tuple[str, str], set[str]] = {}
    for name in current.keys() & upstream.keys():
        old, new = json.loads(current[name]), json.loads(upstream[name])
        old_names, new_names = _stations(old), _stations(new)
        for i, j in _aligned_pairs(old, new):
            seen.setdefault((_line(name), new_names[j]), set()).add(old_names[i])
    return {key: names.pop() for key, names in seen.items() if len(names) == 1}


def keep_station_names(
    current: dict[str, Any] | None,
    new: dict[str, Any],
    aliases: Aliases | None = None,
    line: str = "",
) -> dict[str, Any]:
    """Return ``new`` with our station names.

    A stop that matches a stop of ``current`` takes its name; any other stop
    takes the learned alias for its upstream name on this line, if there is one.
    """
    merged: dict[str, Any] = json.loads(json.dumps(new))
    stops = merged.get("timetable", [])
    matched: set[int] = set()
    if current is not None:
        old_names = _stations(current)
        for i, j in _aligned_pairs(current, merged, include_equal=True):
            stops[j]["station"] = old_names[i]
            matched.add(j)
    for j, stop in enumerate(stops):
        if j not in matched:
            key = (line, str(stop.get("station", "")))
            stop["station"] = (aliases or {}).get(key, stop.get("station"))
    return merged


def merge(
    current: dict[str, str], upstream: Upstream, validate: Validator
) -> MergeResult:
    result = MergeResult()
    aliases = learn_aliases(current, upstream.files)
    for name in sorted(set(current) | set(upstream.files)):
        if name in upstream.files:
            new = json.loads(upstream.files[name])
            old = json.loads(current[name]) if name in current else None
            candidate = keep_station_names(old, new, aliases, _line(name))
            if candidate == old:
                result.files[name] = current[name]
                continue
            text = json.dumps(candidate, ensure_ascii=False, indent=2) + "\n"
            errors = validate(name, text)
            if old is None:
                if errors:
                    result.skipped_new[name] = errors
                else:
                    result.files[name] = text
                    result.added.append(name)
            elif errors:
                result.files[name] = current[name]
                result.kept_previous[name] = errors
            else:
                result.files[name] = text
                result.changed.append(name)
        elif name in upstream.errors:
            result.files[name] = current[name]
            result.kept_unreachable.append(name)
        else:
            result.removed.append(name)
    return result


def check_upstream(current: dict[str, str], upstream: Upstream) -> None:
    if current and len(upstream.files) < MIN_UPSTREAM_FRACTION * len(current):
        raise UpdateError(
            "upstream returned too few timetables",
            upstream=len(upstream.files),
            current=len(current),
        )
    if len(upstream.errors) > MAX_FETCH_ERROR_FRACTION * upstream.probed:
        raise UpdateError(
            "too many upstream fetch errors",
            errors=len(upstream.errors),
            probed=upstream.probed,
            sample=dict(list(upstream.errors.items())[:5]),
        )


def check_merge(result: MergeResult) -> None:
    if len(result.removed) > MAX_REMOVED_TRAINS:
        raise UpdateError(
            "too many trains disappeared upstream", removed=result.removed
        )
    size = sum(len(k) + len(v.encode("utf-8")) for k, v in result.files.items())
    if size > CONFIGMAP_MAX_BYTES:
        raise UpdateError("timetables exceed the ConfigMap size limit", bytes=size)


def importer_validator() -> Validator:
    """Validate with raildbsetup's own parser (``app`` must be importable)."""
    from app.infrastructure.parsers.raw_schedule_reader import (  # noqa: PLC0415
        _parse_raw_file,
    )

    def validate(filename: str, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            path.write_text(text, encoding="utf-8")
            try:
                train = _parse_raw_file(path)
            except Exception as exc:  # one malformed file must not end the run
                return [f"importer failed: {type(exc).__name__}: {exc}"]
        if train is None:
            return ["importer could not parse the file"]
        return train.validate()

    return validate


# ──────────────────────────────────────────────────────────────────────────── #
# Kubernetes (in-cluster, REST)                                                 #
# ──────────────────────────────────────────────────────────────────────────── #

_SA_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
#: Annotation on the live ConfigMap holding the load report of its data.
REPORT_ANNOTATION = "railtwin.io/load-report"


class Kube:
    def __init__(self, namespace: str) -> None:
        host = os.environ["KUBERNETES_SERVICE_HOST"]
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        self._base = f"https://{host}:{port}"
        self._token = (_SA_DIR / "token").read_text().strip()
        self._ctx = ssl.create_default_context(cafile=str(_SA_DIR / "ca.crt"))
        self.namespace = namespace

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        accept: str = "application/json",
    ) -> bytes:
        data = json.dumps(body).encode() if body is not None else None
        req = request.Request(  # noqa: S310 - fixed in-cluster API URL
            f"{self._base}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "Accept": accept,
            },
        )
        try:
            with request.urlopen(req, context=self._ctx, timeout=30) as resp:  # noqa: S310
                payload: bytes = resp.read()
                return payload
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise UpdateError(
                "kubernetes API call failed",
                method=method,
                path=path,
                status=exc.code,
                detail=detail,
            ) from exc

    def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        result: dict[str, Any] = json.loads(self._request(method, path, body) or b"{}")
        return result

    def _ns(self, group: str, resource: str) -> str:
        return f"{group}/namespaces/{self.namespace}/{resource}"

    def get_configmap(self, name: str) -> dict[str, Any]:
        return self._call("GET", f"{self._ns('/api/v1', 'configmaps')}/{name}")

    def replace_configmap_data(
        self,
        configmap: dict[str, Any],
        data: dict[str, str],
        annotations: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        name = str(configmap["metadata"]["name"])
        body: dict[str, Any] = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": name,
                "namespace": self.namespace,
                "resourceVersion": configmap["metadata"]["resourceVersion"],
                "labels": configmap["metadata"].get("labels", {}),
                "annotations": {
                    **(configmap["metadata"].get("annotations") or {}),
                    **(annotations or {}),
                    "railtwin.io/updated-at": datetime.now(tz=UTC).isoformat(),
                },
            },
            "data": data,
        }
        return self._call("PUT", f"{self._ns('/api/v1', 'configmaps')}/{name}", body)

    def get_job(self, name: str) -> dict[str, Any] | None:
        try:
            return self._call("GET", f"{self._ns('/apis/batch/v1', 'jobs')}/{name}")
        except UpdateError as exc:
            if exc.context.get("status") == 404:
                return None
            raise

    def create_job(self, manifest: dict[str, Any]) -> None:
        self._call("POST", self._ns("/apis/batch/v1", "jobs"), manifest)

    def job_log(self, job: str) -> str:
        """The log of the Job's most recent pod ("" when it has none)."""
        selector = parse.quote(f"job-name={job}")
        pods = self._call(
            "GET", f"{self._ns('/api/v1', 'pods')}?labelSelector={selector}"
        ).get("items", [])
        if not pods:
            return ""
        pod = max(pods, key=lambda p: p["metadata"].get("creationTimestamp", ""))
        name = pod["metadata"]["name"]
        raw = self._request(
            "GET", f"{self._ns('/api/v1', 'pods')}/{name}/log", accept="*/*"
        )
        return raw.decode("utf-8", "replace")


# ──────────────────────────────────────────────────────────────────────────── #
# raildbsetup reload Job and its load report                                    #
# ──────────────────────────────────────────────────────────────────────────── #


@dataclass(frozen=True)
class SetupJob:
    """How to run raildbsetup against the live timetables (mirrors job.yaml)."""

    image: str
    configmap: str
    live_dir: str = "/schedule-live"
    config_configmap: str = "raildbsetup-config"
    secret: str = "raildbsetup-secrets"  # noqa: S105 - a Secret's name
    pull_secret: str = "ghcr-registry-secret"  # noqa: S105 - a Secret's name
    region: str = "ger"


def setup_job_manifest(name: str, job: SetupJob, timeout_s: int) -> dict[str, Any]:
    labels = {
        "app.kubernetes.io/name": "raildbsetup",
        "app.kubernetes.io/component": "setup",
        "app.kubernetes.io/part-of": "railtwin",
        "app.kubernetes.io/managed-by": SERVICE,
    }
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": timeout_s,
            "ttlSecondsAfterFinished": 7 * 86400,
            "template": {
                "metadata": {"labels": labels},
                "spec": {
                    "restartPolicy": "Never",
                    "imagePullSecrets": [{"name": job.pull_secret}],
                    "automountServiceAccountToken": False,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 10001,
                        "runAsGroup": 10001,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "affinity": {
                        "nodeAffinity": {
                            "requiredDuringSchedulingIgnoredDuringExecution": {
                                "nodeSelectorTerms": [
                                    {
                                        "matchExpressions": [
                                            {
                                                "key": "tip.io/region",
                                                "operator": "In",
                                                "values": [job.region],
                                            }
                                        ]
                                    }
                                ]
                            }
                        }
                    },
                    "containers": [
                        {
                            "name": "raildbsetup",
                            "image": job.image,
                            "imagePullPolicy": "Always",
                            "command": ["python", "-m", "app"],
                            "args": ["all"],
                            "envFrom": [
                                {"configMapRef": {"name": job.config_configmap}},
                                {"secretRef": {"name": job.secret}},
                            ],
                            "env": [
                                {"name": "SCHEDULE_LIVE_DIR", "value": job.live_dir}
                            ],
                            "resources": {
                                "requests": {"cpu": "250m", "memory": "512Mi"},
                                "limits": {"memory": "2Gi"},
                            },
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "volumeMounts": [
                                {"name": "tmp", "mountPath": "/tmp"},  # noqa: S108
                                {
                                    "name": "schedule-live",
                                    "mountPath": job.live_dir,
                                    "readOnly": True,
                                },
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "tmp", "emptyDir": {}},
                        {
                            "name": "schedule-live",
                            "configMap": {"name": job.configmap},
                        },
                    ],
                },
            },
        },
    }


def parse_setup_report(log_text: str) -> dict[str, Any] | None:
    """The last ``setup_report`` in a raildbsetup log (JSON lines), if any."""
    report: dict[str, Any] | None = None
    for raw_line in log_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("event") == "setup_report":
            found = record.get("report")
            if isinstance(found, dict):
                report = found
    return report


def run_setup_job(
    kube: Kube, job: SetupJob, purpose: str, timeout_s: int
) -> dict[str, Any]:
    """Run raildbsetup ``all`` on the live ConfigMap; return its load report."""
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d%H%M%S")
    name = f"timetable-reload-{purpose}-{stamp}"
    kube.create_job(setup_job_manifest(name, job, timeout_s))
    log("info", "timetable_reload_started", job=name, purpose=purpose)
    deadline = time.monotonic() + timeout_s + 60
    finished = False
    while time.monotonic() < deadline:
        status = (kube.get_job(name) or {}).get("status") or {}
        if status.get("succeeded") or status.get("failed"):
            finished = True
            break
        time.sleep(JOB_POLL_S)
    report = parse_setup_report(kube.job_log(name))
    if report is None:
        raise UpdateError(
            "raildbsetup reload left no load report",
            job=name,
            finished=finished,
        )
    log(
        "info",
        "timetable_reload_finished",
        job=name,
        purpose=purpose,
        succeeded=report.get("succeeded"),
    )
    return report


def setup_job_active(kube: Kube, name: str) -> bool:
    found = kube.get_job(name)
    return bool(found and (found.get("status") or {}).get("active"))


def load_problems(
    status: dict[str, Any], baseline: dict[str, Any], expected_trains: int
) -> list[str]:
    """What is worse in ``status`` than ``baseline``; empty means good.

    Every train must load; any other count may stay as it was but not rise,
    so a problem the live data already has does not block later updates.
    """
    results = status.get("results") or {}
    sched = results.get("schedules") or {}
    plans = results.get("movement_plans") or {}
    base = baseline.get("results") or {}
    base_sched = base.get("schedules") or {}
    base_plans = base.get("movement_plans") or {}
    problems: list[str] = []
    if not status.get("succeeded", True):
        problems.append(f"raildbsetup failed at step {status.get('failed_step')}")
    if not sched.get("success"):
        problems.append("schedule import did not succeed")
    if sched.get("trains_loaded") != expected_trains:
        problems.append(
            f"loaded {sched.get('trains_loaded')} trains, expected {expected_trains}"
        )
    for key, now, before in (
        *(
            (key, sched.get(key), base_sched.get(key))
            for key in ("validation_errors", "unresolved_stations", "failed_trains")
        ),
        *(
            (key, plans.get(key), base_plans.get(key))
            for key in ("plans_invalid", "plans_degraded")
        ),
    ):
        if _count(now) > _count(before):
            problems.append(f"{key} rose from {_count(before)} to {_count(now)}")
    if not plans.get("success"):
        problems.append("movement plan build did not succeed")
    return problems


def _count(value: Any) -> int:
    """A report value as a count (older reports carried lists)."""
    if isinstance(value, list | tuple | set | dict):
        return len(value)
    return int(value or 0)


# ──────────────────────────────────────────────────────────────────────────── #
# Runs                                                                          #
# ──────────────────────────────────────────────────────────────────────────── #


def log_merge(result: MergeResult) -> None:
    for name, errors in result.kept_previous.items():
        log(
            "warning",
            "timetable_upstream_invalid_kept_previous",
            file=name,
            errors=errors,
        )
    for name, errors in result.skipped_new.items():
        log(
            "warning",
            "timetable_upstream_invalid_new_skipped",
            file=name,
            errors=errors,
        )
    for name in result.kept_unreachable:
        log("warning", "timetable_upstream_unreachable_kept_previous", file=name)
    for name in result.removed:
        log("warning", "timetable_removed_upstream", file=name)
    log("info", "timetable_merge_complete", **result.summary())


def run_local(args: argparse.Namespace) -> int:
    current = {
        p.name: p.read_text(encoding="utf-8") for p in args.local_dir.glob("*.json")
    }
    upstream = fetch_upstream(current)
    log_fetch(upstream)
    check_upstream(current, upstream)
    result = merge(current, upstream, importer_validator())
    check_merge(result)
    log_merge(result)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, text in result.files.items():
        (args.output_dir / name).write_text(text, encoding="utf-8")
    return 0


def run_cluster(args: argparse.Namespace) -> int:
    kube = Kube(args.namespace)
    job = SetupJob(image=args.setup_image, configmap=args.configmap)
    live_cm = kube.get_configmap(args.configmap)
    current: dict[str, str] = live_cm.get("data") or {}
    if not current:
        raise UpdateError("live ConfigMap has no timetables", configmap=args.configmap)
    if setup_job_active(kube, args.deploy_job):
        raise UpdateError(
            "a raildbsetup deploy is running, refusing to update", job=args.deploy_job
        )

    upstream = fetch_upstream(current)
    log_fetch(upstream)
    check_upstream(current, upstream)
    result = merge(current, upstream, importer_validator())
    check_merge(result)
    log_merge(result)

    if not result.has_changes:
        log("info", "timetable_update_no_changes", trains=len(current))
        return 0

    annotations = live_cm["metadata"].get("annotations") or {}
    try:
        baseline: dict[str, Any] = json.loads(annotations[REPORT_ANNOTATION])
    except KeyError, ValueError:
        # First run (or a hand-edited ConfigMap): measure the live data first.
        baseline = run_setup_job(kube, job, "baseline", args.timeout)
        if not baseline.get("succeeded"):
            raise UpdateError(
                "raildbsetup fails on the live timetables, refusing to update",
                report=baseline,
            ) from None
        log("info", "timetable_baseline_measured", report=baseline)

    previous_cm = kube.get_configmap(args.previous_configmap)
    kube.replace_configmap_data(previous_cm, current)
    live_cm = kube.replace_configmap_data(live_cm, result.files)
    log("info", "timetable_configmap_updated", trains=len(result.files))

    status: dict[str, Any] = {}
    try:
        status = run_setup_job(kube, job, "update", args.timeout)
        problems = load_problems(status, baseline, len(result.files))
    except UpdateError as exc:
        problems = [exc.reason]

    if problems:
        log("error", "timetable_update_regression", problems=problems, report=status)
        try:
            kube.replace_configmap_data(
                live_cm, current, {REPORT_ANNOTATION: json.dumps(baseline)}
            )
            restored = run_setup_job(kube, job, "rollback", args.timeout)
            if not restored.get("succeeded"):
                raise UpdateError("raildbsetup failed on the restored timetables")
        except UpdateError as exc:
            log(
                "error",
                "timetable_update_rollback_failed",
                reason=exc.reason,
                **exc.context,
            )
            return 1
        log(
            "error",
            "timetable_update_rolled_back",
            reason="new timetables made the load worse",
            problems=problems,
        )
        return 1

    kube.replace_configmap_data(
        live_cm, result.files, {REPORT_ANNOTATION: json.dumps(status)}
    )
    log(
        "info",
        "timetable_update_succeeded",
        plan_version=(status["results"].get("movement_plans") or {}).get(
            "plan_version"
        ),
        **result.summary(),
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    env = os.environ.get
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--namespace", default=env("NAMESPACE", "railway"))
    p.add_argument(
        "--configmap", default=env("SCHEDULE_CONFIGMAP", "railtwin-schedule-raw")
    )
    p.add_argument(
        "--previous-configmap",
        default=env("SCHEDULE_PREVIOUS_CONFIGMAP", "railtwin-schedule-raw-previous"),
    )
    p.add_argument(
        "--setup-image",
        default=env("SETUP_IMAGE", "ghcr.io/andreybotkin/railtwin/raildbsetup:latest"),
        help="raildbsetup image the reload Job runs",
    )
    p.add_argument(
        "--deploy-job",
        default=env("DEPLOY_JOB", "raildbsetup"),
        help="deploy.sh's setup Job; no update while it runs",
    )
    p.add_argument("--timeout", type=int, default=int(env("STEP_TIMEOUT_S", "1800")))
    p.add_argument("--local-dir", type=Path, help="merge against a directory instead")
    p.add_argument("--output-dir", type=Path, help="where --local-dir writes the merge")
    args = p.parse_args(argv)
    if args.local_dir and not args.output_dir:
        p.error("--local-dir needs --output-dir")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    mode = "local" if args.local_dir else "cluster"
    log("info", "timetable_update_started", mode=mode)
    try:
        return run_local(args) if args.local_dir else run_cluster(args)
    except UpdateError as exc:
        log("error", "timetable_update_failed", reason=exc.reason, **exc.context)
    except Exception as exc:  # every failure must reach the log
        log(
            "error",
            "timetable_update_failed",
            reason=f"{type(exc).__name__}: {exc}",
            traceback=traceback.format_exc(),
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
