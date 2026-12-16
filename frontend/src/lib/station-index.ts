/**
 * Stations of the topology by id and by code, built once per topology so
 * the boards, deep links and map handlers look stations up in O(1) instead
 * of scanning the list on every render.
 */

import type { LonLat } from '@/lib/route-line';
import type { Station } from '@/types';

export interface StationIndex {
  byId: ReadonlyMap<number, Station>;
  /** Upper-cased station code → station. */
  byCode: ReadonlyMap<string, Station>;
}

export const EMPTY_STATION_INDEX: StationIndex = {
  byId: new Map(),
  byCode: new Map(),
};

export function buildStationIndex(stations: readonly Station[]): StationIndex {
  const byId = new Map<number, Station>();
  const byCode = new Map<string, Station>();
  for (const station of stations) {
    byId.set(station.id, station);
    if (station.code) byCode.set(station.code.toUpperCase(), station);
  }
  return { byId, byCode };
}

/** Where a station is, or null when the topology does not know it. */
export function stationLocation(
  index: StationIndex,
  id: number
): LonLat | null {
  return (
    (index.byId.get(id)?.location.coordinates as LonLat | undefined) ?? null
  );
}
