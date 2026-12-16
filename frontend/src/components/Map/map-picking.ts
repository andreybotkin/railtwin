/**
 * Which 3D train a click lands on: the vehicle bodies are drawn by three.js,
 * so MapLibre cannot query them; each vehicle is tested as a screen-space
 * segment from its front to its rear.
 */

import type { VehiclePose } from '@/lib/consist-layout';

export interface ScreenPoint {
  x: number;
  y: number;
}

/** How far from a vehicle, in pixels, a click still selects it. */
export const PICK_RADIUS_PX = 14;

const METRES_PER_DEG_LAT = 111_320;

export function distanceToSegment(
  p: ScreenPoint,
  a: ScreenPoint,
  b: ScreenPoint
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

/**
 * The train whose body is under (or nearest to) a screen point, within
 * `PICK_RADIUS_PX`; `project` maps [lon, lat] to screen pixels.
 */
export function pickTrain(
  poses: ReadonlyMap<number, readonly VehiclePose[]>,
  project: (lonLat: [number, number]) => ScreenPoint,
  point: ScreenPoint
): number | null {
  let best: number | null = null;
  let bestDistance = PICK_RADIUS_PX;
  for (const [trainId, vehicles] of poses) {
    for (const pose of vehicles) {
      const half = pose.lengthM / 2;
      const b = (pose.bearing * Math.PI) / 180;
      const dLat = (Math.cos(b) * half) / METRES_PER_DEG_LAT;
      const dLon =
        (Math.sin(b) * half) /
        (METRES_PER_DEG_LAT * Math.cos((pose.lat * Math.PI) / 180));
      const front = project([pose.lon + dLon, pose.lat + dLat]);
      const rear = project([pose.lon - dLon, pose.lat - dLat]);
      const d = distanceToSegment(point, front, rear);
      if (d < bestDistance) {
        bestDistance = d;
        best = trainId;
      }
    }
  }
  return best;
}
