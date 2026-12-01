import { describe, expect, it } from 'vitest';
import { clipRows } from './clips';
import type { StageRun } from './types';

const stages: StageRun[] = [
  { key: 'scan_folder', title: 'Scan folder', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 15, clips: [
    { name: 'a.mp4', start: 0, end: 10, length: 10 },
    { name: 'b.mp4', start: 0, end: 5, length: 5 },
  ] } },
  { key: 'detect_action', title: 'Detect action', status: 'done', startedAt: '2026-11-20T10:00:00Z', finishedAt: null, details: { kind: 'clips', total: 3, clips: [
    { name: 'a.mp4', start: 2, end: 4, length: 2 },
  ] } },
];

describe('clipRows', () => {
  it('lists each scanned clip with the parts detection kept and whether it was found or not', () => {
    const [a, b] = clipRows(stages, {});
    expect(a).toMatchObject({ name: 'a.mp4', length: 10, found: 'found', stillAt: 2, trims: [] });
    expect(a.parts).toEqual([{ start: 2, end: 4 }]);
    expect(b).toMatchObject({ name: 'b.mp4', found: 'none', parts: [] });
  });

  it('marks a clip as waiting while detection has not finished', () => {
    const running = stages.slice(0, 1);
    expect(clipRows(running, {})[0].found).toBe('waiting');
  });

  it('carries each clip frame rate, and none when the scan could not read it', () => {
    const withRate: StageRun[] = [{ ...stages[0], details: { kind: 'clips', total: 15, clips: [
      { name: 'a.mp4', start: 0, end: 10, length: 10, fps: 25 },
      { name: 'b.mp4', start: 0, end: 5, length: 5, fps: null },
    ] } }];
    const [a, b] = clipRows(withRate, {});
    expect(a.fps).toBe(25);
    expect(b.fps).toBeNull();
  });

  it('reads the user trims of each clip from the pass', () => {
    const [a] = clipRows(stages, { apply_trims: { trims: { 'a.mp4': [{ start: 1, end: 3 }] } } } as never);
    expect(a.trims).toEqual([{ start: 1, end: 3 }]);
  });
});
