/** The map's starting view and the camera remembered between visits. */

import type { Map as MapLibreMap } from 'maplibre-gl';

import type { MapViewSettings } from '@/lib/stores/railway-store';

export const THAILAND_CENTER: [number, number] = [100.9925, 15.87];
export const INITIAL_ZOOM = 5.5;
export const PITCH_3D = 55;
/** Close enough to tell carriages apart. */
export const TRAIN_FOCUS_ZOOM = 17.5;

const VIEW_STORAGE_KEY = 'rt-map-view';

export interface SavedCamera {
  center: [number, number];
  zoom: number;
  pitch: number;
  bearing: number;
}

/** The camera of the last visit, or the whole of Thailand. */
export function loadCamera(mode: MapViewSettings['mode']): SavedCamera {
  const fallback: SavedCamera = {
    center: THAILAND_CENTER,
    zoom: INITIAL_ZOOM,
    pitch: 0,
    bearing: 0,
  };
  try {
    const v = JSON.parse(localStorage.getItem(VIEW_STORAGE_KEY) ?? 'null');
    if (
      !v ||
      !isFinite(v.lat) ||
      !isFinite(v.lng) ||
      !(v.zoom >= 1 && v.zoom <= 20)
    ) {
      return fallback;
    }
    const flat = mode === '2d';
    return {
      center: [v.lng, v.lat],
      // The Leaflet map stored zoom on a 256 px grid; MapLibre uses 512 px.
      zoom: v.engine === 'maplibre' ? v.zoom : Math.max(1, v.zoom - 1),
      pitch: flat ? 0 : Number(v.pitch) || 0,
      bearing: flat ? 0 : Number(v.bearing) || 0,
    };
  } catch {
    return fallback;
  }
}

export function saveCamera(map: MapLibreMap): void {
  const c = map.getCenter();
  try {
    localStorage.setItem(
      VIEW_STORAGE_KEY,
      JSON.stringify({
        engine: 'maplibre',
        lat: c.lat,
        lng: c.lng,
        zoom: map.getZoom(),
        pitch: map.getPitch(),
        bearing: map.getBearing(),
      })
    );
  } catch {
    /* private mode: the camera lasts for this visit only */
  }
}
