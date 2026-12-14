/**
 * The departure board of one station: which trains come next, in which
 * direction, how late, and the day's services as a timeline.
 *
 * Timetable times are Bangkok wall-clock times. A train that is running has
 * a live trajectory whose anchors carry the expected time of every stop
 * (`t_ms`, delay included); those win over the timetable. Everything else is
 * an estimate from the timetable, and the board says so.
 */

import { type LonLat, bearingDeg, haversineM } from '@/lib/route-line';
import type { Schedule, Trajectory } from '@/types';

const DAY_MIN = 24 * 60;
/** Services this long ago still show as "departed" (and on the timeline). */
const RECENT_MIN = 180;
/** Services whose travel bearings differ by less than this share a track direction. */
const SAME_DIRECTION_DEG = 50;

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
  /** The stop before this one and the stop after it (null at the ends). */
  previousStop: StationRef | null;
  nextStop: StationRef | null;
  /**
   * Compass bearing the train leaves in (toward its next stop; for a train
   * ending here, the way it was going). Null when stations cannot be located.
   */
  travelBearing: number | null;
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
  /** Minutes from now to the expected arrival here (the departure if none). */
  arrivalMinutesUntil: number;
  delayMinutes: number;
  /** Times come from a running train, not only the timetable. */
  live: boolean;
  status: ServiceStatus;
  platform: string | null;
}

export interface BoardDirection {
  /**
   * `dir-N` for a track direction found from bearings; without locations,
   * the destination id, or `terminating` for trains ending here.
   */
  key: string;
  /** Where its trains go, most frequent first; empty if all end here. */
  destinations: StationRef[];
  /** The nearest next stop this way: the neighbour on the line diagram. */
  toward: StationRef | null;
  /** The nearest previous stop: where its trains come from. */
  from: StationRef | null;
  /** Mean travel bearing, degrees; null for groups made without locations. */
  bearing: number | null;
  /** Upcoming services, soonest first. */
  services: BoardService[];
  /** The day's services this way, by timetable time. */
  day: BoardService[];
  /** The latest service that already left (or arrived), if any. */
  last: BoardService | null;
}

export interface BoardOptions {
  /** Station coordinates by id; enables grouping by track direction. */
  locate?: (stationId: number) => LonLat | null;
}

export interface StationBoard {
  /** Next services from now, soonest first. */
  upcoming: BoardService[];
  /**
   * Services grouped by the way they travel, soonest upcoming group first;
   * groups with nothing upcoming come last.
   */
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
  nowMs: number,
  options: BoardOptions = {}
): StationBoard {
  const here = options.locate?.(stationId) ?? null;
  const at = (ref: StationRef | null): LonLat | null =>
    ref && options.locate ? options.locate(ref.id) : null;
  /** Bearing from this station to another, if both are located and apart. */
  const toward = (ref: StationRef | null): number | null => {
    const there = at(ref);
    if (!here || !there || haversineM(here, there) < 50) return null;
    return bearingDeg(here, there);
  };
  const now = bangkokMinutes(nowMs) + (nowMs % 60_000) / 60_000;
  const day: BoardService[] = [];

  for (const schedule of schedules) {
    const arrival = parseClock(schedule.arrival_time);
    const departure = parseClock(schedule.departure_time);
    // Older servers do not send the terminals yet: undefined, not null.
    const destination: StationRef | null = schedule.destination ?? null;
    const origin: StationRef | null = schedule.origin ?? null;
    const previousStop: StationRef | null = schedule.previous_station ?? null;
    const nextStop: StationRef | null = schedule.next_station ?? null;
    const terminates =
      destination?.id === stationId || (departure === null && arrival !== null);
    const originates = origin?.id === stationId;
    const scheduledMin = terminates
      ? (arrival ?? departure)
      : (departure ?? arrival);
    if (scheduledMin === null) continue;
    const ahead = toward(nextStop) ?? (terminates ? null : toward(destination));
    const behind = toward(previousStop) ?? toward(origin);
    const travelBearing =
      ahead ?? (behind === null ? null : (behind + 180) % 360);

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

    const arrivalMs = stop ? (stop.arrivalMs ?? expectedMs) : null;
    const arrivalMinutesUntil =
      arrivalMs !== null
        ? (arrivalMs - nowMs) / 60_000
        : arrival !== null
          ? wrapDelta(arrival - now)
          : minutesUntil;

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
      previousStop,
      nextStop,
      travelBearing,
      terminates,
      originates,
      scheduledMin,
      expectedMin:
        expectedMs !== null ? bangkokMinutes(expectedMs) : scheduledMin,
      minutesUntil,
      arrivalMinutesUntil,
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

  const directions = groupDirections(day, upcoming, here !== null, (ref) => {
    const there = at(ref);
    return here && there ? haversineM(here, there) : Infinity;
  });
  return { upcoming, directions, day };
}

/** Angular distance between two bearings, 0–180°. */
function bearingGap(a: number, b: number): number {
  const d = Math.abs(a - b) % 360;
  return d > 180 ? 360 - d : d;
}

function mostFrequent(refs: (StationRef | null)[]): StationRef[] {
  const counts = new Map<number, { ref: StationRef; n: number }>();
  for (const ref of refs) {
    if (!ref) continue;
    const entry = counts.get(ref.id) ?? { ref, n: 0 };
    entry.n += 1;
    counts.set(ref.id, entry);
  }
  return Array.from(counts.values())
    .sort((a, b) => b.n - a.n)
    .map((e) => e.ref);
}

function nearest(
  refs: (StationRef | null)[],
  distance: (ref: StationRef) => number
): StationRef | null {
  let best: StationRef | null = null;
  let bestM = Infinity;
  for (const ref of refs) {
    if (!ref) continue;
    const m = distance(ref);
    if (m < bestM) [best, bestM] = [ref, m];
  }
  return best ?? mostFrequent(refs)[0] ?? null;
}

/**
 * Track directions, like the platforms of a metro station: services whose
 * travel bearings agree go together, so a train to Chiang Mai and one to
 * Ubon share a card while they share the line. Without station locations,
 * fall back to one group per destination.
 */
function groupDirections(
  day: BoardService[],
  upcoming: BoardService[],
  located: boolean,
  distance: (ref: StationRef) => number
): BoardDirection[] {
  const clusters: {
    key: string;
    x: number;
    y: number;
    members: BoardService[];
  }[] = [];
  const keyOf = new Map<number, string>();
  for (const service of day) {
    let key: string;
    if (located && service.travelBearing !== null) {
      const b = service.travelBearing;
      let cluster = clusters.find(
        (c) =>
          bearingGap((Math.atan2(c.x, c.y) * 180) / Math.PI, b) <
          SAME_DIRECTION_DEG
      );
      if (!cluster) {
        cluster = { key: `dir-${clusters.length}`, x: 0, y: 0, members: [] };
        clusters.push(cluster);
      }
      const rad = (b * Math.PI) / 180;
      cluster.x += Math.sin(rad);
      cluster.y += Math.cos(rad);
      cluster.members.push(service);
      key = cluster.key;
    } else {
      key = service.terminates
        ? 'terminating'
        : String(service.destination?.id ?? 'unknown');
    }
    keyOf.set(service.scheduleId, key);
  }
  const bearingOf = new Map(
    clusters.map((c) => [
      c.key,
      ((Math.atan2(c.x, c.y) * 180) / Math.PI + 360) % 360,
    ])
  );

  const groups = new Map<string, BoardDirection>();
  const group = (key: string): BoardDirection => {
    let g = groups.get(key);
    if (!g) {
      g = {
        key,
        destinations: [],
        toward: null,
        from: null,
        bearing: bearingOf.get(key) ?? null,
        services: [],
        day: [],
        last: null,
      };
      groups.set(key, g);
    }
    return g;
  };
  for (const service of day)
    group(keyOf.get(service.scheduleId)!).day.push(service);
  for (const service of upcoming)
    group(keyOf.get(service.scheduleId)!).services.push(service);

  for (const g of groups.values()) {
    g.destinations = mostFrequent(
      g.day.filter((s) => !s.terminates).map((s) => s.destination)
    );
    g.toward = nearest(
      g.day.map((s) => s.nextStop),
      distance
    );
    g.from = nearest(
      g.day.map((s) => s.previousStop),
      distance
    );
    g.last =
      g.day
        .filter((s) => s.minutesUntil < 0 && s.status !== 'at_station')
        .sort((a, b) => b.minutesUntil - a.minutesUntil)[0] ?? null;
  }

  const soonest = (g: BoardDirection) =>
    g.services[0]?.minutesUntil ?? Infinity;
  return Array.from(groups.values()).sort(
    (a, b) => soonest(a) - soonest(b) || b.day.length - a.day.length
  );
}
