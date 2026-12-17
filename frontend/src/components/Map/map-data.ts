/**
 * GeoJSON builders for the map overlay: network, stations, the selected
 * train's route and stops, and low-zoom train points.
 *
 * Pure functions of the store data, so the map component only moves data
 * into sources.
 */

import type { FeatureCollection, LineString, Point } from 'geojson';

import type {
  NetworkEdgeCollection,
  Station,
  TrainRoute,
  Trajectory,
  TimetableDetail,
} from '@/types';
import { routeLineFor, windowDistanceAt, type LonLat } from '@/lib/route-line';
import { formatClock } from '@/lib/time';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';
import { getRouteColor, getTrainTypeColor } from '@/lib/utils';

/** Well-known interchange stations, drawn larger. */
export const MAJOR_STATIONS: ReadonlySet<string> = new Set([
  'BKK',
  'BSG',
  'CNX',
  'HDY',
  'UBN',
  'NKI',
  'PSL',
  'NKR',
  'SRT',
]);

export function delayColor(delayMinutes: number): string {
  if (delayMinutes <= 0) return '#43A047';
  if (delayMinutes <= 5) return '#FDD835';
  if (delayMinutes <= 15) return '#FB8C00';
  return '#E53935';
}

export function emptyCollection<
  G extends Point | LineString,
>(): FeatureCollection<G> {
  return { type: 'FeatureCollection', features: [] };
}

/** Network edges with each undirected pair kept once, coloured by line. */
export function networkFeatures(
  edges: NetworkEdgeCollection | null | undefined
): FeatureCollection<LineString> {
  const seen = new Set<string>();
  const features: FeatureCollection<LineString>['features'] = [];
  for (const edge of edges?.features ?? []) {
    const a = edge.properties.from_node_id;
    const b = edge.properties.to_node_id;
    const key = `${Math.min(a, b)}:${Math.max(a, b)}`;
    if (seen.has(key)) continue;
    seen.add(key);
    features.push({
      type: 'Feature',
      geometry: edge.geometry as LineString,
      properties: {
        color: getRouteColor(String(edge.properties.route_type ?? '')),
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

export function stationFeatures(
  stations: Station[],
  locale: string
): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: stations.map((station) => ({
      type: 'Feature',
      id: station.id,
      geometry: {
        type: 'Point',
        coordinates: station.location.coordinates as [number, number],
      },
      properties: {
        id: station.id,
        major: MAJOR_STATIONS.has(station.code),
        name:
          locale === 'th' && station.name_th ? station.name_th : station.name,
      },
    })),
  };
}

/**
 * The selected train's route: the whole of it once fetched, until then the
 * stretch around the train its trajectory carries.
 */
export function selectedRouteFeatures(
  trajectory: Trajectory | null,
  route: TrainRoute | null = null
): FeatureCollection<LineString> {
  if (!trajectory) return emptyCollection();
  const coords =
    route && route.train_id === trajectory.train_id
      ? route.route_coords
      : trajectory.route_coords;
  if (coords.length < 2) return emptyCollection();
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: coords as unknown as number[][],
        },
        properties: { color: getTrainTypeColor(trajectory.meta.train_type) },
      },
    ],
  };
}

export type StopState = 'passed' | 'next' | 'pending';

/**
 * One point per scheduled stop of the selected train: placed at its
 * departure (where the train stands), labelled with the arrival time; the
 * first stop ahead of the train is `next`.
 */
export function stopFeatures(
  trajectory: Trajectory | null,
  nowMs: number
): FeatureCollection<Point> {
  if (
    !trajectory ||
    trajectory.route_coords.length < 2 ||
    !trajectory.anchors.length
  ) {
    return emptyCollection();
  }
  type Anchor = Trajectory['anchors'][number];
  const byStation = new Map<string, { pos: Anchor; time: Anchor }>();
  for (const anchor of trajectory.anchors) {
    const key =
      anchor.station_id !== null
        ? String(anchor.station_id)
        : anchor.station_name;
    const entry = byStation.get(key);
    if (!entry) byStation.set(key, { pos: anchor, time: anchor });
    else {
      if (anchor.event === 'departure') entry.pos = anchor;
      if (anchor.event === 'arrival') entry.time = anchor;
    }
  }

  const frame = getTrajectoryFrameAt(nowMs, trajectory);
  const current =
    frame?.geomFraction ?? trajectory.meta.route_progress_pct / 100;
  const forward = frame?.travelForward ?? true;
  const stops = Array.from(byStation.values()).sort((a, b) =>
    forward
      ? a.pos.geom_fraction - b.pos.geom_fraction
      : b.pos.geom_fraction - a.pos.geom_fraction
  );

  const line = routeLineFor(trajectory.route_coords as unknown as LonLat[]);
  let nextFound = false;
  return {
    type: 'FeatureCollection',
    features: stops.map(({ pos, time }) => {
      const passed = forward
        ? pos.geom_fraction < current
        : pos.geom_fraction > current;
      let state: StopState = passed ? 'passed' : 'pending';
      if (!passed && !nextFound) {
        state = 'next';
        nextFound = true;
      }
      // Older servers do not pin anchors; their route_coords was whole.
      const point =
        pos.lon != null && pos.lat != null
          ? { lon: pos.lon, lat: pos.lat }
          : line.pointAt(
              windowDistanceAt(line, trajectory.route_window, pos.geom_fraction)
            );
      const scheduled = formatClock(time.scheduled_minutes);
      const late = !passed && time.delay_minutes > 0;
      return {
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [point.lon, point.lat] },
        properties: {
          state,
          name: pos.station_name,
          label: late
            ? `${formatClock(time.adjusted_minutes)} (${scheduled})`
            : scheduled,
          late,
        },
      };
    }),
  };
}

/** Head positions for the low-zoom point layer. */
export function trainPointFeatures(
  trajectories: Iterable<Trajectory>,
  nowMs: number,
  selectedId: number | null
): FeatureCollection<Point> {
  const features: FeatureCollection<Point>['features'] = [];
  for (const trajectory of trajectories) {
    const frame = getTrajectoryFrameAt(nowMs, trajectory);
    if (!frame) continue;
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [frame.lon, frame.lat] },
      properties: {
        id: trajectory.train_id,
        number: trajectory.meta.train_number,
        color: getTrainTypeColor(trajectory.meta.train_type),
        delayColor: delayColor(trajectory.meta.delay_minutes),
        bearing: frame.travelForward
          ? frame.rotation
          : (frame.rotation + 180) % 360,
        selected: trajectory.train_id === selectedId,
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

export interface LabelText {
  minutes: string;
  arriving: string;
}

/** "12 min → Ayutthaya", "arriving → Ayutthaya", or "" without a next stop. */
export function nextStopText(
  trajectory: Trajectory,
  nowMs: number,
  locale: string,
  text: LabelText
): string {
  const { meta } = trajectory;
  const next =
    locale === 'th' && meta.next_station_th
      ? meta.next_station_th
      : meta.next_station;
  if (!next) return '';
  if (meta.eta_next_ms === null) return `→ ${next}`;
  const minutes = Math.round((meta.eta_next_ms - nowMs) / 60_000);
  const eta = minutes <= 0 ? text.arriving : `${minutes} ${text.minutes}`;
  return `${eta} → ${next}`;
}

/**
 * Labels above every train at street zoom (the selected one has its own,
 * richer label). Anchored at the locomotive the 3D layer drew last frame.
 */
export function trainLabelFeatures(
  trajectories: Iterable<Trajectory>,
  heads: ReadonlyMap<number, { lon: number; lat: number }>,
  nowMs: number,
  selectedId: number | null,
  locale: string,
  text: LabelText
): FeatureCollection<Point> {
  const features: FeatureCollection<Point>['features'] = [];
  for (const trajectory of trajectories) {
    if (trajectory.train_id === selectedId) continue;
    const head = heads.get(trajectory.train_id);
    if (!head) continue;
    const next = nextStopText(trajectory, nowMs, locale, text);
    features.push({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [head.lon, head.lat] },
      properties: {
        id: trajectory.train_id,
        label: next
          ? `${trajectory.meta.train_number}  ${next}`
          : trajectory.meta.train_number,
        delayed: trajectory.meta.delay_minutes > 0,
      },
    });
  }
  return { type: 'FeatureCollection', features };
}

/**
 * The track of a train that is not on the line, from its timetable. Drawn
 * in the same layer as a live train's route.
 */
export function plannedRouteFeatures(
  planned: TimetableDetail | null
): FeatureCollection<LineString> {
  if (!planned || planned.route_coords.length < 2) return emptyCollection();
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: { type: 'LineString', coordinates: planned.route_coords },
        properties: { color: getTrainTypeColor(planned.train_type) },
      },
    ],
  };
}

/** The stops of a train that is not on the line, labelled with their times. */
export function plannedStopFeatures(
  planned: TimetableDetail | null
): FeatureCollection<Point> {
  if (!planned) return emptyCollection();
  return {
    type: 'FeatureCollection',
    features: planned.stops.flatMap((stop) => {
      if (stop.lon == null || stop.lat == null) return [];
      const time = stop.departure_time ?? stop.arrival_time;
      return [
        {
          type: 'Feature' as const,
          geometry: {
            type: 'Point' as const,
            coordinates: [stop.lon, stop.lat],
          },
          properties: {
            state: 'pending' as StopState,
            name: stop.station.name,
            label: time ?? '',
            late: false,
          },
        },
      ];
    }),
  };
}
