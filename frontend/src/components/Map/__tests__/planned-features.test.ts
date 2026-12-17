import { plannedRouteFeatures, plannedStopFeatures } from '../map-data';
import type { TimetableDetail } from '@/types';

const plan = {
  train_id: 201,
  train_number: '201',
  train_type: 'ordinary',
  stop_count: 2,
  arrival_day_offset: 0,
  running_now: false,
  route_valid: true,
  route_coords: [
    [100.5, 13.7],
    [100.6, 14.8],
  ],
  next_departures: [],
  stops: [
    {
      sequence: 1,
      station: { station_id: 1, name: 'Bangkok' },
      lon: 100.5,
      lat: 13.7,
      departure_time: '09:25',
      arrival_day_offset: 0,
      departure_day_offset: 0,
    },
    {
      sequence: 2,
      station: { station_id: null, name: 'Unknown halt' },
      lon: null,
      lat: null,
      arrival_time: '10:00',
      arrival_day_offset: 0,
      departure_day_offset: 0,
    },
  ],
} as unknown as TimetableDetail;

describe('planned map features', () => {
  it('draws the timetable track of a train off the line', () => {
    const route = plannedRouteFeatures(plan);
    expect(route.features).toHaveLength(1);
    expect(route.features[0].geometry.coordinates).toEqual(plan.route_coords);
    expect(plannedRouteFeatures(null).features).toHaveLength(0);
  });

  it('marks only stops with a position, labelled with their time', () => {
    const stops = plannedStopFeatures(plan);
    expect(stops.features).toHaveLength(1);
    expect(stops.features[0].properties).toMatchObject({
      name: 'Bangkok',
      label: '09:25',
      state: 'pending',
    });
  });
});
