/**
 * API client for the RailTwin gateway.
 *
 * The gateway is the only surface the frontend talks to; everything that
 * isn't a trajectory / stop-sequence stream goes through its catch-all proxy
 * to the simulation service.
 */

import axios, { AxiosInstance, AxiosError } from 'axios';
import type {
  MapSnapshot,
  StationSchedule,
  TrainRoute,
  TrainStopSequence,
  Trajectory,
} from '@/types';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8002';

const createApiClient = (): AxiosInstance => {
  const client = axios.create({
    baseURL: `${API_BASE_URL}/api/v1`,
    timeout: 10_000,
    headers: { 'Content-Type': 'application/json' },
  });

  client.interceptors.response.use(
    (response) => response,
    (error: AxiosError) => {
      console.error('API Error:', error.message);
      return Promise.reject(error);
    }
  );

  return client;
};

const api = createApiClient();

export const scheduleApi = {
  getStationSchedule: async (
    stationId: number,
    dayOfWeek?: number
  ): Promise<StationSchedule> => {
    const response = await api.get<StationSchedule>(
      `/schedules/station/${stationId}`,
      { params: { day_of_week: dayOfWeek } }
    );
    return response.data;
  },
};

export const mapApi = {
  /** Fetch the full stations + network-edges snapshot in one request. */
  getTopology: async (): Promise<MapSnapshot> => {
    const response = await api.get<MapSnapshot>('/map/topology');
    return response.data;
  },
};

export const gatewayApi = {
  getTrajectories: async (bbox?: string): Promise<Trajectory[]> => {
    const response = await api.get<Trajectory[]>('/trains/trajectories', {
      params: bbox ? { bbox } : undefined,
    });
    return response.data;
  },
  /** The whole route of an active train; trajectories carry a stretch of it. */
  getTrainRoute: async (trainId: number): Promise<TrainRoute> => {
    const response = await api.get<TrainRoute>(`/trains/${trainId}/route`);
    return response.data;
  },
  getStopSequence: async (trainId: number): Promise<TrainStopSequence> => {
    const response = await api.get<TrainStopSequence>(
      `/trains/${trainId}/stopsequence`
    );
    return response.data;
  },
};

export default api;
