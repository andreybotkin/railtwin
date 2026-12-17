"""Weekly timetable updater: thaitrainguide.com → ConfigMap → raildbsetup reload.

Runs as the ``timetable-updater`` CronJob in the raildbsetup image (it imports
the importer's own parser, so a timetable is accepted here exactly when the
import would accept it). Standard library only, apart from ``app``.

One run:

1. read the timetables live in production from ConfigMap ``railtwin-schedule-raw``
   and the last load report from raildbsetup (``/api/v1/setup/status``);
2. download every timetable from thaitrainguide.com: every train listed on
   the upstream line pages, every train we already have, and the fixed
   number ranges as a fallback should the line pages change;
3. merge: take times and new stops from upstream but keep our station names
   (the repository disambiguates names such as ``Tha Chang South`` that
   upstream publishes ambiguously); keep the previous version of any train
   whose new timetable fails validation; drop a train only when upstream
   answers 404 for it;
4. if nothing changed, stop. Otherwise save the live data to
   ``railtwin-schedule-raw-previous``, publish the merge, restart raildbsetup
   (it reloads schedules and movement plans on start) and compare its report
   with the one before the update;
5. on a regression restore the previous data and restart raildbsetup again;
   on success restart simulation, which copies reference data to Redis only
   on start.

Every line on stdout is one JSON object with ``level`` and ``event``; failures
are ``level=error`` and the process exits 1. In Grafana (Loki)::

    {namespace="railway", container="timetable-updater"} | json | level="error"

Without Kubernetes, ``--local-dir`` merges against a directory and writes the
result to ``--output-dir`` (nothing is restarted)::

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
from urllib import error, request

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


class Kube:
    def __init__(self, namespace: str) -> None:
        host = os.environ["KUBERNETES_SERVICE_HOST"]
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        self._base = f"https://{host}:{port}"
        self._token = (_SA_DIR / "token").read_text().strip()
        self._ctx = ssl.create_default_context(cafile=str(_SA_DIR / "ca.crt"))
        self.namespace = namespace

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        content_type: str = "application/json",
    ) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = request.Request(  # noqa: S310 - fixed in-cluster API URL
            f"{self._base}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": content_type,
                "Accept": "application/json",
            },
        )
        try:
            with request.urlopen(req, context=self._ctx, timeout=30) as resp:  # noqa: S310
                result: dict[str, Any] = json.loads(resp.read() or b"{}")
                return result
        except error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise UpdateError(
                "kubernetes API call failed",
                method=method,
                path=path,
                status=exc.code,
                detail=detail,
            ) from exc

    def _cm_path(self, name: str) -> str:
        return f"/api/v1/namespaces/{self.namespace}/configmaps/{name}"

    def _deploy_path(self, name: str) -> str:
        return f"/apis/apps/v1/namespaces/{self.namespace}/deployments/{name}"

    def get_configmap(self, name: str) -> dict[str, Any]:
        return self._call("GET", self._cm_path(name))

    def replace_configmap_data(
        self, configmap: dict[str, Any], data: dict[str, str]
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
                    **configmap["metadata"].get("annotations", {}),
                    "railtwin.io/updated-at": datetime.now(tz=UTC).isoformat(),
                },
            },
            "data": data,
        }
        return self._call("PUT", self._cm_path(name), body)

    def restart_deployment(self, name: str) -> None:
        stamp = datetime.now(tz=UTC).isoformat()
        patch = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {"kubectl.kubernetes.io/restartedAt": stamp}
                    }
                }
            }
        }
        self._call(
            "PATCH",
            self._deploy_path(name),
            patch,
            "application/strategic-merge-patch+json",
        )

    def wait_rollout(self, name: str, timeout_s: int) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            dep = self._call("GET", self._deploy_path(name))
            spec_replicas = dep["spec"].get("replicas", 1)
            st = dep.get("status", {})
            if (
                st.get("observedGeneration", 0) >= dep["metadata"]["generation"]
                and st.get("updatedReplicas", 0) == spec_replicas
                and st.get("replicas", 0) == spec_replicas
                and st.get("availableReplicas", 0) == spec_replicas
            ):
                return
            time.sleep(5)
        raise UpdateError("deployment rollout timed out", deployment=name)


# ──────────────────────────────────────────────────────────────────────────── #
# raildbsetup load report                                                       #
# ──────────────────────────────────────────────────────────────────────────── #


def get_setup_status(url: str) -> dict[str, Any]:
    with request.urlopen(url, timeout=15) as resp:  # noqa: S310 - in-cluster URL
        status: dict[str, Any] = json.loads(resp.read())
        return status


def wait_setup_done(
    url: str, previous_plan: str | None, timeout_s: int
) -> dict[str, Any]:
    """Wait for a finished load whose plan version differs from ``previous_plan``."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        try:
            last = get_setup_status(url)
        except OSError, ValueError:
            time.sleep(5)
            continue
        if last.get("failed"):
            raise UpdateError(
                "raildbsetup load failed", error=last.get("error"), status=last
            )
        plan = _plan_version(last)
        if last.get("current_step") == "done" and plan != previous_plan:
            return last
        time.sleep(5)
    raise UpdateError("raildbsetup load did not finish in time", status=last)


def _plan_version(status: dict[str, Any]) -> str | None:
    plans = (status.get("results") or {}).get("movement_plans") or {}
    version = plans.get("plan_version")
    return str(version) if version else None


def load_problems(
    status: dict[str, Any], baseline: dict[str, Any], expected_trains: int
) -> list[str]:
    """What is worse in ``status`` than an acceptable load; empty means good."""
    results = status.get("results") or {}
    sched = results.get("schedules") or {}
    plans = results.get("movement_plans") or {}
    base_plans = (baseline.get("results") or {}).get("movement_plans") or {}
    problems: list[str] = []
    if not sched.get("success"):
        problems.append("schedule import did not succeed")
    if sched.get("trains_loaded") != expected_trains:
        problems.append(
            f"loaded {sched.get('trains_loaded')} trains, expected {expected_trains}"
        )
    for key in ("validation_errors", "unresolved_stations", "failed_trains"):
        if sched.get(key):
            problems.append(f"{key}: {sched[key]}")
    if not plans.get("success"):
        problems.append("movement plan build did not succeed")
    for key in ("plans_invalid", "plans_degraded"):
        if int(plans.get(key) or 0) > int(base_plans.get(key) or 0):
            problems.append(
                f"{key} rose from {base_plans.get(key, 0)} to {plans.get(key)}"
            )
    return problems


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
    live_cm = kube.get_configmap(args.configmap)
    current: dict[str, str] = live_cm.get("data") or {}
    if not current:
        raise UpdateError("live ConfigMap has no timetables", configmap=args.configmap)

    baseline = get_setup_status(args.setup_status_url)
    if baseline.get("current_step") != "done" or baseline.get("failed"):
        raise UpdateError(
            "raildbsetup is not idle, refusing to update", status=baseline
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

    previous_cm = kube.get_configmap(args.previous_configmap)
    kube.replace_configmap_data(previous_cm, current)
    live_cm = kube.replace_configmap_data(live_cm, result.files)
    log("info", "timetable_configmap_updated", trains=len(result.files))

    plan_before = _plan_version(baseline)
    status: dict[str, Any] = {}
    try:
        kube.restart_deployment(args.setup_deployment)
        kube.wait_rollout(args.setup_deployment, args.timeout)
        status = wait_setup_done(args.setup_status_url, plan_before, args.timeout)
        problems = load_problems(status, baseline, len(result.files))
    except UpdateError as exc:
        problems = [exc.reason]
        status = exc.context.get("status") or status

    if problems:
        log("error", "timetable_update_regression", problems=problems)
        try:
            kube.replace_configmap_data(live_cm, current)
            kube.restart_deployment(args.setup_deployment)
            kube.wait_rollout(args.setup_deployment, args.timeout)
            wait_setup_done(
                args.setup_status_url,
                _plan_version(status) if status.get("current_step") == "done" else None,
                args.timeout,
            )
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

    for deployment in args.restart_after:
        kube.restart_deployment(deployment)
        kube.wait_rollout(deployment, args.timeout)
    log(
        "info",
        "timetable_update_succeeded",
        plan_version=_plan_version(status),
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
    p.add_argument("--setup-deployment", default=env("SETUP_DEPLOYMENT", "raildbsetup"))
    p.add_argument(
        "--setup-status-url",
        default=env(
            "SETUP_STATUS_URL", "http://raildbsetup-service:8003/api/v1/setup/status"
        ),
    )
    p.add_argument(
        "--restart-after",
        nargs="*",
        default=env("RESTART_AFTER", "simulation").split(),
        help="deployments restarted after a successful load",
    )
    p.add_argument("--timeout", type=int, default=int(env("STEP_TIMEOUT_S", "900")))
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
