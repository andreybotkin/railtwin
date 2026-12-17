"""PostgreSQL persistence of timetables.

The matching and binding *rules* live in the domain
(:mod:`app.domain.schedule.station_matching`,
:mod:`app.domain.schedule.route_binding`); this repository only loads their
inputs and stores their results.
"""

from datetime import time as dt_time
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.domain.schedule.repository import ScheduleRepository
from app.domain.schedule.route_binding import (
    RouteStationRef,
    TimetableStopRef,
    bind_stops_to_route,
)
from app.domain.schedule.station_matching import (
    StationCandidate,
    StationCatalog,
    max_hop_km,
)
from railtwin_core.db.tables import (
    t_route_stations,
    t_routes,
    t_schedules,
    t_station_aliases,
    t_stations,
    t_trains,
)
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.domain.schedule.entities import TrainData

logger = get_logger(__name__)

SOURCE_NAME = "raildbsetup_raw"
ALIAS_SOURCE = "schedule_raw"
# Aliases sourced from the curated JSON file (schedule_aliases block +
# per-station schedule_name). They take priority over runtime-learned
# ``schedule_raw`` aliases.
JSON_ALIAS_SOURCE = "json_aliases"
LEGACY_SOURCE_NAMES = {"raw_file", "seed_file", "local_cache", SOURCE_NAME}


def _parse_time(t: str | dt_time | None) -> dt_time | None:
    if t is None or isinstance(t, dt_time):
        return t
    try:
        parts = t.split(":")
        return dt_time(int(parts[0]) % 24, int(parts[1]))
    except AttributeError, ValueError, IndexError:
        return None


class SqlScheduleRepository(ScheduleRepository):
    def __init__(
        self,
        session: AsyncSession,
        *,
        issues: list[dict[str, str | None]] | None = None,
    ) -> None:
        self._s = session
        self._catalog: StationCatalog | None = None
        self._issues = issues
        self._current_train_number: str | None = None

    def set_current_train(self, train_number: str | None) -> None:
        """Tag unresolved-station issues with the train currently being processed."""
        self._current_train_number = train_number

    async def count_trains(self) -> int:
        result = await self._s.execute(select(func.count()).select_from(t_trains))
        return result.scalar_one() or 0

    async def reset_source_timetable(self) -> None:
        await self._s.execute(
            delete(t_station_aliases).where(t_station_aliases.c.source == ALIAS_SOURCE)
        )
        await self._s.execute(
            delete(t_trains).where(t_trains.c.source.in_(LEGACY_SOURCE_NAMES))
        )
        if self._catalog is not None:
            self._catalog.forget_learned_aliases()

    async def upsert_train(self, train: TrainData) -> int:
        stmt = (
            pg_insert(t_trains)
            .values(
                train_number=train.train_number,
                train_type=train.train_type,
                name=train.name,
                capacity=None,
                operator=train.operator,
                source=SOURCE_NAME,
                source_url=train.source_url,
                service_notes=train.service_notes or {"route_type": train.route_type},
                current_route_id=None,
            )
            .on_conflict_do_update(
                index_elements=["train_number"],
                set_={
                    "train_type": train.train_type,
                    "name": train.name,
                    "capacity": None,
                    "operator": train.operator,
                    "source": SOURCE_NAME,
                    "source_url": train.source_url,
                    "service_notes": train.service_notes
                    or {"route_type": train.route_type},
                    "current_route_id": None,
                },
            )
            .returning(t_trains.c.id)
        )
        train_id: int = (await self._s.execute(stmt)).scalar_one()
        return train_id

    async def replace_schedules(self, train_id: int, train: TrainData) -> int:
        await self._s.execute(
            delete(t_schedules).where(t_schedules.c.train_id == train_id)
        )
        count = 0
        prev_station_id: int | None = None
        prev_left: int | None = None  # absolute minutes the previous stop was left
        for stop in train.stops:
            reached = stop.arrival_minutes()
            if reached is None:
                reached = stop.departure_minutes()
            elapsed = (
                reached - prev_left
                if reached is not None and prev_left is not None
                else None
            )
            station_id = await self._resolve_station_id(
                stop.station_name,
                route_type_hint=train.route_type,
                prev_station_id=prev_station_id,
                max_distance_km=max_hop_km(elapsed),
            )
            await self._s.execute(
                pg_insert(t_schedules).values(
                    train_id=train_id,
                    station_id=station_id,
                    station_name=stop.station_name,
                    arrival_time=_parse_time(stop.arrival_time),
                    departure_time=_parse_time(stop.departure_time),
                    arrival_day_offset=stop.arrival_day_offset,
                    departure_day_offset=stop.departure_day_offset,
                    day_of_week=stop.day_of_week,
                    platform=stop.platform,
                    sequence=stop.sequence,
                    distance_from_origin_km=stop.distance_from_origin_km,
                )
            )
            if station_id is not None:
                prev_station_id = station_id
                left = stop.departure_minutes()
                prev_left = left if left is not None else reached
            count += 1
        return count

    async def assign_routes_by_station_match(self, min_matches: int = 2) -> int:
        await self._s.execute(
            update(t_trains)
            .where(t_trains.c.source == SOURCE_NAME)
            .values(current_route_id=None)
        )
        ranked = (
            select(
                t_trains.c.id.label("train_id"),
                t_route_stations.c.route_id,
                func.count().label("matches"),
                func.row_number()
                .over(
                    partition_by=t_trains.c.id,
                    order_by=[
                        func.count().desc(),
                        t_route_stations.c.route_id.asc(),
                    ],
                )
                .label("rn"),
            )
            .select_from(t_trains)
            .join(t_schedules, t_schedules.c.train_id == t_trains.c.id)
            .join(
                t_route_stations,
                t_route_stations.c.station_id == t_schedules.c.station_id,
            )
            .where(
                t_trains.c.source == SOURCE_NAME,
                t_schedules.c.station_id.isnot(None),
            )
            .group_by(t_trains.c.id, t_route_stations.c.route_id)
            .cte("ranked_routes")
        )
        stmt = (
            update(t_trains)
            .values(current_route_id=ranked.c.route_id)
            .where(
                t_trains.c.id == ranked.c.train_id,
                ranked.c.rn == 1,
                ranked.c.matches >= min_matches,
            )
        )
        result = await self._s.execute(stmt)
        updated = result.rowcount or 0  # type: ignore[attr-defined]
        logger.info("Route assignment complete", trains_updated=updated)
        return updated

    async def bind_route_stations_for_assigned_trains(self) -> int:
        trains = (
            await self._s.execute(
                select(t_trains.c.id, t_trains.c.current_route_id)
                .where(
                    t_trains.c.source == SOURCE_NAME,
                    t_trains.c.current_route_id.isnot(None),
                )
                .order_by(t_trains.c.id)
            )
        ).fetchall()

        updates = 0
        for train in trains:
            train_id = int(train.id)
            route_id = int(train.current_route_id)

            route_distance = (
                await self._s.execute(
                    select(t_routes.c.distance_km).where(t_routes.c.id == route_id)
                )
            ).scalar_one_or_none()
            route_distance_km = (
                float(route_distance) if route_distance is not None else None
            )

            route_stations = (
                await self._s.execute(
                    select(
                        t_route_stations.c.id,
                        t_route_stations.c.station_id,
                        t_route_stations.c.sequence,
                        t_route_stations.c.distance_from_start,
                    )
                    .where(t_route_stations.c.route_id == route_id)
                    .order_by(t_route_stations.c.sequence)
                )
            ).fetchall()
            if not route_stations:
                continue

            schedules = (
                await self._s.execute(
                    select(
                        t_schedules.c.id,
                        t_schedules.c.station_id,
                        t_schedules.c.sequence,
                        t_schedules.c.distance_from_origin_km,
                    )
                    .where(t_schedules.c.train_id == train_id)
                    .order_by(t_schedules.c.sequence)
                )
            ).fetchall()
            if not schedules:
                continue

            bindings = bind_stops_to_route(
                [
                    TimetableStopRef(
                        id=int(row.id),
                        station_id=(
                            int(row.station_id) if row.station_id is not None else None
                        ),
                        distance_from_origin_km=row.distance_from_origin_km,
                    )
                    for row in schedules
                ],
                [
                    RouteStationRef(
                        id=int(row.id),
                        station_id=int(row.station_id),
                        distance_from_start_km=(
                            float(row.distance_from_start)
                            if row.distance_from_start is not None
                            else None
                        ),
                    )
                    for row in route_stations
                ],
                route_distance_km,
            )
            for binding in bindings:
                values: dict[str, object] = {
                    "route_station_id": binding.route_station_id
                }
                if binding.distance_from_origin_km is not None:
                    values["distance_from_origin_km"] = binding.distance_from_origin_km
                if binding.route_progress is not None:
                    values["route_progress"] = binding.route_progress
                await self._s.execute(
                    update(t_schedules)
                    .where(t_schedules.c.id == binding.schedule_id)
                    .values(**values)
                )
                updates += 1

        logger.info("Route station binding complete", schedule_rows_updated=updates)
        return updates

    async def _station_catalog(self) -> StationCatalog:
        if self._catalog is not None:
            return self._catalog
        station_rows = (
            await self._s.execute(
                select(
                    t_stations.c.id,
                    t_stations.c.name,
                    t_stations.c.source_route_type,
                    func.ST_X(t_stations.c.location).label("lon"),
                    func.ST_Y(t_stations.c.location).label("lat"),
                )
            )
        ).fetchall()
        alias_rows = (
            await self._s.execute(
                select(
                    t_station_aliases.c.normalized_alias,
                    t_station_aliases.c.station_id,
                    t_station_aliases.c.source,
                ).where(
                    t_station_aliases.c.source.in_([ALIAS_SOURCE, JSON_ALIAS_SOURCE])
                )
            )
        ).fetchall()
        self._catalog = StationCatalog(
            (
                StationCandidate(
                    id=int(row.id),
                    name=str(row.name),
                    route_type=(
                        str(row.source_route_type) if row.source_route_type else None
                    ),
                    lon=float(row.lon),
                    lat=float(row.lat),
                )
                for row in station_rows
            ),
            (
                (
                    str(row.normalized_alias),
                    int(row.station_id),
                    "curated" if row.source == JSON_ALIAS_SOURCE else "learned",
                )
                for row in alias_rows
            ),
        )
        return self._catalog

    async def _resolve_station_id(
        self,
        station_name: str,
        route_type_hint: str | None,
        prev_station_id: int | None,
        max_distance_km: float | None = None,
    ) -> int | None:
        catalog = await self._station_catalog()
        resolution = catalog.resolve(
            station_name,
            route_type_hint=route_type_hint,
            prev_station_id=prev_station_id,
            max_distance_km=max_distance_km,
        )
        if resolution.learned_alias is not None:
            key, station_id = resolution.learned_alias
            await self._persist_alias(station_name, key, station_id)
        if resolution.station_id is None:
            logger.warning(
                "Station not matched from raw schedule", station_name=station_name
            )
            if self._issues is not None:
                self._issues.append(
                    {
                        "train_number": self._current_train_number,
                        "station_name": station_name,
                        "route_type": route_type_hint,
                        "reason": "not_matched",
                    }
                )
        return resolution.station_id

    async def _persist_alias(
        self, station_name: str, normalized_alias: str, station_id: int
    ) -> None:
        await self._s.execute(
            pg_insert(t_station_aliases)
            .values(
                station_id=station_id,
                source=ALIAS_SOURCE,
                alias=station_name,
                normalized_alias=normalized_alias,
            )
            .on_conflict_do_nothing(
                constraint="uq_station_aliases_source_normalized_alias"
            )
        )
