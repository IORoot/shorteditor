import { vi } from 'vitest';
import type { RunMode, RunPreview, TaggingOptions, TaggingRun } from '../lib/api';

export function makeRun(extra: Partial<TaggingRun> = {}): TaggingRun {
  return { id: 1, status: 'running', message: null, total: 100, done: 0, failed: 0, skipped: 0, queued: 100, running: 0, concurrency: 2, startedAt: '2026-12-10T10:00:00+00:00', finishedAt: null, failures: [], ...extra };
}

export const PREVIEW: RunPreview = { files: 1240, images: 1100, videos: 140, folders: 3, requests: 1240, imagesSent: 2060, pending: 1240, stale: 0 };

/** A run API that behaves like the server's for one run: the test moves the run along with `set`, and the buttons change its status. */
export function fakeRunApi(initial: TaggingRun | null = null, preview: RunPreview = PREVIEW, byMode: Partial<Record<RunMode, RunPreview>> = {}) {
  let run = initial;
  const previewOf = (mode: RunMode) => byMode[mode] ?? preview;
  const change = (status: TaggingRun['status'], message: string | null = null) => { run = { ...run!, status, message }; return run; };
  return {
    runPreview: vi.fn(async (mode: RunMode = 'pending') => previewOf(mode)),
    startRun: vi.fn(async (mode: RunMode = 'pending') => (run = makeRun({ total: previewOf(mode).files, queued: previewOf(mode).files }))),
    currentRun: vi.fn(async () => run),
    pauseRun: vi.fn(async () => change('paused')),
    resumeRun: vi.fn(async () => change('running')),
    stopRun: vi.fn(async () => (run = { ...run!, status: 'stopped', skipped: run!.skipped + run!.queued, queued: 0, finishedAt: '2026-12-10T11:00:00+00:00' })),
    /** What the server would now answer for the current run. */
    set(next: TaggingRun | null) { run = next; },
    get run() { return run; },
  };
}

export const SAVED_OPTIONS: Pick<TaggingOptions, 'model' | 'defaultModel'> = { model: null, defaultModel: 'pipe/model' };
