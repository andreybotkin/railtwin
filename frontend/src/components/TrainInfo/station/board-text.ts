/** The words of the station board, in the UI language. */

'use client';

import { useMemo } from 'react';
import { useLocale, useTranslations } from 'next-intl';

import type {
  BoardDirection,
  BoardService,
  StationRef,
} from '@/lib/station-board';
import type { StationIndex } from '@/lib/station-index';

export interface BoardText {
  /** A station's name in the UI language, from the topology when known. */
  stationName: (ref: StationRef | null) => string;
  typeName: (type: string | null) => string;
  countdown: (s: BoardService) => string;
  directionTitle: (d: BoardDirection) => string;
  directionVia: (d: BoardDirection) => string | null;
  lastLine: (d: BoardDirection) => string | null;
  /** Where a service goes, for rows of a card that serves several places. */
  shortDestination: (s: BoardService) => string | null;
  originLine: (s: BoardService) => string | null;
  listHeading: (s: BoardService) => string;
}

export function useBoardText(stations: StationIndex): BoardText {
  const t = useTranslations();
  const locale = useLocale();

  return useMemo(() => {
    const hoursMinutes = (m: number) => ({
      h: Math.floor(m / 60),
      m: String(m % 60).padStart(2, '0'),
    });

    const stationName = (ref: StationRef | null): string => {
      if (!ref) return '—';
      const known = stations.byId.get(ref.id);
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
      return t('schedule.inHourMin', hoursMinutes(m));
    };

    const ago = (minutes: number): string => {
      const m = Math.max(0, Math.round(-minutes));
      return m < 60
        ? t('schedule.minAgo', { m })
        : t('schedule.hourAgo', hoursMinutes(m));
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

    return {
      stationName,
      typeName,
      countdown,
      directionTitle,
      directionVia: (d) =>
        d.toward && d.destinations[0]?.id !== d.toward.id
          ? t('schedule.via', { name: stationName(d.toward) })
          : null,
      lastLine: (d) =>
        d.last
          ? t(
              d.last.terminates ? 'schedule.lastArrived' : 'schedule.lastLeft',
              {
                train: d.last.trainNumber,
                ago: ago(d.last.minutesUntil),
              }
            )
          : null,
      shortDestination: (s) =>
        s.terminates
          ? t('schedule.terminatesHere')
          : s.destination
            ? stationName(s.destination)
            : null,
      originLine: (s) =>
        s.terminates && s.origin
          ? t('schedule.from', { name: stationName(s.origin) })
          : null,
      listHeading: (s) =>
        s.terminates
          ? t('schedule.terminatesHere')
          : s.destination
            ? t('schedule.towards', { name: stationName(s.destination) })
            : typeName(s.trainType),
    };
  }, [t, locale, stations]);
}
