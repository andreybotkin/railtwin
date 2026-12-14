import type { MapSnapshot, Station } from '@/types';

import { useRailwayStore } from '../stores/railway-store';
import {
  buildStationIndex,
  EMPTY_STATION_INDEX,
  stationLocation,
} from '../station-index';

function station(id: number, code: string): Station {
  return {
    id,
    code,
    name: `Station ${id}`,
    name_th: null,
    city: null,
    province: null,
    has_schedule: true,
    facilities: null,
    created_at: null,
    updated_at: null,
    location: { type: 'Point', coordinates: [100 + id, 14] },
  } as unknown as Station;
}

describe('buildStationIndex', () => {
  const index = buildStationIndex([station(1, 'bkk'), station(2, 'AYA')]);

  it('finds stations by id and by upper-cased code', () => {
    expect(index.byId.get(2)?.code).toBe('AYA');
    expect(index.byCode.get('BKK')?.id).toBe(1);
    expect(index.byCode.get('bkk')).toBeUndefined();
  });

  it('gives a station location, or null for an unknown station', () => {
    expect(stationLocation(index, 1)).toEqual([101, 14]);
    expect(stationLocation(index, 99)).toBeNull();
  });
});

describe('railway store station index', () => {
  afterEach(() => useRailwayStore.getState().setTopology(null));

  it('follows the topology', () => {
    const topology = {
      stations: [station(5, 'CNX')],
    } as unknown as MapSnapshot;
    useRailwayStore.getState().setTopology(topology);
    expect(useRailwayStore.getState().stations.byCode.get('CNX')?.id).toBe(5);

    const before = useRailwayStore.getState().stations;
    useRailwayStore.getState().setTopology(topology);
    expect(useRailwayStore.getState().stations).toBe(before);

    useRailwayStore.getState().setTopology(null);
    expect(useRailwayStore.getState().stations).toBe(EMPTY_STATION_INDEX);
  });
});
