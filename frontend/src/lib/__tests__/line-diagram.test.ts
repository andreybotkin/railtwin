import { lineDiagram, NEARBY_MIN } from '../line-diagram';
import type {
  BoardDirection,
  BoardService,
  StationRef,
} from '../station-board';

const ref = (id: number): StationRef => ({
  id,
  name: `S${id}`,
  code: `S${id}`,
});

function service(
  id: number,
  overrides: Partial<BoardService> = {}
): BoardService {
  return {
    scheduleId: id,
    trainId: id,
    trainNumber: String(id),
    trainType: 'rapid',
    origin: null,
    destination: null,
    previousStop: null,
    nextStop: null,
    travelBearing: null,
    terminates: false,
    originates: false,
    scheduledMin: 600,
    expectedMin: 600,
    minutesUntil: 10,
    arrivalMinutesUntil: 8,
    delayMinutes: 0,
    live: false,
    status: 'upcoming',
    platform: null,
    ...overrides,
  };
}

function direction(
  key: string,
  bearing: number | null,
  day: BoardService[],
  from: StationRef | null,
  toward: StationRef | null
): BoardDirection {
  return {
    key,
    destinations: [],
    toward,
    from,
    bearing,
    services: day.filter((s) => s.minutesUntil >= 0),
    day,
    last: null,
  };
}

describe('lineDiagram', () => {
  it('is null without a located direction', () => {
    expect(lineDiagram([direction('d', null, [service(1)], null, null)])).toBe(
      null
    );
  });

  it('puts the busiest direction left to right and the opposite one back', () => {
    const north = direction('n', 0, [service(1), service(2)], ref(10), ref(20));
    const south = direction('s', 175, [service(3)], ref(20), ref(10));
    const diagram = lineDiagram([south, north]);
    expect(diagram?.left?.id).toBe(10);
    expect(diagram?.right?.id).toBe(20);
    expect(diagram?.tracks.map((t) => t.rightward)).toEqual([true, false]);
  });

  it('ignores a second direction that is not opposite', () => {
    const a = direction('a', 0, [service(1), service(2)], ref(1), ref(2));
    const b = direction('b', 60, [service(3)], ref(1), ref(3));
    expect(lineDiagram([a, b])?.tracks).toHaveLength(1);
  });

  it('shows trains coming within the hour and live ones just gone', () => {
    const coming = service(1, { arrivalMinutesUntil: 30 });
    const far = service(2, { arrivalMinutesUntil: NEARBY_MIN + 1 });
    const gone = service(3, { live: true, minutesUntil: -5 });
    const goneUnlive = service(4, { live: false, minutesUntil: -5 });
    const [track] = lineDiagram([
      direction('a', 90, [coming, far, gone, goneUnlive], null, null),
    ])!.tracks;
    expect(track.approaching.map((s) => s.scheduleId)).toEqual([1]);
    expect(track.leaving.map((s) => s.scheduleId)).toEqual([3]);
  });
});
