/**
 * Custom React hooks.
 */

import { useCallback, useEffect, useSyncExternalStore } from 'react';
import { useQuery, UseQueryResult } from '@tanstack/react-query';

import {
  gatewayApi,
  mapApi,
  scheduleApi,
  timetableApi,
} from '@/lib/api/client';
import type {
  MapSnapshot,
  Schedule,
  StationSchedule,
  TimetableCatalog,
  TimetableDetail,
  Trajectory,
  TrainRoute,
  TrainStopSequence,
} from '@/types';

export { useTrajectoryStream } from './useTrajectoryStream';
export { useBottomSheetDrag } from './useBottomSheetDrag';
export type { SheetType } from './useBottomSheetDrag';
export { useStationDeepLink } from './useStationDeepLink';

export function useStationSchedule(
  stationId: number | null
): UseQueryResult<StationSchedule | null> {
  return useQuery({
    queryKey: ['station-schedule', stationId],
    queryFn: () =>
      stationId ? scheduleApi.getStationSchedule(stationId) : null,
    enabled: !!stationId,
    staleTime: 5 * 60 * 1000,
  });
}

/** Half-size of the box around a station, degrees: about an hour of running. */
const NEARBY_DEG = 1.2;

/**
 * Live trajectories of trains around a station, whatever the map shows: the
 * stream only carries the viewport, and a station board zoomed in on its
 * platforms still needs the trains half an hour away.
 */
export function useNearbyTrajectories(
  stationId: number | null,
  location: readonly [number, number] | null
): UseQueryResult<Trajectory[]> {
  // The box is part of the key: the query must not serve one place's trains
  // for another (a station that moved, or the topology arriving late).
  const bbox = location
    ? [
        location[0] - NEARBY_DEG,
        location[1] - NEARBY_DEG,
        location[0] + NEARBY_DEG,
        location[1] + NEARBY_DEG,
      ]
        .map((v) => v.toFixed(3))
        .join(',')
    : null;
  return useQuery({
    queryKey: ['station-nearby', stationId, bbox],
    queryFn: () => gatewayApi.getTrajectories(bbox!),
    enabled: stationId !== null && bbox !== null,
    staleTime: 30_000,
    refetchInterval: 60_000,
  });
}

/** The selected train's whole route, for drawing it; it rarely changes. */
export function useTrainRoute(
  trainId: number | null
): UseQueryResult<TrainRoute | null> {
  return useQuery({
    queryKey: ['train-route', trainId],
    queryFn: () => (trainId ? gatewayApi.getTrainRoute(trainId) : null),
    enabled: !!trainId,
    staleTime: 10 * 60 * 1000,
    retry: 1,
  });
}

export function useStopSequence(
  trainId: number | null
): UseQueryResult<TrainStopSequence | null> {
  return useQuery({
    queryKey: ['stopsequence', trainId],
    queryFn: () => (trainId ? gatewayApi.getStopSequence(trainId) : null),
    enabled: !!trainId,
    refetchInterval: 30_000,
  });
}

/**
 * Every timetabled train, for search: fetched when search first opens and
 * kept a minute, since `next_departure` and `running_now` move with the clock.
 */
export function useTimetableCatalog(
  enabled: boolean
): UseQueryResult<TimetableCatalog> {
  return useQuery({
    queryKey: ['timetable-catalog'],
    queryFn: () => timetableApi.getCatalog(),
    enabled,
    staleTime: 60_000,
  });
}

/** The planned movement of one train: stops, track and coming departures. */
export function useTimetable(
  trainId: number | null
): UseQueryResult<TimetableDetail | null> {
  return useQuery({
    queryKey: ['timetable', trainId],
    queryFn: () => (trainId ? timetableApi.getTimetable(trainId) : null),
    enabled: !!trainId,
    staleTime: 60_000,
    retry: 1,
  });
}

export function useMapTopology(): UseQueryResult<MapSnapshot> {
  return useQuery({
    queryKey: ['map-topology'],
    queryFn: () => mapApi.getTopology(),
    staleTime: Infinity,
    gcTime: Infinity,
  });
}

export type AppTheme = 'light' | 'dark' | 'satellite';

function applyThemeClass(theme: AppTheme): void {
  document.documentElement.classList.remove('dark', 'satellite');
  if (theme === 'dark') document.documentElement.classList.add('dark');
  else if (theme === 'satellite')
    document.documentElement.classList.add('satellite');
}

const THEME_STORAGE_KEY = 'theme';
const THEME_ORDER: AppTheme[] = ['light', 'dark', 'satellite'];

function readTheme(): AppTheme {
  const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
  if (stored === 'light' || stored === 'dark' || stored === 'satellite') {
    return stored;
  }
  return window.matchMedia('(prefers-color-scheme: dark)').matches
    ? 'dark'
    : 'light';
}

function subscribeToTheme(onChange: () => void): () => void {
  const media = window.matchMedia('(prefers-color-scheme: dark)');
  window.addEventListener('storage', onChange);
  media.addEventListener('change', onChange);
  return () => {
    window.removeEventListener('storage', onChange);
    media.removeEventListener('change', onChange);
  };
}

/**
 * The colour theme, persisted in localStorage.
 *
 * Read through `useSyncExternalStore`: the server (and the hydration pass)
 * render the light theme, and React switches to the stored theme right after
 * hydration, so the first client render always matches the server HTML.
 */
export function useTheme(): { theme: AppTheme; cycleTheme: () => void } {
  const theme = useSyncExternalStore(
    subscribeToTheme,
    readTheme,
    () => 'light' as const
  );

  useEffect(() => {
    applyThemeClass(theme);
  }, [theme]);

  const cycleTheme = useCallback(() => {
    const next =
      THEME_ORDER[(THEME_ORDER.indexOf(readTheme()) + 1) % THEME_ORDER.length];
    window.localStorage.setItem(THEME_STORAGE_KEY, next);
    applyThemeClass(next);
    // Tile layers and marker styles are created once per theme.
    window.location.reload();
  }, []);

  return { theme, cycleTheme };
}

export type { Schedule };
