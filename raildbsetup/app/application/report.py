"""Human-readable end-of-run report.

Printed to stderr so an operator running the job (``kubectl logs``, ``docker
compose run``) sees which source records need fixing; the counts are also
logged as one structured event for alerting.
"""

from __future__ import annotations

import sys
from typing import Any

from railtwin_core.observability.logging import get_logger

logger = get_logger(__name__)

_MAX_ITEMS = 50
_MAX_UNIQUE_NAMES = 80


#: Unresolved station names quoted in the load report.
_REPORT_SAMPLE = 20


def load_report(
    succeeded: bool,
    failed_step: str | None,
    schedules: dict[str, Any],
    movement_plans: dict[str, Any] | None,
) -> dict[str, Any]:
    """The machine-readable outcome of a load, for the ``setup_report`` log line.

    The timetable-updater reads it from the Job's log to judge a reload, so
    its shape is a contract: counts, not lists, apart from a sample of the
    unresolved names.
    """
    plans = movement_plans or {}
    unresolved = schedules.get("unresolved_stations") or []
    names = sorted({str(u.get("station_name") or "") for u in unresolved})
    return {
        "succeeded": succeeded,
        "failed_step": failed_step,
        "results": {
            "schedules": {
                "success": bool(schedules.get("success")),
                "error": schedules.get("error"),
                "trains_loaded": int(schedules.get("trains_loaded") or 0),
                "validation_errors": len(schedules.get("validation_errors") or []),
                "unresolved_stations": len(unresolved),
                "unresolved_names": names[:_REPORT_SAMPLE],
                "failed_trains": len(schedules.get("failed_trains") or []),
            },
            "movement_plans": {
                "success": bool(plans.get("success")),
                "error": plans.get("error"),
                "plans_ready": int(plans.get("plans_ready") or 0),
                "plans_degraded": int(plans.get("plans_degraded") or 0),
                "plans_invalid": int(plans.get("plans_invalid") or 0),
                "plan_version": plans.get("plan_version"),
            },
        },
    }


def print_issue_summary(
    railroad: dict[str, Any],
    topology: dict[str, Any],
    schedules: dict[str, Any],
    movement_plans: dict[str, Any] | None = None,
) -> None:
    """Print a human-readable list of issues encountered during setup.

    Written to both structured logs (for containers) and stderr (for humans
    eyeballing ``docker-compose up`` output) so the operator can fix source
    data and re-run.
    """
    lines: list[str] = []
    lines.append("=" * 78)
    lines.append("RAILDBSETUP — end-of-run diagnostic report")
    lines.append("=" * 78)

    railroad_errors = railroad.get("validation_errors") or []
    if railroad_errors:
        lines.append(f"\n[Railroad] {len(railroad_errors)} validation issue(s):")
        for err in railroad_errors[:_MAX_ITEMS]:
            lines.append(f"  • {err}")
        if len(railroad_errors) > _MAX_ITEMS:
            lines.append(f"  … and {len(railroad_errors) - _MAX_ITEMS} more")

    unsnapped = topology.get("unsnapped_stations") or []
    if unsnapped:
        lines.append(
            f"\n[Topology] {len(unsnapped)} station(s) could not be snapped "
            "to the rail graph:"
        )
        for name in unsnapped[:_MAX_ITEMS]:
            lines.append(f"  • {name}")
        if len(unsnapped) > _MAX_ITEMS:
            lines.append(f"  … and {len(unsnapped) - _MAX_ITEMS} more")

    disconnected = topology.get("disconnected_station_count") or 0
    if disconnected:
        lines.append(
            f"\n[Topology] {disconnected} station(s) not on the main component."
        )

    schedule_validation = schedules.get("validation_errors") or []
    if schedule_validation:
        lines.append(
            f"\n[Schedules] {len(schedule_validation)} train validation error(s):"
        )
        for err in schedule_validation[:_MAX_ITEMS]:
            lines.append(f"  • {err}")
        if len(schedule_validation) > _MAX_ITEMS:
            lines.append(f"  … and {len(schedule_validation) - _MAX_ITEMS} more")

    unresolved = schedules.get("unresolved_stations") or []
    if unresolved:
        by_train: dict[str, list[str]] = {}
        for item in unresolved:
            key = item.get("train_number") or "<unknown>"
            by_train.setdefault(key, []).append(item.get("station_name") or "")
        unique_stations = sorted(
            {item.get("station_name") or "" for item in unresolved}
        )
        lines.append(
            f"\n[Schedules] {len(unresolved)} unresolved station "
            f"reference(s) across {len(by_train)} train(s); "
            f"{len(unique_stations)} unique name(s):"
        )
        for name in unique_stations[:_MAX_UNIQUE_NAMES]:
            hits = sum(1 for item in unresolved if item.get("station_name") == name)
            lines.append(f"  • {name}  ×{hits}")
        if len(unique_stations) > _MAX_UNIQUE_NAMES:
            lines.append(
                f"  … and {len(unique_stations) - _MAX_UNIQUE_NAMES} more unique names"
            )

    failed = schedules.get("failed_trains") or []
    if failed:
        lines.append(f"\n[Schedules] {len(failed)} train(s) failed to save:")
        for item in failed[:_MAX_ITEMS]:
            lines.append(
                f"  • #{item.get('train_number', '?')} — {item.get('error', '')}"
            )
        if len(failed) > _MAX_ITEMS:
            lines.append(f"  … and {len(failed) - _MAX_ITEMS} more")

    if movement_plans:
        mp_error = movement_plans.get("error")
        if mp_error:
            lines.append(f"\n[MovementPlans] Build failed: {mp_error}")
        else:
            ready = movement_plans.get("plans_ready", 0)
            degraded = movement_plans.get("plans_degraded", 0)
            invalid = movement_plans.get("plans_invalid", 0)
            top_codes = movement_plans.get("top_warning_codes") or []
            lines.append(
                f"\n[MovementPlans] {ready} ready, {degraded} degraded, "
                f"{invalid} invalid plan(s) across "
                f"{movement_plans.get('trains_seen', 0)} train(s)."
            )
            if top_codes:
                lines.append(f"  Top warning codes: {', '.join(top_codes)}")

    if len(lines) == 3:
        lines.append("\nNo issues detected. All source data imported cleanly.")

    lines.append("=" * 78)
    banner = "\n".join(lines)
    print(banner, file=sys.stderr, flush=True)  # noqa: T201
    logger.info(
        "raildbsetup diagnostic summary",
        railroad_validation_errors=len(railroad_errors),
        topology_unsnapped=len(unsnapped),
        topology_disconnected=disconnected,
        schedule_validation_errors=len(schedule_validation),
        schedule_unresolved_stations=len(unresolved),
        schedule_failed_trains=len(failed),
    )
