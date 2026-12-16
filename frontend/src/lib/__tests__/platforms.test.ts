import { platformFeatures, TrackIndex } from '@/lib/platforms';
import { haversineM, type LonLat } from '@/lib/route-line';

// Northbound track split at a station node at 13.705 °N, plus a branch that
// turns east at the node.
const NODE: LonLat = [100.5, 13.705];
const SOUTH: LonLat[] = [[100.5, 13.7], NODE];
const NORTH: LonLat[] = [NODE, [100.5, 13.71]];
const BRANCH: LonLat[] = [NODE, [100.51, 13.705]];

describe('TrackIndex', () => {
  const index = new TrackIndex([SOUTH, NORTH, BRANCH]);

  it('snaps a point to the nearest track', () => {
    const hit = index.nearest([100.5002, 13.703]);
    expect(hit?.line).toBe(0);
    expect(hit?.distanceM).toBeCloseTo(21.6, 0);
    expect(hit?.foot[0]).toBeCloseTo(100.5, 9);
  });

  it('extends an edge by its straight continuation, not the branch', () => {
    const line = index.extended(0);
    expect(line[0]).toEqual(SOUTH[0]);
    expect(line[line.length - 1]).toEqual(NORTH[1]);
  });
});

describe('platformFeatures', () => {
  const index = new TrackIndex([SOUTH, NORTH, BRANCH]);

  it('puts a platform on each side of the track, across the node', () => {
    const { features } = platformFeatures(
      [{ id: 7, major: false, coordinates: [100.49995, 13.705] }],
      index,
      { lengthM: 200, widthM: 4, edgeOffsetM: 1.6 }
    );
    expect(features).toHaveLength(2);
    const lats = features.flatMap((f) =>
      f.geometry.coordinates[0].map((p) => p[1])
    );
    // Spans the node: 100 m south to 100 m north of it.
    expect(Math.min(...lats)).toBeCloseTo(13.705 - 100 / 111_195, 4);
    expect(Math.max(...lats)).toBeCloseTo(13.705 + 100 / 111_195, 4);
    // East and west of the track, from 1.6 m to 5.6 m.
    const sides = features.map((f) => {
      const lons = f.geometry.coordinates[0].map((p) => p[0]);
      const near = Math.min(...lons.map((x) => Math.abs(x - 100.5)));
      const far = Math.max(...lons.map((x) => Math.abs(x - 100.5)));
      return [
        Math.sign(lons[0] - 100.5),
        haversineM([100.5, 13.705], [100.5 + near, 13.705]),
        haversineM([100.5, 13.705], [100.5 + far, 13.705]),
      ];
    });
    expect(sides.map((s) => s[0]).sort()).toEqual([-1, 1]);
    for (const [, near, far] of sides) {
      expect(near).toBeCloseTo(1.6, 1);
      expect(far).toBeCloseTo(5.6, 1);
    }
  });

  it('skips stations far from any track', () => {
    const { features } = platformFeatures(
      [{ id: 1, major: true, coordinates: [100.6, 13.705] }],
      index
    );
    expect(features).toHaveLength(0);
  });
});
