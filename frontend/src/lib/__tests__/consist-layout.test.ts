import {
  COUPLING_GAP_M,
  consistLengthM,
  layoutConsist,
} from '@/lib/consist-layout';
import { haversineM, RouteLine, type LonLat } from '@/lib/route-line';

const NORTHBOUND = new RouteLine([
  [100.5, 13.7],
  [100.5, 13.72],
]);

// An L-shaped line: 1.1 km north, then 1.1 km east.
const CORNER: LonLat = [100.5, 13.71];
const L_SHAPED = new RouteLine([[100.5, 13.7], CORNER, [100.5113, 13.71]]);

const CONSIST = { locomotive_length_m: 20, car_count: 3, car_length_m: 24 };

describe('layoutConsist', () => {
  it('places the locomotive first and carriages behind it at real length', () => {
    const head = 1500;
    const poses = layoutConsist({
      line: NORTHBOUND,
      consist: CONSIST,
      headDistanceM: head,
      travelForward: true,
    });
    expect(poses.map((p) => p.kind)).toEqual([
      'locomotive',
      'car',
      'car',
      'car',
    ]);

    const start: LonLat = [100.5, 13.7];
    const along = poses.map((p) => haversineM(start, [p.lon, p.lat]));
    expect(along[0]).toBeCloseTo(head - 10, 0); // loco centre: half its length
    expect(along[1]).toBeCloseTo(head - 20 - COUPLING_GAP_M - 12, 0);
    expect(along[0] - along[1]).toBeCloseTo(10 + COUPLING_GAP_M + 12, 0);
    for (const pose of poses) expect(pose.bearing).toBeCloseTo(0, 2);
  });

  it('lays the train out the other way when it runs against the line', () => {
    const poses = layoutConsist({
      line: NORTHBOUND,
      consist: CONSIST,
      headDistanceM: 500,
      travelForward: false,
    });
    // Head faces south; carriages trail to the north of it.
    expect(poses[0].bearing).toBeCloseTo(180, 2);
    expect(poses[3].lat).toBeGreaterThan(poses[0].lat);
  });

  it('bends through a curve instead of sticking out of it', () => {
    const cornerDistance = haversineM([100.5, 13.7], CORNER);
    const poses = layoutConsist({
      line: L_SHAPED,
      consist: CONSIST,
      headDistanceM: cornerDistance + 40,
      travelForward: true,
    });
    // The locomotive is past the corner (heading east), the last carriage
    // has not reached it yet (heading north).
    expect(poses[0].bearing).toBeCloseTo(90, 0);
    expect(poses[3].bearing).toBeCloseTo(0, 0);
    // No vehicle body leaves the rail corridor by more than a few metres.
    for (const pose of poses) {
      const offNorthLeg = haversineM([100.5, pose.lat], [pose.lon, pose.lat]);
      const offEastLeg = haversineM(
        [pose.lon, CORNER[1]],
        [pose.lon, pose.lat]
      );
      expect(Math.min(offNorthLeg, offEastLeg)).toBeLessThan(10);
    }
  });

  it('caps the carriage count and tolerates junk counts', () => {
    const many = layoutConsist({
      line: NORTHBOUND,
      consist: { ...CONSIST, car_count: 500 },
      headDistanceM: 2000,
      travelForward: true,
      maxCars: 12,
    });
    expect(many).toHaveLength(13);
    const none = layoutConsist({
      line: NORTHBOUND,
      consist: { ...CONSIST, car_count: -3 },
      headDistanceM: 2000,
      travelForward: true,
    });
    expect(none).toHaveLength(1);
  });
});

describe('consistLengthM', () => {
  it('adds every vehicle and coupling', () => {
    expect(consistLengthM(CONSIST)).toBe(20 + 3 * 24 + 3 * COUPLING_GAP_M);
  });
});

it('preserves TTS vehicle types and order without inventing a leading engine', () => {
  const car = {
    position: null,
    bogey_name: null,
    seats: null,
    number: null,
    travel_class: null,
    aircon: null,
    label_en: null,
    label_th: null,
    changed: false,
  };
  const consist = {
    ...CONSIST,
    formation: {
      latest_station: null,
      notice_en: null,
      snapshot: null,
      notice_th: null,
      runhash: 'abc',
      source: 'tts' as const,
      vehicles: [
        { ...car, kind: 'sleeper' as const },
        { ...car, kind: 'dining' as const },
        { ...car, kind: 'locomotive' as const },
      ],
    },
  };
  const poses = layoutConsist({
    line: NORTHBOUND,
    consist,
    headDistanceM: 1500,
    travelForward: true,
  });
  expect(poses.map((p) => p.vehicle?.kind)).toEqual([
    'sleeper',
    'dining',
    'locomotive',
  ]);
  expect(consistLengthM(consist)).toBe(24 + 24 + 20 + 2 * COUPLING_GAP_M);
});
