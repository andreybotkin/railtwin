'use client';

import { ArrowLeft, ArrowRight } from 'lucide-react';

import { NEARBY_MIN, type LineDiagramModel } from '@/lib/line-diagram';
import type { BoardService, StationRef } from '@/lib/station-board';

import { panelInner, serviceColor } from './parts';

/** Horizontal position: the station in the middle, an hour out at the edge. */
function trackX(rightward: boolean, minutes: number): string {
  const offset = (Math.min(Math.abs(minutes), NEARBY_MIN) / NEARBY_MIN) * 44;
  const side = minutes >= 0 ? -1 : 1; // coming in: behind; gone: ahead
  return `${50 + (rightward ? side : -side) * offset}%`;
}

export function LineDiagram({
  left,
  right,
  tracks,
  here,
  name,
  label,
  empty,
  hint,
  minutes,
}: LineDiagramModel & {
  here: string;
  name: (ref: StationRef | null) => string;
  label: string;
  empty: string;
  hint: string;
  minutes: (m: number) => string;
}) {
  const anything = tracks.some(
    (tr) => tr.approaching.length > 0 || tr.leaving.length > 0
  );
  const anyScheduled = tracks.some((tr) => tr.approaching.some((s) => !s.live));
  const chip = (s: BoardService, rightward: boolean, gone: boolean) => {
    const until = gone ? s.minutesUntil : s.arrivalMinutesUntil;
    return (
      <span
        key={s.scheduleId}
        title={`#${s.trainNumber}`}
        className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full px-1.5 text-[10px] leading-4 font-semibold whitespace-nowrap tabular-nums"
        style={{
          left: trackX(rightward, until),
          background: 'var(--panel-bg-strong)',
          color: serviceColor(s),
          border: `1.5px ${s.live ? 'solid' : 'dashed'} currentColor`,
          opacity: gone ? 0.45 : 1,
        }}
      >
        {s.status === 'at_station' ? '●' : minutes(Math.round(Math.abs(until)))}
      </span>
    );
  };
  return (
    <section className="mt-4 rounded-2xl px-3 pt-2.5 pb-2" style={panelInner}>
      <h3
        className="text-[10px] tracking-[0.14em] uppercase"
        style={{ color: 'var(--panel-subtext)' }}
      >
        {label}
      </h3>
      {tracks.map((tr, i) => (
        <div key={i}>
          {i === 1 ? (
            <StationTick left={name(left)} here={here} right={name(right)} />
          ) : null}
          <div className="relative mt-1 h-6">
            <div
              className="absolute inset-x-0 top-1/2 border-t border-dashed"
              style={{ borderColor: 'var(--panel-inner-ring)' }}
            />
            <span
              className="absolute top-1/2 -translate-y-1/2"
              style={{
                [tr.rightward ? 'right' : 'left']: 0,
                color: 'var(--panel-subtext)',
              }}
              aria-hidden="true"
            >
              {tr.rightward ? (
                <ArrowRight className="h-3 w-3" />
              ) : (
                <ArrowLeft className="h-3 w-3" />
              )}
            </span>
            {tr.approaching.map((s) => chip(s, tr.rightward, false))}
            {tr.leaving.map((s) => chip(s, tr.rightward, true))}
          </div>
        </div>
      ))}
      {tracks.length === 1 ? (
        <StationTick left={name(left)} here={here} right={name(right)} />
      ) : null}
      <div
        className="mt-1 text-[10px] leading-snug"
        style={{ color: 'var(--panel-subtext)' }}
      >
        {!anything ? empty : anyScheduled ? hint : null}
      </div>
    </section>
  );
}

/** The station and its neighbours, drawn between the two tracks. */
function StationTick({
  left,
  here,
  right,
}: {
  left: string;
  here: string;
  right: string;
}) {
  return (
    <div
      className="mt-1 grid grid-cols-[1fr_auto_1fr] items-center gap-1 text-[9px] leading-none"
      style={{ color: 'var(--panel-subtext)' }}
    >
      <span className="truncate text-left">{left}</span>
      <span
        className="rounded-full px-1.5 py-0.5 font-semibold text-white"
        style={{ background: 'var(--station-icon-bg)' }}
      >
        {here || '●'}
      </span>
      <span className="truncate text-right">{right}</span>
    </div>
  );
}
