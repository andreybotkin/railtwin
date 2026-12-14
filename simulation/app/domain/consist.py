"""Rolling-stock catalogue: the physical consist of each SRT train type.

Lengths are based on State Railway of Thailand rolling stock: diesel-electric
locomotives are about 20 m long, air-conditioned and sleeper coaches about
24 m, third-class coaches about 20 m. The values are deliberately
conservative; unknown train types fall back to the ordinary consist.
"""

from __future__ import annotations

from railtwin_core.contracts import ConsistSpec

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
    "ordinary": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=8, car_length_m=20.0
    ),
    "commuter": ConsistSpec.build(
        locomotive_length_m=_LOCOMOTIVE_LENGTH_M, car_count=6, car_length_m=20.0
    ),
}

DEFAULT_CONSIST: ConsistSpec = _CONSIST_BY_TYPE["ordinary"]


def resolve_consist(train_type: str | None) -> ConsistSpec:
    """Return the consist of a train type, defaulting to the ordinary consist.

    Timetable data is noisy, so an unexpected classifier must never crash the
    simulation.
    """
    if train_type is None:
        return DEFAULT_CONSIST
    return _CONSIST_BY_TYPE.get(train_type.strip().lower(), DEFAULT_CONSIST)
