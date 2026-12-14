/**
 * The departure board of the selected station: the next trains each way,
 * the line through the station with trains coming in, the day's services,
 * and the timetable.
 *
 * Only composes: the board itself is built by `lib/station-board`, the line
 * by `lib/line-diagram`, the words by `useBoardText`, and the pieces live in
 * `./station/`.
 */

'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Building2, Clock, Info, Link2, MapPin, X } from 'lucide-react';

import {
  useNearbyTrajectories,
  useStationDeepLink,
  useStationSchedule,
} from '@/lib/hooks';
import { lineDiagram } from '@/lib/line-diagram';
import { useRailwayStore } from '@/lib/stores/railway-store';
import { buildStationBoard, liveStopsAt } from '@/lib/station-board';
import { stationLocation } from '@/lib/station-index';
import { bangkokMinutes, formatClock } from '@/lib/time';
import type { Trajectory } from '@/types';

import { InfoSheet } from './InfoSheet';
import { useBoardText } from './station/board-text';
import { DayTimeline, type TimelineRow } from './station/DayTimeline';
import { DirectionCard } from './station/DirectionCard';
import { LineDiagram } from './station/LineDiagram';
import {
  ClockTime,
  Notice,
  panelInner,
  ServiceBadges,
  TrainChip,
} from './station/parts';

/** Direction cards on the board, and trains shown in each. */
const MAX_DIRECTIONS = 4;
const PER_DIRECTION = 3;
const MAX_LIST = 12;
const TICK_MS = 15_000;
/** Timeline rows: the busiest directions, each on its own strip. */
const MAX_TIMELINE_ROWS = 3;

export default function StationInfoSheet() {
  useStationDeepLink();
  const selectedStationId = useRailwayStore((s) => s.selectedStationId);
  // Closed, the sheet renders nothing and keeps no timers.
  return selectedStationId === null ? null : (
    <StationBoardSheet stationId={selectedStationId} />
  );
}

function StationBoardSheet({ stationId }: { stationId: number }) {
  const t = useTranslations();
  const locale = useLocale();

  const stations = useRailwayStore((s) => s.stations);
  const trajectories = useRailwayStore((s) => s.trajectories);
  const selectStation = useRailwayStore((s) => s.selectStation);
  const { data: schedule, isLoading } = useStationSchedule(stationId);
  const station = stations.byId.get(stationId) ?? null;
  const text = useBoardText(stations);

  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), TICK_MS);
    return () => window.clearInterval(id);
  }, []);

  const { data: nearby } = useNearbyTrajectories(
    stationId,
    station?.location.coordinates ?? null
  );

  const board = useMemo(() => {
    if (!schedule?.schedules) return null;
    // The stream is fresher for trains in view; the nearby fetch fills in the rest.
    const running = new Map<number, Trajectory>(
      (nearby ?? []).map((tr) => [tr.train_id, tr])
    );
    for (const [id, tr] of trajectories) running.set(id, tr);
    return buildStationBoard(
      stationId,
      schedule.schedules,
      liveStopsAt(stationId, running.values()),
      nowMs,
      { locate: (id) => stationLocation(stations, id) }
    );
  }, [stationId, schedule, trajectories, nearby, nowMs, stations]);

  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const id = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(id);
  }, [copied]);
  const copyLink = () => {
    void navigator.clipboard?.writeText(window.location.href).then(
      () => setCopied(true),
      () => undefined
    );
  };

  const snap1Ref = useRef<HTMLDivElement>(null);
  const snap2Ref = useRef<HTMLDivElement>(null);

  const displayName =
    (locale === 'th' ? station?.name_th || station?.name : station?.name) ??
    schedule?.station?.name ??
    `${t('common.station')} #${stationId}`;
  const city = station?.city ?? null;
  const province =
    station?.province && station.province !== city ? station.province : null;
  const code = station?.code ?? schedule?.station?.code ?? null;
  const directions =
    board?.directions
      .filter((d) => d.services.length > 0)
      .slice(0, MAX_DIRECTIONS) ?? [];
  const timelineRows: TimelineRow[] =
    board?.directions
      .slice()
      .sort((a, b) => b.day.length - a.day.length)
      .slice(0, MAX_TIMELINE_ROWS)
      .map((d) => ({
        key: d.key,
        label: d.toward
          ? text.stationName(d.toward)
          : d.destinations[0]
            ? text.stationName(d.destinations[0])
            : t('schedule.terminatesHere'),
        services: d.day,
      })) ?? [];
  const diagram = board ? lineDiagram(board.directions) : null;
  const upcoming = board?.upcoming.slice(0, MAX_LIST) ?? [];
  const nowMin = bangkokMinutes(nowMs);

  return (
    <InfoSheet
      type="station"
      label={displayName}
      onClose={() => selectStation(null)}
      widthClass="sm:w-[24rem]"
      snap1Ref={snap1Ref}
      snap2Ref={snap2Ref}
    >
      <header className="flex items-start justify-between gap-2 sm:gap-3">
        <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-white shadow-sm sm:h-11 sm:w-11 sm:rounded-2xl"
            style={{ background: 'var(--station-icon-bg)' }}
            aria-hidden="true"
          >
            <Building2 className="h-5 w-5" />
          </div>
          <div className="min-w-0 leading-tight">
            <h2
              className="truncate text-sm font-semibold"
              style={{ color: 'var(--panel-text)' }}
            >
              {displayName}
            </h2>
            <div
              className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]"
              style={{ color: 'var(--panel-subtext)' }}
            >
              {code ? (
                <span
                  className="rounded px-1.5 py-0.5 font-mono tracking-wide"
                  style={{ background: 'var(--panel-inner)' }}
                >
                  {code}
                </span>
              ) : null}
              {city ? (
                <span className="flex items-center gap-1">
                  <MapPin className="h-3 w-3" aria-hidden="true" /> {city}
                  {province ? (
                    <span style={{ opacity: 0.6 }}>· {province}</span>
                  ) : null}
                </span>
              ) : null}
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center">
          <button
            type="button"
            aria-label={
              copied ? t('schedule.linkCopied') : t('schedule.copyLink')
            }
            title={copied ? t('schedule.linkCopied') : t('schedule.copyLink')}
            onClick={copyLink}
            className="flex h-9 w-9 items-center justify-center rounded-full transition"
            style={{
              color: copied ? 'var(--panel-text)' : 'var(--panel-subtext)',
            }}
          >
            <Link2 className="h-4 w-4" />
          </button>
          <button
            type="button"
            aria-label={t('common.close')}
            onClick={() => selectStation(null)}
            className="flex h-9 w-9 items-center justify-center rounded-full transition"
            style={{ color: 'var(--panel-subtext)' }}
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </header>
      {/* Snap-1 sentinel: sheet stops here showing only the station header */}
      <div ref={snap1Ref} />

      {isLoading ? (
        <Notice>{t('schedule.loading')}</Notice>
      ) : directions.length === 0 ? (
        <Notice>{t('schedule.noServices')}</Notice>
      ) : (
        <div className="mt-3 space-y-2 sm:mt-4">
          {directions.map((direction, index) => (
            <DirectionCard
              key={direction.key}
              title={text.directionTitle(direction)}
              via={text.directionVia(direction)}
              last={text.lastLine(direction)}
              services={direction.services.slice(0, PER_DIRECTION)}
              manyPlaces={direction.destinations.length > 1}
              primary={index === 0}
              countdown={text.countdown}
              typeName={text.typeName}
              destinationName={text.shortDestination}
              originName={text.originLine}
            />
          ))}
        </div>
      )}
      {/* Snap-2 sentinel: sheet stops here showing header + next direction */}
      <div ref={snap2Ref} />

      {diagram ? (
        <LineDiagram
          {...diagram}
          here={code ?? ''}
          name={text.stationName}
          label={t('schedule.nearby')}
          empty={t('schedule.nothingNearby')}
          hint={t('schedule.scheduledOnly')}
          minutes={(m) => t('schedule.minShort', { m })}
        />
      ) : null}

      {board && board.day.length > 0 ? (
        <DayTimeline
          rows={timelineRows}
          nowMin={nowMin}
          label={`${t('schedule.today')} · ${formatClock(nowMin)}`}
          count={t('schedule.services', { count: board.day.length })}
        />
      ) : null}

      {upcoming.length > 0 ? (
        <section className="mt-4">
          <h3
            className="flex items-center gap-1.5 text-[10px] tracking-[0.14em] uppercase"
            style={{ color: 'var(--panel-subtext)' }}
          >
            <Clock className="h-3 w-3" aria-hidden="true" />{' '}
            {t('schedule.timetable')}
          </h3>
          <ul className="mt-2 space-y-1.5">
            {upcoming.map((s) => {
              const heading = text.listHeading(s);
              const type = text.typeName(s.trainType);
              return (
                <li
                  key={s.scheduleId}
                  className="flex items-center gap-3 rounded-2xl px-3 py-2"
                  style={panelInner}
                >
                  <TrainChip service={s} />
                  <div className="min-w-0 flex-1">
                    <div
                      className="truncate text-xs font-medium"
                      style={{ color: 'var(--panel-text)' }}
                    >
                      {heading}
                    </div>
                    <div
                      className="flex items-center gap-1.5 text-[11px]"
                      style={{ color: 'var(--panel-subtext)' }}
                    >
                      {heading !== type ? (
                        <span className="truncate">{type}</span>
                      ) : null}
                      {s.platform ? (
                        <span>
                          · {t('schedule.platform')} {s.platform}
                        </span>
                      ) : null}
                      <ServiceBadges service={s} compact />
                    </div>
                  </div>
                  <div className="flex flex-col items-end text-[11px] leading-tight tabular-nums">
                    <ClockTime service={s} />
                    <span style={{ color: 'var(--panel-subtext)' }}>
                      {text.countdown(s)}
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      <p
        className="mt-4 flex gap-1.5 text-[10px] leading-snug"
        style={{ color: 'var(--panel-subtext)' }}
      >
        <Info className="mt-px h-3 w-3 shrink-0" aria-hidden="true" />
        {t('schedule.disclaimer')}
      </p>
    </InfoSheet>
  );
}
