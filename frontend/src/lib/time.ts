/**
 * Railway time: timetables and the live feed are in Bangkok time, so every
 * clock the UI shows is Bangkok time too, whatever the browser's time zone.
 */

export const MINUTES_PER_DAY = 24 * 60;

/** Thailand has no daylight saving time: UTC+7 all year. */
const BANGKOK_OFFSET_MIN = 7 * 60;

const wrap = (minutes: number) =>
  ((minutes % MINUTES_PER_DAY) + MINUTES_PER_DAY) % MINUTES_PER_DAY;

const pad = (n: number) => String(n).padStart(2, '0');

/** Whole minutes since midnight in Bangkok at an epoch time. */
export function bangkokMinutes(epochMs: number): number {
  return wrap(Math.floor(epochMs / 60_000) + BANGKOK_OFFSET_MIN);
}

/** Minutes since midnight of an "HH:MM" (or "HH:MM:SS") string. */
export function parseClock(value: string | null | undefined): number | null {
  if (!value) return null;
  const [h, m] = value.split(':').map(Number);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return null;
  return h * 60 + m;
}

/** "HH:MM" of minutes since midnight; past midnight wraps to the next day. */
export function formatClock(minutes: number): string {
  const m = wrap(Math.round(minutes));
  return `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
}

/** "HH:MM" in Bangkok at an epoch time; a dash when there is none. */
export function formatEpochClock(epochMs: number | null): string {
  return epochMs === null ? '—' : formatClock(bangkokMinutes(epochMs));
}
