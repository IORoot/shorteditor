import { describe, expect, it, vi } from 'vitest';
import { SettingsApi } from './api';

describe('SettingsApi.aiTestRun', () => {
  it('turns each model call from the server snake case into the web names, and keeps each attempt', { tags: ['full'] }, async () => {
    const wire = {
      video: '/nas/clip.mp4',
      duration: 60,
      intervals: [[1.5, 12.25]],
      calls: [
        {
          model: 'model-x',
          mode: 'frames',
          chunk_start: 0,
          chunk_end: 60,
          overlap: 5,
          attempt: 0,
          error: null,
          responses: [
            { text: '{}', finish: 'stop', sections: [], request: [{ role: 'user', content: 'Find.' }], intervals: [[1.5, 12.25]], error: null },
          ],
        },
      ],
      cutPoints: 'always_send',
      error: null,
    };
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify(wire), { status: 200 }));
    const api = new SettingsApi(fetchImpl as unknown as typeof fetch);
    const result = await api.aiTestRun({ video: '/nas/clip.mp4', model: 'model-x', prompt: 'Find.', settings: {} as never });
    expect(result.calls[0]).toMatchObject({ chunkStart: 0, chunkEnd: 60, model: 'model-x' });
    expect(result.calls[0].responses[0]).toMatchObject({ request: [{ role: 'user', content: 'Find.' }], intervals: [[1.5, 12.25]] });
    expect(result.intervals).toEqual([[1.5, 12.25]]);
  });
});
