"""Rolling-stock catalogue: physical consist and curated SRT formations.

Lengths are based on State Railway of Thailand rolling stock: diesel-electric
locomotives are about 20 m long, air-conditioned and sleeper coaches about
24 m, third-class coaches about 20 m. Curated vehicle formations enrich the
catalogue consist using timetable rolling-stock metadata and live TTS subtype
identifiers whenever live ``trainConsist`` data is unavailable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from railtwin_core.contracts import ConsistSpec, Formation, Vehicle

if TYPE_CHECKING:
    from collections.abc import Mapping

    from railtwin_core.contracts import LiveTrainState

_LOCOMOTIVE_LENGTH_M = 20.0

_CONSIST_BY_TYPE: dict[str, ConsistSpec] = {
    "special_express": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=12, car_length_m=24.0
    ),
    "express": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=11, car_length_m=24.0
    ),
    "rapid": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=10, car_length_m=24.0
    ),
    "sprinter": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=3, car_length_m=24.0
    ),
    "ordinary": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=8, car_length_m=20.0
    ),
    "local": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=4, car_length_m=20.0
    ),
    "commuter": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=6, car_length_m=20.0
    ),
}

DEFAULT_CONSIST: ConsistSpec = _CONSIST_BY_TYPE["ordinary"]

_CNR_SPECIAL_EXPRESS = frozenset({"9", "10", "23", "24", "25", "26", "31", "32"})
_CNR_SUBTYPES = frozenset({"uttrawithi", "isan wattana", "isan mankha", "thaksinarath"})
_DAEWOO_SPECIAL_EXPRESS = frozenset(
    {"3", "4", "7", "8", "21", "22", "39", "40", "41", "42", "43", "44"}
)
_DAEWOO_4CAR = frozenset({"39", "40", "43", "44"})
_CLASSIC_SPECIAL_EXPRESS = frozenset({"13", "14", "37", "38", "45", "46"})
_DAYTIME_DMU_EXPRESS = frozenset({"71", "72", "75", "76"})
_SLEEPER_EXPRESS = frozenset({"51", "52", "83", "84", "85", "86"})
_SLEEPER_RAPID = frozenset(
    {
        "107",
        "108",
        "109",
        "133",
        "134",
        "139",
        "140",
        "167",
        "168",
        "169",
        "170",
        "171",
        "172",
        "173",
        "174",
    }
)
_BORDER_SHUTTLES = frozenset({"947", "948", "949", "950"})
_RHN_LOCAL_NUMBERS = frozenset(str(n) for n in range(415, 441))


def _loco() -> Vehicle:
    return Vehicle(kind="locomotive", position=1)


def _seat(
    pos: int | None, cls: str, *, aircon: bool, number: str | None = None
) -> Vehicle:
    return Vehicle(
        kind="seat",
        position=pos,
        number=number,
        travel_class=cls,
        aircon=aircon,
    )


def _sleeper(
    pos: int | None, cls: str, *, aircon: bool = True, number: str | None = None
) -> Vehicle:
    return Vehicle(
        kind="sleeper",
        position=pos,
        number=number,
        travel_class=cls,
        aircon=aircon,
    )


def _service(
    pos: int | None,
    kind: str,
    *,
    aircon: bool | None = None,
) -> Vehicle:
    return Vehicle(kind=kind, position=pos, aircon=aircon)  # type: ignore[arg-type]


def _numbered(vehicles: list[Vehicle]) -> list[Vehicle]:
    return [v.model_copy(update={"position": i + 1}) for i, v in enumerate(vehicles)]


def _cnr_sleeper_vehicles() -> list[Vehicle]:
    cars: list[Vehicle] = [
        _loco(),
        _service(2, "power"),
        _sleeper(3, "1", number="1"),
    ]
    for idx in range(2, 7):
        cars.append(_sleeper(idx + 2, "2", number=str(idx)))
    cars.append(_service(8, "dining", aircon=True))
    for idx in range(7, 12):
        cars.append(_sleeper(idx + 2, "2", number=str(idx)))
    return cars


def _classic_special_express_vehicles() -> list[Vehicle]:
    cars: list[Vehicle] = [
        _loco(),
        _service(2, "power"),
        _sleeper(3, "1", number="1"),
    ]
    for idx in range(2, 7):
        cars.append(_sleeper(idx + 2, "2", number=str(idx)))
    cars.append(_service(8, "dining", aircon=True))
    cars.extend(
        [
            _seat(9, "2", aircon=False, number="7"),
            _seat(10, "2", aircon=False, number="8"),
            _seat(11, "3", aircon=False, number="9"),
            _seat(12, "3", aircon=False, number="10"),
            _seat(13, "3", aircon=False, number="11"),
        ]
    )
    return cars


def _sleeper_express_vehicles(*, include_first: bool) -> list[Vehicle]:
    cars: list[Vehicle] = [_loco(), _service(2, "baggage")]
    if include_first:
        cars.append(_sleeper(3, "1"))
    cars.extend(_sleeper(None, "2") for _ in range(4))
    cars.append(_service(None, "dining", aircon=False))
    cars.extend(_seat(None, "2", aircon=False) for _ in range(2))
    cars.extend(_seat(None, "3", aircon=False) for _ in range(3))
    return _numbered(cars)


def _sleeper_rapid_vehicles(*, include_dining: bool) -> list[Vehicle]:
    cars: list[Vehicle] = [_loco(), _service(2, "baggage")]
    cars.extend(_sleeper(None, "2") for _ in range(3))
    if include_dining:
        cars.append(_service(None, "dining", aircon=False))
    cars.extend(_seat(None, "2", aircon=False) for _ in range(2))
    cars.extend(_seat(None, "3", aircon=False) for _ in range(4))
    return _numbered(cars)


def _facilities_vehicles(
    norm_type: str, facilities: Mapping[str, Any]
) -> list[Vehicle]:
    classes = [str(c) for c in facilities.get("classes", [])]
    climate = str(facilities.get("climate") or "").lower()
    seating = [str(s) for s in facilities.get("seating", [])]
    dining = bool(facilities.get("dining"))
    has_sleeper = any("sleeper" in s for s in seating)
    ac_only = climate == "ac"

    cars: list[Vehicle] = [_loco(), _service(2, "baggage")]
    if "1st" in classes:
        cars.append(_sleeper(None, "1", aircon=True))
    if has_sleeper and "2nd" in classes:
        cars.extend(_sleeper(None, "2", aircon=True) for _ in range(3))
    if dining:
        cars.append(_service(None, "dining", aircon=ac_only))
    if "2nd" in classes and (not has_sleeper or "3rd" in classes or len(seating) > 1):
        cars.extend(_seat(None, "2", aircon=ac_only) for _ in range(2))
    if "3rd" in classes or len(cars) <= 2:
        count = 5 if norm_type == "rapid" else 4
        cars.extend(_seat(None, "3", aircon=False) for _ in range(count))
    return _numbered(cars)


def _default_curated_vehicles(norm_type: str) -> list[Vehicle]:
    if norm_type == "special_express":
        return _classic_special_express_vehicles()
    if norm_type == "express":
        return _sleeper_express_vehicles(include_first=False)
    if norm_type == "rapid":
        cars: list[Vehicle] = [_loco(), _service(2, "baggage")]
        cars.extend(_seat(None, "2", aircon=False) for _ in range(2))
        cars.extend(_seat(None, "3", aircon=False) for _ in range(7))
        return _numbered(cars)
    if norm_type == "commuter":
        return _numbered([_loco(), *(_seat(None, "3", aircon=False) for _ in range(6))])
    if norm_type == "local":
        return _numbered([_loco(), *(_seat(None, "3", aircon=False) for _ in range(4))])
    return _numbered(
        [
            _loco(),
            _service(2, "baggage"),
            *(_seat(None, "3", aircon=False) for _ in range(7)),
        ]
    )


def _curated_vehicles(
    norm_type: str,
    num: str,
    notes: Mapping[str, Any],
    live_state: LiveTrainState | None,
) -> list[Vehicle] | None:
    rs_type = str(notes.get("rolling_stock_type") or "").lower()
    album = str(notes.get("photoalbum") or "").lower()
    badge = str(notes.get("badge") or "").lower()
    raw_fac = notes.get("facilities")
    facilities: Mapping[str, Any] = raw_fac if isinstance(raw_fac, dict) else {}
    sub_id = live_state.train_sub_type_id if live_state else None
    sub_en = (live_state.subtype_en or "").strip().lower() if live_state else ""

    if (
        "cnr-sleeper" in album
        or sub_id == 10
        or sub_en in _CNR_SUBTYPES
        or (norm_type == "special_express" and num in _CNR_SPECIAL_EXPRESS)
    ):
        return _cnr_sleeper_vehicles()

    if (
        "daewoo dmu" in rs_type
        or norm_type == "sprinter"
        or sub_id == 11
        or (norm_type == "special_express" and num in _DAEWOO_SPECIAL_EXPRESS)
        or num in {"997", "998"}
    ):
        count = 4 if num in _DAEWOO_4CAR else 3
        return [_seat(i + 1, "2", aircon=True, number=str(i + 1)) for i in range(count)]

    if "dmu railcar" in rs_type or (
        norm_type in {"express", "rapid"} and num in _DAYTIME_DMU_EXPRESS
    ):
        return [
            _seat(1, "3", aircon=False, number="1"),
            _seat(2, "3", aircon=False, number="2"),
            _seat(3, "2", aircon=True, number="3"),
        ]

    if "rhn dmu" in rs_type or (
        norm_type in {"local", "ordinary", "commuter"} and num in _RHN_LOCAL_NUMBERS
    ):
        return [_seat(i + 1, "3", aircon=False) for i in range(3)]

    if sub_id == 9 or (
        norm_type == "special_express" and num in _CLASSIC_SPECIAL_EXPRESS
    ):
        return _classic_special_express_vehicles()

    if norm_type == "express" and ("sleeper" in badge or num in _SLEEPER_EXPRESS):
        classes = [str(c) for c in facilities.get("classes", [])]
        return _sleeper_express_vehicles(
            include_first="1st" in classes or num in {"83", "84", "85", "86"}
        )

    if norm_type == "rapid" and ("sleeper" in badge or num in _SLEEPER_RAPID):
        return _sleeper_rapid_vehicles(include_dining=bool(facilities.get("dining")))

    if num in _BORDER_SHUTTLES and norm_type in {"ordinary", "local"}:
        return _numbered([_loco(), *(_seat(None, "3", aircon=False) for _ in range(4))])

    if facilities:
        return _facilities_vehicles(norm_type, facilities)

    if notes or sub_id is not None or sub_en:
        return _default_curated_vehicles(norm_type)

    return None


def resolve_consist(
    train_type: str | None,
    *,
    train_number: str | None = None,
    service_notes: Mapping[str, Any] | None = None,
    live_state: LiveTrainState | None = None,
) -> ConsistSpec:
    """Return the consist of a train, enriched with a curated SRT formation.

    When called with only ``train_type`` (and no timetable metadata or live
    state), returns the plain catalogue :class:`ConsistSpec` without a
    ``formation`` so catalogue-only callers remain unaffected.
    """
    norm_type = (train_type or "").strip().lower()
    base = _CONSIST_BY_TYPE.get(norm_type, DEFAULT_CONSIST)

    num = (train_number or "").strip()
    notes = service_notes if isinstance(service_notes, dict) else {}
    vehicles = _curated_vehicles(norm_type, num, notes, live_state)
    if not vehicles:
        return base

    runhash = live_state.runhash if live_state and live_state.runhash else None
    return base.with_formation(
        Formation(runhash=runhash, source="curated", vehicles=vehicles)
    )
