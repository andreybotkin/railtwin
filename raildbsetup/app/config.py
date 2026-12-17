"""raildbsetup configuration (environment variables, case-insensitive)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field

from railtwin_core.settings import ServiceSettings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
"""``raildbsetup/``: holds ``alembic.ini`` and the bundled source data."""


class Settings(ServiceSettings):
    service_name: str = "raildbsetup"

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/railway_db"
    )
    # Startup races: the job may start before PostgreSQL accepts connections.
    db_connect_attempts: int = Field(30, ge=1)
    db_connect_delay_seconds: float = Field(2.0, gt=0)

    # Bundled source data (overridable to test a new extract without a rebuild).
    kml_local_path: Path = (
        PROJECT_ROOT / "railroad" / "arc" / "thailand_railways_combined.kml"
    )
    route_extensions_kml_path: Path = PROJECT_ROOT / "railroad" / "route_extensions.kml"
    stations_kml_path: Path = (
        PROJECT_ROOT / "railroad" / "20260428Thai_railway_stations.kml"
    )
    # Curated timetable-name aliases. The station KML stays the only source of
    # coordinates; this file only maps alternative spellings to stations.
    station_aliases_path: Path = (
        PROJECT_ROOT / "railroad" / "arc" / "thai_railway_stations_full.json"
    )
    schedule_raw_dir: Path = PROJECT_ROOT / "schedule" / "raw"
    # Live timetables kept current by the timetable-updater CronJob (in
    # Kubernetes, ConfigMap railtwin-schedule-raw mounted here). Used instead
    # of the bundled ``schedule_raw_dir`` whenever it holds any timetable, so
    # a deploy does not undo the weekly update.
    schedule_live_dir: Path | None = None

    @property
    def schedule_source_dir(self) -> Path:
        """Where the timetables are loaded from: live if present, else bundled."""
        live = self.schedule_live_dir
        if live is not None and live.is_dir() and any(live.glob("*.json")):
            return live
        return self.schedule_raw_dir

    # Sanity thresholds: an import below these is treated as a broken extract.
    min_routes_expected: int = 1
    min_stations_expected: int = 10
    min_trains_expected: int = 1
    # A schedule load is rolled back as a whole when more than this share of
    # the valid trains fail to save: a partial timetable must not go live.
    schedule_max_failed_ratio: float = Field(0.05, ge=0, le=1)

    # Topology. A station joins the rail graph only within ``snap`` metres of a
    # track (a 2 km corridor produced false matches across branches), and a
    # route only within ``route_match`` metres of its line.
    topology_snap_distance_m: float = 500.0
    topology_route_match_distance_m: float = 25.0
    # Epsilon for ordering station projections and dropping zero-length edges.
    topology_fraction_epsilon: float = 1e-6


@lru_cache
def get_settings() -> Settings:
    return Settings()
