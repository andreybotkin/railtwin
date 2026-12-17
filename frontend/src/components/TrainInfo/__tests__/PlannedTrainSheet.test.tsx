import { act, screen } from '@testing-library/react';

import { useRailwayStore } from '@/lib/stores/railway-store';
import { renderWithIntl } from '@/test/render';
import type { TimetableDetail } from '@/types';

import PlannedTrainSheet from '../PlannedTrainSheet';

const plan: TimetableDetail = {
  train_id: 201,
  train_number: '201',
  train_type: 'ordinary',
  name: 'Ordinary 201',
  origin: { station_id: 1, name: 'Bangkok', name_th: 'กรุงเทพ', code: 'BKK' },
  destination: {
    station_id: 3,
    name: 'Phitsanulok',
    name_th: 'พิษณุโลก',
    code: 'PL',
  },
  departure_time: '10:15',
  arrival_time: '17:55',
  arrival_day_offset: 0,
  duration_minutes: 460,
  days_of_week: [0, 1, 2, 3, 4, 5, 6],
  stop_count: 2,
  distance_km: 390.1,
  running_now: false,
  next_departure: '2026-12-18T10:15:00+07:00',
  next_departures: ['2026-12-18T10:15:00+07:00', '2026-12-19T10:15:00+07:00'],
  route_coords: [
    [100.5, 13.7],
    [100.3, 16.8],
  ],
  route_valid: true,
  source_url: null,
  stops: [
    {
      sequence: 1,
      station: { station_id: 1, name: 'Bangkok', name_th: null, code: null },
      lon: 100.5,
      lat: 13.7,
      arrival_time: null,
      departure_time: '10:15',
      platform: null,
      arrival_day_offset: 0,
      departure_day_offset: 0,
      distance_km: 0,
    },
    {
      sequence: 2,
      station: {
        station_id: 3,
        name: 'Phitsanulok',
        name_th: null,
        code: null,
      },
      lon: 100.3,
      lat: 16.8,
      arrival_time: '17:55',
      departure_time: null,
      platform: null,
      arrival_day_offset: 0,
      departure_day_offset: 0,
      distance_km: 390.1,
    },
  ],
};

jest.mock('@/lib/hooks', () => ({
  ...jest.requireActual('@/lib/hooks'),
  useTimetable: (trainId: number | null) => ({
    data: trainId === 201 ? plan : null,
    isError: false,
  }),
}));

describe('PlannedTrainSheet', () => {
  afterEach(() => act(() => useRailwayStore.getState().selectTrain(null)));

  it('shows the planned movement of a train that is off the line', () => {
    useRailwayStore.getState().selectTrain(201);
    renderWithIntl(<PlannedTrainSheet />);

    expect(screen.getByText('#201')).toBeTruthy();
    expect(screen.getByText('Not on the line now')).toBeTruthy();
    expect(screen.getByText('Daily')).toBeTruthy();
    expect(screen.getByText('Journey: 7 h 40 min')).toBeTruthy();
    expect(screen.getAllByText('Phitsanulok').length).toBeGreaterThan(0);
    expect(screen.getAllByText('390 km')).toHaveLength(2);
  });

  it('stays closed while nothing is selected', () => {
    const { container } = renderWithIntl(<PlannedTrainSheet />);
    expect(container.innerHTML).toBe('');
  });
});
