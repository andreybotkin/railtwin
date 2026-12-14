/**
 * Zustand store for the live railway scene.
 *
 * Holds the map topology snapshot with its station index, the current trajectory dictionary (keyed
 * by train id), the selected train, and the viewport bbox. Everything the
 * map layers and info sheet need, so they can subscribe to narrow
 * slices of state rather than ping-ponging props.
 */

import { create } from 'zustand';

import {
  buildStationIndex,
  EMPTY_STATION_INDEX,
  type StationIndex,
} from '@/lib/station-index';
import type { MapSnapshot, Trajectory } from '@/types';

/**
 * One-shot request to the map to fly to a location. `RailMap` consumes the
 * target and immediately sets it back to `null`, so the same coords can be
 * re-sent later. `nonce` lets repeated fly-tos to the same coords trigger a
 * subscription update.
 */
export interface FlyToTarget {
  lon: number;
  lat: number;
  zoom?: number;
  nonce: number;
}

export type MapMode = '3d' | '2d';

export interface MapViewSettings {
  mode: MapMode;
  /** Extruded OpenStreetMap buildings at street zoom. */
  buildings: boolean;
}

const VIEW_SETTINGS_KEY = 'rt-map-settings';
const DEFAULT_VIEW_SETTINGS: MapViewSettings = { mode: '3d', buildings: true };

function loadViewSettings(): MapViewSettings {
  if (typeof window === 'undefined') return DEFAULT_VIEW_SETTINGS;
  try {
    const raw = JSON.parse(localStorage.getItem(VIEW_SETTINGS_KEY) ?? '{}');
    return {
      mode: raw.mode === '2d' ? '2d' : '3d',
      buildings: raw.buildings !== false,
    };
  } catch {
    return DEFAULT_VIEW_SETTINGS;
  }
}

function saveViewSettings(settings: MapViewSettings): void {
  try {
    localStorage.setItem(VIEW_SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    /* private mode: the choice lasts for this visit only */
  }
}

interface RailwayState {
  topology: MapSnapshot | null;
  /** The topology's stations by id and code; follows `topology`. */
  stations: StationIndex;
  trajectories: Map<number, Trajectory>;
  selectedTrainId: number | null;
  selectedStationId: number | null;
  viewportBbox: string | null;
  wsConnected: boolean;
  flyTo: FlyToTarget | null;
  viewSettings: MapViewSettings;

  setTopology: (snapshot: MapSnapshot | null) => void;
  /** Takes ownership of `next`: the caller must not mutate it afterwards. */
  setTrajectories: (next: Map<number, Trajectory>) => void;
  upsertTrajectory: (trajectory: Trajectory) => void;
  removeTrajectory: (trainId: number) => void;
  selectTrain: (trainId: number | null) => void;
  selectStation: (stationId: number | null) => void;
  setViewportBbox: (bbox: string | null) => void;
  setWsConnected: (connected: boolean) => void;
  requestFlyTo: (target: Omit<FlyToTarget, 'nonce'> | null) => void;
  updateViewSettings: (patch: Partial<MapViewSettings>) => void;
}

export const useRailwayStore = create<RailwayState>((set) => ({
  topology: null,
  stations: EMPTY_STATION_INDEX,
  trajectories: new Map(),
  selectedTrainId: null,
  selectedStationId: null,
  viewportBbox: null,
  wsConnected: false,
  flyTo: null,
  viewSettings: loadViewSettings(),

  setTopology: (snapshot) =>
    set((state) =>
      snapshot === state.topology
        ? state
        : {
            topology: snapshot,
            stations: snapshot
              ? buildStationIndex(snapshot.stations)
              : EMPTY_STATION_INDEX,
          }
    ),
  setTrajectories: (next) => set({ trajectories: next }),
  upsertTrajectory: (trajectory) =>
    set((state) => {
      const next = new Map(state.trajectories);
      next.set(trajectory.train_id, trajectory);
      return { trajectories: next };
    }),
  removeTrajectory: (trainId) =>
    set((state) => {
      if (!state.trajectories.has(trainId)) return state;
      const next = new Map(state.trajectories);
      next.delete(trainId);
      return { trajectories: next };
    }),
  selectTrain: (trainId) =>
    set({ selectedTrainId: trainId, selectedStationId: null }),
  selectStation: (stationId) =>
    set({ selectedStationId: stationId, selectedTrainId: null }),
  setViewportBbox: (bbox) => set({ viewportBbox: bbox }),
  setWsConnected: (connected) => set({ wsConnected: connected }),
  requestFlyTo: (target) =>
    set((state) =>
      target === null
        ? { flyTo: null }
        : {
            flyTo: {
              lon: target.lon,
              lat: target.lat,
              zoom: target.zoom,
              nonce: (state.flyTo?.nonce ?? 0) + 1,
            },
          }
    ),
  updateViewSettings: (patch) =>
    set((state) => {
      const viewSettings = { ...state.viewSettings, ...patch };
      saveViewSettings(viewSettings);
      return { viewSettings };
    }),
}));
