"""Trajectory engine: turns the reference read model into live trajectories.

The engine performs all I/O for one simulation tick (trains, timetables, route
geometry and movement plans from the Redis read model, real-time delays from
the collector) and delegates the computation to two pure builders:

* :func:`app.domain.trajectory.plan_builder.resolve_trajectory` replays a
  precomputed movement plan (fast path, feature-flagged);
* :func:`app.domain.trajectory.schedule_builder.build_trajectory` runs the physics
  model directly (fallback, and the default when plans are disabled).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Protocol

from app.domain.geometry.geodesy import Polyline
from app.domain.geometry.route_window import full_route, window_trajectory
from app.domain.geometry.train_route import TrainGeometry
from app.domain.physics.train_physics import LegCache
from app.domain.timetable import clock
from app.domain.trajectory.plan_builder import resolve_trajectory
from app.domain.trajectory.schedule_builder import (
    DEFAULT_LOOKAHEAD_SECONDS,
    DEFAULT_STEP_SECONDS,
    build_stop_sequence,
    build_trajectory,
)
from app.repositories.reference_snapshot import (
    schedule_payloads_to_domain,
    train_payload_to_domain,
)
from railtwin_core.contracts import ConsistSpec
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from app.domain.movement_plan import PlannedTrainRun
    from app.domain.reference import ScheduleStop, TrainRef
    from railtwin_core.contracts import (
        LiveTrainState,
        LiveTtsSnapshot,
        StopSequenceItem,
        TrainRoute,
        Trajectory,
    )
    from railtwin_core.contracts.trajectory import Formation
    from railtwin_core.formations import FormationStore

logger = get_logger(__name__)

# Yield to the event loop every N trains so a long tick never starves the
# worker's health endpoint.
_COOPERATIVE_YIELD_EVERY = 25
_MISSING_GEOMETRY = TrainGeometry(valid=False, issues=({"code": "missing_geometry"},))
_TRAIN_BATCH_SIZE = 100


class SimulationReader(Protocol):
    """The slice of :class:`RedisReferenceReader` the engine depends on."""

    async def get_all_trains_for_simulation(
        self, *, skip: int, limit: int
    ) -> list[dict[str, Any]]: ...

    async def get_schedules_by_trains(
        self, train_ids: list[int]
    ) -> dict[int, list[dict[str, Any]]]: ...

    async def get_train_geometry_bulk(
        self, train_ids: list[int]
    ) -> dict[int, TrainGeometry]: ...

    async def get_movement_plans_bulk(
        self, train_ids: list[int]
    ) -> dict[int, PlannedTrainRun | None]: ...


class DelaySource(Protocol):
    async def read(self) -> dict[str, int]: ...


class LiveTtsSource(Protocol):
    async def read(self) -> LiveTtsSnapshot | None: ...


@dataclass(frozen=True, slots=True)
class EngineOptions:
    movement_plan_runtime_enabled: bool = False
    movement_plan_fallback_enabled: bool = True
    lookahead_seconds: int = DEFAULT_LOOKAHEAD_SECONDS
    step_seconds: int = DEFAULT_STEP_SECONDS


@dataclass(slots=True)
class SimulationSnapshot:
    """Everything one tick produces for the read model."""

    trajectories: list[Trajectory] = field(default_factory=list)
    stop_sequences: dict[int, list[StopSequenceItem]] = field(default_factory=dict)
    #: The whole route of every trajectory, which itself carries only a window.
    routes: dict[int, TrainRoute] = field(default_factory=dict)
    skipped_invalid_geometry: int = 0
    skipped_cancelled: int = 0


@dataclass(frozen=True, slots=True)
class _TrainContext:
    train: TrainRef
    schedules: list[ScheduleStop]
    geometry: TrainGeometry
    plan: PlannedTrainRun | None
    delay: int
    current_minutes: float
    saved_consist: ConsistSpec | None = None
    live_state: LiveTrainState | None = None


class TrajectoryEngine:
    """Compute the trajectory and stop sequence of every active train."""

    def __init__(
        self,
        reader: SimulationReader,
        delays: DelaySource,
        options: EngineOptions | None = None,
        *,
        formations: FormationStore | None = None,
        live_tts: LiveTtsSource | None = None,
        clock: Callable[[], float] = clock.get_current_time_minutes,
    ) -> None:
        self._formations = formations
        self._live_tts = live_tts
        self._reader = reader
        self._delays = delays
        self._options = options or EngineOptions()
        self._clock = clock
        # Outlive ticks: solved legs are reused until the timetable changes,
        # measured routes until a train's geometry does.
        self._leg_cache = LegCache()
        self._lines: dict[int, tuple[tuple[Any, ...], Polyline]] = {}

    async def compute(self, *, topology_version: str | None) -> SimulationSnapshot:
        """Run one simulation tick over all trains, in batches."""
        delays = await self._delays.read()
        formations = await self._formations.read() if self._formations else {}
        live_snapshot = await self._live_tts.read() if self._live_tts else None
        snapshot = SimulationSnapshot()
        processed = 0
        skip = 0
        while True:
            payloads = await self._reader.get_all_trains_for_simulation(
                skip=skip, limit=_TRAIN_BATCH_SIZE
            )
            if not payloads:
                break
            async for context in self._contexts(
                payloads, delays, snapshot, live_snapshot=live_snapshot
            ):
                self._simulate(
                    context,
                    snapshot,
                    formations=formations,
                    topology_version=topology_version,
                )
                processed += 1
                if processed % _COOPERATIVE_YIELD_EVERY == 0:
                    await asyncio.sleep(0)
            if len(payloads) < _TRAIN_BATCH_SIZE:
                break
            skip += _TRAIN_BATCH_SIZE
        return snapshot

    async def _contexts(
        self,
        payloads: list[dict[str, Any]],
        delays: dict[str, int],
        snapshot: SimulationSnapshot,
        *,
        live_snapshot: LiveTtsSnapshot | None = None,
    ) -> AsyncIterator[_TrainContext]:
        """Yield the inputs of every *active* train of a batch (three bulk reads)."""
        train_ids = [int(payload["id"]) for payload in payloads]
        raw_schedules = await self._reader.get_schedules_by_trains(train_ids)
        geometry_by_train = await self._reader.get_train_geometry_bulk(train_ids)
        plans: dict[int, PlannedTrainRun | None] = {}
        if self._options.movement_plan_runtime_enabled:
            plans = await self._reader.get_movement_plans_bulk(train_ids)

        cancelled_set = set(live_snapshot.cancelled_trains) if live_snapshot else set()
        live_trains = live_snapshot.trains if live_snapshot else {}

        for payload in payloads:
            train = train_payload_to_domain(payload)
            live_state = live_trains.get(train.train_number)
            if train.train_number in cancelled_set or (
                live_state is not None and live_state.cancelled
            ):
                snapshot.skipped_cancelled += 1
                continue
            schedules = schedule_payloads_to_domain(raw_schedules.get(train.id, []))
            if not schedules:
                continue
            geometry = geometry_by_train.get(train.id) or _MISSING_GEOMETRY
            if not geometry.valid:
                snapshot.skipped_invalid_geometry += 1
                logger.debug(
                    "train_geometry_invalid",
                    train_id=train.id,
                    issues=list(geometry.issues),
                )
                continue
            delay = (
                live_state.delay_minutes
                if live_state is not None
                else delays.get(train.train_number, 0)
            )
            current_minutes = clock.candidate_current_minutes(
                schedules, self._clock(), delay=delay
            )
            if current_minutes is None:
                continue  # not running right now
            yield _TrainContext(
                train=train,
                schedules=schedules,
                geometry=geometry,
                plan=plans.get(train.id),
                delay=delay,
                current_minutes=current_minutes,
                saved_consist=ConsistSpec.model_validate(saved)
                if (saved := payload.get("saved_consist"))
                else None,
                live_state=live_state,
            )

    def _simulate(
        self,
        ctx: _TrainContext,
        snapshot: SimulationSnapshot,
        *,
        topology_version: str | None,
        formations: dict[str, Formation],
    ) -> None:
        line = self._route_line(ctx)
        trajectory = self._trajectory(ctx, line, topology_version=topology_version)
        if trajectory is not None:
            day = clock.bangkok_now().date() - timedelta(
                days=int(ctx.current_minutes // clock.MINUTES_PER_DAY)
            )
            formation = formations.get(f"{ctx.train.train_number}:{day}")
            # An empty live run only identifies a train. Never attach its
            # runhash to a saved formation from another day.
            if formation and formation.vehicles:
                spec = trajectory.consist.with_formation(formation)
            elif ctx.saved_consist:
                spec = ctx.saved_consist
            elif formation:
                spec = trajectory.consist.with_formation(formation)
            else:
                spec = None
            if spec:
                trajectory = trajectory.model_copy(update={"consist": spec})
            snapshot.routes[ctx.train.id] = full_route(trajectory)
            snapshot.trajectories.append(window_trajectory(trajectory, line))
        stops = build_stop_sequence(
            ctx.schedules,
            delay=ctx.delay,
            current_minutes=ctx.current_minutes,
            live_state=ctx.live_state,
        )
        if stops:
            snapshot.stop_sequences[ctx.train.id] = stops

    def _route_line(self, ctx: _TrainContext) -> Polyline | None:
        """The train's route geometry, measured once and kept across ticks."""
        coords = ctx.geometry.coords
        if len(coords) < 2:
            return None
        signature = (len(coords), tuple(coords[0][:2]), tuple(coords[-1][:2]))
        cached = self._lines.get(ctx.train.id)
        if cached is not None and cached[0] == signature:
            return cached[1]
        line = Polyline(coords)
        self._lines[ctx.train.id] = (signature, line)
        return line

    def _trajectory(
        self,
        ctx: _TrainContext,
        line: Polyline | None,
        *,
        topology_version: str | None,
    ) -> Trajectory | None:
        options = self._options
        route_coords = ctx.geometry.coords or None
        route_distance_km = ctx.geometry.distance_km
        route_segments = ctx.geometry.segments

        # Plans are built against the route polyline; station-graph geometry
        # (a different polyline) cannot replay them.
        use_plan = (
            options.movement_plan_runtime_enabled
            and ctx.geometry.source != "station_graph"
            and ctx.plan is not None
            and ctx.plan.is_usable()
        )
        if use_plan and ctx.plan is not None:
            try:
                trajectory = resolve_trajectory(
                    planned_run=ctx.plan,
                    route_coords=route_coords or [],
                    route_length_m=(route_distance_km or 0.0) * 1000.0,
                    current_minutes=ctx.current_minutes,
                    delay_minutes=ctx.delay,
                    train=ctx.train,
                    schedules=ctx.schedules,
                    route_segments=route_segments,
                    topology_version=topology_version,
                    lookahead_seconds=options.lookahead_seconds,
                    step_seconds=options.step_seconds,
                    route_line=line,
                    live_state=ctx.live_state,
                )
            except Exception as exc:
                logger.warning(
                    "movement_plan_runtime_error", train_id=ctx.train.id, error=str(exc)
                )
                trajectory = None
            if trajectory is not None:
                return trajectory

        if options.movement_plan_runtime_enabled and not (
            options.movement_plan_fallback_enabled
        ):
            return None  # strict mode: plans only

        return build_trajectory(
            ctx.train,
            ctx.schedules,
            route_coords,
            route_distance_km,
            delay=ctx.delay,
            current_minutes=ctx.current_minutes,
            topology_version=topology_version,
            route_segments=route_segments,
            route_stop_positions=ctx.geometry.stop_positions,
            lookahead_seconds=options.lookahead_seconds,
            step_seconds=options.step_seconds,
            leg_cache=self._leg_cache,
            route_line=line,
            live_state=ctx.live_state,
        )
