import { describe, expect, it } from 'vitest';
import { lanesOf, outputAt, outputFor } from './timelineLanes';

const videos = [{ name: 'a.mp4', length: 300 }, { name: 'b.mp4', length: 200 }];
const pieces = [
  { name: 'a.mp4', start: 30, end: 90 },
  { name: 'b.mp4', start: 20, end: 60 },
  { name: 'b.mp4', start: 110, end: 150 },
];

describe('timeline lanes', () => {
  it('gives one lane per clip, with its segments at their place in the render', () => {
    const { lanes, outputLength } = lanesOf(videos, pieces);
    expect(lanes.map((l) => l.name)).toEqual(['a.mp4', 'b.mp4']);
    expect(lanes[1].segments).toEqual([{ start: 20, end: 60, outStart: 60 }, { start: 110, end: 150, outStart: 100 }]);
    expect(outputLength).toBe(140);
  });

  it('finds the source clip and time under an output time', () => {
    const { lanes } = lanesOf(videos, pieces);
    expect(outputAt(lanes, 65)).toEqual({ name: 'b.mp4', time: 25 });
    expect(outputAt(lanes, 0)).toEqual({ name: 'a.mp4', time: 30 });
    expect(outputAt(lanes, 999)).toBeNull();
  });

  it('turns a source time into an output time, moving a gap to the next segment', () => {
    const { lanes } = lanesOf(videos, pieces);
    expect(outputFor(lanes, 'b.mp4', 40)).toBe(80);
    expect(outputFor(lanes, 'b.mp4', 80)).toBe(100);
  });
});
