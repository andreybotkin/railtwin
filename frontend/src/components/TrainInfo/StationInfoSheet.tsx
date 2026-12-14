'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { Building2, Clock, Info, Link2, MapPin, Timer, X } from 'lucide-react';

import { useStationDeepLink, useStationSchedule } from '@/lib/hooks';
import { useBottomSheetDrag } from '@/lib/hooks/useBottomSheetDrag';
import { useRailwayStore } from '@/lib/stores/railway-store';
import {
  type BoardDirection,
  type BoardService,
  type StationRef,
  bangkokMinutes,
  buildStationBoard,
  formatClock,
  liveStopsAt,
} from '@/lib/station-board';
import { cn, getTrainTypeColor } from '@/lib/utils';
import type { Station } from '@/types';

/** Direction cards on the board, and trains shown in each. */
const MAX_DIRECTIONS = 4;
const PER_DIRECTION = 3;
const MAX_LIST = 12;
const TICK_MS = 15_000;

function findStation(
  topology: ReturnType<typeof useRailwayStore.getState>['topology'],
  id: number | null
): Station | null {
  if (topology == null || id == null) return null;
  return topology.stations.find((s) => s.id === id) ?? null;
}

const panelInner = {
  background: 'var(--panel-inner)',
  boxShadow: '0 0 0 1px var(--panel-inner-ring)',
} as const;

export default function StationInfoSheet() {
  const t = useTranslations();
  const locale = useLocale();
  useStationDeepLink();

  const selectedStationId = useRailwayStore((s) => s.selectedStationId);
  const topology = useRailwayStore((s) => s.topology);
  const trajectories = useRailwayStore((s) => s.trajectories);
  const selectStation = useRailwayStore((s) => s.selectStation);
  const { data: schedule, isLoading } = useStationSchedule(selectedStationId);

  const station = useMemo(
    () => findStation(topology, selectedStationId),
    [topology, selectedStationId]
  );

  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (selectedStationId === null) return;
    const id = window.setInterval(() => setNowMs(Date.now()), TICK_MS);
    return () => window.clearInterval(id);
  }, [selectedStationId]);

  const board = useMemo(() => {
    if (selectedStationId === null || !schedule?.schedules) return null;
    return buildStationBoard(
      selectedStationId,
      schedule.schedules,
      liveStopsAt(selectedStationId, trajectories.values()),
      nowMs
    );
  }, [selectedStationId, schedule, trajectories, nowMs]);

  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const id = window.setTimeout(() => setCopied(false), 1500);
    return () => window.clearTimeout(id);
  }, [copied]);

  const innerRef = useRef<HTMLDivElement>(null);
  const snap1Ref = useRef<HTMLDivElement>(null);
  const snap2Ref = useRef<HTMLDivElement>(null);
  const { sheetStyle, handleBarProps } = useBottomSheetDrag('station', {
    innerRef,
    snap1Ref,
    snap2Ref,
  });

  if (selectedStationId === null) return null;

  /** A station's name in the UI language, from the topology when we have it. */
  const stationName = (ref: StationRef | null): string => {
    if (!ref) return '—';
    const known = findStation(topology, ref.id);
    const th = known?.name_th || ref.name_th;
    return locale === 'th' && th ? th : (known?.name ?? ref.name);
  };

  const typeName = (type: string | null) => {
    if (!type) return t('trains.trainNo');
    const key = `trains.${type}` as Parameters<typeof t>[0];
    return t.has(key) ? t(key) : type;
  };

  const countdown = (s: BoardService): string => {
    if (s.status === 'at_station') return t('schedule.atStation');
    if (s.status === 'departed') return t('schedule.departed');
    if (s.status === 'arrived') return t('schedule.arrived');
    if (s.status === 'due') return t('schedule.now');
    const m = Math.round(s.minutesUntil);
    if (m < 60) return t('schedule.inMin', { m });
    return t('schedule.inHourMin', {
      h: Math.floor(m / 60),
      m: String(m % 60).padStart(2, '0'),
    });
  };

  const directionTitle = (d: BoardDirection): string =>
    d.key === 'terminating'
      ? t('schedule.terminatesHere')
      : d.destination
        ? t('schedule.towards', { name: stationName(d.destination) })
        : t('schedule.departures');

  const listHeading = (s: BoardService): string =>
    s.terminates
      ? t('schedule.terminatesHere')
      : s.destination
        ? t('schedule.towards', { name: stationName(s.destination) })
        : typeName(s.trainType);

  const copyLink = () => {
    void navigator.clipboard?.writeText(window.location.href).then(
      () => setCopied(true),
      () => undefined
    );
  };

  const displayName =
    (locale === 'th' ? station?.name_th || station?.name : station?.name) ??
    schedule?.station?.name ??
    `${t('common.station')} #${selectedStationId}`;
  const city = station?.city ?? null;
  const province =
    station?.province && station.province !== city ? station.province : null;
  const code = station?.code ?? schedule?.station?.code ?? null;
  const directions = board?.directions.slice(0, MAX_DIRECTIONS) ?? [];
  const upcoming = board?.upcoming.slice(0, MAX_LIST) ?? [];
  const serviceCount = board?.day.length ?? 0;

  return (
    <div
      className={cn(
        'info-sheet pointer-events-auto fixed z-[1000] text-zinc-900',
        'inset-x-2 bottom-[max(0.5rem,env(safe-area-inset-bottom))] rounded-3xl',
        'sm:inset-x-auto sm:right-4 sm:bottom-4 sm:w-[24rem] sm:rounded-3xl',
        'backdrop-blur-xl',
        'flex flex-col overflow-hidden',
        'sm:max-h-[80dvh]'
      )}
      style={{
        background: 'var(--panel-bg-strong)',
        border: '1px solid var(--panel-border)',
        boxShadow: 'var(--panel-shadow-up)',
        color: 'var(--panel-text)',
        ...sheetStyle,
      }}
    >
      {/* Drag handle — mobile only. Always visible above scrollable content. */}
      <div
        {...handleBarProps}
        className="mx-auto mt-2 h-1.5 w-10 flex-shrink-0 rounded-full sm:hidden"
        style={{
          background: 'var(--panel-inner-ring)',
          ...handleBarProps.style,
        }}
        aria-label="Resize panel"
      />

      <div
        ref={innerRef}
        className="relative flex-1 overflow-y-auto overscroll-contain p-3 pb-4 sm:p-5"
      >
        <header className="flex items-start justify-between gap-2 sm:gap-3">
          <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
            <div
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-white shadow-sm sm:h-11 sm:w-11 sm:rounded-2xl"
              style={{ background: 'var(--station-icon-bg)' }}
            >
              <Building2 className="h-5 w-5" />
            </div>
            <div className="min-w-0 leading-tight">
              <div
                className="truncate text-sm font-semibold"
                style={{ color: 'var(--panel-text)' }}
              >
                {displayName}
              </div>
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
                    <MapPin className="h-3 w-3" /> {city}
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
              aria-label={t('schedule.copyLink')}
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
                title={directionTitle(direction)}
                services={direction.services.slice(0, PER_DIRECTION)}
                primary={index === 0}
                countdown={countdown}
                typeName={typeName}
                originName={(s) =>
                  s.terminates && s.origin
                    ? t('schedule.from', { name: stationName(s.origin) })
                    : null
                }
                badges={(s) => serviceBadges(s)}
              />
            ))}
          </div>
        )}
        {/* Snap-2 sentinel: sheet stops here showing header + next direction */}
        <div ref={snap2Ref} />

        {board && board.day.length > 0 ? (
          <DayTimeline
            services={board.day}
            nowMin={bangkokMinutes(nowMs)}
            label={`${t('schedule.today')} · ${formatClock(bangkokMinutes(nowMs))}`}
            count={t('schedule.services', { count: serviceCount })}
          />
        ) : null}

        {upcoming.length > 0 ? (
          <section className="mt-4">
            <div
              className="flex items-center gap-1.5 text-[10px] tracking-[0.14em] uppercase"
              style={{ color: 'var(--panel-subtext)' }}
            >
              <Clock className="h-3 w-3" /> {t('schedule.timetable')}
            </div>
            <ul className="mt-2 space-y-1.5">
              {upcoming.map((s) => (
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
                      {listHeading(s)}
                    </div>
                    <div
                      className="flex items-center gap-1.5 text-[11px]"
                      style={{ color: 'var(--panel-subtext)' }}
                    >
                      {listHeading(s) !== typeName(s.trainType) ? (
                        <span className="truncate">
                          {typeName(s.trainType)}
                        </span>
                      ) : null}
                      {s.platform ? (
                        <span>
                          · {t('schedule.platform')} {s.platform}
                        </span>
                      ) : null}
                      {serviceBadges(s, true)}
                    </div>
                  </div>
                  <div className="flex flex-col items-end text-[11px] leading-tight tabular-nums">
                    <ClockTime service={s} />
                    <span style={{ color: 'var(--panel-subtext)' }}>
                      {countdown(s)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <p
          className="mt-4 flex gap-1.5 text-[10px] leading-snug"
          style={{ color: 'var(--panel-subtext)' }}
        >
          <Info className="mt-px h-3 w-3 shrink-0" />
          {t('schedule.disclaimer')}
        </p>
      </div>
    </div>
  );

  function serviceBadges(service: BoardService, compact = false) {
    if (!service.live) {
      return compact ? null : (
        <span
          className="rounded-full px-1.5 text-[10px]"
          style={{ boxShadow: '0 0 0 1px currentColor', opacity: 0.6 }}
        >
          {t('schedule.estimated')}
        </span>
      );
    }
    const late = service.delayMinutes >= 1;
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold">
        <span
          className="inline-block h-1.5 w-1.5 animate-pulse rounded-full"
          style={{ background: late ? '#ef4444' : '#22c55e' }}
          aria-label={t('schedule.live')}
        />
        <span style={{ color: late ? '#ef4444' : '#16a34a' }}>
          {late
            ? t('schedule.late', { m: Math.round(service.delayMinutes) })
            : t('schedule.onTime')}
        </span>
      </span>
    );
  }
}

function Notice({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="mt-3 rounded-2xl p-3 text-xs"
      style={{ ...panelInner, color: 'var(--panel-subtext)' }}
    >
      {children}
    </div>
  );
}

function TrainChip({ service }: { service: BoardService }) {
  return (
    <span
      className="inline-flex h-7 min-w-[2.75rem] shrink-0 items-center justify-center rounded-full px-2 text-[11px] font-semibold text-white tabular-nums"
      style={{
        backgroundColor: service.trainType
          ? getTrainTypeColor(service.trainType)
          : '#2196F3',
      }}
    >
      {service.trainNumber}
    </span>
  );
}

/** Expected time; the timetable time struck through when they differ. */
function ClockTime({
  service,
  large = false,
}: {
  service: BoardService;
  large?: boolean;
}) {
  const expected = formatClock(service.expectedMin);
  const scheduled = formatClock(service.scheduledMin);
  return (
    <span className="inline-flex items-baseline gap-1 tabular-nums">
      {expected !== scheduled ? (
        <s className="text-[10px] font-normal" style={{ opacity: 0.55 }}>
          {scheduled}
        </s>
      ) : null}
      <span className={cn('font-semibold', large && 'text-sm')}>
        {expected}
      </span>
    </span>
  );
}

function DirectionCard({
  title,
  services,
  primary,
  countdown,
  typeName,
  originName,
  badges,
}: {
  title: string;
  services: BoardService[];
  primary: boolean;
  countdown: (s: BoardService) => string;
  typeName: (type: string | null) => string;
  originName: (s: BoardService) => string | null;
  badges: (s: BoardService) => React.ReactNode;
}) {
  const [first, ...rest] = services;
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
      <div
        className="flex items-center gap-1.5 truncate text-[11px] font-semibold tracking-wide"
        style={{ opacity: 0.75 }}
      >
        <Timer className="h-3 w-3 shrink-0" /> {title}
      </div>
      <div className="mt-2 flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <TrainChip service={first} />
          <div className="min-w-0 leading-tight">
            <div className="truncate text-xs font-medium">
              {typeName(first.trainType)}
            </div>
            <div className="mt-0.5 flex items-center gap-1.5 text-[11px]">
              <ClockTime service={first} />
              {badges(first)}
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
              <span style={{ opacity: 0.6 }}>#{s.trainNumber}</span>
              <ClockTime service={s} />
              <span style={{ opacity: 0.6 }}>· {countdown(s)}</span>
            </span>
          ))}
        </div>
      ) : null}
    </section>
  );
}

/** The day's services on a 24-hour strip, ARL style: what passed, what comes. */
function DayTimeline({
  services,
  nowMin,
  label,
  count,
}: {
  services: BoardService[];
  nowMin: number;
  label: string;
  count: string;
}) {
  const pct = (min: number) => `${((min % 1440) / 1440) * 100}%`;
  return (
    <section className="mt-4">
      <div
        className="flex items-center justify-between text-[10px] tracking-[0.14em] uppercase"
        style={{ color: 'var(--panel-subtext)' }}
      >
        <span>{label}</span>
        <span>{count}</span>
      </div>
      <div className="relative mt-2 h-7 rounded-lg" style={panelInner}>
        {services.map((s) => (
          <span
            key={s.scheduleId}
            title={`#${s.trainNumber} ${formatClock(s.scheduledMin)}`}
            className="absolute top-1.5 bottom-1.5 w-[2px] -translate-x-1/2 rounded-full"
            style={{
              left: pct(s.scheduledMin),
              background: s.trainType
                ? getTrainTypeColor(s.trainType)
                : '#2196F3',
              opacity: s.scheduledMin < nowMin ? 0.3 : 1,
            }}
          />
        ))}
        <span
          className="absolute -top-1 -bottom-1 w-[2px] -translate-x-1/2 rounded-full bg-red-500"
          style={{ left: pct(nowMin) }}
        />
      </div>
      <div
        className="mt-1 flex justify-between text-[9px] tabular-nums"
        style={{ color: 'var(--panel-subtext)' }}
      >
        {['00', '06', '12', '18', '24'].map((h) => (
          <span key={h}>{h}</span>
        ))}
      </div>
    </section>
  );
}
