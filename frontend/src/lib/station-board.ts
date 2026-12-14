/**
 * The departure board of one station: which trains come next, in which
 * direction, how late, and the day's services as a timeline.
 *
 * Timetable times are Bangkok wall-clock times. A train that is running has
 * a live trajectory whose anchors carry the expected time of every stop
 * (`t_ms`, delay included); those win over the timetable. Everything else is
 * an estimate from the timetable, and the board says so.
 */

import type { Schedule, Trajectory } from '@/types';

const DAY_MIN = 24 * 60;
/** Services this long ago still show as "departed" (and on the timeline). */
const RECENT_MIN = 180;

export type ServiceStatus =
  | 'at_station'
  | 'due'
  | 'upcoming'
  | 'departed'
  | 'arrived';

export interface StationRef {
  id: number;
  name: string;
  name_th?: string | null;
  code: string;
}

export interface BoardService {
  scheduleId: number;
  trainId: number;
  trainNumber: string;
  trainType: string | null;
  origin: StationRef | null;
  destination: StationRef | null;
  /** The train ends its run here. */
  terminates: boolean;
  /** The train starts its run here. */
  originates: boolean;
  /** Timetable time of the event shown (departure, or arrival at a terminus). */
  scheduledMin: number;
  /** Expected time of that event, minutes since midnight in Bangkok. */
  expectedMin: number;
  /** Minutes from now to the expected event; negative once it happened. */
  minutesUntil: number;
  delayMinutes: number;
  /** Times come from a running train, not only the timetable. */
  live: boolean;
  status: ServiceStatus;
  platform: string | null;
}

export interface BoardDirection {
  /** Destination station id, or `terminating` for trains ending here. */
  key: string;
  destination: StationRef | null;
  services: BoardService[];
}

export interface StationBoard {
  /** Next services from now, soonest first. */
  upcoming: BoardService[];
  /** Upcoming services grouped by where they go, soonest group first. */
  directions: BoardDirection[];
  /** Every service of the day, by timetable time, for the timeline strip. */
  day: BoardService[];
}

/** Minutes since midnight in Bangkok, whatever the browser's time zone. */
export function bangkokMinutes(nowMs: number): number {
  // Thailand has no daylight saving time: UTC+7 all year.
  const minutes = Math.floor(nowMs / 60_000) + 7 * 60;
  return ((minutes % DAY_MIN) + DAY_MIN) % DAY_MIN;
}

export function parseClock(value: string | null | undefined): number | null {
  if (!value) return null;
  const [h, m] = value.split(':').map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}

export function formatClock(minutes: number): string {
  const m = ((Math.round(minutes) % DAY_MIN) + DAY_MIN) % DAY_MIN;
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}

interface LiveStop {
  arrivalMs: number | null;
  departureMs: number | null;
  delayMinutes: number;
}

/** Expected arrival/departure at a station for every running train. */
export function liveStopsAt(
  stationId: number,
  trajectories: Iterable<Trajectory>
): Map<number, LiveStop> {
  const stops = new Map<number, LiveStop>();
  for (const trajectory of trajectories) {
    for (const anchor of trajectory.anchors) {
      if (anchor.station_id !== stationId) continue;
      const stop = stops.get(trajectory.train_id) ?? {
        arrivalMs: null,
        departureMs: null,
        delayMinutes: 0,
      };
      if (anchor.event === 'arrival') stop.arrivalMs = anchor.t_ms;
      else stop.departureMs = anchor.t_ms;
      stop.delayMinutes = Math.max(stop.delayMinutes, anchor.delay_minutes);
      stops.set(trajectory.train_id, stop);
    }
  }
  return stops;
}

/** `delta` in (-RECENT_MIN, DAY_MIN - RECENT_MIN]: recent past or the next 21 h. */
function wrapDelta(delta: number): number {
  let d = delta % DAY_MIN;
  if (d <= -RECENT_MIN) d += DAY_MIN;
  if (d > DAY_MIN - RECENT_MIN) d -= DAY_MIN;
  return d;
}

export function buildStationBoard(
  stationId: number,
  schedules: readonly Schedule[],
  live: ReadonlyMap<number, LiveStop>,
  nowMs: number
): StationBoard {
  const now = bangkokMinutes(nowMs) + (nowMs % 60_000) / 60_000;
  const day: BoardService[] = [];

  for (const schedule of schedules) {
    const arrival = parseClock(schedule.arrival_time);
    const departure = parseClock(schedule.departure_time);
    // Older servers do not send the terminals yet: undefined, not null.
    const destination: StationRef | null = schedule.destination ?? null;
    const origin: StationRef | null = schedule.origin ?? null;
    const terminates =
      destination?.id === stationId || (departure === null && arrival !== null);
    const originates = origin?.id === stationId;
    const scheduledMin = terminates
      ? (arrival ?? departure)
      : (departure ?? arrival);
    if (scheduledMin === null) continue;

    const stop = live.get(schedule.train_id);
    const expectedMs = stop
      ? terminates
        ? (stop.arrivalMs ?? stop.departureMs)
        : (stop.departureMs ?? stop.arrivalMs)
      : null;
    const minutesUntil =
      expectedMs !== null
        ? (expectedMs - nowMs) / 60_000
        : wrapDelta(scheduledMin - now);

    let status: ServiceStatus;
    if (
      stop?.arrivalMs != null &&
      stop.departureMs != null &&
      stop.arrivalMs <= nowMs &&
      nowMs < stop.departureMs
    ) {
      status = 'at_station';
    } else if (minutesUntil < 0) {
      status = terminates ? 'arrived' : 'departed';
    } else if (minutesUntil < 2) {
      status = 'due';
    } else {
      status = 'upcoming';
    }

    day.push({
      scheduleId: schedule.id,
      trainId: schedule.train_id,
      trainNumber: schedule.train?.train_number ?? String(schedule.train_id),
      trainType: schedule.train?.train_type ?? null,
      origin,
      destination,
      terminates,
      originates,
      scheduledMin,
      expectedMin:
        expectedMs !== null ? bangkokMinutes(expectedMs) : scheduledMin,
      minutesUntil,
      delayMinutes: stop?.delayMinutes ?? 0,
      live: stop !== undefined,
      status,
      platform: schedule.platform,
    });
  }

  day.sort((a, b) => a.scheduledMin - b.scheduledMin);
  const upcoming = day
    .filter((s) => s.status === 'at_station' || s.minutesUntil >= 0)
    .sort((a, b) => a.minutesUntil - b.minutesUntil);

  const groups = new Map<string, BoardDirection>();
  for (const service of upcoming) {
    const key = service.terminates
      ? 'terminating'
      : String(service.destination?.id ?? 'unknown');
    const group = groups.get(key) ?? {
      key,
      destination: service.terminates ? null : service.destination,
      services: [],
    };
    group.services.push(service);
    groups.set(key, group);
  }

  return { upcoming, directions: Array.from(groups.values()), day };
}
