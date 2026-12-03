import { describe, expect, it } from 'vitest';
import { addRange, dragEdge, formatTime, gapRange, isWhole, moveRange, nudgeEdge, parseTime, removeRange, sameRanges, seconds, sortRanges, typeEdge, MIN_LENGTH } from './trims';

const LENGTH = 10;

describe('trims', () => {
  it('moves a start edge but never before the range before it or the clip start', () => {
    const ranges = [{ start: 1, end: 2 }, { start: 4, end: 6 }];
    expect(dragEdge(ranges, 1, 'start', 2.5, LENGTH)[1]).toEqual({ start: 2.5, end: 6 });
    expect(dragEdge(ranges, 1, 'start', 0.2, LENGTH)[1]).toEqual({ start: 2, end: 6 });
    expect(dragEdge(ranges, 0, 'start', -3, LENGTH)[0]).toEqual({ start: 0, end: 2 });
  });

  it('moves an end edge but never past the range after it or the clip end', () => {
    const ranges = [{ start: 1, end: 2 }, { start: 4, end: 6 }];
    expect(dragEdge(ranges, 0, 'end', 3.5, LENGTH)[0]).toEqual({ start: 1, end: 3.5 });
    expect(dragEdge(ranges, 0, 'end', 9, LENGTH)[0]).toEqual({ start: 1, end: 4 });
    expect(dragEdge(ranges, 1, 'end', 14, LENGTH)[1]).toEqual({ start: 4, end: 10 });
  });

  it('keeps every range at least the minimum length long', () => {
    const [moved] = dragEdge([{ start: 1, end: 2 }], 0, 'start', 1.99, LENGTH);
    expect(moved.end - moved.start).toBeGreaterThanOrEqual(MIN_LENGTH);
  });

  it('adds a range in free space, sorted, and refuses one that overlaps', () => {
    const ranges = [{ start: 4, end: 6 }];
    expect(addRange(ranges, 1, 2, LENGTH)).toEqual([{ start: 1, end: 2 }, { start: 4, end: 6 }]);
    expect(addRange(ranges, 5, 8, LENGTH)).toBeNull();
    expect(addRange(ranges, 3, 3.01, LENGTH)).toBeNull();
  });

  it('removes one range by its place in the list', () => {
    expect(removeRange([{ start: 1, end: 2 }, { start: 4, end: 6 }], 0)).toEqual([{ start: 4, end: 6 }]);
  });

  it('sorts ranges and compares two lists by their times', () => {
    expect(sortRanges([{ start: 4, end: 6 }, { start: 1, end: 2 }])[0].start).toBe(1);
    expect(sameRanges([{ start: 1, end: 2 }], [{ start: 1.0004, end: 2 }])).toBe(true);
    expect(sameRanges([{ start: 1, end: 2 }], [{ start: 1, end: 3 }])).toBe(false);
  });

  it('knows a single range covering the whole clip, and formats seconds for the list', () => {
    expect(isWhole([{ start: 0, end: 10 }], LENGTH)).toBe(true);
    expect(isWhole([{ start: 0, end: 9 }], LENGTH)).toBe(false);
    expect(seconds(65.25)).toBe('1:05.25');
  });
});

describe('time text and nudges', () => {
  const ranges = [{ start: 1, end: 2 }, { start: 2.2, end: 5 }];

  it('reads m:ss and m:ss.s and refuses anything else with a reason', () => {
    expect(parseTime('1:05.3')).toEqual({ ok: true, seconds: 65.3 });
    expect(parseTime(' 0:07 ')).toEqual({ ok: true, seconds: 7 });
    for (const bad of ['', 'abc', '5', '1:5', '1:75', '-1:00', '1:05.', '1:05.3.1']) {
      const result = parseTime(bad);
      expect(result.ok).toBe(false);
      if (!result.ok) expect(result.reason).not.toBe('');
    }
  });

  it('shows a time as m:ss.s to one decimal place', () => {
    expect(formatTime(65.25)).toBe('1:05.3');
    expect(formatTime(0)).toBe('0:00.0');
    expect(formatTime(119.96)).toBe('2:00.0');
    expect(parseTime(formatTime(83.4))).toEqual({ ok: true, seconds: 83.4 });
  });

  it('moves a point by 0.1 seconds', () => {
    expect(nudgeEdge(ranges, 0, 'end', 1, LENGTH)[0].end).toBeCloseTo(2.1, 5);
    expect(nudgeEdge(ranges, 1, 'start', -1, LENGTH)[1].start).toBeCloseTo(2.1, 5);
  });

  it('stops at the clip ends, the neighbour and the minimum length', () => {
    expect(nudgeEdge([{ start: 0, end: 1 }], 0, 'start', -1, LENGTH)[0].start).toBe(0);
    expect(nudgeEdge([{ start: 1, end: LENGTH }], 0, 'end', 1, LENGTH)[0].end).toBe(LENGTH);
    expect(nudgeEdge(ranges, 0, 'end', 1, LENGTH)[0].end).toBeCloseTo(2.1, 5);
    expect(nudgeEdge([{ start: 1, end: 2 }, { start: 2, end: 3 }], 0, 'end', 1, LENGTH)[0].end).toBe(2);
    expect(nudgeEdge([{ start: 1, end: 1.1 }], 0, 'end', -1, LENGTH)[0].end).toBeCloseTo(1.1, 5);
  });

  it('sets an edge to a typed time when it is inside the clip, clear of its neighbours and long enough', () => {
    const ranges = [{ start: 1, end: 2 }, { start: 4, end: 6 }];
    expect(typeEdge(ranges, 1, 'start', 4.5, LENGTH)).toEqual({ ok: true, ranges: [{ start: 1, end: 2 }, { start: 4.5, end: 6 }] });
    expect(typeEdge(ranges, 0, 'end', 3, LENGTH)).toEqual({ ok: true, ranges: [{ start: 1, end: 3 }, { start: 4, end: 6 }] });
  });

  it('refuses a typed time outside the clip, with the reason', () => {
    const result = typeEdge([{ start: 1, end: 2 }], 0, 'end', 12, LENGTH);
    expect(result.ok).toBe(false);
    expect(result).toMatchObject({ ok: false, reason: expect.stringContaining('outside the clip') });
    expect(typeEdge([{ start: 1, end: 2 }], 0, 'start', -0.5, LENGTH).ok).toBe(false);
  });

  it('refuses a typed time that overlaps a neighbouring part, with the reason', () => {
    const ranges = [{ start: 1, end: 2 }, { start: 4, end: 6 }];
    expect(typeEdge(ranges, 1, 'start', 1.5, LENGTH)).toMatchObject({ ok: false, reason: expect.stringContaining('overlap') });
    expect(typeEdge(ranges, 0, 'end', 5, LENGTH)).toMatchObject({ ok: false, reason: expect.stringContaining('overlap') });
  });

  it('refuses a typed time that leaves a part shorter than the minimum, with the reason', () => {
    const result = typeEdge([{ start: 1, end: 2 }], 0, 'end', 1.05, LENGTH);
    expect(result).toMatchObject({ ok: false, reason: expect.stringContaining(`${MIN_LENGTH}`) });
    expect(typeEdge([{ start: 1, end: 2 }], 0, 'start', 2, LENGTH).ok).toBe(false);
  });

  it('places a new part at the start of the largest uncovered stretch, up to the wanted length', () => {
    // covered 1–2 and 4–6 of a 10 s clip: the largest gap is 6–10
    expect(gapRange([{ start: 1, end: 2 }, { start: 4, end: 6 }], LENGTH, 2)).toEqual([{ start: 1, end: 2 }, { start: 4, end: 6 }, { start: 6, end: 8 }]);
    // the gap is shorter than the wanted length: the part fills it
    expect(gapRange([{ start: 0, end: 9 }], LENGTH, 5)).toEqual([{ start: 0, end: 9 }, { start: 9, end: 10 }]);
  });

  it('finds no room when no stretch is long enough for a part', () => {
    expect(gapRange([{ start: 0, end: 9.95 }], LENGTH, 5)).toBeNull();
    expect(gapRange([{ start: 0, end: 10 }], LENGTH, 5)).toBeNull();
  });

  it('slides a whole part along its clip, keeping its length, and stops at the neighbours and the clip ends', () => {
    const ranges = [{ start: 1, end: 2 }, { start: 4, end: 6 }];
    expect(moveRange(ranges, 1, 2.5, LENGTH)).toEqual([{ start: 1, end: 2 }, { start: 2.5, end: 4.5 }]);
    // the part before ends at 2, so the second part cannot start earlier than that, and the end of the clip caps it
    expect(moveRange(ranges, 1, 0, LENGTH)).toEqual([{ start: 1, end: 2 }, { start: 2, end: 4 }]);
    expect(moveRange(ranges, 1, 9, LENGTH)).toEqual([{ start: 1, end: 2 }, { start: 8, end: 10 }]);
  });
});
