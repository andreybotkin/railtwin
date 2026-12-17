"""The load report the timetable-updater reads, and where timetables come from."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.application.report import load_report
from app.config import Settings

if TYPE_CHECKING:
    from pathlib import Path


def test_schedules_load_from_the_live_dir_only_when_it_holds_timetables(
    tmp_path: Path,
) -> None:
    bundled = tmp_path / "raw"
    live = tmp_path / "live"
    bundled.mkdir()
    live.mkdir()

    def source(live_dir: Path | None) -> Path:
        return Settings(
            schedule_raw_dir=bundled, schedule_live_dir=live_dir
        ).schedule_source_dir

    assert source(None) == bundled
    assert source(tmp_path / "missing") == bundled
    assert source(live) == bundled  # an empty (optional) ConfigMap mount
    (live / "northern_train7.json").write_text("{}", encoding="utf-8")
    assert source(live) == live


def test_load_report_counts_problems_and_samples_unresolved_names() -> None:
    report = load_report(
        False,
        "schedules",
        {
            "success": False,
            "trains_loaded": 3,
            "validation_errors": ["Train 1: bad"],
            "unresolved_stations": [
                {"station_name": "Tha Khae", "train_number": "201"},
                {"station_name": "Tha Khae", "train_number": "202"},
                {"station_name": "Ban Pa Wai", "train_number": "201"},
            ],
            "failed_trains": [],
        },
        None,
    )

    assert report["succeeded"] is False
    assert report["failed_step"] == "schedules"
    sched = report["results"]["schedules"]
    assert sched["validation_errors"] == 1
    assert sched["unresolved_stations"] == 3
    assert sched["unresolved_names"] == ["Ban Pa Wai", "Tha Khae"]
    assert sched["failed_trains"] == 0
    plans = report["results"]["movement_plans"]
    assert plans == {
        "success": False,
        "error": None,
        "plans_ready": 0,
        "plans_degraded": 0,
        "plans_invalid": 0,
        "plan_version": None,
    }
