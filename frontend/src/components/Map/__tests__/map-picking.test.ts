import type { VehiclePose } from '@/lib/consist-layout';

import { distanceToSegment, pickTrain, PICK_RADIUS_PX } from '../map-picking';
import { escapeHtml } from '../train-label';

/** A flat projection: 1 px per metre around (100° E, 0° N). */
const project = ([lon, lat]: [number, number]) => ({
  x: (lon - 100) * 111_320,
  y: -lat * 111_320,
});

function vehicle(lonOffsetM: number, lengthM = 20): VehiclePose {
  return {
    lon: 100 + lonOffsetM / 111_320,
    lat: 0,
    bearing: 90, // pointing east: the body lies along x
    lengthM,
  } as VehiclePose;
}

describe('distanceToSegment', () => {
  it('measures to the nearest point of the segment, ends included', () => {
    expect(
      distanceToSegment({ x: 5, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })
    ).toBe(3);
    expect(
      distanceToSegment({ x: 13, y: 4 }, { x: 0, y: 0 }, { x: 10, y: 0 })
    ).toBe(5);
    expect(
      distanceToSegment({ x: 3, y: 4 }, { x: 0, y: 0 }, { x: 0, y: 0 })
    ).toBe(5);
  });
});

describe('pickTrain', () => {
  const poses = new Map<number, VehiclePose[]>([
    [1, [vehicle(0)]],
    [2, [vehicle(100)]],
  ]);

  it('selects the train whose body is under the click', () => {
    expect(pickTrain(poses, project, { x: 8, y: 2 })).toBe(1);
    expect(pickTrain(poses, project, { x: 95, y: -3 })).toBe(2);
  });

  it('selects nothing beyond the pick radius', () => {
    expect(
      pickTrain(poses, project, { x: 50, y: PICK_RADIUS_PX + 1 })
    ).toBeNull();
  });
});

describe('escapeHtml', () => {
  it('neutralises markup from the feed', () => {
    expect(escapeHtml('<img src=x onerror="a">')).not.toMatch(/[<>"]/);
  });
});
