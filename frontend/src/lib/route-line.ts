/**
 * A route polyline measured once, then queried by distance in metres.
 *
 * Trains are drawn at real scale: every carriage is placed by walking a
 * number of metres along the rail. Measuring the polyline costs O(n); each
 * lookup afterwards is an O(log n) bisection. A measured line is cached per
 * `route_coords` array, so the animation loop never re-measures a route —
 * re-measuring per frame is exactly what once pinned the simulation worker
 * at its CPU limit.
 */

const EARTH_RADIUS_M = 6_371_008.8;
const DEG = Math.PI / 180;

export type LonLat = readonly [number, number];

export interface RoutePoint {
  lon: number;
  lat: number;
  /** Compass bearing of the polyline at this point, clockwise from North. */
  bearing: number;
}

export function haversineM(a: LonLat, b: LonLat): number {
  const dLat = (b[1] - a[1]) * DEG;
  const dLon = (b[0] - a[0]) * DEG;
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a[1] * DEG) * Math.cos(b[1] * DEG) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(s)));
}

/** Initial great-circle bearing from `a` to `b` in degrees, 0..360. */
export function bearingDeg(a: LonLat, b: LonLat): number {
  const lat1 = a[1] * DEG;
  const lat2 = b[1] * DEG;
  const dLon = (b[0] - a[0]) * DEG;
  const y = Math.sin(dLon) * Math.cos(lat2);
  const x =
    Math.cos(lat1) * Math.sin(lat2) -
    Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
  const deg = Math.atan2(y, x) / DEG;
  return (deg + 360) % 360;
}

export class RouteLine {
  readonly coords: readonly LonLat[];
  /** `cumulative[i]` = metres from the first vertex to vertex `i`. */
  readonly cumulative: Float64Array;
  readonly lengthM: number;

  constructor(coords: readonly LonLat[]) {
    this.coords = coords;
    this.cumulative = new Float64Array(coords.length);
    let total = 0;
    for (let i = 1; i < coords.length; i++) {
      total += haversineM(coords[i - 1], coords[i]);
      this.cumulative[i] = total;
    }
    this.lengthM = total;
  }

  /** Metres from the start of the line at a 0..1 fraction of its length. */
  distanceAtFraction(fraction: number): number {
    return Math.max(0, Math.min(1, fraction)) * this.lengthM;
  }

  /**
   * The point `distanceM` metres from the start. Distances outside the line
   * are extrapolated along the first/last segment so that a train standing at
   * a terminus keeps its full length instead of folding onto one point.
   */
  pointAt(distanceM: number): RoutePoint {
    const { coords, cumulative } = this;
    const n = coords.length;
    if (n === 0) return { lon: 0, lat: 0, bearing: 0 };
    if (n === 1 || this.lengthM <= 0) {
      return { lon: coords[0][0], lat: coords[0][1], bearing: 0 };
    }

    let i: number; // segment index: from vertex i to i + 1
    if (distanceM <= 0) i = firstNonZeroSegment(cumulative);
    else if (distanceM >= this.lengthM) i = lastNonZeroSegment(cumulative);
    else {
      // Smallest vertex index whose cumulative distance reaches distanceM.
      let lo = 1;
      let hi = n - 1;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (cumulative[mid] < distanceM) lo = mid + 1;
        else hi = mid;
      }
      i = lo - 1;
    }

    const a = coords[i];
    const b = coords[i + 1];
    const segment = cumulative[i + 1] - cumulative[i];
    const t = segment > 0 ? (distanceM - cumulative[i]) / segment : 0;
    return {
      lon: a[0] + (b[0] - a[0]) * t,
      lat: a[1] + (b[1] - a[1]) * t,
      bearing: bearingDeg(a, b),
    };
  }
}

function firstNonZeroSegment(cumulative: Float64Array): number {
  for (let i = 0; i < cumulative.length - 1; i++) {
    if (cumulative[i + 1] > cumulative[i]) return i;
  }
  return 0;
}

function lastNonZeroSegment(cumulative: Float64Array): number {
  for (let i = cumulative.length - 2; i >= 0; i--) {
    if (cumulative[i + 1] > cumulative[i]) return i;
  }
  return cumulative.length - 2;
}

/**
 * Metres along a trajectory's `route_coords` at a `geom_fraction` of its full
 * route. `route_coords` is only the stretch around the train; `window` gives
 * the full-route fractions of its two ends (absent from older servers, whose
 * `route_coords` was the whole route).
 */
export function windowDistanceAt(
  line: RouteLine,
  window: readonly [number, number] | undefined,
  fraction: number
): number {
  const [start, end] = window ?? [0, 1];
  const local = end > start ? (fraction - start) / (end - start) : fraction;
  return line.distanceAtFraction(local);
}

const cache = new WeakMap<object, RouteLine>();

/** The measured line of a `route_coords` array, measured at most once. */
export function routeLineFor(coords: readonly LonLat[]): RouteLine {
  let line = cache.get(coords);
  if (!line) {
    line = new RouteLine(coords);
    cache.set(coords, line);
  }
  return line;
}
