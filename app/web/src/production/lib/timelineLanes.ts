import type { TimelinePiece, TimelineVideo } from './timeline';

export interface LaneSegment {
  start: number;
  end: number;
  /** Where this segment starts in the output video. */
  outStart: number;
}

export interface Lane {
  name: string;
  length: number;
  segments: LaneSegment[];
}

/** One row per clip. The segments are placed in render order, so each knows where it starts in the output. */
export function lanesOf(videos: TimelineVideo[], pieces: TimelinePiece[]): { lanes: Lane[]; outputLength: number } {
  let at = 0;
  const placed = pieces.map((piece) => {
    const segment = { name: piece.name, start: piece.start, end: piece.end, outStart: at };
    at += piece.end - piece.start;
    return segment;
  });
  const lanes = videos.map((video) => ({
    name: video.name,
    length: video.length,
    segments: placed.filter((s) => s.name === video.name).map(({ start, end, outStart }) => ({ start, end, outStart })),
  }));
  return { lanes, outputLength: at };
}

/** The clip and its source time under an output time, or null when the output time is past the end. */
export function outputAt(lanes: Lane[], output: number): { name: string; time: number } | null {
  for (const lane of lanes) {
    for (const segment of lane.segments) {
      const offset = output - segment.outStart;
      if (offset >= 0 && offset < segment.end - segment.start) return { name: lane.name, time: segment.start + offset };
    }
  }
  return null;
}

/** The output time for a source time of a clip. A time in a gap goes to the next segment of that clip, or to its last end. */
export function outputFor(lanes: Lane[], name: string, time: number): number {
  const lane = lanes.find((l) => l.name === name);
  if (!lane || lane.segments.length === 0) return 0;
  const inside = lane.segments.find((s) => time >= s.start && time <= s.end);
  if (inside) return inside.outStart + (time - inside.start);
  const next = lane.segments.find((s) => s.start > time);
  if (next) return next.outStart;
  const last = lane.segments[lane.segments.length - 1];
  return last.outStart + (last.end - last.start);
}
