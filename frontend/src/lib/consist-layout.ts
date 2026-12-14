/**
 * Real-scale placement of a train's vehicles along the rail.
 *
 * The server sends the consist (locomotive length, carriage count and
 * length) and the head position along the route. Each vehicle is placed like
 * a real carriage on two bogies: its front and rear ends sit on the rail and
 * the body is the chord between them, so a long train bends through curves
 * instead of sticking out of them.
 */

import type { ConsistSpec } from '@/types';

import type { RouteLine } from './route-line';
import { bearingDeg } from './route-line';

/** Space between two coupled vehicles, buffers included. */
export const COUPLING_GAP_M = 1.0;

export type VehicleKind = 'locomotive' | 'car';

export interface VehiclePose {
  kind: VehicleKind;
  /** Body centre. */
  lon: number;
  lat: number;
  /** Direction the vehicle faces (toward the head of the train), 0 = North. */
  bearing: number;
  lengthM: number;
}

export interface ConsistLayoutInput {
  line: RouteLine;
  consist: Pick<
    ConsistSpec,
    'locomotive_length_m' | 'car_count' | 'car_length_m'
  >;
  /** Metres from the start of the line to the head of the train. */
  headDistanceM: number;
  /** True when the train runs toward the end of the polyline. */
  travelForward: boolean;
  /** Upper bound on drawn carriages (keeps bad data from drawing 500 cars). */
  maxCars?: number;
}

/** Vehicles from the head of the train backwards. */
export function layoutConsist({
  line,
  consist,
  headDistanceM,
  travelForward,
  maxCars = 24,
}: ConsistLayoutInput): VehiclePose[] {
  const direction = travelForward ? 1 : -1;
  const vehicles: { kind: VehicleKind; lengthM: number }[] = [
    { kind: 'locomotive', lengthM: consist.locomotive_length_m },
  ];
  const carCount = Math.max(
    0,
    Math.min(maxCars, Math.floor(consist.car_count))
  );
  for (let i = 0; i < carCount; i++) {
    vehicles.push({ kind: 'car', lengthM: consist.car_length_m });
  }

  const poses: VehiclePose[] = [];
  let offset = 0; // metres from the head to the front of the current vehicle
  for (const vehicle of vehicles) {
    const front = line.pointAt(headDistanceM - direction * offset);
    const rear = line.pointAt(
      headDistanceM - direction * (offset + vehicle.lengthM)
    );
    const sameSpot = front.lon === rear.lon && front.lat === rear.lat;
    poses.push({
      kind: vehicle.kind,
      lon: (front.lon + rear.lon) / 2,
      lat: (front.lat + rear.lat) / 2,
      bearing: sameSpot
        ? travelForward
          ? front.bearing
          : (front.bearing + 180) % 360
        : bearingDeg([rear.lon, rear.lat], [front.lon, front.lat]),
      lengthM: vehicle.lengthM,
    });
    offset += vehicle.lengthM + COUPLING_GAP_M;
  }
  return poses;
}

/** Total drawn length of a consist, couplings included. */
export function consistLengthM(
  consist: ConsistLayoutInput['consist'],
  maxCars = 24
): number {
  const cars = Math.max(0, Math.min(maxCars, Math.floor(consist.car_count)));
  return (
    consist.locomotive_length_m +
    cars * consist.car_length_m +
    cars * COUPLING_GAP_M
  );
}
