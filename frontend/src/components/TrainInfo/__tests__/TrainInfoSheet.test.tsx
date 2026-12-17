import { screen } from '@testing-library/react';
import { act } from 'react';

import { useRailwayStore } from '@/lib/stores/railway-store';
import { renderWithIntl } from '@/test/render';
import type { StopSequenceItem, Trajectory } from '@/types';

import TrainInfoSheet from '../TrainInfoSheet';

jest.mock('@/lib/hooks', () => ({
  useStopSequence: () => ({
    data: [
      {
        station_name: 'Krung Thep Aphiwat',
        station_name_th: 'กรุงเทพอภิวัฒน์',
        sequence: 1,
        aimed_arrival_minutes: null,
        aimed_departure_minutes: 1205,
        arrival_day_offset: 0,
        departure_day_offset: 0,
        delay_minutes: 0,
        platform: '2',
        gate: 'B',
        state: 'PASSED',
      } satisfies StopSequenceItem,
    ],
  }),
}));

function makeTrajectory(): Trajectory {
  const now = Date.now();
  return {
    train_id: 9,
    generated_at_ms: now - 1000,
    valid_until_ms: now + 60_000,
    route_coords: [
      [100.5, 13.8],
      [100.6, 14.3],
    ],
    route_window: [0, 1],
    route_length_m: 60_000,
    frames: [
      {
        t_ms: now - 1000,
        lon: 100.5,
        lat: 13.8,
        geom_fraction: 0.1,
        head_distance_m: 6000,
        rotation_deg: 0,
        speed_kmh: 90,
        elevation_m: 5,
        grade_permille: 0,
        speed_limit_kmh: 120,
        status: 'moving',
      },
      {
        t_ms: now + 60_000,
        lon: 100.6,
        lat: 14.3,
        geom_fraction: 0.5,
        head_distance_m: 30_000,
        rotation_deg: 0,
        speed_kmh: 90,
        elevation_m: 5,
        grade_permille: 0,
        speed_limit_kmh: 120,
        status: 'moving',
      },
    ],
    anchors: [],
    consist: {
      locomotive_length_m: 20,
      car_length_m: 24,
      car_count: 13,
      total_length_m: 332,
      formation: {
        source: 'curated',
        latest_station: null,
        notice_en: null,
        snapshot: null,
        notice_th: null,
        runhash: 'lyMHo7e9OZlgDc7G',
        vehicles: [
          {
            kind: 'locomotive',
            position: 1,
            bogey_name: null,
            seats: null,
            number: null,
            travel_class: null,
            aircon: null,
            label_en: null,
            label_th: null,
            changed: false,
          },
          {
            kind: 'sleeper',
            position: 2,
            bogey_name: null,
            seats: null,
            number: '1',
            travel_class: '1',
            aircon: true,
            label_en: null,
            label_th: null,
            changed: false,
          },
        ],
      },
    },
    meta: {
      train_id: 9,
      train_number: '9',
      train_type: 'special_express',
      train_name: 'Uttrawithi',
      color: '#E53935',
      operator: 'State Railway of Thailand',
      origin_station: 'Krung Thep Aphiwat',
      destination_station: 'Chiang Mai',
      origin_station_th: null,
      destination_station_th: null,
      prev_station: 'Ayutthaya',
      next_station: 'Lop Buri',
      next_station_th: null,
      eta_next_ms: now + 600_000,
      delay_minutes: 12,
      route_id: 1,
      route_progress_pct: 10,
      segment_progress_pct: 40,
      current_edge_id: null,
      graph_from_station_id: null,
      graph_to_station_id: null,
      topology_version: 'v1',
      subtype_en: 'Uttrawithi',
      subtype_th: 'อุตราวิถี',
      delay_cause_en: 'Track maintenance',
      delay_cause_th: null,
      is_diverted: true,
      effective_origin_en: null,
      effective_origin_th: null,
      effective_destination_en: 'Lampang',
      effective_destination_th: null,
    },
    bounds: [100.5, 13.8, 100.6, 14.3],
  };
}

describe('TrainInfoSheet', () => {
  afterEach(() => {
    act(() => {
      useRailwayStore.getState().selectTrain(null);
      useRailwayStore.getState().setTrajectories(new Map());
    });
  });

  it('shows rolling-stock subtype, live operational notices, and stop platform/gate', () => {
    const traj = makeTrajectory();
    act(() => {
      useRailwayStore.getState().setTrajectories(new Map([[9, traj]]));
      useRailwayStore.getState().selectTrain(9);
    });

    renderWithIntl(<TrainInfoSheet />);

    expect(screen.getByText('Uttrawithi')).toBeTruthy();
    expect(screen.getByText('Diverted route')).toBeTruthy();
    expect(screen.getByText('Service terminates at Lampang')).toBeTruthy();
    expect(screen.getByText('Track maintenance')).toBeTruthy();
    expect(screen.getByText('Plat. 2 · Gate B')).toBeTruthy();
    expect(screen.getByText('SRT formation · 13 cars')).toBeTruthy();
  });
});
