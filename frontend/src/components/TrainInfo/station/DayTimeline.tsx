'use client';

import type { BoardService } from '@/lib/station-board';
import { formatClock, MINUTES_PER_DAY } from '@/lib/time';

import { panelInner, serviceColor } from './parts';

export interface TimelineRow {
  key: string;
  label: string;
  services: BoardService[];
}

const pct = (min: number) =>
  `${((min % MINUTES_PER_DAY) / MINUTES_PER_DAY) * 100}%`;

/**
 * The day's services on 24-hour strips, one per direction, ARL style: what
 * passed (faded), what comes, and now.
 */
export function DayTimeline({
  rows,
  nowMin,
  label,
  count,
}: {
  rows: TimelineRow[];
  nowMin: number;
  label: string;
  count: string;
}) {
  return (
    <section className="mt-4">
      <h3
        className="flex items-center justify-between text-[10px] tracking-[0.14em] uppercase"
        style={{ color: 'var(--panel-subtext)' }}
      >
        <span>{label}</span>
        <span>{count}</span>
      </h3>
      <div className="mt-2 space-y-1">
        {rows.map((row) => (
          <div key={row.key}>
            <div
              className="truncate text-[10px]"
              style={{ color: 'var(--panel-subtext)' }}
            >
              → {row.label}
            </div>
            <div className="relative h-5 rounded-md" style={panelInner}>
              {row.services.map((s) => (
                <span
                  key={s.scheduleId}
                  title={`#${s.trainNumber} ${formatClock(s.scheduledMin)}`}
                  className="absolute top-1 bottom-1 w-[3px] -translate-x-1/2 rounded-sm"
                  style={{
                    left: pct(s.scheduledMin),
                    background: serviceColor(s),
                    opacity: s.scheduledMin < nowMin ? 0.3 : 1,
                  }}
                />
              ))}
              <span
                className="absolute -top-0.5 -bottom-0.5 w-[2px] -translate-x-1/2 rounded-full bg-red-500"
                style={{ left: pct(nowMin) }}
              />
            </div>
          </div>
        ))}
      </div>
      <div
        className="mt-1 flex justify-between text-[9px] tabular-nums"
        style={{ color: 'var(--panel-subtext)' }}
        aria-hidden="true"
      >
        {['00', '06', '12', '18', '24'].map((h) => (
          <span key={h}>{h}</span>
        ))}
      </div>
    </section>
  );
}
