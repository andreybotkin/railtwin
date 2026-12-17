import {
  describeDeparture,
  formatDuration,
  formatServiceDays,
  lineBounds,
  matchTimetable,
} from '../timetable';
import type { TimetableSummary } from '@/types';

const rapid: TimetableSummary = {
  train_id: 7,
  train_number: '201',
  train_type: 'ordinary',
  name: 'Ordinary 201',
  origin: { station_id: 1, name: 'Bangkok', name_th: 'กรุงเทพ', code: 'BKK' },
  destination: {
    station_id: 3,
    name: 'Phitsanulok',
    name_th: 'พิษณุโลก',
    code: null,
  },
  departure_time: '09:25',
  arrival_time: '17:10',
  arrival_day_offset: 0,
  duration_minutes: 465,
  days_of_week: null,
  stop_count: 60,
  distance_km: 389,
  running_now: false,
  next_departure: '2026-12-18T09:25:00+07:00',
};

describe('matchTimetable', () => {
  it('ranks the exact number above names and end stations', () => {
    expect(matchTimetable(rapid, '201')).toBe(100);
    expect(matchTimetable(rapid, '20')).toBe(85);
    expect(matchTimetable(rapid, 'ordinary')).toBe(60);
    expect(matchTimetable(rapid, 'phitsa')).toBe(30);
    expect(matchTimetable(rapid, 'พิษณุ')).toBe(30);
    expect(matchTimetable(rapid, 'chiang')).toBe(0);
  });
});

describe('formatServiceDays', () => {
  it('is null for daily trains and lists weekdays otherwise', () => {
    expect(formatServiceDays(null, 'en')).toBeNull();
    expect(formatServiceDays([0, 1, 2, 3, 4, 5, 6], 'en')).toBeNull();
    expect(formatServiceDays([5, 0], 'en')).toBe('Mon, Sat');
  });
});

describe('describeDeparture', () => {
  // Thursday 2026-12-17, 23:30 Bangkok.
  const now = Date.UTC(2026, 11, 17, 16, 30);

  it('names today and tomorrow by the Bangkok calendar', () => {
    expect(
      describeDeparture('2026-12-17T23:50:00+07:00', now, 'en')
    ).toMatchObject({
      day: 'today',
      time: '23:50',
    });
    expect(
      describeDeparture('2026-12-18T09:25:00+07:00', now, 'en')
    ).toMatchObject({
      day: 'tomorrow',
      time: '09:25',
    });
  });

  it('gives a date further ahead', () => {
    const later = describeDeparture('2026-12-21T09:25:00+07:00', now, 'en');
    expect(later.day).toBe('later');
    expect(later.date).toContain('21');
  });
});

describe('formatDuration', () => {
  it('pads minutes after hours', () => {
    expect(formatDuration(465)).toBe('7 h 45 min');
    expect(formatDuration(125)).toBe('2 h 05 min');
    expect(formatDuration(45)).toBe('45 min');
    expect(formatDuration(null)).toBe('—');
  });
});

describe('lineBounds', () => {
  it('spans every point', () => {
    expect(
      lineBounds([
        [100.5, 13.7],
        [100.6, 14.8],
        [100.4, 14.0],
      ])
    ).toEqual([100.4, 13.7, 100.6, 14.8]);
    expect(lineBounds([])).toBeNull();
  });
});
