"""Use case: load the canonical railway network sources into the database.

Order:
    1. Load routes from the local KML file.
    2. Load stations from the local station JSON file.
    3. Validate both source datasets.
    4. Replace routes, then replace stations.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.config import get_settings
from app.domain.railroad.service import RailroadDomainService
from app.infrastructure.parsers.json_station_parser import parse_stations_json
from app.infrastructure.parsers.kml_parser import parse_kml_routes
from app.infrastructure.parsers.kml_station_parser import parse_stations_kml
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from app.domain.railroad.repository import RailroadRepository

logger = get_logger(__name__)


@dataclass
class RailroadInitResult:
    skipped: bool = False
    success: bool = False
    routes_inserted: int = 0
    stations_inserted: int = 0
    validation_errors: list[str] | None = None
    error: str | None = None


class InitRailroadUseCase:
    def __init__(self, repository: RailroadRepository) -> None:
        self._svc = RailroadDomainService(repository)

    async def execute(self, force: bool = False) -> RailroadInitResult:
        if not force and await self._svc.is_initialized():
            logger.info("Railroad network already present, skipping initialization")
            return RailroadInitResult(skipped=True, success=True)

        kml_path = get_settings().kml_local_path
        if not kml_path.exists():
            return RailroadInitResult(error=f"KML file not found: {kml_path}")

        kml_bytes = kml_path.read_bytes()
        logger.info("Loading canonical route geometry from KML", path=str(kml_path))

        routes = parse_kml_routes(kml_bytes)
        extensions_path = get_settings().route_extensions_kml_path
        if extensions_path.exists():
            extensions = parse_kml_routes(extensions_path.read_bytes())
            routes.extend(extensions)
            logger.info(
                "KML route extensions parsed",
                routes=len(extensions),
                path=str(extensions_path),
            )
        logger.info("KML routes parsed", routes=len(routes))

        stations_path = get_settings().stations_kml_path
        if not stations_path.exists():
            return RailroadInitResult(error=f"Stations KML not found: {stations_path}")
        parsed = parse_stations_kml(stations_path)
        stations = parsed.stations
        aliases = dict(parsed.aliases)

        aliases_path = get_settings().station_aliases_path
        if aliases_path.exists():
            alias_source = parse_stations_json(aliases_path).aliases
            canonical_names = {station.name.casefold() for station in stations}
            valid_aliases = {
                alias: target
                for alias, target in alias_source.items()
                if target.casefold() in canonical_names
            }
            # Some historical station rows are only alternate transliterations
            # of another row.  Remove those duplicate nodes and retain their
            # schedule spelling as an alias to the canonical station.
            aliased_station_names = {
                alias.casefold()
                for alias, target in valid_aliases.items()
                if alias.casefold() != target.casefold()
            }
            stations = [
                station
                for station in stations
                if station.name.casefold() not in aliased_station_names
            ]
            aliases.update(valid_aliases)
        else:
            logger.warning("Station alias source not found", path=str(aliases_path))
        logger.info(
            "Station KML parsed",
            stations=len(stations),
            aliases=len(aliases),
        )

        validation_errors: list[str] = []
        for route in routes:
            validation_errors.extend(route.validate())
        for station in stations:
            validation_errors.extend(station.validate())

        if validation_errors:
            msg = (
                "Canonical source data failed validation "
                f"({len(validation_errors)} errors)"
            )
            logger.error(msg, first_errors=validation_errors[:5])
            if len(stations) < get_settings().min_stations_expected:
                return RailroadInitResult(
                    validation_errors=validation_errors,
                    error=f"{msg}. Too few valid stations to proceed.",
                )
            logger.warning(
                "Proceeding despite validation errors",
                error_count=len(validation_errors),
            )

        if len(stations) < get_settings().min_stations_expected:
            return RailroadInitResult(
                error=f"Too few stations in JSON: {len(stations)} < "
                f"{get_settings().min_stations_expected} expected"
            )
        if len(routes) < get_settings().min_routes_expected:
            return RailroadInitResult(
                error=f"Too few routes in KML: {len(routes)} < "
                f"{get_settings().min_routes_expected} expected"
            )

        routes_count = await self._svc.replace_routes(routes)
        stations_count = await self._svc.replace_stations(stations, aliases)
        logger.info(
            "Railroad network initialized",
            routes=routes_count,
            stations=stations_count,
        )
        return RailroadInitResult(
            success=True,
            routes_inserted=routes_count,
            stations_inserted=stations_count,
            validation_errors=validation_errors if validation_errors else None,
        )
