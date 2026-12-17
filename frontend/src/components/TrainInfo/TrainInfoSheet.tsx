/**
 * Live info panel for the currently selected train.
 *
 * Mobile-first layout:
 *   • On narrow screens (<640 px) the card docks to the bottom of the
 *     viewport as a full-width "bottom sheet" with a swipe handle, mirroring
 *     Google/Apple Maps conventions.
 *   • On larger screens it floats as a 22 rem card in the bottom-right.
 *
 * Three content blocks:
 *   1. Status header — train number badge, name, live status pill.
 *   2. Live stats — live-interpolated speed, ETA countdown, segment progress.
 *   3. Stop timeline — past/current/upcoming stops with live states.
 *
 * Clock times are Bangkok time (`lib/time`), like the timetable, whatever
 * the browser's time zone.
 *
 * The live speed and countdown tick twice per second through a clock held
 * in state that re-derives the interpolated frame; we deliberately *don't*
 * subscribe to the rAF loop here to keep the component cheap.
 */

'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';

import {
  ChevronRight,
  Gauge,
  MapPin,
  Navigation,
  Train as TrainIcon,
  X,
} from 'lucide-react';

import { TrainFormation } from './TrainFormation';
import { useStopSequence } from '@/lib/hooks';
import { useRailwayStore } from '@/lib/stores/railway-store';
import { buildStopTimeline } from '@/lib/stop-timeline';
import { formatClock, formatEpochClock } from '@/lib/time';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';
import { cn, formatDelay, formatSpeed } from '@/lib/utils';
import type { StopSequenceItem } from '@/types';

import { InfoSheet } from './InfoSheet';

function delayColor(minutes: number): string {
  if (minutes <= 0) return '#15803D';
  if (minutes <= 5) return '#B45309';
  if (minutes <= 15) return '#C2410C';
  return '#991B1B';
}

type StatusKey = 'atStation' | 'arrived' | 'boarding' | 'stopped' | 'enRoute';

function statusKey(status: string, speedKmh: number): StatusKey {
  if (status === 'dwelling') return 'atStation';
  if (status === 'arrived') return 'arrived';
  if (status === 'boarding') return 'boarding';
  if (speedKmh < 1) return 'stopped';
  return 'enRoute';
}

function statusTint(status: string, speedKmh: number): string {
  if (status === 'dwelling' || status === 'boarding')
    return 'bg-amber-100 text-amber-900 ring-amber-200';
  if (status === 'arrived')
    return 'bg-emerald-100 text-emerald-900 ring-emerald-200';
  if (speedKmh < 1) return 'bg-zinc-200 text-zinc-700 ring-zinc-300';
  return 'bg-emerald-100 text-emerald-900 ring-emerald-200';
}

function formatCountdown(
  targetMs: number | null,
  nowMs: number,
  t: ReturnType<typeof useTranslations>
): string {
  if (targetMs === null) return '—';
  const deltaSec = Math.max(0, Math.round((targetMs - nowMs) / 1000));
  if (deltaSec <= 0) return t('schedule.now');
  const mins = Math.floor(deltaSec / 60);
  const secs = deltaSec % 60;
  if (mins >= 60) {
    const hours = Math.floor(mins / 60);
    const remMins = mins % 60;
    return `${hours}h ${remMins}m`;
  }
  if (mins === 0) return `${secs}s`;
  return `${mins}m ${secs.toString().padStart(2, '0')}s`;
}

function formatStopTime(minutes: number | null): string {
  return minutes === null ? '—' : formatClock(minutes);
}

function StopRow({
  stop,
  isActive,
  isLast,
  locale,
  t,
}: {
  stop: StopSequenceItem;
  isActive: boolean;
  isLast: boolean;
  locale: string;
  t: ReturnType<typeof useTranslations>;
}) {
  const displayName =
    locale === 'th' && stop.station_name_th
      ? stop.station_name_th
      : stop.station_name;
  const dot =
    stop.state === 'PASSED'
      ? 'bg-zinc-300'
      : isActive
        ? 'bg-amber-500 ring-4 ring-amber-200'
        : 'bg-zinc-950';

  // Adjusted arrival (delay-aware), only for pending/boarding stops
  const isPending = stop.state !== 'PASSED';
  const hasDelay = isPending && stop.delay_minutes !== 0;
  const adjustedArrMins =
    hasDelay && stop.aimed_arrival_minutes !== null
      ? stop.aimed_arrival_minutes + stop.delay_minutes
      : null;
  const showDep =
    stop.aimed_departure_minutes !== null &&
    stop.aimed_departure_minutes !== stop.aimed_arrival_minutes;

  return (
    <li className="relative flex items-center gap-3 py-1.5">
      <div className="relative flex h-5 w-5 shrink-0 items-center justify-center">
        <span className={cn('h-2 w-2 rounded-full', dot)} />
        {!isLast && (
          <span
            className="absolute top-full left-1/2 h-[22px] w-px -translate-x-1/2"
            style={{ background: 'var(--panel-inner-ring)' }}
          />
        )}
      </div>
      <div
        className="flex min-w-0 flex-1 items-center justify-between gap-2 text-sm"
        style={{
          color:
            stop.state === 'PASSED'
              ? 'var(--panel-subtext)'
              : 'var(--panel-text)',
          fontWeight: isActive ? 600 : 400,
          opacity: stop.state === 'PASSED' ? 0.6 : 1,
        }}
      >
        <div className="min-w-0">
          <span className="block truncate">{displayName}</span>
          {(stop.platform || stop.gate) && (
            <span
              className="mt-0.5 inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium"
              style={{
                background: 'var(--panel-inner)',
                color: 'var(--panel-subtext)',
              }}
            >
              {[
                stop.platform &&
                  t('trains.platformShort', { platform: stop.platform }),
                stop.gate && t('trains.gateShort', { gate: stop.gate }),
              ]
                .filter(Boolean)
                .join(' · ')}
            </span>
          )}
        </div>

        {/* Time column */}
        <span
          className="flex flex-col items-end gap-0.5 text-[11px] tabular-nums"
          style={{ color: 'var(--panel-subtext)' }}
        >
          {/* Arrival row: sched (+ adjusted if delayed) */}
          {stop.aimed_arrival_minutes !== null && (
            <span className="flex items-center gap-1">
              <span
                style={{
                  textDecoration:
                    adjustedArrMins !== null ? 'line-through' : 'none',
                  opacity: adjustedArrMins !== null ? 0.45 : 1,
                }}
              >
                {formatStopTime(stop.aimed_arrival_minutes)}
              </span>
              {adjustedArrMins !== null && (
                <span
                  style={{
                    fontWeight: 700,
                    color: stop.delay_minutes > 0 ? '#C2410C' : '#15803D',
                  }}
                >
                  {formatStopTime(adjustedArrMins)}
                </span>
              )}
              {/* Show departure inline when no delay (compact single-line) */}
              {adjustedArrMins === null && showDep && (
                <>
                  <span style={{ opacity: 0.35 }}>→</span>
                  <span>{formatStopTime(stop.aimed_departure_minutes)}</span>
                </>
              )}
            </span>
          )}

          {/* Departure on its own line when arrival is also shown and delayed */}
          {stop.aimed_arrival_minutes !== null &&
            adjustedArrMins !== null &&
            showDep && (
              <span style={{ opacity: 0.65 }}>
                → {formatStopTime(stop.aimed_departure_minutes)}
              </span>
            )}

          {/* Departure-only stop */}
          {stop.aimed_arrival_minutes === null &&
            stop.aimed_departure_minutes !== null && (
              <span>{formatStopTime(stop.aimed_departure_minutes)}</span>
            )}
        </span>
      </div>
    </li>
  );
}

export default function TrainInfoSheet() {
  const t = useTranslations();
  const locale = useLocale();
  const selectedTrainId = useRailwayStore((s) => s.selectedTrainId);
  const trajectory = useRailwayStore((s) =>
    selectedTrainId !== null
      ? (s.trajectories.get(selectedTrainId) ?? null)
      : null
  );
  const selectTrain = useRailwayStore((s) => s.selectTrain);
  const { data: stopSequence } = useStopSequence(selectedTrainId);

  // The clock the panel shows: ticks twice a second while a train is open.
  const [nowMs, setNowMs] = useState(() => Date.now());
  const open = trajectory !== null;
  useEffect(() => {
    if (!open) return;
    const id = window.setInterval(() => setNowMs(Date.now()), 500);
    return () => window.clearInterval(id);
  }, [open]);

  const liveFrame = useMemo(
    () => (trajectory ? getTrajectoryFrameAt(nowMs, trajectory) : null),
    [trajectory, nowMs]
  );

  const { stops: timelineStops, activeIndex } = useMemo(
    () => buildStopTimeline(stopSequence),
    [stopSequence]
  );

  const snap1Ref = useRef<HTMLDivElement>(null);
  const snap2Ref = useRef<HTMLDivElement>(null);

  if (!trajectory) return null;

  const meta = trajectory.meta;
  const speed = liveFrame?.speedKmh ?? 0;
  const status = liveFrame?.status ?? 'moving';
  const liveGeomFraction =
    liveFrame?.geomFraction ?? meta.route_progress_pct / 100;
  const progressPct = Math.round(
    Math.max(0, Math.min(100, liveGeomFraction * 100))
  );
  const segmentPct = Math.round(
    Math.max(0, Math.min(100, meta.segment_progress_pct))
  );
  const statusClass = statusTint(status, speed);
  const statusText = t(`trains.${statusKey(status, speed)}`);
  const localTypeName = (type: string) => {
    const key = `trains.${type}` as Parameters<typeof t>[0];
    try {
      return t(key);
    } catch {
      return type || '—';
    }
  };
  const trainLabel = meta.train_number
    ? `${localTypeName(meta.train_type as string)} ${t('trains.trainNo')} ${meta.train_number}`
    : meta.train_name || localTypeName(meta.train_type as string);
  const nextStationDisplay =
    locale === 'th' && meta.next_station_th
      ? meta.next_station_th
      : (meta.next_station ?? '—');
  const destDisplay =
    locale === 'th' && meta.destination_station_th
      ? meta.destination_station_th
      : (meta.destination_station ?? '—');
  const originDisplay =
    locale === 'th' && meta.origin_station_th
      ? meta.origin_station_th
      : (meta.origin_station ?? '—');
  const delayHex = delayColor(meta.delay_minutes);
  const subtypeDisplay =
    locale === 'th'
      ? meta.subtype_th || meta.subtype_en
      : meta.subtype_en || meta.subtype_th;
  const delayCauseDisplay =
    locale === 'th'
      ? meta.delay_cause_th || meta.delay_cause_en
      : meta.delay_cause_en || meta.delay_cause_th;
  const effectiveOrigin =
    locale === 'th'
      ? meta.effective_origin_th || meta.effective_origin_en
      : meta.effective_origin_en || meta.effective_origin_th;
  const effectiveDestination =
    locale === 'th'
      ? meta.effective_destination_th || meta.effective_destination_en
      : meta.effective_destination_en || meta.effective_destination_th;

  return (
    <InfoSheet
      type="train"
      label={trainLabel}
      onClose={() => selectTrain(null)}
      widthClass="sm:w-[22rem]"
      snap1Ref={snap1Ref}
      snap2Ref={snap2Ref}
      style={{ borderTop: `3px solid ${meta.color}` }}
    >
      <header className="flex items-start justify-between gap-2 sm:gap-3">
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-white shadow-sm sm:h-11 sm:w-11 sm:rounded-2xl"
            style={{ backgroundColor: meta.color }}
          >
            <TrainIcon className="h-5 w-5" />
          </div>
          <div className="min-w-0 leading-tight">
            <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
              <span
                className="inline-flex h-6 shrink-0 items-center rounded-full px-2 text-xs font-semibold text-white sm:px-2.5"
                style={{ backgroundColor: meta.color }}
              >
                #{meta.train_number}
              </span>
              <span
                className={cn(
                  'inline-flex h-6 min-w-0 items-center truncate rounded-full px-2 text-[11px] font-semibold ring-1 sm:px-2.5',
                  statusClass
                )}
              >
                {statusText}
              </span>
              {subtypeDisplay && (
                <span
                  className="inline-flex h-6 min-w-0 items-center truncate rounded-full px-2 text-[11px] font-medium sm:px-2.5"
                  style={{
                    background: 'var(--panel-inner)',
                    color: 'var(--panel-subtext)',
                  }}
                >
                  {subtypeDisplay}
                </span>
              )}
            </div>
            <h2
              className="mt-1 truncate text-[13px] font-semibold"
              style={{ color: 'var(--panel-text)' }}
            >
              {trainLabel}
            </h2>
          </div>
        </div>
        <button
          aria-label={t('common.close')}
          onClick={() => selectTrain(null)}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition"
          style={{ color: 'var(--panel-subtext)' }}
        >
          <X className="h-4 w-4" />
        </button>
      </header>
      {/* Snap-1 sentinel: sheet stops here showing only the header */}
      <div ref={snap1Ref} />

      <section className="mt-3 grid grid-cols-3 gap-1.5 sm:mt-4 sm:gap-2">
        {[
          {
            label: t('trains.speed'),
            icon: <Gauge className="h-3 w-3" />,
            value: formatSpeed(speed, locale),
            color: undefined as string | undefined,
            sub: undefined as string | undefined,
          },
          {
            label: t('trains.delay'),
            icon: null,
            value:
              meta.delay_minutes === 0
                ? t('trains.onTime')
                : formatDelay(meta.delay_minutes, locale),
            color: delayHex,
            sub: undefined as string | undefined,
          },
          {
            label: t('trains.eta'),
            icon: <Navigation className="h-3 w-3" />,
            value: formatEpochClock(meta.eta_next_ms),
            color: undefined,
            sub:
              meta.eta_next_ms !== null
                ? formatCountdown(meta.eta_next_ms, nowMs, t)
                : undefined,
          },
        ].map(({ label, icon, value, color, sub }) => (
          <div
            key={label}
            className="min-w-0 rounded-xl px-2 py-2 sm:rounded-2xl sm:px-3"
            style={{
              background: 'var(--panel-inner)',
              boxShadow: `0 0 0 1px var(--panel-inner-ring)`,
            }}
          >
            <div
              className="flex items-center gap-1 truncate text-[9px] tracking-[0.08em] uppercase sm:text-[10px] sm:tracking-[0.14em]"
              style={{ color: 'var(--panel-subtext)' }}
            >
              {icon} {label}
            </div>
            <div
              className="mt-0.5 truncate text-base font-semibold tabular-nums sm:text-lg"
              style={{ color: color ?? 'var(--panel-text)' }}
            >
              {value}
            </div>
            {sub && (
              <div
                className="text-[10px] tabular-nums"
                style={{ color: 'var(--panel-subtext)', marginTop: '1px' }}
              >
                {sub}
              </div>
            )}
          </div>
        ))}
      </section>

      {(delayCauseDisplay ||
        meta.is_diverted ||
        effectiveOrigin ||
        effectiveDestination) && (
        <section
          className="mt-2.5 flex flex-col gap-1 rounded-xl border px-3 py-2 text-xs"
          style={{
            borderColor: 'rgba(217, 119, 6, 0.45)',
            background: 'rgba(217, 119, 6, 0.1)',
            color: 'var(--panel-text)',
          }}
        >
          {meta.is_diverted && (
            <span className="font-semibold text-purple-700 dark:text-purple-300">
              {t('trains.diverted')}
            </span>
          )}
          {effectiveOrigin && (
            <span>
              {t('trains.shortTurnFrom', { station: effectiveOrigin })}
            </span>
          )}
          {effectiveDestination && (
            <span>
              {t('trains.shortTurnTo', { station: effectiveDestination })}
            </span>
          )}
          {delayCauseDisplay && <span>{delayCauseDisplay}</span>}
        </section>
      )}

      <section
        className="mt-3 rounded-2xl px-3 py-2.5"
        style={{
          background: 'var(--panel-inner)',
          boxShadow: `0 0 0 1px var(--panel-inner-ring)`,
        }}
      >
        <div
          className="flex items-center justify-between text-xs"
          style={{ color: 'var(--panel-subtext)' }}
        >
          <span className="truncate">
            <span style={{ opacity: 0.6 }}>{t('trains.next')}</span>{' '}
            <span
              className="font-semibold"
              style={{ color: 'var(--panel-text)' }}
            >
              {nextStationDisplay}
            </span>
          </span>
          <span
            className="text-[11px] font-semibold tabular-nums"
            style={{ color: 'var(--panel-text)' }}
          >
            {segmentPct}%
          </span>
        </div>
        <div
          className="mt-1.5 h-1.5 overflow-hidden rounded-full"
          style={{ background: 'var(--panel-inner-ring)' }}
        >
          <div
            className="h-full rounded-full transition-[width] duration-500"
            style={{ width: `${segmentPct}%`, backgroundColor: meta.color }}
          />
        </div>
        <div
          className="mt-2 flex items-center justify-between text-[11px]"
          style={{ color: 'var(--panel-subtext)' }}
        >
          <span>
            {t('trains.routeProgress')} {progressPct}%
          </span>
          <span className="truncate">
            <span style={{ opacity: 0.6 }}>{t('trains.to')}</span>{' '}
            <span
              className="font-medium"
              style={{ color: 'var(--panel-text)', opacity: 0.8 }}
            >
              {destDisplay}
            </span>
          </span>
        </div>
        <div
          className="mt-1.5 h-1 overflow-hidden rounded-full"
          style={{ background: 'var(--panel-inner-ring)' }}
        >
          <div
            className="h-full rounded-full transition-[width] duration-500"
            style={{
              width: `${progressPct}%`,
              background: 'var(--panel-text)',
              opacity: 0.8,
            }}
          />
        </div>
      </section>
      {/* Snap-2 sentinel: sheet stops here showing header + speed/delay/eta + next station */}
      <div ref={snap2Ref} />

      <TrainFormation consist={trajectory.consist} />

      {timelineStops.length > 0 && (
        <section className="mt-4">
          <div
            className="flex items-center gap-1.5 text-[10px] tracking-[0.14em] uppercase"
            style={{ color: 'var(--panel-subtext)' }}
          >
            <MapPin className="h-3 w-3" /> {t('trains.stopTimeline')}
          </div>
          <ol className="mt-1.5">
            {timelineStops.map((stop, idx) => (
              <StopRow
                key={`${stop.sequence}-${stop.station_name}`}
                stop={stop}
                isActive={idx === activeIndex}
                isLast={idx === timelineStops.length - 1}
                locale={locale}
                t={t}
              />
            ))}
          </ol>
        </section>
      )}

      {meta.origin_station && meta.destination_station && (
        <footer
          className="mt-3 flex items-center justify-between gap-2 rounded-2xl px-3 py-2 text-xs"
          style={{
            background: 'var(--panel-inner)',
            color: 'var(--panel-subtext)',
          }}
        >
          <span className="truncate">
            <span style={{ opacity: 0.6 }}>{t('trains.from')}</span>{' '}
            <span
              className="font-medium"
              style={{ color: 'var(--panel-text)' }}
            >
              {originDisplay}
            </span>
          </span>
          <ChevronRight
            className="h-3.5 w-3.5 shrink-0"
            style={{ opacity: 0.4 }}
          />
          <span className="truncate text-right">
            <span
              className="font-medium"
              style={{ color: 'var(--panel-text)' }}
            >
              {destDisplay}
            </span>
          </span>
        </footer>
      )}
    </InfoSheet>
  );
}
