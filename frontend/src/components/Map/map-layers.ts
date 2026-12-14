/**
 * The overlay drawn over the base map: network, platforms, the selected
 * route and its stops, stations, train points and street-zoom train labels.
 *
 * MapLibre drops custom sources and layers on every style load, so
 * `addOverlay` is called again each time.
 */

import type { GeoJSONSource, Map as MapLibreMap } from 'maplibre-gl';

import {
  BUILDINGS_LAYER_ID,
  buildingsLayer,
  LABEL_FONT,
  LABEL_FONT_BOLD,
  type MapTheme,
} from './map-style';
import { emptyCollection } from './map-data';
import { TRAINS_3D_MIN_ZOOM } from './trains-layer-3d';

const PILL_IMAGE = 'rt-pill';
export const TRAIN_LABELS_MIN_ZOOM = 14;

/** Layers a click can select something on. */
export const CLICKABLE_LAYERS = [
  'rt-train-points',
  'rt-station-clusters',
  'rt-stations',
] as const;

export const SRC = {
  network: 'rt-network',
  stations: 'rt-stations',
  route: 'rt-selected-route',
  stops: 'rt-stops',
  trains: 'rt-train-points',
  platforms: 'rt-platforms',
  trainLabels: 'rt-train-labels',
} as const;

/** Steps of the animated dash that runs along the selected route. */
export const DASH_SEQUENCE: number[][] = [
  [0, 4, 3],
  [0.5, 4, 2.5],
  [1, 4, 2],
  [1.5, 4, 1.5],
  [2, 4, 1],
  [2.5, 4, 0.5],
  [3, 4, 0],
  [0, 0.5, 3, 3.5],
  [0, 1, 3, 3],
  [0, 1.5, 3, 2.5],
  [0, 2, 3, 2],
  [0, 2.5, 3, 1.5],
  [0, 3, 3, 1],
  [0, 3.5, 3, 0.5],
];

/** Metres per pixel at zoom 20 at Thai latitudes (~14° N, 512 px tiles). */
const METRES_PER_PX_Z20 = 0.0724;

/**
 * Line width that stays legible at country zoom and becomes the real width
 * of the track bed at street zoom, where trains are drawn at real scale:
 * a 2.8 m carriage must not ride on a 17 m wide line.
 */
const trackWidth = (minPx: number, metres: number) =>
  [
    'interpolate',
    ['exponential', 2],
    ['zoom'],
    5,
    minPx * 0.6,
    12,
    minPx,
    15,
    Math.max(minPx, metres / METRES_PER_PX_Z20 / 32),
    20,
    metres / METRES_PER_PX_Z20,
  ] as unknown as number;

export function addOverlay(
  map: MapLibreMap,
  theme: MapTheme,
  buildings: boolean
) {
  const dark = theme !== 'light';
  const textColor = dark ? '#f1f5f9' : '#1f2937';
  const halo = dark ? 'rgba(15,23,42,0.85)' : 'rgba(255,255,255,0.95)';

  map.addSource(SRC.network, { type: 'geojson', data: emptyCollection() });
  map.addSource(SRC.route, { type: 'geojson', data: emptyCollection() });
  map.addSource(SRC.stops, { type: 'geojson', data: emptyCollection() });
  map.addSource(SRC.stations, {
    type: 'geojson',
    data: emptyCollection(),
    cluster: true,
    clusterMaxZoom: 8,
    clusterRadius: 40,
  });
  map.addSource(SRC.trains, { type: 'geojson', data: emptyCollection() });
  map.addSource(SRC.platforms, { type: 'geojson', data: emptyCollection() });
  map.addSource(SRC.trainLabels, {
    type: 'geojson',
    data: emptyCollection(),
  });
  addPillImage(map);

  if (buildings) map.addLayer(buildingsLayer(theme));

  map.addLayer({
    id: 'rt-network-casing',
    type: 'line',
    source: SRC.network,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      'line-color': '#ffffff',
      'line-opacity': 0.65,
      'line-width': trackWidth(5, 7),
    },
  });
  map.addLayer({
    id: 'rt-network-line',
    type: 'line',
    source: SRC.network,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      'line-color': ['get', 'color'],
      'line-opacity': 0.85,
      'line-width': trackWidth(3, 4.5),
    },
  });

  // Platforms on both sides of the track; low, like most SRT platforms.
  map.addLayer({
    id: 'rt-platforms',
    type: 'fill-extrusion',
    source: SRC.platforms,
    minzoom: 14,
    paint: {
      'fill-extrusion-color': dark ? '#64748b' : '#d4d0c8',
      'fill-extrusion-height': 0.9,
      'fill-extrusion-opacity': [
        'interpolate',
        ['linear'],
        ['zoom'],
        14,
        0,
        14.6,
        0.95,
      ],
    },
  });

  map.addLayer({
    id: 'rt-route-casing',
    type: 'line',
    source: SRC.route,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      'line-color': '#ffffff',
      'line-opacity': 0.9,
      'line-width': trackWidth(10, 9),
    },
  });
  map.addLayer({
    id: 'rt-route-line',
    type: 'line',
    source: SRC.route,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': ['get', 'color'], 'line-width': trackWidth(7, 6) },
  });
  map.addLayer({
    id: 'rt-route-wave',
    type: 'line',
    source: SRC.route,
    paint: {
      'line-color': 'rgba(255,255,255,0.85)',
      'line-width': trackWidth(3.5, 2),
      'line-dasharray': DASH_SEQUENCE[0],
    },
  });

  map.addLayer({
    id: 'rt-stops',
    type: 'circle',
    source: SRC.stops,
    paint: {
      'circle-radius': ['match', ['get', 'state'], 'next', 9, 6],
      'circle-color': [
        'match',
        ['get', 'state'],
        'passed',
        '#9CA3AF',
        'next',
        '#22C55E',
        '#86EFAC',
      ],
      'circle-opacity': ['match', ['get', 'state'], 'passed', 0.55, 0.9],
      'circle-stroke-width': 2,
      'circle-stroke-color': [
        'match',
        ['get', 'state'],
        'passed',
        '#6B7280',
        'next',
        '#15803D',
        '#16A34A',
      ],
      'circle-pitch-alignment': 'map',
    },
  });
  map.addLayer({
    id: 'rt-stops-label',
    type: 'symbol',
    source: SRC.stops,
    filter: ['!=', ['get', 'state'], 'passed'],
    layout: {
      'text-field': [
        'format',
        ['get', 'name'],
        { 'font-scale': 0.85 },
        '\n',
        {},
        ['get', 'label'],
        {},
      ],
      'text-font': LABEL_FONT,
      'text-size': ['match', ['get', 'state'], 'next', 14, 12],
      'text-offset': [0, 1.4],
      'text-anchor': 'top',
      'text-optional': true,
    },
    paint: {
      'text-color': ['case', ['get', 'late'], '#DC2626', textColor],
      'text-halo-color': halo,
      'text-halo-width': 1.6,
    },
  });

  map.addLayer({
    id: 'rt-station-clusters',
    type: 'circle',
    source: SRC.stations,
    filter: ['has', 'point_count'],
    paint: {
      'circle-color': dark ? '#334155' : '#ffffff',
      'circle-stroke-color': dark ? '#e2e8f0' : '#1a1a1a',
      'circle-stroke-width': 1.5,
      'circle-radius': ['step', ['get', 'point_count'], 11, 10, 14, 50, 18],
    },
  });
  map.addLayer({
    id: 'rt-station-cluster-count',
    type: 'symbol',
    source: SRC.stations,
    filter: ['has', 'point_count'],
    layout: {
      'text-field': ['get', 'point_count_abbreviated'],
      'text-font': LABEL_FONT_BOLD,
      'text-size': 11,
      'text-allow-overlap': true,
    },
    paint: { 'text-color': textColor },
  });
  map.addLayer({
    id: 'rt-stations',
    type: 'circle',
    source: SRC.stations,
    filter: ['!', ['has', 'point_count']],
    paint: {
      'circle-radius': [
        'interpolate',
        ['linear'],
        ['zoom'],
        8,
        ['case', ['get', 'major'], 6, 4],
        15,
        ['case', ['get', 'major'], 10, 8],
      ],
      'circle-color': '#ffffff',
      'circle-stroke-color': [
        'case',
        ['boolean', ['feature-state', 'selected'], false],
        '#2563EB',
        '#1a1a1a',
      ],
      'circle-stroke-width': [
        'case',
        ['boolean', ['feature-state', 'selected'], false],
        3.5,
        ['case', ['get', 'major'], 2.5, 1.8],
      ],
      'circle-pitch-alignment': 'map',
    },
  });
  map.addLayer({
    id: 'rt-station-labels',
    type: 'symbol',
    source: SRC.stations,
    filter: ['!', ['has', 'point_count']],
    minzoom: 10,
    layout: {
      'text-field': ['get', 'name'],
      'text-font': LABEL_FONT,
      'text-size': ['interpolate', ['linear'], ['zoom'], 10, 11, 15, 14],
      'text-offset': [0, 1.1],
      'text-anchor': 'top',
      'text-optional': true,
    },
    paint: {
      'text-color': textColor,
      'text-halo-color': halo,
      'text-halo-width': 1.5,
    },
  });

  map.addLayer({
    id: 'rt-train-points',
    type: 'circle',
    source: SRC.trains,
    maxzoom: TRAINS_3D_MIN_ZOOM + 0.5,
    paint: {
      'circle-radius': [
        'interpolate',
        ['linear'],
        ['zoom'],
        5,
        ['case', ['get', 'selected'], 7, 5],
        12,
        ['case', ['get', 'selected'], 10, 8],
      ],
      'circle-color': ['get', 'color'],
      'circle-stroke-color': ['get', 'delayColor'],
      'circle-stroke-width': ['case', ['get', 'selected'], 3.5, 2.5],
    },
  });
  map.addLayer({
    id: 'rt-train-numbers',
    type: 'symbol',
    source: SRC.trains,
    minzoom: 8,
    maxzoom: TRAINS_3D_MIN_ZOOM + 0.5,
    layout: {
      'text-field': ['get', 'number'],
      'text-font': LABEL_FONT_BOLD,
      'text-size': 11,
      'text-offset': [0, -1.5],
      'text-optional': true,
    },
    paint: {
      'text-color': textColor,
      'text-halo-color': halo,
      'text-halo-width': 1.5,
    },
  });

  // "133  4 min → Ayutthaya" over every train at street zoom.
  map.addLayer({
    id: 'rt-train-labels',
    type: 'symbol',
    source: SRC.trainLabels,
    minzoom: TRAIN_LABELS_MIN_ZOOM,
    layout: {
      'text-field': ['get', 'label'],
      'text-font': LABEL_FONT_BOLD,
      'text-size': 12,
      'text-max-width': 40,
      'text-anchor': 'bottom',
      'text-offset': [0, -1.6],
      'icon-image': PILL_IMAGE,
      'icon-text-fit': 'both',
      'icon-text-fit-padding': [3, 8, 3, 8],
      'text-optional': false,
    },
    paint: {
      'text-color': '#ffffff',
      'icon-opacity': 0.92,
    },
  });
}

/** A stretchable dark pill behind train labels (9-slice, 2x pixel ratio). */
function addPillImage(map: MapLibreMap) {
  if (map.hasImage(PILL_IMAGE)) return;
  const w = 64;
  const h = 40;
  const r = 20;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.fillStyle = 'rgba(15, 23, 42, 0.9)';
  ctx.beginPath();
  ctx.roundRect(0, 0, w, h, r);
  ctx.fill();
  map.addImage(PILL_IMAGE, ctx.getImageData(0, 0, w, h), {
    pixelRatio: 2,
    stretchX: [[r, w - r]],
    stretchY: [[r - 2, r + 2]],
    content: [r / 2, 6, w - r / 2, h - 6],
  });
}

export function setSourceData(
  map: MapLibreMap,
  id: string,
  data: GeoJSON.GeoJSON
) {
  (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
}

/** Adds or removes the 3D buildings under the network. */
export function setBuildings(
  map: MapLibreMap,
  theme: MapTheme,
  visible: boolean
): void {
  const present = Boolean(map.getLayer(BUILDINGS_LAYER_ID));
  if (visible && !present) {
    map.addLayer(buildingsLayer(theme), 'rt-network-casing');
  } else if (!visible && present) {
    map.removeLayer(BUILDINGS_LAYER_ID);
  }
}
