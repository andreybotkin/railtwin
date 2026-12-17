/**
 * Planned movement of a selected train that is not on the line right now:
 * when it runs, its next departures and its full timetable. Opens from search
 * (or stays open when a live train finishes its run); its route and stops are
 * drawn on the map from the same data (`RailMap`).
 */

'use client';

import { useEffect, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import {
  CalendarClock,
  ExternalLink,
  Train as TrainIcon,
  X,
} from 'lucide-react';

import { useTimetable } from '@/lib/hooks';
import { useRailwayStore } from '@/lib/stores/railway-store';
import {
  describeDeparture,
  formatDuration,
  formatServiceDays,
} from '@/lib/timetable';
import { getTrainTypeColor } from '@/lib/utils';
import type { TimetableDetail, TimetableStop } from '@/types';

import { InfoSheet } from './InfoSheet';

function stationLabel(
  station: TimetableStop['station'],
  locale: string
): string {
  return locale === 'th' && station.name_th ? station.name_th : station.name;
}

function dayMark(offset: number): string {
  return offset > 0 ? ` +${offset}` : '';
}

function StopRow({ stop, locale }: { stop: TimetableStop; locale: string }) {
  const showBoth =
    stop.arrival_time &&
    stop.departure_time &&
    stop.arrival_time !== stop.departure_time;
  return (
    <li className="flex items-baseline gap-3 py-1 text-xs">
      <span
        className="w-24 shrink-0 font-mono tabular-nums"
        style={{ color: 'var(--panel-text)' }}
      >
        {showBoth ? (
          <>
            {stop.arrival_time}
            <span style={{ opacity: 0.4 }}> → </span>
            {stop.departure_time}
          </>
        ) : (
          (stop.departure_time ?? stop.arrival_time ?? '—')
        )}
        <span style={{ color: 'var(--panel-subtext)' }}>
          {dayMark(
            stop.departure_time
              ? stop.departure_day_offset
              : stop.arrival_day_offset
          )}
        </span>
      </span>
      <span
        className="min-w-0 flex-1 truncate"
        style={{ color: 'var(--panel-text)' }}
      >
        {stationLabel(stop.station, locale)}
      </span>
      {stop.distance_km != null && (
        <span
          className="shrink-0 tabular-nums"
          style={{ color: 'var(--panel-subtext)' }}
        >
          {Math.round(stop.distance_km)} km
        </span>
      )}
    </li>
  );
}

function Body({ plan }: { plan: TimetableDetail }) {
  const t = useTranslations();
  const locale = useLocale();
  const [nowMs] = useState(() => Date.now());
  const days = formatServiceDays(plan.days_of_week, locale);
  const origin = plan.origin ? stationLabel(plan.origin, locale) : '—';
  const destination = plan.destination
    ? stationLabel(plan.destination, locale)
    : '—';

  return (
    <>
      <section
        className="mt-3 rounded-2xl px-3 py-2.5 text-xs"
        style={{
          background: 'var(--panel-inner)',
          boxShadow: '0 0 0 1px var(--panel-inner-ring)',
          color: 'var(--panel-subtext)',
        }}
      >
        <div className="flex items-baseline justify-between gap-2">
          <span className="truncate" style={{ color: 'var(--panel-text)' }}>
            <span className="font-semibold">{origin}</span>
            <span style={{ opacity: 0.5 }}> → </span>
            <span className="font-semibold">{destination}</span>
          </span>
          <span className="shrink-0 font-mono tabular-nums">
            {plan.departure_time ?? '—'}–{plan.arrival_time ?? '—'}
            {dayMark(plan.arrival_day_offset)}
          </span>
        </div>
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
          <span>
            {t('planned.journey')}: {formatDuration(plan.duration_minutes)}
          </span>
          {plan.distance_km != null && (
            <span>{Math.round(plan.distance_km)} km</span>
          )}
          <span>{t('planned.stops', { count: plan.stop_count })}</span>
          <span>{days ?? t('planned.daily')}</span>
        </div>
      </section>

      <section className="mt-3">
        <h3
          className="mb-1 flex items-center gap-1.5 text-[10px] tracking-[0.14em] uppercase"
          style={{ color: 'var(--panel-subtext)' }}
        >
          <CalendarClock className="h-3 w-3" /> {t('planned.nextDepartures')}
        </h3>
        {plan.next_departures.length === 0 ? (
          <p className="text-xs" style={{ color: 'var(--panel-subtext)' }}>
            {t('planned.noDepartures')}
          </p>
        ) : (
          <ul className="flex flex-wrap gap-1.5">
            {plan.next_departures.map((iso) => {
              const when = describeDeparture(iso, nowMs, locale);
              const dayText =
                when.day === 'later' ? when.date : t(`planned.${when.day}`);
              return (
                <li
                  key={iso}
                  className="rounded-full px-2.5 py-1 text-[11px] tabular-nums"
                  style={{
                    background: 'var(--panel-inner)',
                    boxShadow: '0 0 0 1px var(--panel-inner-ring)',
                    color: 'var(--panel-text)',
                  }}
                >
                  {dayText} · {when.time}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="mt-3">
        <h3
          className="mb-1 text-[10px] tracking-[0.14em] uppercase"
          style={{ color: 'var(--panel-subtext)' }}
        >
          {t('schedule.timetable')}
        </h3>
        <ol>
          {plan.stops.map((stop) => (
            <StopRow key={stop.sequence} stop={stop} locale={locale} />
          ))}
        </ol>
        {!plan.route_valid && (
          <p
            className="mt-2 text-[11px]"
            style={{ color: 'var(--panel-subtext)' }}
          >
            {t('planned.routeUnavailable')}
          </p>
        )}
        {plan.source_url && (
          <a
            href={plan.source_url}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-2 inline-flex items-center gap-1 text-[11px] underline"
            style={{ color: 'var(--panel-subtext)' }}
          >
            {t('planned.source')} <ExternalLink className="h-3 w-3" />
          </a>
        )}
      </section>
    </>
  );
}

export default function PlannedTrainSheet() {
  const t = useTranslations();
  const selectedTrainId = useRailwayStore((s) => s.selectedTrainId);
  const onLine = useRailwayStore((s) =>
    s.selectedTrainId !== null ? s.trajectories.has(s.selectedTrainId) : false
  );
  const selectTrain = useRailwayStore((s) => s.selectTrain);
  const trainId = selectedTrainId !== null && !onLine ? selectedTrainId : null;
  const { data: plan, isError } = useTimetable(trainId);

  const snap1Ref = useRef<HTMLDivElement>(null);
  const snap2Ref = useRef<HTMLDivElement>(null);

  // A train that cannot be found closes its panel rather than leaving it empty.
  useEffect(() => {
    if (trainId !== null && isError) selectTrain(null);
  }, [trainId, isError, selectTrain]);

  if (trainId === null) return null;
  const current = plan && plan.train_id === trainId ? plan : null;
  const color = current ? getTrainTypeColor(current.train_type) : '#71717a';
  const typeName = (type: string) => {
    try {
      return t(`trains.${type}` as Parameters<typeof t>[0]);
    } catch {
      return type || '—';
    }
  };
  const label = current
    ? `${typeName(current.train_type)} ${t('trains.trainNo')} ${current.train_number}`
    : t('common.loading');
  const status = current?.running_now
    ? t('planned.noLivePosition')
    : t('planned.notRunning');

  return (
    <InfoSheet
      type="train"
      label={label}
      onClose={() => selectTrain(null)}
      widthClass="sm:w-[22rem]"
      snap1Ref={snap1Ref}
      snap2Ref={snap2Ref}
      style={{ borderTop: `3px solid ${color}` }}
    >
      <header className="flex items-start justify-between gap-2 sm:gap-3">
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-white shadow-sm sm:h-11 sm:w-11 sm:rounded-2xl"
            style={{ backgroundColor: color }}
          >
            <TrainIcon className="h-5 w-5" />
          </div>
          <div className="min-w-0 leading-tight">
            {current && (
              <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
                <span
                  className="inline-flex h-6 shrink-0 items-center rounded-full px-2 text-xs font-semibold text-white sm:px-2.5"
                  style={{ backgroundColor: color }}
                >
                  #{current.train_number}
                </span>
                <span className="inline-flex h-6 min-w-0 items-center truncate rounded-full bg-zinc-200 px-2 text-[11px] font-semibold text-zinc-700 ring-1 ring-zinc-300 sm:px-2.5">
                  {status}
                </span>
              </div>
            )}
            <h2
              className="mt-1 truncate text-[13px] font-semibold"
              style={{ color: 'var(--panel-text)' }}
            >
              {label}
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
      <div ref={snap1Ref} />
      {current ? (
        <Body plan={current} />
      ) : (
        <p className="mt-3 text-xs" style={{ color: 'var(--panel-subtext)' }}>
          {t('schedule.loading')}
        </p>
      )}
      <div ref={snap2Ref} />
    </InfoSheet>
  );
}
