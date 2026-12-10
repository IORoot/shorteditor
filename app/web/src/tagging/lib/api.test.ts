import { describe, expect, it, vi } from 'vitest';
import { TaggingApi } from './api';

describe('TaggingApi', () => {
  it('lists, adds and removes folders', async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === 'DELETE' ? new Response(null, { status: 204 }) : new Response(JSON.stringify([{ id: 1, path: '/a', pendingCount: 0 }]), { status: 200 }),
    );
    const api = new TaggingApi(fetchMock);
    expect(await api.folders()).toEqual([{ id: 1, path: '/a', pendingCount: 0 }]);
    await api.addFolder('/a');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders', expect.objectContaining({ method: 'POST', body: JSON.stringify({ path: '/a' }) }));
    await api.removeFolder(1);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders/1', { method: 'DELETE' });
  });

  it('scans a folder', async () => {
    const result = { new: 1, moved: 0, alreadyKnown: 0, duplicateCopies: 0, unreadable: 0 };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(result), { status: 200 }));
    expect(await new TaggingApi(fetchMock).scanFolder(3)).toEqual(result);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders/3/scan', expect.objectContaining({ method: 'POST' }));
  });
});
