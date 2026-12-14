/**
 * Root map of the RailTwin UI: MapLibre GL with real-scale 3D trains.
 *
 *  - Vector base map (OpenFreeMap) or satellite imagery, by theme; optional
 *    3D buildings; 3D (pitched, rotatable) or flat 2D view.
 *  - Network, stations (clustered at country zoom), the selected train's
 *    route with its stops.
 *  - Trains: points at country zoom; from street zoom every locomotive and
 *    carriage at its real size, bending along the rail (three.js layer).
 *  - Reports the viewport bbox to the store for server-side trajectory
 *    filtering and remembers the camera between visits.
 */

'use client';

import 'maplibre-gl/dist/maplibre-gl.css';
import './maplibre-worker';

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  Map as MapLibreMap,
  Marker,
  ScaleControl,
  type GeoJSONSource,
  type MapGeoJSONFeature,
  type MapMouseEvent,
} from 'maplibre-gl';
import { Box, Building2, Square } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';

import type { Trajectory } from '@/types';
import {
  useMapTopology,
  useTheme,
  useTrainRoute,
  useTrajectoryStream,
} from '@/lib/hooks';
import {
  useRailwayStore,
  type MapViewSettings,
} from '@/lib/stores/railway-store';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';
import {
  platformFeatures,
  TrackIndex,
  type PlatformStation,
} from '@/lib/platforms';
import type { LonLat } from '@/lib/route-line';
import { getTrainTypeColor } from '@/lib/utils';

import {
  baseStyle,
  BUILDINGS_LAYER_ID,
  buildingsLayer,
  LABEL_FONT,
  LABEL_FONT_BOLD,
  type MapTheme,
} from './map-style';
import {
  delayColor,
  emptyCollection,
  MAJOR_STATIONS,
  networkFeatures,
  nextStopText,
  trainLabelFeatures,
  type LabelText,
  selectedRouteFeatures,
  stationFeatures,
  stopFeatures,
  trainPointFeatures,
} from './map-data';
import { TrainsLayer3D, TRAINS_3D_MIN_ZOOM } from './trains-layer-3d';

const THAILAND_CENTER: [number, number] = [100.9925, 15.87];
const INITIAL_ZOOM = 5.5;
const PITCH_3D = 55;
/** Close enough to tell carriages apart. */
const TRAIN_FOCUS_ZOOM = 17.5;

interface RailMapProps {
  onLocateReady?: (locateFn: (() => void) | null) => void;
}

// ─── Camera persistence ──────────────────────────────────────────────────────

const VIEW_STORAGE_KEY = 'rt-map-view';

interface SavedCamera {
  center: [number, number];
  zoom: number;
  pitch: number;
  bearing: number;
}

function loadCamera(mode: MapViewSettings['mode']): SavedCamera {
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

function saveCamera(map: MapLibreMap): void {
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
    /* ignore */
  }
}

// ─── Overlay layers ──────────────────────────────────────────────────────────

const SRC = {
  network: 'rt-network',
  stations: 'rt-stations',
  route: 'rt-selected-route',
  stops: 'rt-stops',
  trains: 'rt-train-points',
  platforms: 'rt-platforms',
  trainLabels: 'rt-train-labels',
} as const;

const DASH_SEQUENCE: number[][] = [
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

function addOverlay(map: MapLibreMap, theme: MapTheme, buildings: boolean) {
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

const PILL_IMAGE = 'rt-pill';
const TRAIN_LABELS_MIN_ZOOM = 14;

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

/** The label strings of the current locale. */
function labelText(t: (key: string) => string): LabelText {
  return { minutes: t('minutesShort'), arriving: t('arriving') };
}

function setSourceData(map: MapLibreMap, id: string, data: GeoJSON.GeoJSON) {
  (map.getSource(id) as GeoJSONSource | undefined)?.setData(data);
}

// ─── Train picking ───────────────────────────────────────────────────────────

const PICK_RADIUS_PX = 14;

function distanceToSegment(
  p: { x: number; y: number },
  a: { x: number; y: number },
  b: { x: number; y: number }
): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len2 = dx * dx + dy * dy;
  const t =
    len2 > 0
      ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2))
      : 0;
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}

/** The 3D train whose body is under (or nearest to) a screen point. */
function pickTrain3D(
  map: MapLibreMap,
  layer: TrainsLayer3D,
  point: { x: number; y: number }
): number | null {
  let best: number | null = null;
  let bestDistance = PICK_RADIUS_PX;
  for (const [trainId, poses] of layer.poses) {
    for (const pose of poses) {
      const half = pose.lengthM / 2;
      const b = (pose.bearing * Math.PI) / 180;
      const dLat = (Math.cos(b) * half) / 111_320;
      const dLon =
        (Math.sin(b) * half) / (111_320 * Math.cos((pose.lat * Math.PI) / 180));
      const front = map.project([pose.lon + dLon, pose.lat + dLat]);
      const rear = map.project([pose.lon - dLon, pose.lat - dLat]);
      const d = distanceToSegment(point, front, rear);
      if (d < bestDistance) {
        bestDistance = d;
        best = trainId;
      }
    }
  }
  return best;
}

// ─── Selected train label ────────────────────────────────────────────────────

function labelHtml(
  trajectory: Trajectory,
  nowMs: number,
  locale: string,
  text: LabelText
): string {
  const { meta } = trajectory;
  const color = getTrainTypeColor(meta.train_type);
  const delay =
    meta.delay_minutes > 0
      ? `<span class="rt-label-delay" style="background:${delayColor(meta.delay_minutes)}">+${meta.delay_minutes}</span>`
      : '';
  const next = nextStopText(trajectory, nowMs, locale, text);
  const route = next
    ? `<span class="rt-label-next">${escapeHtml(next)}</span>`
    : '';
  return `<span class="rt-label-number" style="background:${color}">${escapeHtml(meta.train_number)}</span>${delay}${route}`;
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

// ─── Component ───────────────────────────────────────────────────────────────

export default function RailMap({ onLocateReady }: RailMapProps) {
  const t = useTranslations('map');
  const locale = useLocale();
  const { theme } = useTheme();
  const { data: topology } = useMapTopology();
  useTrajectoryStream();

  const setTopology = useRailwayStore((s) => s.setTopology);
  const setViewportBbox = useRailwayStore((s) => s.setViewportBbox);
  const selectTrain = useRailwayStore((s) => s.selectTrain);
  const selectStation = useRailwayStore((s) => s.selectStation);
  // Only the selected train re-renders the map; the whole set changes on every
  // publication and goes to the layers through store subscriptions instead.
  const selectedTrajectory = useRailwayStore((s) =>
    s.selectedTrainId === null
      ? null
      : (s.trajectories.get(s.selectedTrainId) ?? null)
  );
  const selectedTrainId = useRailwayStore((s) => s.selectedTrainId);
  const selectedStationId = useRailwayStore((s) => s.selectedStationId);
  const flyTo = useRailwayStore((s) => s.flyTo);
  const requestFlyTo = useRailwayStore((s) => s.requestFlyTo);
  const viewSettings = useRailwayStore((s) => s.viewSettings);
  const updateViewSettings = useRailwayStore((s) => s.updateViewSettings);

  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const trainsLayerRef = useRef<TrainsLayer3D | null>(null);
  const labelRef = useRef<Marker | null>(null);
  const [styleRevision, setStyleRevision] = useState(0);
  const [zoom, setZoom] = useState(INITIAL_ZOOM);

  // Latest values for map event handlers and the animation loop.
  const live = useRef({
    selectedTrainId,
    selectedStationId,
    theme: theme as MapTheme,
    viewSettings,
    locale,
    t,
  });
  // Layout effects run before the effects below, so handlers see this render.
  useLayoutEffect(() => {
    live.current = {
      selectedTrainId,
      selectedStationId,
      theme: theme as MapTheme,
      viewSettings,
      locale,
      t,
    };
  });

  useEffect(() => {
    setTopology(topology ?? null);
  }, [topology, setTopology]);

  // ── Create the map once ────────────────────────────────────────────────────
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const { theme: initialTheme, viewSettings: settings } = live.current;
    const camera = loadCamera(settings.mode);
    const map = new MapLibreMap({
      container,
      style: baseStyle(initialTheme),
      center: camera.center,
      zoom: camera.zoom,
      pitch: settings.mode === '3d' ? camera.pitch : 0,
      bearing: camera.bearing,
      maxPitch: 75,
      attributionControl: { compact: true },
      canvasContextAttributes: { antialias: true },
    });
    mapRef.current = map;
    if (process.env.NODE_ENV !== 'production') {
      // Handle for debugging and browser tests in development builds.
      (window as unknown as { __rtMap?: MapLibreMap }).__rtMap = map;
    }
    map.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-right');

    const trainsLayer = new TrainsLayer3D({
      colorFor: (trajectory) => getTrainTypeColor(trajectory.meta.train_type),
    });
    trainsLayerRef.current = trainsLayer;

    // Every style (re)load drops custom sources and layers: add them again.
    map.on('style.load', () => {
      const { theme: current, viewSettings: view } = live.current;
      addOverlay(map, current, view.buildings);
      map.addLayer(trainsLayer);
      setStyleRevision((r) => r + 1);
    });

    const publishViewport = () => {
      const b = map.getBounds();
      setViewportBbox(
        [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]
          .map((n) => n.toFixed(4))
          .join(',')
      );
      saveCamera(map);
      setZoom(map.getZoom());
    };
    map.on('moveend', publishViewport);
    map.once('load', publishViewport);

    map.on('click', (event: MapMouseEvent) => {
      const features: MapGeoJSONFeature[] = map.queryRenderedFeatures(
        event.point,
        {
          layers: [
            'rt-train-points',
            'rt-station-clusters',
            'rt-stations',
          ].filter((id) => map.getLayer(id)),
        }
      );
      const current = live.current.selectedTrainId;
      const trainId =
        pickTrain3D(map, trainsLayer, event.point) ??
        (features.find((f) => f.layer.id === 'rt-train-points')?.properties
          .id as number | undefined) ??
        null;
      if (trainId !== null) {
        selectTrain(trainId === current ? null : trainId);
        return;
      }
      const cluster = features.find(
        (f) => f.layer.id === 'rt-station-clusters'
      );
      if (cluster) {
        const source = map.getSource(SRC.stations) as GeoJSONSource;
        void source
          .getClusterExpansionZoom(cluster.properties.cluster_id)
          .then((z) => {
            map.easeTo({
              center: (cluster.geometry as GeoJSON.Point).coordinates as [
                number,
                number,
              ],
              zoom: z,
            });
          });
        return;
      }
      const station = features.find((f) => f.layer.id === 'rt-stations');
      if (station) selectStation(station.properties.id as number);
    });

    for (const layerId of [
      'rt-train-points',
      'rt-station-clusters',
      'rt-stations',
    ]) {
      map.on(
        'mouseenter',
        layerId,
        () => (map.getCanvas().style.cursor = 'pointer')
      );
      map.on('mouseleave', layerId, () => (map.getCanvas().style.cursor = ''));
    }

    return () => {
      labelRef.current?.remove();
      labelRef.current = null;
      map.remove();
      mapRef.current = null;
      trainsLayerRef.current = null;
    };
  }, [selectStation, selectTrain, setViewportBbox]);

  // ── Theme → base style ─────────────────────────────────────────────────────
  const appliedTheme = useRef(theme);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || appliedTheme.current === theme) return;
    appliedTheme.current = theme;
    map.setStyle(baseStyle(theme as MapTheme), { diff: false });
  }, [theme]);

  // ── 3D / 2D ────────────────────────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (viewSettings.mode === '3d') {
      map.dragRotate.enable();
      map.touchZoomRotate.enableRotation();
      map.touchPitch.enable();
      map.keyboard.enableRotation();
      if (map.getPitch() < 5) map.easeTo({ pitch: PITCH_3D, duration: 700 });
    } else {
      map.dragRotate.disable();
      map.touchZoomRotate.disableRotation();
      map.touchPitch.disable();
      map.keyboard.disableRotation();
      map.easeTo({ pitch: 0, bearing: 0, duration: 700 });
    }
  }, [viewSettings.mode]);

  // ── 3D buildings ───────────────────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleRevision === 0) return;
    const present = Boolean(map.getLayer(BUILDINGS_LAYER_ID));
    if (viewSettings.buildings && !present) {
      map.addLayer(buildingsLayer(theme as MapTheme), 'rt-network-casing');
    } else if (!viewSettings.buildings && present) {
      map.removeLayer(BUILDINGS_LAYER_ID);
    }
  }, [viewSettings.buildings, styleRevision, theme]);

  // Platforms depend on the topology only: snap every station once.
  const platforms = useMemo(() => {
    if (!topology) return emptyCollection();
    const index = new TrackIndex(
      topology.network_edges.features.map(
        (edge) => edge.geometry.coordinates as unknown as LonLat[]
      )
    );
    const stations: PlatformStation[] = topology.stations.map((station) => ({
      id: station.id,
      major: MAJOR_STATIONS.has(station.code),
      coordinates: station.location.coordinates as unknown as LonLat,
    }));
    return platformFeatures(stations, index);
  }, [topology]);

  // ── Static data → sources ──────────────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleRevision === 0) return;
    setSourceData(map, SRC.network, networkFeatures(topology?.network_edges));
    setSourceData(map, SRC.platforms, platforms);
    setSourceData(
      map,
      SRC.stations,
      stationFeatures(topology?.stations ?? [], locale)
    );
  }, [topology, platforms, locale, styleRevision]);

  // Selected station highlight.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleRevision === 0 || selectedStationId === null) return;
    const target = { source: SRC.stations, id: selectedStationId };
    map.setFeatureState(target, { selected: true });
    return () => {
      if (map.getSource(SRC.stations))
        map.setFeatureState(target, { selected: false });
    };
  }, [selectedStationId, styleRevision]);

  // ── Trains and the selected route ──────────────────────────────────────────
  const { data: selectedRoute } = useTrainRoute(selectedTrainId);

  useEffect(() => {
    const feed = (trajectories: Map<number, Trajectory>) =>
      trainsLayerRef.current?.setTrajectories(
        Array.from(trajectories.values())
      );
    feed(useRailwayStore.getState().trajectories);
    return useRailwayStore.subscribe((state, previous) => {
      if (state.trajectories !== previous.trajectories)
        feed(state.trajectories);
    });
  }, [styleRevision]);

  useEffect(() => {
    trainsLayerRef.current?.setSelected(selectedTrainId);
  }, [selectedTrainId, styleRevision]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleRevision === 0) return;
    setSourceData(
      map,
      SRC.route,
      selectedRouteFeatures(selectedTrajectory, selectedRoute ?? null)
    );
    setSourceData(map, SRC.stops, stopFeatures(selectedTrajectory, Date.now()));
  }, [selectedTrajectory, selectedRoute, styleRevision]);

  // ── Animation: train points, the selected train's label, route wave ────────
  useEffect(() => {
    let raf = 0;
    let lastPoints = 0;
    let lastDash = 0;
    let lastLabel = 0;
    let lastTrainLabels = 0;
    let trainLabelsShown = false;
    let dashStep = 0;

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const map = mapRef.current;
      if (!map || !map.isStyleLoaded()) return;
      const state = live.current;
      const { trajectories } = useRailwayStore.getState();
      const wallClock = Date.now();

      // Points only matter below the 3D zoom; 4 updates/s is smooth enough.
      if (map.getZoom() < TRAINS_3D_MIN_ZOOM + 0.5 && now - lastPoints > 250) {
        lastPoints = now;
        setSourceData(
          map,
          SRC.trains,
          trainPointFeatures(
            trajectories.values(),
            wallClock,
            state.selectedTrainId
          )
        );
      }

      // Labels over every train at street zoom, anchored at the locomotive.
      if (map.getZoom() >= TRAIN_LABELS_MIN_ZOOM) {
        if (now - lastTrainLabels > 150) {
          lastTrainLabels = now;
          trainLabelsShown = true;
          const heads = new Map<number, { lon: number; lat: number }>();
          for (const [id, poses] of trainsLayerRef.current?.poses ?? []) {
            if (poses[0]) heads.set(id, poses[0]);
          }
          setSourceData(
            map,
            SRC.trainLabels,
            trainLabelFeatures(
              trajectories.values(),
              heads,
              wallClock,
              state.selectedTrainId,
              state.locale,
              labelText(state.t)
            )
          );
        }
      } else if (trainLabelsShown) {
        trainLabelsShown = false;
        setSourceData(map, SRC.trainLabels, emptyCollection());
      }

      if (state.selectedTrainId !== null && now - lastDash > 70) {
        lastDash = now;
        dashStep = (dashStep + 1) % DASH_SEQUENCE.length;
        if (map.getLayer('rt-route-wave')) {
          map.setPaintProperty(
            'rt-route-wave',
            'line-dasharray',
            DASH_SEQUENCE[dashStep]
          );
        }
      }

      const trajectory =
        state.selectedTrainId === null
          ? undefined
          : trajectories.get(state.selectedTrainId);
      if (!trajectory) {
        labelRef.current?.remove();
        labelRef.current = null;
        return;
      }
      const head = trainsLayerRef.current?.poses.get(trajectory.train_id)?.[0];
      const frame = head ? null : getTrajectoryFrameAt(wallClock, trajectory);
      const position: [number, number] | null = head
        ? [head.lon, head.lat]
        : frame
          ? [frame.lon, frame.lat]
          : null;
      if (!position) return;
      if (!labelRef.current) {
        const element = document.createElement('div');
        element.className = 'rt-train-label';
        labelRef.current = new Marker({
          element,
          anchor: 'bottom',
          offset: [0, -14],
        })
          .setLngLat(position)
          .addTo(map);
        lastLabel = 0;
      } else {
        labelRef.current.setLngLat(position);
      }
      if (now - lastLabel > 1000) {
        lastLabel = now;
        labelRef.current.getElement().innerHTML = labelHtml(
          trajectory,
          wallClock,
          state.locale,
          labelText(state.t)
        );
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, []);

  // ── Fly-to requests and locate-me ──────────────────────────────────────────
  useEffect(() => {
    const map = mapRef.current;
    if (!flyTo || !map) return;
    map.flyTo({
      center: [flyTo.lon, flyTo.lat],
      zoom: flyTo.zoom ?? Math.max(map.getZoom(), 11),
      duration: 900,
    });
    requestFlyTo(null);
    // styleRevision: a request made before the map existed is served once it does.
  }, [flyTo, requestFlyTo, styleRevision]);

  const locating = useRef(false);
  const locate = useCallback(() => {
    const map = mapRef.current;
    if (!map || !navigator.geolocation || locating.current) return;
    locating.current = true;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        locating.current = false;
        map.flyTo({
          center: [pos.coords.longitude, pos.coords.latitude],
          zoom: Math.max(map.getZoom(), 14),
          duration: 800,
        });
      },
      () => {
        locating.current = false;
      },
      { enableHighAccuracy: true, timeout: 10_000 }
    );
  }, []);

  // The parent passes a fresh callback every render; announce `locate` once.
  const onLocateReadyRef = useRef(onLocateReady);
  useLayoutEffect(() => {
    onLocateReadyRef.current = onLocateReady;
  });
  useEffect(() => {
    onLocateReadyRef.current?.(locate);
    return () => onLocateReadyRef.current?.(null);
  }, [locate]);

  const showZoomHint = zoom < TRAINS_3D_MIN_ZOOM && selectedTrainId !== null;

  return (
    <div className="relative h-full w-full">
      <div ref={containerRef} className="h-full w-full" />

      <div
        className="rt-map-controls"
        role="group"
        aria-label={t('viewModeLabel')}
      >
        <div className="rt-segmented">
          {(['3d', '2d'] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              aria-pressed={viewSettings.mode === mode}
              onClick={() => updateViewSettings({ mode })}
              title={t(mode === '3d' ? 'view3d' : 'view2d')}
            >
              {mode === '3d' ? (
                <Box className="h-3.5 w-3.5" />
              ) : (
                <Square className="h-3.5 w-3.5" />
              )}
              {t(mode === '3d' ? 'view3d' : 'view2d')}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="rt-round"
          aria-pressed={viewSettings.buildings}
          onClick={() =>
            updateViewSettings({ buildings: !viewSettings.buildings })
          }
          title={t('buildings3d')}
          aria-label={t('buildings3d')}
        >
          <Building2 className="h-4 w-4" />
        </button>
      </div>

      {showZoomHint && (
        <button
          type="button"
          className="rt-zoom-hint"
          onClick={() => {
            const map = mapRef.current;
            const trajectory = selectedTrajectory;
            const frame =
              trajectory && getTrajectoryFrameAt(Date.now(), trajectory);
            if (map && frame) {
              map.flyTo({
                center: [frame.lon, frame.lat],
                zoom: TRAIN_FOCUS_ZOOM,
                pitch: viewSettings.mode === '3d' ? PITCH_3D : 0,
                duration: 1200,
              });
            }
          }}
        >
          {t('zoomInForTrains')}
        </button>
      )}
    </div>
  );
}
