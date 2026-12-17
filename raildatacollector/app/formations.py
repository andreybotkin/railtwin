"""SRT TTS View v3. Only request trainConsist with authorized API access."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import TYPE_CHECKING, Any

import aiohttp

from railtwin_core.contracts.trajectory import Formation, Vehicle
from railtwin_core.formations import FormationStore
from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import SecretStr
    from redis.asyncio import Redis

logger = get_logger(__name__)


def parse_runs(payload: Any) -> dict[str, str]:
    rows = payload.get("data") if isinstance(payload, dict) else payload
    runs: dict[str, set[str]] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or str(row.get("cancel_flag")) == "1":
            continue
        number = str(row.get("train_code") or "").strip()
        try:
            day = date.fromisoformat(str(row.get("started_on")).split("T")[0])
            raw_hash = str(row.get("runhash") or "").strip()
            if not raw_hash:
                continue
            run = Formation(runhash=raw_hash)
        except ValueError:
            continue
        if number and run.runhash:
            runs.setdefault(f"{number}:{day}", set()).add(run.runhash)
    return {key: next(iter(ids)) for key, ids in runs.items() if len(ids) == 1}


def vehicle(car: dict[str, Any]) -> Vehicle:
    if not car or not set(car).intersection(
        {
            "is_loco",
            "use_type_name",
            "bogey_name",
            "pax_class",
            "pax_berth",
            "aircon_flag",
            "cargo_type_name",
            "pax_label_en",
            "pax_label_th",
        }
    ):
        raise ValueError("Missing vehicle data")
    details = {
        "position": car.get("position"),
        "bogey_name": car.get("bogey_name") or None,
        "number": str(car.get("car_number") or "") or None,
    }
    if str(car.get("is_loco", "0")).lower() in {"true", "1"}:
        return Vehicle.model_validate({**details, "kind": "locomotive"})
    use = str(car.get("use_type_name") or "")
    kind = {"1": "seat", "2": "sleeper", "3": "mixed"}.get(str(car.get("pax_berth")))
    if not kind:
        for term, value in (
            ("เสบียง", "dining"),
            ("สัมภาระ", "baggage"),
            ("พรร.", "crew"),
            ("ไฟฟ้า", "power"),
            ("โดยสาร", "passenger"),
            ("สินค้า", "freight"),
            ("เปล่า", "empty"),
        ):
            if term in use:
                kind = value
                break
        else:
            if str(car.get("bogey_name")).startswith(("บพห", "บสพ")):
                kind = "baggage"
            elif car.get("cargo_type_name"):
                kind = "freight"
            elif car.get("pax_class") or car.get("aircon_flag") is not None:
                kind = "passenger"
            else:
                kind = "coach"
    return Vehicle.model_validate(
        {
            "kind": kind,
            **details,
            "seats": car.get("seat"),
            "travel_class": str(car.get("pax_class") or "") or None,
            "aircon": {"1": True, "0": False}.get(str(car.get("aircon_flag"))),
            "label_en": car.get("pax_label_en"),
            "label_th": car.get("pax_label_th"),
        }
    )


def _parse_changes(
    raw_changes: Any,
) -> tuple[set[str], str | None, str | None]:
    if not isinstance(raw_changes, list) or not raw_changes:
        return set(), None, None
    changed_numbers: set[str] = set()
    parts_en: list[str] = []
    parts_th: list[str] = []
    for item in raw_changes:
        if not isinstance(item, dict):
            continue
        change_type = str(item.get("type") or "").strip()
        if change_type == "no_dining":
            parts_en.append("Dining car not in service on this trip")
            parts_th.append("ตู้เสบียง งดให้บริการเที่ยวนี้")
            continue
        cars_raw = str(item.get("cars") or "").strip()
        if cars_raw:
            for num in cars_raw.split(","):
                cleaned = num.strip()
                if cleaned:
                    changed_numbers.add(cleaned)
        from_en = str(item.get("from_en") or item.get("from_th") or "").strip()
        to_en = str(item.get("to_en") or item.get("to_th") or "").strip()
        from_th = str(item.get("from_th") or from_en).strip()
        to_th = str(item.get("to_th") or to_en).strip()
        if cars_raw and to_en:
            parts_en.append(
                f"Car {cars_raw}: {from_en} → {to_en}"
                if from_en
                else f"Car {cars_raw}: {to_en}"
            )
        if cars_raw and to_th:
            parts_th.append(
                f"คันที่ {cars_raw}: เดิม {from_th} → {to_th}"
                if from_th
                else f"คันที่ {cars_raw}: {to_th}"
            )
    return (
        changed_numbers,
        "; ".join(parts_en) if parts_en else None,
        "; ".join(parts_th) if parts_th else None,
    )


def parse_formation(runhash: str, data: Any) -> Formation:
    cars = data.get("cars") if isinstance(data, dict) else None
    if (
        not isinstance(cars, list)
        or not 1 <= len(cars) <= 100
        or not all(isinstance(c, dict) for c in cars)
    ):
        raise ValueError("Invalid trainConsist response")
    if data.get("count", len(cars)) != len(cars):
        raise ValueError("Incomplete trainConsist list")
    changed_numbers, notice_en, notice_th = _parse_changes(data.get("changes"))
    vehicles = [vehicle(c) for c in cars]
    if changed_numbers:
        vehicles = [
            v.model_copy(update={"changed": True})
            if v.number and v.number in changed_numbers
            else v
            for v in vehicles
        ]
    positions = [v.position for v in vehicles]
    if any(pos is not None for pos in positions):
        if None in positions or len(set(positions)) != len(vehicles):
            raise ValueError("Ambiguous vehicle positions")
        vehicles.sort(key=lambda v: v.position or 0)
    return Formation(
        latest_station=data.get("latest_station") or None,
        runhash=runhash,
        source="plan" if data.get("source") == "plan" else "tts",
        vehicles=vehicles,
        notice_en=notice_en,
        notice_th=notice_th,
    )


async def collect_formations(
    redis: Redis,
    runs: dict[str, str],
    token: SecretStr | None,
    directory: Path | None = None,
) -> None:
    snapshot = {key: Formation(runhash=h) for key, h in runs.items()}
    if directory:
        for key, run in snapshot.items():
            if not run.runhash:
                continue
            # Only accept exports for the exact active run. The validated
            # runhash cannot contain file separators or dots.
            path = directory / f"{run.runhash}.json"
            try:
                raw = await asyncio.to_thread(path.read_bytes)
                snapshot[key] = parse_formation(run.runhash, json.loads(raw))
            except FileNotFoundError:
                continue
            except ValueError, OSError:
                logger.warning("tts_invalid_export", run=key)
    if token:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=6),
            headers={"Authorization": "Bearer " + token.get_secret_value()},
        ) as client:
            deadline = asyncio.get_running_loop().time() + 90
            for key, h in runs.items():
                if snapshot[key].vehicles:
                    continue
                if asyncio.get_running_loop().time() >= deadline:
                    break
                try:
                    async with client.get(
                        "https://ttsview.railway.co.th/ttsAPI/public/trainConsist",
                        params={"qParam": h},
                        allow_redirects=False,
                    ) as response:
                        if response.status in (401, 403, 429) or response.status >= 500:
                            logger.warning(
                                "tts_formation_unavailable", status=response.status
                            )
                            break
                        if response.status == 200:
                            snapshot[key] = parse_formation(h, await response.json())
                except ValueError:
                    logger.warning("tts_invalid_formation", run=key)
                except aiohttp.ClientError, TimeoutError:
                    logger.warning("tts_formation_request_failed")
                    break
                await asyncio.sleep(0.5)
    await FormationStore(redis).replace(snapshot)
    logger.info(
        "tts_formations",
        runs=len(runs),
        with_vehicles=sum(bool(f.vehicles) for f in snapshot.values()),
    )
