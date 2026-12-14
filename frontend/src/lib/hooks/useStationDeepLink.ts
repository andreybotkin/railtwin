'use client';

import { useEffect, useRef } from 'react';

import { useRailwayStore } from '@/lib/stores/railway-store';

/** Zoom a station link opens at: the station and its platforms in view. */
const STATION_LINK_ZOOM = 15;

/** The station code in a `#st=CODE` hash, upper-cased; null for any other hash. */
export function stationCodeFromHash(hash: string): string | null {
  const match = /^#?st=([^&]+)/i.exec(hash);
  return match ? decodeURIComponent(match[1]).trim().toUpperCase() : null;
}

/**
 * Keeps `#st=CODE` in the address bar in step with the selected station, so
 * a station board can be shared and bookmarked, and opens the station a
 * link names once the topology is loaded.
 */
export function useStationDeepLink(): void {
  const topology = useRailwayStore((s) => s.topology);
  const selectedStationId = useRailwayStore((s) => s.selectedStationId);
  const selectStation = useRailwayStore((s) => s.selectStation);
  const requestFlyTo = useRailwayStore((s) => s.requestFlyTo);
  /** The hash names no station we still have to open. */
  const applied = useRef(false);

  useEffect(() => {
    if (!topology) return;
    const open = () => {
      const code = stationCodeFromHash(window.location.hash);
      applied.current = true;
      if (!code) return;
      const station = topology.stations.find(
        (s) => s.code.toUpperCase() === code
      );
      if (!station) return;
      const [lon, lat] = station.location.coordinates;
      selectStation(station.id);
      requestFlyTo({ lon, lat, zoom: STATION_LINK_ZOOM });
    };
    if (!applied.current) open();
    window.addEventListener('hashchange', open);
    return () => window.removeEventListener('hashchange', open);
  }, [topology, selectStation, requestFlyTo]);

  // Runs on selection changes only: on the render that loads the topology the
  // linked station is not selected yet, and the link must survive it.
  useEffect(() => {
    const topology = useRailwayStore.getState().topology;
    if (!applied.current || !topology) return;
    const station =
      selectedStationId === null
        ? null
        : topology.stations.find((s) => s.id === selectedStationId);
    const current = window.location.hash;
    const next = station ? `#st=${encodeURIComponent(station.code)}` : '';
    if (next === current) return;
    if (!next && stationCodeFromHash(current) === null) return;
    const url = `${window.location.pathname}${window.location.search}${next}`;
    window.history.replaceState(window.history.state, '', url);
  }, [selectedStationId]);
}
