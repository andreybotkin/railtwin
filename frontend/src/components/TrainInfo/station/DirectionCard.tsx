'use client';

import { Timer } from 'lucide-react';

import type { BoardService } from '@/lib/station-board';

import { ClockTime, panelInner, ServiceBadges, TrainChip } from './parts';

/** The next trains one way, the soonest large; the first card is accented. */
export function DirectionCard({
  title,
  via,
  last,
  services,
  manyPlaces,
  primary,
  countdown,
  typeName,
  destinationName,
  originName,
}: {
  title: string;
  via: string | null;
  last: string | null;
  services: BoardService[];
  /** Trains this way go to different places: name each one's. */
  manyPlaces: boolean;
  primary: boolean;
  countdown: (s: BoardService) => string;
  typeName: (type: string | null) => string;
  destinationName: (s: BoardService) => string | null;
  originName: (s: BoardService) => string | null;
}) {
  const [first, ...rest] = services;
  if (!first) return null;
  return (
    <section
      className="rounded-2xl p-3 sm:p-3.5"
      style={
        primary
          ? {
              background: 'var(--station-next-bg)',
              color: 'var(--station-next-text)',
            }
          : { ...panelInner, color: 'var(--panel-text)' }
      }
    >
      <h3
        className="flex items-center gap-1.5 truncate text-[11px] font-semibold tracking-wide"
        style={{ opacity: 0.75 }}
      >
        <Timer className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span className="truncate">{title}</span>
        {via ? (
          <span className="shrink-0 font-normal" style={{ opacity: 0.75 }}>
            · {via}
          </span>
        ) : null}
      </h3>
      <div className="mt-2 flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <TrainChip service={first} />
          <div className="min-w-0 leading-tight">
            <div className="truncate text-xs font-medium">
              {typeName(first.trainType)}
              {manyPlaces && destinationName(first) ? (
                <span style={{ opacity: 0.75 }}>
                  {' '}
                  → {destinationName(first)}
                </span>
              ) : null}
            </div>
            <div className="mt-0.5 flex items-center gap-1.5 text-[11px]">
              <ClockTime service={first} />
              <ServiceBadges service={first} onAccent={primary} />
            </div>
            {originName(first) ? (
              <div className="truncate text-[10px]" style={{ opacity: 0.6 }}>
                {originName(first)}
              </div>
            ) : null}
          </div>
        </div>
        <div className="shrink-0 text-right text-xl leading-tight font-bold tabular-nums">
          {countdown(first)}
        </div>
      </div>
      {rest.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] tabular-nums">
          {rest.map((s) => (
            <span key={s.scheduleId} className="inline-flex items-center gap-1">
              <span style={{ opacity: 0.6 }}>
                #{s.trainNumber}
                {manyPlaces && destinationName(s)
                  ? ` → ${destinationName(s)}`
                  : ''}
              </span>
              <ClockTime service={s} />
              <span style={{ opacity: 0.6 }}>· {countdown(s)}</span>
            </span>
          ))}
        </div>
      ) : null}
      {last ? (
        <div className="mt-2 text-[10px]" style={{ opacity: 0.6 }}>
          {last}
        </div>
      ) : null}
    </section>
  );
}
