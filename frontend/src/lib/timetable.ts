/**
 * Planned movement of timetabled trains: search matching and the wording of
 * service days, departures and durations. Pure; times are Bangkok time.
 */

import type { TimetableSummary } from '@/types';

const BANGKOK = 'Asia/Bangkok';
const DAY_MS = 24 * 60 * 60 * 1000;

function norm(value: string | null | undefined): string {
  return (value ?? '').toLowerCase().trim();
}

/**
 * How well a timetabled train matches a search: the number first, then its
 * name, then the stations it runs between. 0 means no match.
 */
export function matchTimetable(train: TimetableSummary, query: string): number {
  const q = norm(query);
  if (!q) return 1;
  const number = norm(train.train_number);
  const name = norm(train.name);
  if (number === q) return 100;
  if (number.startsWith(q)) return 85;
  if (name.startsWith(q)) return 60;
  if (number.includes(q)) return 50;
  if (name.includes(q)) return 35;
  const ends = [train.origin, train.destination].flatMap((s) =>
    s ? [norm(s.name), norm(s.name_th)] : []
  );
  if (ends.some((n) => n && n.startsWith(q))) return 30;
  if (ends.some((n) => n && n.includes(q))) return 20;
  return 0;
}

/** The Bangkok calendar day of an epoch time, as days since the epoch. */
function bangkokDay(epochMs: number): number {
  return Math.floor((epochMs + 7 * 60 * 60 * 1000) / DAY_MS);
}

/** Monday-first weekday names, as `days_of_week` numbers them (0 = Monday). */
function weekdayNames(locale: string): string[] {
  const format = new Intl.DateTimeFormat(locale, {
    weekday: 'short',
    timeZone: 'UTC',
  });
  // 2024-01-01 was a Monday.
  return Array.from({ length: 7 }, (_, i) =>
    format.format(new Date(Date.UTC(2024, 0, 1 + i)))
  );
}

/** "Mon, Wed, Fri", or null for a train that runs daily. */
export function formatServiceDays(
  days: number[] | null | undefined,
  locale: string
): string | null {
  if (!days || days.length === 0 || days.length === 7) return null;
  const names = weekdayNames(locale);
  return [...days]
    .sort((a, b) => a - b)
    .map((d) => names[d])
    .join(', ');
}

export type DepartureDay = 'today' | 'tomorrow' | 'later';

/** A departure relative to now: which day, and its date and time to show. */
export function describeDeparture(
  iso: string,
  nowMs: number,
  locale: string
): { day: DepartureDay; date: string; time: string } {
  const at = new Date(iso);
  const delta = bangkokDay(at.getTime()) - bangkokDay(nowMs);
  const time = new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone: BANGKOK,
  }).format(at);
  const date = new Intl.DateTimeFormat(locale, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    timeZone: BANGKOK,
  }).format(at);
  const day: DepartureDay =
    delta <= 0 ? 'today' : delta === 1 ? 'tomorrow' : 'later';
  return { day, date, time };
}

/** "2 h 05 min", "45 min". */
export function formatDuration(minutes: number | null | undefined): string {
  if (minutes == null) return '—';
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m} min`;
  return `${h} h ${String(m).padStart(2, '0')} min`;
}

/** [west, south, east, north] of a polyline, or null when it is empty. */
export function lineBounds(
  coords: number[][]
): [number, number, number, number] | null {
  if (coords.length === 0) return null;
  let [w, s, e, n] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [lon, lat] of coords) {
    w = Math.min(w, lon);
    e = Math.max(e, lon);
    s = Math.min(s, lat);
    n = Math.max(n, lat);
  }
  return [w, s, e, n];
}
