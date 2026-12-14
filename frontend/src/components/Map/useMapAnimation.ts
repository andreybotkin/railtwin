/**
 * The map's animation loop, outside React rendering: train points below the
 * 3D zoom, labels over every train at street zoom, the label over the
 * selected train, and the dash running along its route.
 *
 * Trajectories are read from the store on every frame, so a publication
 * never re-renders the map component.
 */

'use client';

import { useEffect, type RefObject } from 'react';
import { Marker, type Map as MapLibreMap } from 'maplibre-gl';

import { useRailwayStore } from '@/lib/stores/railway-store';
import { getTrajectoryFrameAt } from '@/lib/trajectory-interpolation';

import {
  emptyCollection,
  trainLabelFeatures,
  trainPointFeatures,
} from './map-data';
import {
  DASH_SEQUENCE,
  setSourceData,
  SRC,
  TRAIN_LABELS_MIN_ZOOM,
} from './map-layers';
import { labelHtml, labelText } from './train-label';
import { TRAINS_3D_MIN_ZOOM, type TrainsLayer3D } from './trains-layer-3d';

/** Values of the latest render the loop reads. */
export interface AnimationInputs {
  selectedTrainId: number | null;
  locale: string;
  t: (key: string) => string;
}

/** Minimum time between updates, ms: often enough to look smooth. */
const POINTS_EVERY_MS = 250;
const TRAIN_LABELS_EVERY_MS = 150;
const DASH_EVERY_MS = 70;
const LABEL_TEXT_EVERY_MS = 1000;

export function useMapAnimation(
  mapRef: RefObject<MapLibreMap | null>,
  trainsLayerRef: RefObject<TrainsLayer3D | null>,
  inputs: RefObject<AnimationInputs>
): void {
  useEffect(() => {
    let raf = 0;
    let lastPoints = 0;
    let lastDash = 0;
    let lastLabel = 0;
    let lastTrainLabels = 0;
    let trainLabelsShown = false;
    let dashStep = 0;
    let label: Marker | null = null;

    const removeLabel = () => {
      label?.remove();
      label = null;
    };

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const map = mapRef.current;
      if (!map || !map.isStyleLoaded()) return;
      const state = inputs.current;
      const { trajectories } = useRailwayStore.getState();
      const poses = trainsLayerRef.current?.poses;
      const wallClock = Date.now();
      const zoom = map.getZoom();

      if (
        zoom < TRAINS_3D_MIN_ZOOM + 0.5 &&
        now - lastPoints > POINTS_EVERY_MS
      ) {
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
      if (zoom >= TRAIN_LABELS_MIN_ZOOM) {
        if (now - lastTrainLabels > TRAIN_LABELS_EVERY_MS) {
          lastTrainLabels = now;
          trainLabelsShown = true;
          const heads = new Map<number, { lon: number; lat: number }>();
          for (const [id, vehicles] of poses ?? []) {
            if (vehicles[0]) heads.set(id, vehicles[0]);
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

      if (state.selectedTrainId !== null && now - lastDash > DASH_EVERY_MS) {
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
        removeLabel();
        return;
      }
      const head = poses?.get(trajectory.train_id)?.[0];
      const frame = head ? null : getTrajectoryFrameAt(wallClock, trajectory);
      const position: [number, number] | null = head
        ? [head.lon, head.lat]
        : frame
          ? [frame.lon, frame.lat]
          : null;
      if (!position) return;
      if (!label) {
        const element = document.createElement('div');
        element.className = 'rt-train-label';
        label = new Marker({ element, anchor: 'bottom', offset: [0, -14] })
          .setLngLat(position)
          .addTo(map);
        lastLabel = 0;
      } else {
        label.setLngLat(position);
      }
      if (now - lastLabel > LABEL_TEXT_EVERY_MS) {
        lastLabel = now;
        label.getElement().innerHTML = labelHtml(
          trajectory,
          wallClock,
          state.locale,
          labelText(state.t)
        );
      }
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      removeLabel();
    };
  }, [mapRef, trainsLayerRef, inputs]);
}
