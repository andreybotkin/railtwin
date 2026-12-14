'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Clock,
  Info,
  Link2,
  MapPin,
  Timer,
  X,
} from 'lucide-react';

import {
  useNearbyTrajectories,
  useStationDeepLink,
  useStationSchedule,
} from '@/lib/hooks';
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
import type { LonLat } from '@/lib/route-line';
import { cn, getTrainTypeColor } from '@/lib/utils';
import type { Station, Trajectory } from '@/types';

/** Direction cards on the board, and trains shown in each. */
const MAX_DIRECTIONS = 4;
const PER_DIRECTION = 3;
const MAX_LIST = 12;
const TICK_MS = 15_000;
/** The line diagram shows trains this many minutes either side of the station. */
const NEARBY_MIN = 60;
/** Timeline rows: the busiest directions, each on its own strip. */
const MAX_TIMELINE_ROWS = 3;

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

const NO_TRAJECTORIES: ReadonlyMap<number, Trajectory> = new Map();

export default function StationInfoSheet() {
  const t = useTranslations();
  const locale = useLocale();
  useStationDeepLink();

  const selectedStationId = useRailwayStore((s) => s.selectedStationId);
  const topology = useRailwayStore((s) => s.topology);
  // Closed, the sheet must not re-render on every trajectory publication.
  const trajectories = useRailwayStore((s) =>
    s.selectedStationId === null ? NO_TRAJECTORIES : s.trajectories
  );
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

  const locate = useMemo(() => {
    const where = new Map<number, LonLat>(
      (topology?.stations ?? []).map((s) => [s.id, s.location.coordinates])
    );
    return (id: number) => where.get(id) ?? null;
  }, [topology]);

  const { data: nearby } = useNearbyTrajectories(
    selectedStationId,
    station?.location.coordinates ?? null
  );

  const board = useMemo(() => {
    if (selectedStationId === null || !schedule?.schedules) return null;
    // The stream is fresher for trains in view; the nearby fetch fills in the rest.
    const running = new Map<number, Trajectory>(
      (nearby ?? []).map((tr) => [tr.train_id, tr])
    );
    for (const [id, tr] of trajectories) running.set(id, tr);
    return buildStationBoard(
      selectedStationId,
      schedule.schedules,
      liveStopsAt(selectedStationId, running.values()),
      nowMs,
      { locate }
    );
  }, [selectedStationId, schedule, trajectories, nearby, nowMs, locate]);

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

  const directionTitle = (d: BoardDirection): string => {
    const [first, ...others] = d.destinations;
    if (!first) {
      return d.day.some((s) => s.terminates)
        ? t('schedule.terminatesHere')
        : t('schedule.departures');
    }
    return others.length > 0
      ? t('schedule.towardsMore', {
          name: stationName(first),
          n: others.length,
        })
      : t('schedule.towards', { name: stationName(first) });
  };

  const directionVia = (d: BoardDirection): string | null =>
    d.toward && d.destinations[0]?.id !== d.toward.id
      ? t('schedule.via', { name: stationName(d.toward) })
      : null;

  const ago = (minutes: number): string => {
    const m = Math.max(0, Math.round(-minutes));
    return m < 60
      ? t('schedule.minAgo', { m })
      : t('schedule.hourAgo', {
          h: Math.floor(m / 60),
          m: String(m % 60).padStart(2, '0'),
        });
  };

  const lastLine = (d: BoardDirection): string | null =>
    d.last
      ? t(d.last.terminates ? 'schedule.lastArrived' : 'schedule.lastLeft', {
          train: d.last.trainNumber,
          ago: ago(d.last.minutesUntil),
        })
      : null;

  /** Where a service goes, for rows of a card that serves several places. */
  const shortDestination = (s: BoardService): string | null =>
    s.terminates
      ? t('schedule.terminatesHere')
      : s.destination
        ? stationName(s.destination)
        : null;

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
  const directions =
    board?.directions
      .filter((d) => d.services.length > 0)
      .slice(0, MAX_DIRECTIONS) ?? [];
  const timelineRows =
    board?.directions
      .slice()
      .sort((a, b) => b.day.length - a.day.length)
      .slice(0, MAX_TIMELINE_ROWS)
      .map((d) => ({
        key: d.key,
        label: d.toward
          ? stationName(d.toward)
          : d.destinations[0]
            ? stationName(d.destinations[0])
            : t('schedule.terminatesHere'),
        bearing: d.bearing,
        services: d.day,
      })) ?? [];
  const diagram = board ? lineDiagram(board.directions) : null;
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
                via={directionVia(direction)}
                last={lastLine(direction)}
                services={direction.services.slice(0, PER_DIRECTION)}
                manyPlaces={direction.destinations.length > 1}
                primary={index === 0}
                countdown={countdown}
                typeName={typeName}
                destinationName={shortDestination}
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

        {diagram ? (
          <LineDiagram
            {...diagram}
            here={code ?? ''}
            name={stationName}
            label={t('schedule.nearby')}
            empty={t('schedule.nothingNearby')}
            hint={t('schedule.scheduledOnly')}
            minutes={(m) => t('schedule.minShort', { m })}
          />
        ) : null}

        {board && board.day.length > 0 ? (
          <DayTimeline
            rows={timelineRows}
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
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold whitespace-nowrap">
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
  via,
  last,
  services,
  manyPlaces,
  primary,
  countdown,
  typeName,
  destinationName,
  originName,
  badges,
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
        <Timer className="h-3 w-3 shrink-0" />
        <span className="truncate">{title}</span>
        {via ? (
          <span className="shrink-0 font-normal" style={{ opacity: 0.75 }}>
            · {via}
          </span>
        ) : null}
      </div>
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

interface DiagramTrack {
  /** The way trains on this track travel across the diagram. */
  rightward: boolean;
  /** Trains coming up to the station: minutes away, live or timetable. */
  approaching: BoardService[];
  /** Trains that just left, live only. */
  leaving: BoardService[];
}

/**
 * The two main track directions through the station as a bit of line, BKK
 * style: the neighbouring stops either side, and the trains coming in.
 * Null when the station has no clear line through it.
 */
function lineDiagram(directions: BoardDirection[]): {
  left: StationRef | null;
  right: StationRef | null;
  tracks: DiagramTrack[];
} | null {
  const busiest = directions
    .filter((d) => d.bearing !== null)
    .sort((a, b) => b.day.length - a.day.length);
  const main = busiest[0];
  if (!main) return null;
  const opposite = busiest.find(
    (d) =>
      d !== main &&
      Math.abs(((d.bearing! - main.bearing! + 540) % 360) - 180) > 120
  );
  const track = (d: BoardDirection, rightward: boolean): DiagramTrack => ({
    rightward,
    approaching: d.services.filter(
      (s) =>
        s.status !== 'at_station' &&
        s.arrivalMinutesUntil >= 0 &&
        s.arrivalMinutesUntil <= NEARBY_MIN
    ),
    leaving: d.day.filter(
      (s) =>
        s.live &&
        (s.status === 'at_station' ||
          (s.minutesUntil < 0 && s.minutesUntil > -15))
    ),
  });
  // Main direction runs left to right: it comes from the left neighbour.
  return {
    left: main.from ?? opposite?.toward ?? null,
    right: main.toward ?? opposite?.from ?? null,
    tracks: [track(main, true), ...(opposite ? [track(opposite, false)] : [])],
  };
}

function LineDiagram({
  left,
  right,
  tracks,
  here,
  name,
  label,
  empty,
  hint,
  minutes,
}: {
  left: StationRef | null;
  right: StationRef | null;
  tracks: DiagramTrack[];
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
  /** Horizontal position: the station in the middle, an hour out at the edge. */
  const x = (rightward: boolean, m: number) => {
    const offset = (Math.min(Math.abs(m), NEARBY_MIN) / NEARBY_MIN) * 44;
    const side = m >= 0 ? -1 : 1; // coming in: behind; gone: ahead
    return `${50 + (rightward ? side : -side) * offset}%`;
  };
  const chip = (s: BoardService, rightward: boolean, gone: boolean) => (
    <span
      key={s.scheduleId}
      title={`#${s.trainNumber}`}
      className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full px-1.5 text-[10px] leading-4 font-semibold whitespace-nowrap tabular-nums"
      style={{
        left: x(rightward, gone ? s.minutesUntil : s.arrivalMinutesUntil),
        background: 'var(--panel-bg-strong)',
        color: s.trainType ? getTrainTypeColor(s.trainType) : '#2196F3',
        border: `1.5px ${s.live ? 'solid' : 'dashed'} currentColor`,
        opacity: gone ? 0.45 : 1,
      }}
    >
      {s.status === 'at_station'
        ? '●'
        : minutes(
            Math.round(Math.abs(gone ? s.minutesUntil : s.arrivalMinutesUntil))
          )}
    </span>
  );
  return (
    <section className="mt-4 rounded-2xl px-3 pt-2.5 pb-2" style={panelInner}>
      <div
        className="text-[10px] tracking-[0.14em] uppercase"
        style={{ color: 'var(--panel-subtext)' }}
      >
        {label}
      </div>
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

interface TimelineRow {
  key: string;
  label: string;
  bearing: number | null;
  services: BoardService[];
}

/**
 * The day's services on 24-hour strips, one per direction, ARL style: what
 * passed (faded), what comes, and now.
 */
function DayTimeline({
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
                    background: s.trainType
                      ? getTrainTypeColor(s.trainType)
                      : '#2196F3',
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
      >
        {['00', '06', '12', '18', '24'].map((h) => (
          <span key={h}>{h}</span>
        ))}
      </div>
    </section>
  );
}
