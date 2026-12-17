"""Which station a timetable's stop name refers to.

Timetables spell stations freely ("Bangkok", "Hua Lamphong", "Ban Phachi
Jct.", "Padang Besar (Thai)"). :class:`StationCatalog` resolves a name to a
station of the network in this order:

1. the exact canonical name (so "Padang Besar" and "Padang Besar (Thai)"
   stay distinct);
2. a normalised *match key* of the name or of one of its parentheticals,
   looked up among station keys and known aliases (curated aliases win over
   ones learned earlier in the same load);
3. a fuzzy match on the match key, accepted only when it is clearly good
   (or reasonably good right after a known previous stop), and never to a
   station the train could not have reached from its previous stop in the
   time the timetable gives (``max_distance_km``). Without that limit a halt
   missing from the network resolved to a namesake hundreds of km away.
   Names that share only a common place-name prefix ("Nong Tao" and
   "Nong Don") are scored on the rest of the name.

Among equally good candidates the one on the train's own line wins, then the
one closest to the previous stop, then the shortest name. The catalog is
pure: the repository loads stations and aliases into it and persists the
aliases it learns.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from math import atan2, cos, radians, sin, sqrt
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

__all__ = [
    "MANUAL_ALIAS_KEYS",
    "AliasSource",
    "StationCandidate",
    "StationCatalog",
    "StationResolution",
    "max_hop_km",
    "normalize_station_name",
    "station_match_key",
    "station_match_variants",
]

#: Names whose match key cannot be derived from the station's own name.
MANUAL_ALIAS_KEYS = {
    "bangkok": "bangkokhualamphong",
    "bangkokkrungthepaphiwat": "krungthepaphiwatcentralterminal",
}

#: A fuzzy match must score at least this to be considered at all ...
FUZZY_MIN_SCORE = 0.74
#: ... and this to be accepted without a previous stop to anchor it.
FUZZY_CONFIDENT_SCORE = 0.84
#: Scores within this margin of the best are equally good contenders, and a
#: station on the train's own line gets this bonus.
FUZZY_TIE_MARGIN = 0.03

#: The fastest a train covers ground between two stops, and the slack added
#: for the gap between straight-line and track distance at short hops.
MAX_TRAIN_SPEED_KMH = 160.0
HOP_SLACK_KM = 5.0

#: Leading words that most Thai place names share ("village", "pond",
#: "river", "creek", ...). Two names that agree only on such a word are not
#: alike, so a fuzzy match compares what follows it.
GENERIC_PREFIXES = frozenset(
    {
        "ban",
        "bang",
        "don",
        "hua",
        "huai",
        "khao",
        "khlong",
        "khok",
        "lam",
        "mae",
        "na",
        "nam",
        "nong",
        "pak",
        "phu",
        "sala",
        "tha",
        "thung",
        "wang",
    }
)

_PARENTHETICAL = re.compile(r"\([^)]*\)")

#: ``curated`` aliases come from the reviewed station file and always win;
#: ``learned`` ones are recorded while loading timetables.
AliasSource = Literal["curated", "learned"]


def normalize_station_name(value: str) -> str:
    """ASCII, lower-case words without "station"/"halt" and punctuation."""
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ").replace("jct", "junction")
    text = re.sub(r"\bsta(?:tion)?\b", " ", text)
    text = re.sub(r"\bhalt\b", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def station_match_key(value: str) -> str:
    """The name without parentheticals, normalised and without spaces."""
    return normalize_station_name(_PARENTHETICAL.sub(" ", value)).replace(" ", "")


def station_match_variants(value: str) -> set[str]:
    """Every key the name may be known by, parentheticals included."""
    variants = {
        station_match_key(value),
        normalize_station_name(value).replace(" ", ""),
    }
    variants.update(
        station_match_key(inner) for inner in re.findall(r"\(([^)]*)\)", value)
    )
    variants.discard("")
    for variant in list(variants):
        if variant in MANUAL_ALIAS_KEYS:
            variants.add(MANUAL_ALIAS_KEYS[variant])
            break
    return variants


def _split_generic_prefix(value: str) -> tuple[str, str]:
    """``("nong", "tao")`` for "Nong Tao"; ``("", key)`` without a prefix."""
    words = normalize_station_name(_PARENTHETICAL.sub(" ", value)).split()
    if len(words) > 1 and words[0] in GENERIC_PREFIXES:
        return words[0], "".join(words[1:])
    return "", "".join(words)


def _similarity(name: str, variants: set[str], station: StationCandidate) -> float:
    score = max(
        SequenceMatcher(None, variant, station.match_key).ratio()
        for variant in variants
    )
    prefix, rest = _split_generic_prefix(name)
    station_prefix, station_rest = _split_generic_prefix(station.name)
    if prefix and prefix == station_prefix:
        score = min(score, SequenceMatcher(None, rest, station_rest).ratio())
    return score


def _haversine_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    (lon1, lat1), (lon2, lat2) = first, second
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    )
    return 6371.0 * 2 * atan2(sqrt(a), sqrt(1 - a))


def max_hop_km(elapsed_minutes: float | None) -> float | None:
    """How far a train can be from its previous stop after ``elapsed_minutes``.

    ``None`` (no limit) when the timetable gives no usable time.
    """
    if elapsed_minutes is None or elapsed_minutes < 0:
        return None
    return MAX_TRAIN_SPEED_KMH * elapsed_minutes / 60 + HOP_SLACK_KM


def _route_type(hint: str | None) -> str:
    return (hint or "").strip().lower()


@dataclass(frozen=True, slots=True)
class StationCandidate:
    id: int
    name: str
    route_type: str | None
    lon: float
    lat: float
    match_key: str = field(default="")

    def __post_init__(self) -> None:
        if not self.match_key:
            object.__setattr__(self, "match_key", station_match_key(self.name))


@dataclass(frozen=True, slots=True)
class StationResolution:
    """The station a name resolved to, and an alias worth remembering."""

    station_id: int | None
    #: ``(match key, station id)`` to persist when the name was not already
    #: a canonical name or a known alias of that station.
    learned_alias: tuple[str, int] | None = None


class StationCatalog:
    """Every station and alias, indexed for :meth:`resolve`."""

    def __init__(
        self,
        stations: Iterable[StationCandidate],
        aliases: Iterable[tuple[str, int, AliasSource]] = (),
    ) -> None:
        self._stations = list(stations)
        self._by_id = {station.id: station for station in self._stations}
        self._by_exact_name = {
            station.name.casefold().strip(): station for station in self._stations
        }
        self._by_key: dict[str, list[StationCandidate]] = {}
        for station in self._stations:
            self._by_key.setdefault(station.match_key, []).append(station)
        self._aliases: dict[str, tuple[int, AliasSource]] = {}
        for key, station_id, source in aliases:
            self.add_alias(key, station_id, source)
        self._cache: dict[
            tuple[str, str, int | None, float | None], StationResolution
        ] = {}

    def add_alias(self, key: str, station_id: int, source: AliasSource) -> None:
        """Remember ``key`` for ``station_id``; a curated alias is never replaced."""
        current = self._aliases.get(key)
        if current is None or (source == "curated" and current[1] != "curated"):
            self._aliases[key] = (station_id, source)

    def forget_learned_aliases(self) -> None:
        """Drop what earlier loads learned; curated aliases stay."""
        self._aliases = {
            key: value for key, value in self._aliases.items() if value[1] == "curated"
        }
        self._cache.clear()

    def resolve(
        self,
        name: str,
        *,
        route_type_hint: str | None = None,
        prev_station_id: int | None = None,
        max_distance_km: float | None = None,
    ) -> StationResolution:
        """Resolve one stop name; ``prev_station_id`` is the train's last stop.

        ``max_distance_km`` bounds a fuzzy match's distance from that stop
        (see :func:`max_hop_km`); exact names and aliases are not bounded.
        """
        exact_name = name.casefold().strip()
        hint = _route_type(route_type_hint)
        cache_key = (exact_name, hint, prev_station_id, max_distance_km)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        exact = self._by_exact_name.get(exact_name)
        if exact is not None:
            resolution = StationResolution(exact.id)
        else:
            resolution = self._resolve_by_key(
                name, hint, prev_station_id, max_distance_km
            )
        if resolution.learned_alias is not None:
            self.add_alias(*resolution.learned_alias, "learned")
        self._cache[cache_key] = resolution
        return resolution

    def _resolve_by_key(
        self,
        name: str,
        hint: str,
        prev_station_id: int | None,
        max_distance_km: float | None,
    ) -> StationResolution:
        variants = station_match_variants(name)
        direct = self._direct_matches(variants, prev_station_id, max_distance_km)
        station_id = (
            self._choose(direct, hint, prev_station_id)
            if direct
            else self._fuzzy_match(
                name, variants, hint, prev_station_id, max_distance_km
            )
        )
        if station_id is None:
            return StationResolution(None)
        key = station_match_key(name)
        known = self._aliases.get(key)
        learned = (key, station_id) if key and known is None else None
        return StationResolution(station_id, learned)

    def _direct_matches(
        self,
        variants: set[str],
        prev_station_id: int | None,
        max_distance_km: float | None,
    ) -> list[StationCandidate]:
        found: dict[int, StationCandidate] = {}
        for variant in variants:
            alias = self._aliases.get(variant)
            if alias is None or alias[0] not in self._by_id:
                continue
            station = self._by_id[alias[0]]
            # A learned alias is a past fuzzy match: hold it to the same reach.
            if alias[1] == "curated" or self._within_reach(
                station, prev_station_id, max_distance_km
            ):
                found[station.id] = station
        for variant in variants:
            for station in self._by_key.get(variant, ()):
                found[station.id] = station
        return list(found.values())

    def _pool(self, hint: str) -> Sequence[StationCandidate]:
        if not hint or hint == "other":
            return self._stations
        on_line = [station for station in self._stations if station.route_type == hint]
        return on_line or self._stations

    def _fuzzy_match(
        self,
        name: str,
        variants: set[str],
        hint: str,
        prev_station_id: int | None,
        max_distance_km: float | None,
    ) -> int | None:
        scored: list[tuple[float, StationCandidate]] = []
        for station in self._pool(hint):
            if not self._within_reach(station, prev_station_id, max_distance_km):
                continue
            score = _similarity(name, variants, station)
            if hint and station.route_type == hint:
                score += FUZZY_TIE_MARGIN
            if score >= FUZZY_MIN_SCORE:
                scored.append((score, station))
        if not scored:
            return None
        best = max(score for score, _ in scored)
        if best < FUZZY_CONFIDENT_SCORE and prev_station_id is None:
            return None
        contenders = [s for score, s in scored if score >= best - FUZZY_TIE_MARGIN]
        return self._choose(contenders, hint, prev_station_id)

    def _within_reach(
        self,
        station: StationCandidate,
        prev_station_id: int | None,
        max_distance_km: float | None,
    ) -> bool:
        previous = self._by_id.get(prev_station_id) if prev_station_id else None
        if previous is None or max_distance_km is None:
            return True
        distance = _haversine_km(
            (previous.lon, previous.lat), (station.lon, station.lat)
        )
        return distance <= max_distance_km

    def _choose(
        self,
        candidates: Sequence[StationCandidate],
        hint: str,
        prev_station_id: int | None,
    ) -> int:
        on_line = [station for station in candidates if station.route_type == hint]
        pool = on_line or list(candidates)
        previous = self._by_id.get(prev_station_id) if prev_station_id else None
        if previous is None:
            return min(pool, key=lambda s: (len(s.match_key), s.id)).id
        origin = (previous.lon, previous.lat)
        return min(
            pool,
            key=lambda s: (
                _haversine_km(origin, (s.lon, s.lat)),
                len(s.match_key),
                s.id,
            ),
        ).id
