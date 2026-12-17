"""Resolving timetable stop names to network stations."""

from __future__ import annotations

from app.domain.schedule.station_matching import (
    StationCandidate,
    StationCatalog,
    max_hop_km,
    normalize_station_name,
    station_match_key,
    station_match_variants,
)


def _station(
    station_id: int,
    name: str,
    route_type: str | None = None,
    lon: float = 100.0,
    lat: float = 14.0,
) -> StationCandidate:
    return StationCandidate(
        id=station_id, name=name, route_type=route_type, lon=lon, lat=lat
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


def test_max_hop_km_follows_the_timetable() -> None:
    assert max_hop_km(None) is None
    assert max_hop_km(-5) is None
    assert max_hop_km(0) == 5.0
    assert max_hop_km(30) == 85.0


def _bang_krathum_and_mae_tha() -> StationCatalog:
    return StationCatalog(
        [
            _station(1, "Bang Krathum", "northern", lon=100.33, lat=16.58),
            _station(2, "Mae Tha", "northern", lon=99.55, lat=18.17),
        ]
    )


def test_fuzzy_match_rejects_a_namesake_out_of_reach() -> None:
    # "Mae Thiap" (a halt missing from the network) near Phitsanulok must not
    # become "Mae Tha" near Lampang, 200 km away, 9 minutes after the previous
    # stop.
    unbounded = _bang_krathum_and_mae_tha().resolve(
        "Mae Thiap", route_type_hint="northern", prev_station_id=1
    )
    assert unbounded.station_id == 2  # without times: the old behaviour

    bounded = _bang_krathum_and_mae_tha().resolve(
        "Mae Thiap",
        route_type_hint="northern",
        prev_station_id=1,
        max_distance_km=max_hop_km(9),
    )
    assert bounded.station_id is None
    assert bounded.learned_alias is None


def test_a_learned_alias_is_held_to_the_same_reach() -> None:
    catalog = _bang_krathum_and_mae_tha()
    assert catalog.resolve("Mae Thiap", prev_station_id=1).station_id == 2

    again = catalog.resolve(
        "Mae Thiap", prev_station_id=1, max_distance_km=max_hop_km(9)
    )
    assert again.station_id is None


def test_the_reach_limit_spares_exact_names_and_aliases() -> None:
    catalog = StationCatalog(
        [
            _station(1, "Origin", lon=100.0, lat=14.0),
            _station(2, "Far Away", lon=102.0, lat=17.0),
        ],
        aliases=[("faraway2", 2, "curated")],
    )
    for name in ("Far Away", "Far Away 2"):
        resolved = catalog.resolve(name, prev_station_id=1, max_distance_km=1.0)
        assert resolved.station_id == 2


def test_a_shared_place_name_prefix_alone_is_not_a_match() -> None:
    catalog = StationCatalog(
        [
            _station(1, "Lop Buri", "northern", lon=100.61, lat=14.80),
            _station(2, "Nong Don", "northern", lon=100.70, lat=14.68),
            _station(3, "Huai Rai", "northern", lon=100.05, lat=17.90),
            _station(4, "Ban Kok Kwaow", "northern", lon=100.40, lat=15.15),
        ]
    )
    for name in ("Nong Tao", "Huai Rian"):
        resolved = catalog.resolve(name, route_type_hint="northern", prev_station_id=1)
        assert resolved.station_id is None, name
    # A real spelling variant after the prefix still matches.
    assert (
        catalog.resolve(
            "Ban Khok Kwaow", route_type_hint="northern", prev_station_id=1
        ).station_id
        == 4
    )
