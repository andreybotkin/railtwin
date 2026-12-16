/**
 * The bit of line through a station, BKK style: the neighbouring stops
 * either side and the trains coming in or just gone, on the two main track
 * directions.
 */

import type {
  BoardDirection,
  BoardService,
  StationRef,
} from '@/lib/station-board';

/** The diagram shows trains this many minutes either side of the station. */
export const NEARBY_MIN = 60;

/** A train that left this recently still shows, live only. */
const LEFT_RECENTLY_MIN = 15;

/** Directions at least this far apart in bearing run opposite ways. */
const OPPOSITE_MIN_DEG = 120;

export interface DiagramTrack {
  /** The way trains on this track travel across the diagram. */
  rightward: boolean;
  /** Trains coming up to the station: minutes away, live or timetable. */
  approaching: BoardService[];
  /** Trains that just left, live only. */
  leaving: BoardService[];
}

export interface LineDiagramModel {
  left: StationRef | null;
  right: StationRef | null;
  tracks: DiagramTrack[];
}

/** Angle between two bearings, 0–180°. */
const bearingGap = (a: number, b: number) =>
  Math.abs(((b - a + 540) % 360) - 180);

/** Null when the station has no clear line through it. */
export function lineDiagram(
  directions: readonly BoardDirection[]
): LineDiagramModel | null {
  const busiest = directions
    .filter(
      (d): d is BoardDirection & { bearing: number } => d.bearing !== null
    )
    .sort((a, b) => b.day.length - a.day.length);
  const main = busiest[0];
  if (!main) return null;
  const opposite = busiest.find(
    (d) => d !== main && bearingGap(main.bearing, d.bearing) > OPPOSITE_MIN_DEG
  );
  const track = (d: BoardDirection, rightward: boolean): DiagramTrack => ({
    rightward,
    approaching: d.services.filter(
      (s) =>
        s.status !== 'at_station' &&
        s.arrivalMinutesUntil >= 0 &&
        s.arrivalMinutesUntil <= NEARBY_MIN
    ),
    leaving: d.day.filter(
      (s) =>
        s.live &&
        (s.status === 'at_station' ||
          (s.minutesUntil < 0 && s.minutesUntil > -LEFT_RECENTLY_MIN))
    ),
  });
  // The main direction runs left to right: it comes from the left neighbour.
  return {
    left: main.from ?? opposite?.toward ?? null,
    right: main.toward ?? opposite?.from ?? null,
    tracks: [track(main, true), ...(opposite ? [track(opposite, false)] : [])],
  };
}
