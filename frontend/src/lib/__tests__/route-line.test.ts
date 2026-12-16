import {
  bearingDeg,
  haversineM,
  RouteLine,
  routeLineFor,
  windowDistanceAt,
  type LonLat,
} from '@/lib/route-line';

// ~1.11 km per 0.01° of latitude.
const NORTHBOUND: LonLat[] = [
  [100.5, 13.7],
  [100.5, 13.71],
  [100.5, 13.72],
];

describe('RouteLine', () => {
  it('measures the polyline once, in metres', () => {
    const line = new RouteLine(NORTHBOUND);
    expect(line.lengthM).toBeCloseTo(
      2 * haversineM(NORTHBOUND[0], NORTHBOUND[1]),
      6
    );
    expect(line.lengthM).toBeGreaterThan(2200);
    expect(line.lengthM).toBeLessThan(2250);
  });

  it('finds the point at a distance and the local bearing', () => {
    const line = new RouteLine(NORTHBOUND);
    const mid = line.pointAt(line.lengthM / 2);
    expect(mid.lon).toBeCloseTo(100.5, 9);
    expect(mid.lat).toBeCloseTo(13.71, 6);
    expect(mid.bearing).toBeCloseTo(0, 3);
  });

  it('extrapolates past both ends along the end segments', () => {
    const line = new RouteLine(NORTHBOUND);
    expect(line.pointAt(-100).lat).toBeLessThan(13.7);
    expect(line.pointAt(line.lengthM + 100).lat).toBeGreaterThan(13.72);
  });

  it('skips zero-length segments at the ends', () => {
    const line = new RouteLine([NORTHBOUND[0], NORTHBOUND[0], NORTHBOUND[1]]);
    const before = line.pointAt(-50);
    expect(before.lat).toBeLessThan(13.7);
    expect(before.bearing).toBeCloseTo(0, 3);
  });

  it('handles degenerate input without throwing', () => {
    expect(new RouteLine([]).pointAt(10)).toEqual({
      lon: 0,
      lat: 0,
      bearing: 0,
    });
    expect(new RouteLine([[1, 2]]).pointAt(10)).toEqual({
      lon: 1,
      lat: 2,
      bearing: 0,
    });
  });

  it('caches the measured line per coordinate array', () => {
    const coords: LonLat[] = [...NORTHBOUND];
    expect(routeLineFor(coords)).toBe(routeLineFor(coords));
    expect(routeLineFor([...NORTHBOUND])).not.toBe(routeLineFor(coords));
  });
});

describe('bearingDeg', () => {
  it('points east and south', () => {
    expect(bearingDeg([100, 0], [101, 0])).toBeCloseTo(90, 6);
    expect(bearingDeg([100, 1], [100, 0])).toBeCloseTo(180, 6);
  });
});

describe('windowDistanceAt', () => {
  // A 2.2 km window cut from 40%..60% of an 11 km route.
  const line = new RouteLine(NORTHBOUND);

  it('maps a full-route fraction into the window', () => {
    expect(windowDistanceAt(line, [0.4, 0.6], 0.5)).toBeCloseTo(
      line.lengthM / 2
    );
    expect(windowDistanceAt(line, [0.4, 0.6], 0.4)).toBe(0);
    expect(windowDistanceAt(line, [0.4, 0.6], 0.6)).toBeCloseTo(line.lengthM);
  });

  it('treats a trajectory without a window as the whole route', () => {
    expect(windowDistanceAt(line, undefined, 0.25)).toBeCloseTo(
      line.lengthM / 4
    );
  });

  it('clamps fractions outside the window to its ends', () => {
    expect(windowDistanceAt(line, [0.4, 0.6], 0.1)).toBe(0);
    expect(windowDistanceAt(line, [0.4, 0.6], 0.9)).toBeCloseTo(line.lengthM);
  });
});
