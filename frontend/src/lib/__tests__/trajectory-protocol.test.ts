import {
  applyTrajectoryMessage,
  parseTrajectoryMessage,
  reconnectDelayMs,
} from '@/lib/trajectory-protocol';
import type { Trajectory } from '@/types';

function trajectory(trainId: number, version = 1): Trajectory {
  // Only the identity matters to the protocol; the rest is opaque payload.
  return { train_id: trainId, generated_at_ms: version } as Trajectory;
}

describe('parseTrajectoryMessage', () => {
  it('accepts the three server message kinds', () => {
    expect(
      parseTrajectoryMessage('{"source":"keepalive","timestamp":1}')
    ).toEqual({ source: 'keepalive', timestamp: 1 });
    expect(
      parseTrajectoryMessage(
        '{"source":"delta","updated":[],"deleted":[3],"timestamp":2}'
      )?.source
    ).toBe('delta');
  });

  it('ignores the plain-text pong, unknown kinds and non-objects', () => {
    expect(parseTrajectoryMessage('pong')).toBeNull();
    expect(parseTrajectoryMessage('{"source":"trajectory"}')).toBeNull();
    expect(parseTrajectoryMessage('42')).toBeNull();
  });
});

describe('applyTrajectoryMessage', () => {
  it('replaces the whole map on a snapshot', () => {
    const map = new Map([[9, trajectory(9)]]);
    const changed = applyTrajectoryMessage(map, {
      source: 'snapshot',
      content: [trajectory(1), trajectory(2)],
      timestamp: 0,
    });
    expect(changed).toBe(true);
    expect([...map.keys()]).toEqual([1, 2]);
  });

  it('upserts updated trains and drops deleted ones on a delta', () => {
    const map = new Map([
      [1, trajectory(1)],
      [2, trajectory(2)],
    ]);
    const changed = applyTrajectoryMessage(map, {
      source: 'delta',
      updated: [trajectory(1, 2), trajectory(3)],
      deleted: [2],
      timestamp: 0,
    });
    expect(changed).toBe(true);
    expect([...map.keys()].sort()).toEqual([1, 3]);
    expect(map.get(1)?.generated_at_ms).toBe(2);
  });

  it('reports no change for keepalives and no-op deletions', () => {
    const map = new Map([[1, trajectory(1)]]);
    expect(
      applyTrajectoryMessage(map, { source: 'keepalive', timestamp: 0 })
    ).toBe(false);
    expect(
      applyTrajectoryMessage(map, {
        source: 'delta',
        updated: [],
        deleted: [99],
        timestamp: 0,
      })
    ).toBe(false);
    expect(map.size).toBe(1);
  });
});

describe('reconnectDelayMs', () => {
  it('grows exponentially, stays within [ceiling/2, ceiling] and is capped', () => {
    const low = { random: () => 0 };
    const high = { random: () => 1 };
    expect(reconnectDelayMs(0, low)).toBe(500);
    expect(reconnectDelayMs(0, high)).toBe(1_000);
    expect(reconnectDelayMs(3, high)).toBe(8_000);
    expect(reconnectDelayMs(20, high)).toBe(30_000);
    expect(reconnectDelayMs(20, low)).toBe(15_000);
  });
});
