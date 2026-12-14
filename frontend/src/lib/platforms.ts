/**
 * Station platforms for the 3D map, derived from the track network.
 *
 * The data has no platform geometry, only a point per station. A station is
 * snapped to the nearest track and gets a platform on each side of it,
 * following the track's actual curve over the platform's length. Edges in
 * the network are split at stations, so the track through a station is the
 * nearest edge joined with the edge that continues it most straight.
 */

import type { Feature, FeatureCollection, Polygon } from 'geojson';

import { RouteLine, type LonLat } from './route-line';

export interface PlatformStation {
  id: number;
  major: boolean;
  coordinates: LonLat;
}

export interface PlatformOptions {
  /** Ignore stations farther than this from any track. */
  maxSnapM?: number;
  lengthM?: number;
  majorLengthM?: number;
  widthM?: number;
  /** Track centre line to the platform edge (half a carriage + clearance). */
  edgeOffsetM?: number;
  /** Points per side of a platform outline. */
  samples?: number;
}

const DEFAULTS: Required<PlatformOptions> = {
  maxSnapM: 60,
  lengthM: 200,
  majorLengthM: 320,
  widthM: 4,
  edgeOffsetM: 1.6,
  samples: 12,
};

const CELL_DEG = 0.01;
const M_PER_DEG = 111_320;

type Line = readonly LonLat[];

interface Segment {
  line: number;
  index: number;
}

/** Local equirectangular metres around a latitude, enough within ~1 km. */
function toMetres(p: LonLat, cosLat: number): [number, number] {
  return [p[0] * M_PER_DEG * cosLat, p[1] * M_PER_DEG];
}

function endpointKey(p: LonLat): string {
  return `${p[0].toFixed(5)},${p[1].toFixed(5)}`;
}

export class TrackIndex {
  private readonly grid = new Map<string, Segment[]>();
  private readonly byEndpoint = new Map<string, number[]>();

  constructor(readonly lines: readonly Line[]) {
    lines.forEach((line, lineIndex) => {
      if (line.length < 2) return;
      for (const end of [line[0], line[line.length - 1]]) {
        const key = endpointKey(end);
        const list = this.byEndpoint.get(key) ?? [];
        list.push(lineIndex);
        this.byEndpoint.set(key, list);
      }
      for (let i = 0; i < line.length - 1; i++) {
        const [a, b] = [line[i], line[i + 1]];
        const x0 = Math.floor(Math.min(a[0], b[0]) / CELL_DEG);
        const x1 = Math.floor(Math.max(a[0], b[0]) / CELL_DEG);
        const y0 = Math.floor(Math.min(a[1], b[1]) / CELL_DEG);
        const y1 = Math.floor(Math.max(a[1], b[1]) / CELL_DEG);
        for (let x = x0; x <= x1; x++) {
          for (let y = y0; y <= y1; y++) {
            const key = `${x}:${y}`;
            const cell = this.grid.get(key) ?? [];
            cell.push({ line: lineIndex, index: i });
            this.grid.set(key, cell);
          }
        }
      }
    });
  }

  /** Nearest track to a point: line index, metres from it, and the foot. */
  nearest(p: LonLat): { line: number; distanceM: number; foot: LonLat } | null {
    const cosLat = Math.cos((p[1] * Math.PI) / 180);
    const [px, py] = toMetres(p, cosLat);
    const cx = Math.floor(p[0] / CELL_DEG);
    const cy = Math.floor(p[1] / CELL_DEG);
    let best: { line: number; distanceM: number; foot: LonLat } | null = null;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (const seg of this.grid.get(`${cx + dx}:${cy + dy}`) ?? []) {
          const line = this.lines[seg.line];
          const a = line[seg.index];
          const b = line[seg.index + 1];
          const [ax, ay] = toMetres(a, cosLat);
          const [bx, by] = toMetres(b, cosLat);
          const vx = bx - ax;
          const vy = by - ay;
          const len2 = vx * vx + vy * vy;
          const t =
            len2 > 0
              ? Math.max(
                  0,
                  Math.min(1, ((px - ax) * vx + (py - ay) * vy) / len2)
                )
              : 0;
          const d = Math.hypot(px - ax - t * vx, py - ay - t * vy);
          if (!best || d < best.distanceM) {
            best = {
              line: seg.line,
              distanceM: d,
              foot: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
            };
          }
        }
      }
    }
    return best;
  }

  /**
   * The line extended at both ends by the neighbour that continues it most
   * straight, so a platform at a node does not stop where an edge does.
   */
  extended(lineIndex: number): LonLat[] {
    const line = this.lines[lineIndex];
    const before = this.continuation(lineIndex, line[0], line[1]);
    const after = this.continuation(
      lineIndex,
      line[line.length - 1],
      line[line.length - 2]
    );
    return [...before.reverse(), ...line, ...after];
  }

  /** Vertices beyond `end` (excluding it) of the straightest continuation. */
  private continuation(
    lineIndex: number,
    end: LonLat,
    inner: LonLat
  ): LonLat[] {
    const heading = Math.atan2(end[1] - inner[1], end[0] - inner[0]);
    let best: LonLat[] = [];
    let bestTurn = Math.PI / 4; // ignore branches turning more than 45°
    for (const other of this.byEndpoint.get(endpointKey(end)) ?? []) {
      if (other === lineIndex) continue;
      const line = this.lines[other];
      const forward = endpointKey(line[0]) === endpointKey(end);
      const path = forward ? line.slice(1) : line.slice(0, -1).reverse();
      if (path.length === 0) continue;
      const next = path[0];
      const turn = Math.abs(
        normalizeAngle(Math.atan2(next[1] - end[1], next[0] - end[0]) - heading)
      );
      if (turn < bestTurn) {
        bestTurn = turn;
        best = path;
      }
    }
    return best;
  }
}

function normalizeAngle(a: number): number {
  while (a > Math.PI) a -= 2 * Math.PI;
  while (a < -Math.PI) a += 2 * Math.PI;
  return a;
}

/** Offset a point sideways (positive = right of the bearing) in metres. */
function offset(
  lon: number,
  lat: number,
  bearingDeg: number,
  metres: number
): LonLat {
  const right = ((bearingDeg + 90) * Math.PI) / 180;
  const dLat = (Math.cos(right) * metres) / M_PER_DEG;
  const dLon =
    (Math.sin(right) * metres) / (M_PER_DEG * Math.cos((lat * Math.PI) / 180));
  return [lon + dLon, lat + dLat];
}

/** Metres from the start of `line` to the point on it closest to `p`. */
function distanceAlong(line: RouteLine, p: LonLat): number {
  const cosLat = Math.cos((p[1] * Math.PI) / 180);
  const [px, py] = toMetres(p, cosLat);
  const { coords, cumulative } = line;
  let best = 0;
  let bestD = Infinity;
  for (let i = 0; i < coords.length - 1; i++) {
    const [ax, ay] = toMetres(coords[i], cosLat);
    const [bx, by] = toMetres(coords[i + 1], cosLat);
    const vx = bx - ax;
    const vy = by - ay;
    const len2 = vx * vx + vy * vy;
    const t =
      len2 > 0
        ? Math.max(0, Math.min(1, ((px - ax) * vx + (py - ay) * vy) / len2))
        : 0;
    const d = Math.hypot(px - ax - t * vx, py - ay - t * vy);
    if (d < bestD) {
      bestD = d;
      best = cumulative[i] + t * (cumulative[i + 1] - cumulative[i]);
    }
  }
  return best;
}

export function platformFeatures(
  stations: readonly PlatformStation[],
  index: TrackIndex,
  options: PlatformOptions = {}
): FeatureCollection<Polygon> {
  const o = { ...DEFAULTS, ...options };
  const features: Feature<Polygon>[] = [];
  for (const station of stations) {
    const hit = index.nearest(station.coordinates);
    if (!hit || hit.distanceM > o.maxSnapM) continue;
    const track = new RouteLine(index.extended(hit.line));
    if (track.lengthM <= 0) continue;
    const length = Math.min(
      station.major ? o.majorLengthM : o.lengthM,
      track.lengthM
    );
    const centre = distanceAlong(track, hit.foot);
    const start = Math.max(
      0,
      Math.min(track.lengthM - length, centre - length / 2)
    );

    for (const side of [1, -1]) {
      const inner: LonLat[] = [];
      const outer: LonLat[] = [];
      for (let k = 0; k <= o.samples; k++) {
        const pt = track.pointAt(start + (length * k) / o.samples);
        inner.push(offset(pt.lon, pt.lat, pt.bearing, side * o.edgeOffsetM));
        outer.push(
          offset(pt.lon, pt.lat, pt.bearing, side * (o.edgeOffsetM + o.widthM))
        );
      }
      const ring = [...inner, ...outer.reverse(), inner[0]].map(
        ([lon, lat]) => [lon, lat]
      );
      features.push({
        type: 'Feature',
        geometry: { type: 'Polygon', coordinates: [ring] },
        properties: { station_id: station.id, major: station.major },
      });
    }
  }
  return { type: 'FeatureCollection', features };
}
