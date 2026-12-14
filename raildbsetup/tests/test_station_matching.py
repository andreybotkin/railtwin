"""Resolving timetable stop names to network stations."""

from __future__ import annotations

from app.domain.schedule.station_matching import (
    StationCandidate,
    StationCatalog,
    normalize_station_name,
    station_match_key,
    station_match_variants,
)


def _station(
    station_id: int, name: str, route_type: str | None = None, lon: float = 100.0
) -> StationCandidate:
    return StationCandidate(
        id=station_id, name=name, route_type=route_type, lon=lon, lat=14.0
    )


def test_names_normalise_to_ascii_keys_without_noise_words() -> None:
    assert normalize_station_name("Ban Phachi Jct. Station") == "ban phachi junction"
    assert station_match_key("Chiang Mai (CNX) Halt") == "chiangmai"
    assert {"padangbesar", "padangbesarthai", "thai"} == station_match_variants(
        "Padang Besar (Thai)"
    )
    assert "bangkokhualamphong" in station_match_variants("Bangkok")


def test_exact_canonical_name_beats_parenthetical_insensitive_match() -> None:
    catalog = StationCatalog(
        [_station(1, "Padang Besar"), _station(2, "Padang Besar (Thai)")]
    )
    assert catalog.resolve("Padang Besar (Thai)").station_id == 2
    assert catalog.resolve("padang besar").station_id == 1
    # Exact names are never worth remembering as aliases.
    assert catalog.resolve("Padang Besar").learned_alias is None


def test_a_key_match_is_learned_once_and_curated_aliases_win() -> None:
    catalog = StationCatalog(
        [_station(1, "Bangkok (Hua Lamphong)"), _station(2, "Krung Thep Aphiwat")],
        aliases=[("hualamphong", 2, "learned"), ("hualamphong", 1, "curated")],
    )
    first = catalog.resolve("Hua Lamphong")
    assert first.station_id == 1
    assert first.learned_alias is None  # already a known alias

    learned = catalog.resolve("Bangkok")
    assert learned.station_id == 1
    assert learned.learned_alias == ("bangkok", 1)
    assert catalog.resolve("BANGKOK!").learned_alias is None


def test_fuzzy_matches_need_confidence_or_a_previous_stop() -> None:
    catalog = StationCatalog(
        [_station(1, "Nakhon Pathom"), _station(2, "Ratchaburi", lon=99.8)]
    )
    assert catalog.resolve("Nakhon Phathom").station_id == 1  # close spelling
    assert catalog.resolve("Ratchabury Jn").station_id is None
    assert catalog.resolve("Ratchabury Jn", prev_station_id=1).station_id == 2
    assert catalog.resolve("Somewhere Else", prev_station_id=1).station_id is None


def test_ties_prefer_the_line_then_the_nearest_to_the_previous_stop() -> None:
    catalog = StationCatalog(
        [
            _station(1, "Ban Pong", "southern", lon=99.9),
            _station(2, "Ban Pong", "northern", lon=100.5),
            _station(3, "Ban Pong", "northern", lon=101.5),
            _station(9, "Previous", "northern", lon=101.4),
        ]
    )
    assert catalog.resolve("Ban Pong Halt", route_type_hint="Southern").station_id == 1
    assert (
        catalog.resolve(
            "Ban Pong Halt", route_type_hint="northern", prev_station_id=9
        ).station_id
        == 3
    )


def test_forgetting_learned_aliases_keeps_curated_ones() -> None:
    catalog = StationCatalog(
        [_station(1, "Alpha"), _station(2, "Beta")],
        aliases=[("a", 1, "curated"), ("b", 2, "learned")],
    )
    catalog.forget_learned_aliases()
    assert catalog.resolve("A").station_id == 1
    assert catalog.resolve("B").station_id is None
