/**
 * Wire protocol of the gateway's `/ws/trajectory` stream
 * (specification: `docs/api/asyncapi.yaml`).
 *
 * Server → client (JSON):
 *   snapshot   the complete set of trajectories inside the client's viewport;
 *              sent on connect, after every `BBOX` change and after `RESET`.
 *   delta      one message per published generation: the trajectories that
 *              changed (`updated`) and the train ids that left the viewport
 *              or finished their run (`deleted`).
 *   keepalive  sent when nothing changed for a while.
 *
 * Client → server (plain text): `BBOX minLon,minLat,maxLon,maxLat`, `RESET`,
 * `PING` (answered with the plain-text `pong`).
 */

import type { Trajectory } from '@/types';

export type TrajectoryMessage =
  | { source: 'snapshot'; content: Trajectory[]; timestamp: number }
  | {
      source: 'delta';
      updated: Trajectory[];
      deleted: number[];
      timestamp: number;
    }
  | { source: 'keepalive'; timestamp: number };

/** Parse one frame; anything that is not a known JSON message yields `null`. */
export function parseTrajectoryMessage(raw: string): TrajectoryMessage | null {
  let message: unknown;
  try {
    message = JSON.parse(raw);
  } catch {
    return null; // e.g. the plain-text "pong"
  }
  if (typeof message !== 'object' || message === null) return null;
  const source = (message as { source?: unknown }).source;
  if (source === 'snapshot' || source === 'delta' || source === 'keepalive') {
    return message as TrajectoryMessage;
  }
  return null;
}

/**
 * Apply a message to the client's trajectory map in place.
 *
 * @returns whether the map changed (and subscribers must be notified).
 */
export function applyTrajectoryMessage(
  trajectories: Map<number, Trajectory>,
  message: TrajectoryMessage
): boolean {
  switch (message.source) {
    case 'snapshot':
      trajectories.clear();
      for (const trajectory of message.content) {
        trajectories.set(trajectory.train_id, trajectory);
      }
      return true;
    case 'delta': {
      let changed = false;
      for (const trainId of message.deleted) {
        changed = trajectories.delete(trainId) || changed;
      }
      for (const trajectory of message.updated) {
        trajectories.set(trajectory.train_id, trajectory);
        changed = true;
      }
      return changed;
    }
    case 'keepalive':
      return false;
  }
}

/** Exponential reconnect backoff with full jitter, capped at `maxMs`. */
export function reconnectDelayMs(
  attempt: number,
  { baseMs = 1_000, maxMs = 30_000, random = Math.random } = {}
): number {
  const ceiling = Math.min(maxMs, baseMs * 2 ** attempt);
  return Math.round(ceiling / 2 + random() * (ceiling / 2));
}
