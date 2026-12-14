import {
  bangkokMinutes,
  formatClock,
  formatEpochClock,
  parseClock,
} from '../time';

/** 2026-12-14 at hh:mm in Bangkok (UTC+7), as epoch ms. */
const bkk = (hh: number, mm: number) => Date.UTC(2026, 11, 14, hh - 7, mm);

describe('bangkokMinutes', () => {
  it('is Bangkok wall-clock time whatever the browser zone', () => {
    expect(bangkokMinutes(bkk(8, 30))).toBe(8 * 60 + 30);
    expect(bangkokMinutes(Date.UTC(2026, 11, 14, 20, 0))).toBe(3 * 60);
  });
});

describe('formatClock', () => {
  it('wraps past midnight', () => {
    expect(formatClock(25 * 60 + 5)).toBe('01:05');
    expect(formatClock(-10)).toBe('23:50');
  });
  it('rounds to the minute without leaving 60 in the minutes', () => {
    expect(formatClock(9 * 60 + 59.6)).toBe('10:00');
  });
});

describe('formatEpochClock', () => {
  it('shows Bangkok time, not the browser zone', () => {
    expect(formatEpochClock(bkk(23, 45))).toBe('23:45');
    expect(formatEpochClock(Date.UTC(2026, 11, 14, 0, 0))).toBe('07:00');
  });
  it('shows a dash when there is no time', () => {
    expect(formatEpochClock(null)).toBe('—');
  });
});

describe('parseClock', () => {
  it('reads HH:MM and HH:MM:SS', () => {
    expect(parseClock('06:05')).toBe(365);
    expect(parseClock('06:05:30')).toBe(365);
  });
  it('rejects empty and malformed values', () => {
    expect(parseClock(null)).toBeNull();
    expect(parseClock('')).toBeNull();
    expect(parseClock('soon')).toBeNull();
  });
});
