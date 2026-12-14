import type { Schedule, Trajectory } from '@/types';

import {
  type StationRef,
  bangkokMinutes,
  buildStationBoard,
  formatClock,
  liveStopsAt,
} from '../station-board';
import { stationCodeFromHash } from '../hooks/useStationDeepLink';

const HERE: StationRef = { id: 2, name: 'Here', name_th: null, code: 'HR' };
const NORTH: StationRef = {
  id: 9,
  name: 'North',
  name_th: 'เหนือ',
  code: 'NT',
};
const SOUTH: StationRef = { id: 1, name: 'South', name_th: null, code: 'ST' };

/** 2026-12-14 at hh:mm in Bangkok (UTC+7), as epoch ms. */
function bkk(hh: number, mm: number): number {
  return Date.UTC(2026, 11, 14, hh - 7, mm);
}

function schedule(
  id: number,
  arrival: string | null,
  departure: string | null,
  origin = SOUTH,
  destination = NORTH
): Schedule {
  return {
    id,
    train_id: 100 + id,
    arrival_time: arrival,
    departure_time: departure,
    origin,
    destination,
    platform: null,
    train: { id: 100 + id, train_number: String(id), train_type: 'rapid' },
  } as unknown as Schedule;
}

describe('bangkokMinutes', () => {
  it('is Bangkok wall-clock time whatever the browser zone', () => {
    expect(bangkokMinutes(bkk(8, 30))).toBe(8 * 60 + 30);
    expect(bangkokMinutes(Date.UTC(2026, 11, 14, 20, 0))).toBe(3 * 60);
  });
  it('formats clock times past midnight', () => {
    expect(formatClock(25 * 60 + 5)).toBe('01:05');
  });
});

describe('buildStationBoard', () => {
  it('lists the next services from now, not from midnight', () => {
    const board = buildStationBoard(
      HERE.id,
      [
        schedule(1, '06:00', '06:05'),
        schedule(2, '10:00', '10:05'),
        schedule(3, '12:00', '12:05'),
      ],
      new Map(),
      bkk(10, 0)
    );
    expect(board.upcoming.map((s) => s.trainNumber)).toEqual(['2', '3', '1']);
    expect(board.upcoming[0].minutesUntil).toBe(5);
    // 06:05 tomorrow, not 4 hours ago
    expect(board.upcoming[2].minutesUntil).toBe(20 * 60 + 5);
    expect(board.day.map((s) => s.trainNumber)).toEqual(['1', '2', '3']);
  });

  it('keeps a recent departure as departed', () => {
    const board = buildStationBoard(
      HERE.id,
      [schedule(1, '09:50', '09:55')],
      new Map(),
      bkk(10, 0)
    );
    expect(board.day[0].status).toBe('departed');
    expect(board.day[0].minutesUntil).toBe(-5);
    expect(board.upcoming).toHaveLength(0);
  });

  it('wraps services across midnight', () => {
    const board = buildStationBoard(
      HERE.id,
      [schedule(1, '00:10', '00:15')],
      new Map(),
      bkk(23, 50)
    );
    expect(board.upcoming[0].minutesUntil).toBe(25);
  });

  it('groups by destination and shows trains ending here apart', () => {
    const board = buildStationBoard(
      HERE.id,
      [
        schedule(1, '10:10', '10:15', SOUTH, NORTH),
        schedule(2, '10:20', '10:25', NORTH, SOUTH),
        schedule(3, '10:30', null, SOUTH, HERE),
        schedule(4, '10:40', '10:45', SOUTH, NORTH),
      ],
      new Map(),
      bkk(10, 0)
    );
    expect(board.directions.map((d) => d.key)).toEqual([
      '9',
      '1',
      'terminating',
    ]);
    expect(board.directions[0].services.map((s) => s.trainNumber)).toEqual([
      '1',
      '4',
    ]);
    const ending = board.directions[2].services[0];
    expect(ending.terminates).toBe(true);
    expect(ending.scheduledMin).toBe(10 * 60 + 30);
  });

  it('prefers the live expected time and reports the delay', () => {
    const live = new Map([
      [
        101,
        {
          arrivalMs: bkk(10, 20),
          departureMs: bkk(10, 25),
          delayMinutes: 20,
        },
      ],
    ]);
    const board = buildStationBoard(
      HERE.id,
      [schedule(1, '10:00', '10:05')],
      live,
      bkk(10, 21)
    );
    const service = board.upcoming[0];
    expect(service.live).toBe(true);
    expect(service.delayMinutes).toBe(20);
    expect(service.status).toBe('at_station');
    expect(service.minutesUntil).toBeCloseTo(4);
    expect(formatClock(service.expectedMin)).toBe('10:25');
  });

  it('works with servers that send no terminals yet', () => {
    const old = { ...schedule(1, '10:10', '10:15') } as Record<string, unknown>;
    delete old.origin;
    delete old.destination;
    const board = buildStationBoard(
      HERE.id,
      [old as unknown as Schedule],
      new Map(),
      bkk(10, 0)
    );
    expect(board.directions[0].key).toBe('unknown');
    expect(board.upcoming[0].destination).toBeNull();
  });
});

describe('liveStopsAt', () => {
  it('collects the expected arrival and departure at one station', () => {
    const trajectory = {
      train_id: 7,
      anchors: [
        { station_id: 1, event: 'departure', t_ms: 1, delay_minutes: 3 },
        { station_id: 2, event: 'arrival', t_ms: 10, delay_minutes: 4 },
        { station_id: 2, event: 'departure', t_ms: 20, delay_minutes: 4 },
      ],
    } as unknown as Trajectory;
    expect(liveStopsAt(2, [trajectory]).get(7)).toEqual({
      arrivalMs: 10,
      departureMs: 20,
      delayMinutes: 4,
    });
  });
});

describe('stationCodeFromHash', () => {
  it('reads the station code of a #st= link', () => {
    expect(stationCodeFromHash('#st=e4')).toBe('E4');
    expect(stationCodeFromHash('#st=BKK&x=1')).toBe('BKK');
    expect(stationCodeFromHash('#map')).toBeNull();
    expect(stationCodeFromHash('')).toBeNull();
  });
});
