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
 *
 * This component wires the map to the store; the pieces live next to it:
 * `map-camera` (start view), `map-layers` (sources and layers), `map-data`
 * (GeoJSON), `map-picking` (clicks on 3D trains), `useMapAnimation` (the
 * per-frame loop) and `MapViewControls`.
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
  ScaleControl,
  type GeoJSONSource,
  type MapGeoJSONFeature,
  type MapMouseEvent,
} from 'maplibre-gl';
import { useLocale, useTranslations } from 'next-intl';

import type { Trajectory } from '@/types';
import {
  useMapTopology,
  useTheme,
  useTimetable,
  useTrainRoute,
  useTrajectoryStream,
} from '@/lib/hooks';
import { useRailwayStore } from '@/lib/stores/railway-store';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';
import {
  platformFeatures,
  TrackIndex,
  type PlatformStation,
} from '@/lib/platforms';
import type { LonLat } from '@/lib/route-line';
import { lineBounds } from '@/lib/timetable';
import { getTrainTypeColor } from '@/lib/utils';

import {
  INITIAL_ZOOM,
  loadCamera,
  PITCH_3D,
  saveCamera,
  TRAIN_FOCUS_ZOOM,
} from './map-camera';
import {
  emptyCollection,
  MAJOR_STATIONS,
  networkFeatures,
  plannedRouteFeatures,
  plannedStopFeatures,
  selectedRouteFeatures,
  stationFeatures,
  stopFeatures,
} from './map-data';
import {
  addOverlay,
  CLICKABLE_LAYERS,
  setBuildings,
  setSourceData,
  SRC,
} from './map-layers';
import { pickTrain } from './map-picking';
import { baseStyle, type MapTheme } from './map-style';
import { MapViewControls } from './MapViewControls';
import { TrainsLayer3D, TRAINS_3D_MIN_ZOOM } from './trains-layer-3d';
import { useMapAnimation, type AnimationInputs } from './useMapAnimation';

interface RailMapProps {
  onLocateReady?: (locateFn: (() => void) | null) => void;
}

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

  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const trainsLayerRef = useRef<TrainsLayer3D | null>(null);
  const [styleRevision, setStyleRevision] = useState(0);
  const [zoom, setZoom] = useState(INITIAL_ZOOM);

  // Latest values for map event handlers and the animation loop.
  const live = useRef({
    selectedTrainId,
    theme: theme as MapTheme,
    viewSettings,
  });
  const animationInputs = useRef<AnimationInputs>({
    selectedTrainId,
    locale,
    t,
  });
  // Layout effects run before the effects below, so handlers see this render.
  useLayoutEffect(() => {
    live.current = { selectedTrainId, theme: theme as MapTheme, viewSettings };
    animationInputs.current = { selectedTrainId, locale, t };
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
        { layers: CLICKABLE_LAYERS.filter((id) => map.getLayer(id)) }
      );
      const current = live.current.selectedTrainId;
      const trainId =
        pickTrain(
          trainsLayer.poses,
          (lonLat) => map.project(lonLat),
          event.point
        ) ??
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

    for (const layerId of CLICKABLE_LAYERS) {
      map.on(
        'mouseenter',
        layerId,
        () => (map.getCanvas().style.cursor = 'pointer')
      );
      map.on('mouseleave', layerId, () => (map.getCanvas().style.cursor = ''));
    }

    return () => {
      map.remove();
      mapRef.current = null;
      trainsLayerRef.current = null;
    };
  }, [selectStation, selectTrain, setViewportBbox]);

  useMapAnimation(mapRef, trainsLayerRef, animationInputs);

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
    setBuildings(map, theme as MapTheme, viewSettings.buildings);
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

  // A selected train that is not on the line: its route and stops come from
  // the timetable instead of a trajectory.
  const { data: planned } = useTimetable(
    selectedTrajectory === null ? selectedTrainId : null
  );
  const plannedForSelection =
    selectedTrajectory === null && planned?.train_id === selectedTrainId
      ? planned
      : null;

  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleRevision === 0) return;
    if (plannedForSelection) {
      setSourceData(map, SRC.route, plannedRouteFeatures(plannedForSelection));
      setSourceData(map, SRC.stops, plannedStopFeatures(plannedForSelection));
      return;
    }
    setSourceData(
      map,
      SRC.route,
      selectedRouteFeatures(selectedTrajectory, selectedRoute ?? null)
    );
    setSourceData(map, SRC.stops, stopFeatures(selectedTrajectory, Date.now()));
  }, [selectedTrajectory, selectedRoute, plannedForSelection, styleRevision]);

  // Show the whole planned route once, when a train off the line is picked.
  const framedPlan = useRef<number | null>(null);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !plannedForSelection) return;
    if (framedPlan.current === plannedForSelection.train_id) return;
    const bounds = lineBounds(
      plannedForSelection.route_coords.length >= 2
        ? plannedForSelection.route_coords
        : plannedForSelection.stops.flatMap((stop) =>
            stop.lon != null && stop.lat != null ? [[stop.lon, stop.lat]] : []
          )
    );
    if (!bounds) return;
    framedPlan.current = plannedForSelection.train_id;
    map.fitBounds(bounds, {
      padding: { top: 80, bottom: 260, left: 40, right: 40 },
      maxZoom: 12,
      duration: 900,
    });
  }, [plannedForSelection]);
  useEffect(() => {
    if (selectedTrainId === null) framedPlan.current = null;
  }, [selectedTrainId]);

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

  const focusSelectedTrain = () => {
    const map = mapRef.current;
    const frame =
      selectedTrajectory &&
      getTrajectoryFrameAt(Date.now(), selectedTrajectory);
    if (!map || !frame) return;
    map.flyTo({
      center: [frame.lon, frame.lat],
      zoom: TRAIN_FOCUS_ZOOM,
      pitch: viewSettings.mode === '3d' ? PITCH_3D : 0,
      duration: 1200,
    });
  };

  const showZoomHint = zoom < TRAINS_3D_MIN_ZOOM && selectedTrainId !== null;

  return (
    <div className="relative h-full w-full">
      <div ref={containerRef} className="h-full w-full" />
      <MapViewControls />
      {showZoomHint && (
        <button
          type="button"
          className="rt-zoom-hint"
          onClick={focusSelectedTrain}
        >
          {t('zoomInForTrains')}
        </button>
      )}
    </div>
  );
}
