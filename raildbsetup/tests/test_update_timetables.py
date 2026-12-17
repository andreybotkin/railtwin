"""Tests for scripts/update_timetables.py (the weekly timetable CronJob)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_SCRIPT = Path(__file__).parents[1] / "scripts" / "update_timetables.py"
_spec = importlib.util.spec_from_file_location("update_timetables", _SCRIPT)
assert _spec is not None
assert _spec.loader is not None
upd = importlib.util.module_from_spec(_spec)
sys.modules["update_timetables"] = upd
_spec.loader.exec_module(upd)


def _train(*stops: tuple[str, str, str], name: str = "Local No. 1") -> dict[str, Any]:
    return {
        "name": name,
        "timetable": [
            {"station": s, "arrival": a, "departure": d} for s, a, d in stops
        ],
    }


def _text(train: dict[str, Any]) -> str:
    return json.dumps(train, ensure_ascii=False, indent=2) + "\n"


def _ok(_name: str, _text: str) -> list[str]:
    return []


OLD = _train(
    ("Bangkok", "-", "06:00"),
    ("Tha Chang South", "07:00", "07:01"),
    ("Surat Thani", "08:00", "-"),
)


def test_keep_station_names_restores_curated_names_and_takes_new_times() -> None:
    new = _train(
        ("Bangkok (Hua Lamphong)", "-", "06:10"),
        ("Tha Chang", "07:10", "07:11"),
        ("Surat Thani", "08:10", "-"),
    )

    merged = upd.keep_station_names(OLD, new)

    assert [s["station"] for s in merged["timetable"]] == [
        "Bangkok",
        "Tha Chang South",
        "Surat Thani",
    ]
    assert [s["departure"] for s in merged["timetable"]] == ["06:10", "07:11", "-"]
    assert new["timetable"][1]["station"] == "Tha Chang"  # input untouched


def test_keep_station_names_keeps_inserted_upstream_stops() -> None:
    new = _train(
        ("Bangkok", "-", "06:00"),
        ("New Halt", "06:30", "06:31"),
        ("Tha Chang", "07:00", "07:01"),
        ("Surat Thani", "08:00", "-"),
    )

    merged = upd.keep_station_names(OLD, new)

    names = [s["station"] for s in merged["timetable"]]
    assert names == ["Bangkok", "New Halt", "Tha Chang South", "Surat Thani"]


def test_merge_classifies_every_train() -> None:
    current = {
        "southern_train1.json": _text(OLD),
        "southern_train2.json": _text(OLD),
        "southern_train3.json": _text(OLD),
        "southern_train4.json": _text(OLD),
        "southern_train5.json": _text(OLD),
    }
    retimed = _train(
        ("Bangkok", "-", "06:05"),
        ("Tha Chang", "07:05", "07:06"),
        ("Surat Thani", "08:05", "-"),
    )
    renamed_only = _train(
        ("Bangkok (Hua Lamphong)", "-", "06:00"),
        ("Tha Chang", "07:00", "07:01"),
        ("Surat Thani", "08:00", "-"),
    )
    upstream = upd.Upstream(
        files={
            "southern_train1.json": _text(retimed),  # changed
            "southern_train2.json": _text(renamed_only),  # unchanged after merge
            "southern_train3.json": _text(retimed),  # broken upstream
            "southern_train9.json": _text(retimed),  # new
        },
        errors={"southern_train4.json": "HTTP 503"},  # unreachable
        probed=10,
    )  # train5: 404 upstream -> removed

    def validate(name: str, _text: str) -> list[str]:
        return ["non-positive travel time"] if name == "southern_train3.json" else []

    result = upd.merge(current, upstream, validate)

    assert result.changed == ["southern_train1.json"]
    assert result.added == ["southern_train9.json"]
    assert result.removed == ["southern_train5.json"]
    assert result.kept_unreachable == ["southern_train4.json"]
    assert list(result.kept_previous) == ["southern_train3.json"]
    assert result.files["southern_train2.json"] == current["southern_train2.json"]
    assert result.files["southern_train3.json"] == current["southern_train3.json"]
    assert "southern_train5.json" not in result.files
    stations = json.loads(result.files["southern_train1.json"])["timetable"]
    assert stations[1] == {
        "station": "Tha Chang South",
        "arrival": "07:05",
        "departure": "07:06",
    }


def test_merge_without_changes_reports_none() -> None:
    current = {"southern_train1.json": _text(OLD)}
    upstream = upd.Upstream(files=dict(current), probed=1)

    result = upd.merge(current, upstream, _ok)

    assert not result.has_changes
    assert result.files == current


def test_merge_skips_invalid_new_train() -> None:
    upstream = upd.Upstream(files={"eastern_train7.json": _text(OLD)}, probed=1)

    result = upd.merge({}, upstream, lambda _n, _t: ["bad"])

    assert result.files == {}
    assert result.skipped_new == {"eastern_train7.json": ["bad"]}


def test_check_upstream_rejects_an_outage() -> None:
    current = {f"southern_train{i}.json": "{}" for i in range(100)}
    upstream = upd.Upstream(
        files={f"southern_train{i}.json": "{}" for i in range(50)}, probed=900
    )

    with pytest.raises(upd.UpdateError, match="too few"):
        upd.check_upstream(current, upstream)


def test_check_upstream_rejects_many_fetch_errors() -> None:
    upstream = upd.Upstream(
        files={"a_train1.json": "{}"},
        errors={f"a_train{i}.json": "timeout" for i in range(200)},
        probed=900,
    )

    with pytest.raises(upd.UpdateError, match="fetch errors"):
        upd.check_upstream({"a_train1.json": "{}"}, upstream)


def test_check_merge_rejects_mass_removal() -> None:
    result = upd.MergeResult(removed=[f"x_train{i}.json" for i in range(11)])

    with pytest.raises(upd.UpdateError, match="disappeared"):
        upd.check_merge(result)


def _status(
    *, loaded: int = 128, invalid: int = 0, degraded: int = 0, **sched: Any
) -> dict[str, Any]:
    """A ``setup_report`` as raildbsetup logs it."""
    return {
        "succeeded": True,
        "failed_step": None,
        "results": {
            "schedules": {
                "success": True,
                "trains_loaded": loaded,
                "validation_errors": 0,
                "unresolved_stations": 0,
                "failed_trains": 0,
                **sched,
            },
            "movement_plans": {
                "success": True,
                "plans_invalid": invalid,
                "plans_degraded": degraded,
                "plan_version": "v2",
            },
        },
    }


def test_load_problems_accepts_a_clean_load() -> None:
    assert upd.load_problems(_status(), _status(loaded=126), 128) == []


def test_load_problems_flags_regressions() -> None:
    problems = upd.load_problems(
        _status(loaded=123, invalid=9, validation_errors=["Train 279: ..."]),
        _status(loaded=126),
        128,
    )

    assert "loaded 123 trains, expected 128" in problems
    assert any(p.startswith("validation_errors") for p in problems)
    assert "plans_invalid rose from 0 to 9" in problems


def test_load_problems_tolerates_pre_existing_invalid_plans() -> None:
    assert upd.load_problems(_status(invalid=2), _status(invalid=2), 128) == []


def test_importer_validator_matches_the_importer(tmp_path: Path) -> None:
    validate = upd.importer_validator()
    good = _train(
        ("Ban Kradon", "-", "06:56"),
        ("Nong Khai Nam", "06:59", "07:00"),
    )
    broken = _train(
        ("Sakaeo Govt Center", "16:54", "16:55"),
        ("Tha Kasem", "16:41", "16:42"),
    )

    assert validate("northeastern_train430.json", _text(good)) == []
    errors = validate("eastern_train279.json", _text(broken))
    assert any("non-positive travel time" in e for e in errors)


def test_local_run_merges_into_output_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "raw"
    src.mkdir()
    (src / "southern_train1.json").write_text(_text(OLD), encoding="utf-8")
    retimed = _train(
        ("Bangkok", "-", "06:05"),
        ("Tha Chang", "07:05", "07:06"),
        ("Surat Thani", "08:05", "-"),
    )
    monkeypatch.setattr(
        upd,
        "fetch_upstream",
        lambda *_: upd.Upstream(
            files={"southern_train1.json": _text(retimed)}, probed=1
        ),
    )
    out = tmp_path / "out"

    assert upd.main(["--local-dir", str(src), "--output-dir", str(out)]) == 0

    merged = json.loads((out / "southern_train1.json").read_text(encoding="utf-8"))
    assert merged["timetable"][1]["station"] == "Tha Chang South"


def test_main_logs_failures_as_json_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "southern_train1.json").write_text(_text(OLD), encoding="utf-8")

    def outage(*_: Any) -> Any:
        raise OSError("network unreachable")

    monkeypatch.setattr(upd, "fetch_upstream", outage)

    code = upd.main(["--local-dir", str(tmp_path), "--output-dir", str(tmp_path)])

    assert code == 1
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["level"] == "error"
    assert last["event"] == "timetable_update_failed"
    assert "network unreachable" in last["reason"]


def test_new_train_gets_learned_curated_names() -> None:
    current = {"southern_train1.json": _text(OLD)}
    upstream_old = _train(
        ("Bangkok", "-", "06:00"),
        ("Tha Chang", "07:00", "07:01"),
        ("Surat Thani", "08:00", "-"),
    )
    brand_new = _train(
        ("Bangkok", "-", "20:00"),
        ("Tha Chang", "21:00", "21:01"),
        ("Surat Thani", "22:00", "-"),
    )
    northeastern = _train(("Tha Chang", "-", "05:00"), ("Khon Kaen", "06:00", "-"))
    upstream = upd.Upstream(
        files={
            "southern_train1.json": _text(upstream_old),
            "southern_train173.json": _text(brand_new),
            "northeastern_train5.json": _text(northeastern),
        },
        probed=3,
    )

    result = upd.merge(current, upstream, _ok)

    new_names = [
        s["station"]
        for s in json.loads(result.files["southern_train173.json"])["timetable"]
    ]
    assert new_names == ["Bangkok", "Tha Chang South", "Surat Thani"]
    # The alias is per line: a northeastern "Tha Chang" is not renamed.
    ne = json.loads(result.files["northeastern_train5.json"])["timetable"]
    assert ne[0]["station"] == "Tha Chang"


def test_learn_aliases_drops_ambiguous_names() -> None:
    a = _train(("X", "-", "06:00"), ("Tha Chang South", "07:00", "-"))
    b = _train(("X", "-", "06:00"), ("Tha Chang Other", "07:00", "-"))
    up = _train(("X", "-", "06:00"), ("Tha Chang", "07:00", "-"))

    aliases = upd.learn_aliases(
        {"southern_train1.json": _text(a), "southern_train2.json": _text(b)},
        {"southern_train1.json": _text(up), "southern_train2.json": _text(up)},
    )

    assert ("southern", "Tha Chang") not in aliases


def test_aliases_do_not_rename_stops_whose_name_is_unchanged() -> None:
    # Train 1 teaches ("eastern", "Khlong X") -> "Klong X"; train 2 already
    # uses "Khlong X" in our data and must keep it.
    ours_1 = _train(("A", "-", "06:00"), ("Klong X", "07:00", "-"))
    ours_2 = _train(("A", "-", "09:00"), ("Khlong X", "10:00", "-"))
    up_1 = _train(("A", "-", "06:00"), ("Khlong X", "07:00", "-"))
    up_2 = _train(("A", "-", "09:05"), ("Khlong X", "10:05", "-"))
    current = {
        "eastern_train1.json": _text(ours_1),
        "eastern_train2.json": _text(ours_2),
    }
    upstream = upd.Upstream(
        files={"eastern_train1.json": _text(up_1), "eastern_train2.json": _text(up_2)},
        probed=2,
    )

    result = upd.merge(current, upstream, _ok)

    stops = json.loads(result.files["eastern_train2.json"])["timetable"]
    assert stops[1] == {"station": "Khlong X", "arrival": "10:05", "departure": "-"}
    assert result.changed == ["eastern_train2.json"]


class FakeKube:
    """In-memory stand-in for the Kubernetes API used by run_cluster.

    Each reload Job created takes the next entry of ``loads`` as the
    ``setup_report`` its pod logs; ``None`` leaves no report.
    """

    def __init__(
        self, live: dict[str, str], loads: list[dict[str, Any] | None]
    ) -> None:
        self.cms: dict[str, dict[str, Any]] = {
            "railtwin-schedule-raw": self._cm("railtwin-schedule-raw", live),
            "railtwin-schedule-raw-previous": self._cm(
                "railtwin-schedule-raw-previous", {}
            ),
        }
        self.loads = list(loads)
        self.jobs: dict[str, dict[str, Any]] = {}
        self.logs: dict[str, str] = {}
        self.data_at_reload: list[dict[str, str]] = []

    @staticmethod
    def _cm(
        name: str, data: dict[str, str], annotations: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return {
            "metadata": {
                "name": name,
                "resourceVersion": "1",
                "annotations": dict(annotations or {}),
            },
            "data": data,
        }

    def get_configmap(self, name: str) -> dict[str, Any]:
        return json.loads(json.dumps(self.cms[name]))

    def replace_configmap_data(
        self,
        configmap: dict[str, Any],
        data: dict[str, str],
        annotations: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        name = configmap["metadata"]["name"]
        merged = {**configmap["metadata"].get("annotations", {}), **(annotations or {})}
        self.cms[name] = self._cm(name, dict(data), merged)
        return self.get_configmap(name)

    def get_job(self, name: str) -> dict[str, Any] | None:
        return self.jobs.get(name)

    def create_job(self, manifest: dict[str, Any]) -> None:
        name = manifest["metadata"]["name"]
        self.data_at_reload.append(dict(self.cms["railtwin-schedule-raw"]["data"]))
        report = self.loads.pop(0)
        self.jobs[name] = {"manifest": manifest, "status": {"succeeded": 1}}
        line = {"event": "setup_report", "level": "info", "report": report}
        self.logs[name] = "=== banner on stderr ===\n" + (
            json.dumps(line) if report else ""
        )

    def job_log(self, job: str) -> str:
        return self.logs.get(job, "")

    @property
    def reloads(self) -> list[str]:
        return [name.split("-")[2] for name in self.jobs]


RETIMED = _train(
    ("Bangkok", "-", "06:05"),
    ("Tha Chang", "07:05", "07:06"),
    ("Surat Thani", "08:05", "-"),
)


def _cluster(
    monkeypatch: pytest.MonkeyPatch,
    loads: list[dict[str, Any] | None],
    *,
    baseline: dict[str, Any] | None = None,
) -> tuple[FakeKube, Any]:
    """Live data = OLD as train 1; upstream retimes it (a real change)."""
    live = {"southern_train1.json": _text(OLD)}
    kube = FakeKube(live, loads)
    if baseline is not None:
        cm = kube.cms["railtwin-schedule-raw"]
        cm["metadata"]["annotations"][upd.REPORT_ANNOTATION] = json.dumps(baseline)
    monkeypatch.setattr(upd, "Kube", lambda _ns: kube)
    monkeypatch.setattr(
        upd,
        "fetch_upstream",
        lambda *_: upd.Upstream(
            files={"southern_train1.json": _text(RETIMED)}, probed=1
        ),
    )
    monkeypatch.setattr(upd, "importer_validator", lambda: _ok)
    return kube, live


def _events(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_cluster_run_publishes_and_reloads(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(monkeypatch, [_status(loaded=1)], baseline=_status(loaded=1))

    assert upd.main([]) == 0

    live_cm = kube.cms["railtwin-schedule-raw"]
    published = live_cm["data"]["southern_train1.json"]
    assert json.loads(published)["timetable"][1]["station"] == "Tha Chang South"
    assert kube.cms["railtwin-schedule-raw-previous"]["data"] == live
    assert kube.reloads == ["update"]
    # The reload saw the new data, and its report is stored for next time.
    assert kube.data_at_reload == [live_cm["data"]]
    stored = json.loads(live_cm["metadata"]["annotations"][upd.REPORT_ANNOTATION])
    assert stored == _status(loaded=1)
    assert _events(capsys)[-1]["event"] == "timetable_update_succeeded"


def test_cluster_run_measures_a_baseline_first_when_none_is_stored(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(
        monkeypatch, [_status(loaded=1, invalid=2), _status(loaded=1, invalid=2)]
    )

    assert upd.main([]) == 0

    assert kube.reloads == ["baseline", "update"]
    assert kube.data_at_reload[0] == live  # the baseline ran on the old data
    events = [e["event"] for e in _events(capsys)]
    assert "timetable_baseline_measured" in events


def test_cluster_run_rolls_back_a_regression(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(
        monkeypatch,
        [_status(loaded=1, invalid=3), _status(loaded=1)],
        baseline=_status(loaded=1),
    )

    assert upd.main([]) == 1

    live_cm = kube.cms["railtwin-schedule-raw"]
    assert live_cm["data"] == live
    assert kube.reloads == ["update", "rollback"]
    assert kube.data_at_reload[1] == live
    stored = json.loads(live_cm["metadata"]["annotations"][upd.REPORT_ANNOTATION])
    assert stored == _status(loaded=1)  # the baseline, not the bad load
    events = _events(capsys)
    errors = [e["event"] for e in events if e["level"] == "error"]
    assert errors == ["timetable_update_regression", "timetable_update_rolled_back"]
    assert "plans_invalid rose from 0 to 3" in events[-1]["problems"]


def test_cluster_run_rolls_back_when_the_reload_leaves_no_report(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(
        monkeypatch, [None, _status(loaded=1)], baseline=_status(loaded=1)
    )

    assert upd.main([]) == 1

    assert kube.cms["railtwin-schedule-raw"]["data"] == live
    assert kube.reloads == ["update", "rollback"]
    assert _events(capsys)[-1]["event"] == "timetable_update_rolled_back"


def test_cluster_run_reports_a_failed_rollback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = {**_status(loaded=1), "succeeded": False, "failed_step": "schedules"}
    _cluster(
        monkeypatch,
        [_status(loaded=1, invalid=3), broken],
        baseline=_status(loaded=1),
    )

    assert upd.main([]) == 1

    last = _events(capsys)[-1]
    assert last["level"] == "error"
    assert last["event"] == "timetable_update_rollback_failed"


def test_cluster_run_without_changes_reloads_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(monkeypatch, [])
    monkeypatch.setattr(
        upd, "fetch_upstream", lambda *_: upd.Upstream(files=dict(live), probed=1)
    )

    assert upd.main([]) == 0

    assert kube.reloads == []
    assert _events(capsys)[-1]["event"] == "timetable_update_no_changes"


def test_cluster_run_waits_out_a_deploy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    kube, live = _cluster(monkeypatch, [])
    kube.jobs["raildbsetup"] = {"status": {"active": 1}}

    assert upd.main([]) == 1

    assert kube.cms["railtwin-schedule-raw"]["data"] == live
    assert "deploy is running" in _events(capsys)[-1]["reason"]


def test_setup_job_mounts_the_live_timetables() -> None:
    job = upd.SetupJob(image="img:1", configmap="railtwin-schedule-raw")

    manifest = upd.setup_job_manifest("timetable-reload-update-1", job, 600)

    pod = manifest["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert container["args"] == ["all"]
    assert {"name": "SCHEDULE_LIVE_DIR", "value": "/schedule-live"} in container["env"]
    mount = next(m for m in container["volumeMounts"] if m["name"] == "schedule-live")
    assert mount["mountPath"] == "/schedule-live"
    volume = next(v for v in pod["volumes"] if v["name"] == "schedule-live")
    assert volume["configMap"]["name"] == "railtwin-schedule-raw"
    # Selected by the namespace's database-clients NetworkPolicy.
    labels = manifest["spec"]["template"]["metadata"]["labels"]
    assert labels["app.kubernetes.io/name"] == "raildbsetup"


def test_parse_setup_report_takes_the_last_report_line() -> None:
    first = {"event": "setup_report", "report": {"succeeded": False}}
    last = {"event": "setup_report", "report": {"succeeded": True}}
    log = "\n".join(
        [
            "not json",
            json.dumps({"event": "other"}),
            json.dumps(first),
            "{broken",
            json.dumps(last),
        ]
    )

    assert upd.parse_setup_report(log) == {"succeeded": True}
    assert upd.parse_setup_report("") is None


LINE_PAGE = """
<script>
  const trains = [
    { name: "7 DRC (KTW - Chiang Mai)", file: "northern/train7.json" },
\t\t\t{ name: "201 (Bangkok - Phitsanulok)", file: "northern/train201.json" },
\t\t\t{ name: "9001", file: 'northern/train9001.json' }
  ];
</script>
"""


def test_parse_line_pages_reads_the_index_select() -> None:
    html = (
        '<option value="">-- Choose a Line --</option>'
        '<option value="northern.html">Northern Line</option>'
        '<option value="mekong.html">Mekong Line</option>'
        '<option value="northern.html">again</option>'
    )

    assert upd.parse_line_pages(html) == ["northern", "mekong"]


def test_parse_train_files_finds_every_listed_train() -> None:
    assert upd.parse_train_files(LINE_PAGE) == {
        ("northern", 7),
        ("northern", 201),
        ("northern", 9001),
    }


def _fake_site(
    monkeypatch: pytest.MonkeyPatch, pages: dict[str, tuple[str | None, str | None]]
) -> list[str]:
    asked: list[str] = []

    def get(url: str) -> tuple[str | None, str | None]:
        asked.append(url)
        return pages.get(url.removeprefix(upd.BASE_URL + "/"), (None, None))

    monkeypatch.setattr(upd, "_get", get)
    return asked


def test_discover_index_reads_every_line_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_site(
        monkeypatch,
        {
            "": ('<option value="northern.html"><option value="mekong.html">', None),
            "northern.html": (LINE_PAGE, None),
            "eastern.html": (None, "HTTP 503"),
        },
    )

    index = upd.discover_index()

    assert ("northern", 201) in index.trains
    assert index.lines == ["northern"]
    assert "mekong" in index.missing
    assert index.errors == {"eastern": "HTTP 503"}


def test_fetch_upstream_asks_for_indexed_known_and_ranged_trains(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(upd, "PROBE_RANGES", {"northern": [(1, 2)]})
    monkeypatch.setattr(
        upd,
        "discover_index",
        lambda: upd.Index(trains={("northern", 201)}, lines=["northern"]),
    )
    asked: list[tuple[str, int]] = []

    def fetch_one(line: str, number: int) -> tuple[str, str | None, str | None]:
        asked.append((line, number))
        if number == 2:
            return f"{line}_train{number}.json", None, "HTTP 500"
        return f"{line}_train{number}.json", _text(OLD), None

    monkeypatch.setattr(upd, "_fetch_one", fetch_one)

    upstream = upd.fetch_upstream(["southern_train173.json", "README.md"])

    assert sorted(asked) == [
        ("northern", 1),
        ("northern", 2),
        ("northern", 201),
        ("southern", 173),
    ]
    assert upstream.probed == 4
    assert "northern_train201.json" in upstream.files
    assert upstream.errors == {"northern_train2.json": "HTTP 500"}


def test_fetch_one_treats_404_and_empty_timetables_as_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_site(
        monkeypatch,
        {
            "northern/train1.json": (_text(OLD), None),
            "northern/train2.json": ('{"timetable": []}', None),
            "northern/train3.json": ("not json", None),
        },
    )

    assert upd._fetch_one("northern", 1)[1] == _text(OLD)
    assert upd._fetch_one("northern", 2)[1:] == (None, None)
    assert upd._fetch_one("northern", 4)[1:] == (None, None)
    assert upd._fetch_one("northern", 3)[2].startswith("JSONDecodeError")


def test_log_fetch_warns_when_the_index_is_empty(
    capsys: pytest.CaptureFixture[str],
) -> None:
    upd.log_fetch(upd.Upstream(probed=1, index=upd.Index(errors={"index": "x"})))

    events = _events(capsys)
    assert [e["event"] for e in events] == [
        "timetable_index_unavailable",
        "timetable_fetch_complete",
    ]
    assert events[0]["level"] == "warning"


def test_fetch_one_strips_revision_dates_from_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    annotated = _train(
        ("Bangkok", "-", "06:00"),
        ("Ban Pa Wai", "08:05 (13-08-2025)", "08:06"),
        ("Phitsanulok", "Final Stop", "-"),
    )
    _fake_site(monkeypatch, {"northern/train304.json": (_text(annotated), None)})

    text = upd._fetch_one("northern", 304)[1]

    stops = json.loads(text)["timetable"]
    assert stops[1]["arrival"] == "08:05"
    assert stops[2]["arrival"] == "Final Stop"


def test_importer_validator_reports_a_crash_as_an_error() -> None:
    validate = upd.importer_validator()
    broken = _train(("Bangkok", "-", "06:00"), ("Rangsit", "06:xx", "-"))

    errors = validate("northern_train1.json", _text(broken))

    assert errors
    assert errors[0].startswith("importer failed: ValueError")
