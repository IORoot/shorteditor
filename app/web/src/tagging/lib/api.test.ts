import { describe, expect, it, vi } from 'vitest';
import { TaggingApi } from './api';

describe('TaggingApi', () => {
  it('lists, adds and removes folders', async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === 'DELETE' ? new Response(null, { status: 204 }) : new Response(JSON.stringify([{ id: 1, path: '/a', pendingCount: 0, missingCount: 0 }]), { status: 200 }),
    );
    const api = new TaggingApi(fetchMock);
    expect(await api.folders()).toEqual([{ id: 1, path: '/a', pendingCount: 0, missingCount: 0 }]);
    await api.addFolder('/a');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders', expect.objectContaining({ method: 'POST', body: JSON.stringify({ path: '/a' }) }));
    await api.removeFolder(1);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders/1', { method: 'DELETE' });
  });

  it('scans a folder', async () => {
    const result = { new: 1, moved: 0, alreadyKnown: 0, duplicateCopies: 0, unreadable: 0, missing: 0, foundAgain: 0, folderFound: true, incomplete: false, emptyFolder: false };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(result), { status: 200 }));
    expect(await new TaggingApi(fetchMock).scanFolder(3)).toEqual(result);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/folders/3/scan', expect.objectContaining({ method: 'POST' }));
  });

  it('lists tags, searching with encoded text', async () => {
    const list = { tags: [], vocabularyVersion: 2 };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(list), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    expect(await api.tags()).toEqual(list);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags', undefined);
    await api.tags('a b&c');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags?search=a%20b%26c', undefined);
  });

  it('adds and changes tags and their aliases', async () => {
    const tag = { id: 4, name: 'rail', aliases: [], offered: true };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(tag), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.addTag('rail');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags', expect.objectContaining({ method: 'POST', body: JSON.stringify({ name: 'rail' }) }));
    await api.changeTag(4, { offered: false });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/4', expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ offered: false }) }));
    await api.addAlias(4, 'pole');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/4/aliases', expect.objectContaining({ method: 'POST', body: JSON.stringify({ alias: 'pole' }) }));
    await api.removeAlias(4, 'café');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/4/aliases/caf%C3%A9', { method: 'DELETE' });
  });

  it('lists the unused tags and deletes them, all or only the given ones', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ tags: [], total: 0, truncated: false, removed: 0, names: [], skipped: 0 }), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.unusedTags();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/unused', undefined);
    await api.deleteUnusedTags();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/unused', expect.objectContaining({ method: 'DELETE', body: JSON.stringify({}) }));
    await api.deleteUnusedTags([3, 4]);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/tags/unused', expect.objectContaining({ method: 'DELETE', body: JSON.stringify({ ids: [3, 4] }) }));
  });

  it('lists files with only the given filters in the query', async () => {
    const page = { files: [], hasMore: false };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(page), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    expect(await api.files()).toEqual(page);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files', undefined);
    await api.files({ folderId: 2, status: 'tagged', cursor: 'c2', limit: 20 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?folderId=2&status=tagged&cursor=c2&limit=20', undefined);
    await api.files({ folderId: undefined, status: 'pending' });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?status=pending', undefined);
  });

  it('sends the kind, tag, subtree, sort, direction and cursor of a file list query', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ files: [], hasMore: false, nextCursor: null }), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.files({ folderId: 2, subtree: true, kind: 'video', tag: 7, sort: 'tagCount', direction: 'desc', cursor: 'abc' });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?folderId=2&subtree=true&kind=video&tag=7&sort=tagCount&direction=desc&cursor=abc', undefined);
    await api.files({ subtree: false, kind: undefined });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?subtree=false', undefined);
  });

  it('lists only missing files, and clears the missing files of all folders or one', async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => new Response(JSON.stringify(init?.method === 'DELETE' ? { removed: 4 } : { files: [], hasMore: false }), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.files({ stale: true });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?stale=true', undefined);
    await api.files({ missing: true });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files?missing=true', undefined);
    expect(await api.clearMissingFiles()).toEqual({ removed: 4 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files/missing', { method: 'DELETE' });
    await api.clearMissingFiles(3);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files/missing?folderId=3', { method: 'DELETE' });
  });

  it('reads how many files are missing in all folders', async () => {
    const fetchMock = vi.fn(async (_url: string) => new Response(JSON.stringify({ count: 6 }), { status: 200 }));
    expect(await new TaggingApi(fetchMock).missingFilesCount()).toEqual({ count: 6 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files/missing/count', undefined);
  });

  it('tags a file and reads and changes the options', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({}), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.tagFile(7);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/files/7/tag', expect.objectContaining({ method: 'POST' }));
    await api.options();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/options', undefined);
    await api.models();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/models', undefined);
    await api.changeOptions({ model: null });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/options', expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ model: null }) }));
    await api.changeOptions({ maxTags: 3 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/options', expect.objectContaining({ method: 'PATCH', body: JSON.stringify({ maxTags: 3 }) }));
  });

  it('reads the review queue with only the given query, and encodes nothing it does not need', async () => {
    const page = { items: [], total: 0, hasMore: false };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(page), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    expect(await api.reviewQueue()).toEqual(page);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review', undefined);
    await api.reviewQueue({ before: '4:9', limit: 20 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review?before=4%3A9&limit=20', undefined);
  });

  it('approves and rejects one queued tag, or all of them, optionally for one file', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ total: 0, changed: 0 }), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.approveReview(3, 8);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/3/8/approve', expect.objectContaining({ method: 'POST' }));
    await api.rejectReview(3, 8);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/3/8/reject', expect.objectContaining({ method: 'POST' }));
    await api.approveAllReview();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/approve-all', expect.objectContaining({ method: 'POST' }));
    await api.rejectAllReview(5);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/reject-all?fileId=5', expect.objectContaining({ method: 'POST' }));
  });

  it('reads proposed tags and decides them, encoding names with hyphens and non-ASCII letters', async () => {
    const page = { items: [], total: 0, hasMore: false };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify(page), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    expect(await api.proposals()).toEqual(page);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/proposals', undefined);
    await api.proposals({ before: 'équilibre', limit: 20 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/proposals?before=%C3%A9quilibre&limit=20', undefined);
    await api.approveProposal('équilibre-sur-rail', 4);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/proposals/%C3%A9quilibre-sur-rail/approve', expect.objectContaining({ method: 'POST', body: JSON.stringify({ primaryTagId: 4 }) }));
    await api.approveProposal('kerb', null);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/proposals/kerb/approve', expect.objectContaining({ body: JSON.stringify({ primaryTagId: null }) }));
    await api.rejectProposal('a-b');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/review/proposals/a-b/reject', expect.objectContaining({ method: 'POST' }));
  });

  it('reads and clears the proxy cache', async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
      new Response(JSON.stringify(init?.method === 'DELETE' ? { removed: 2, bytes: 30 } : { count: 2, bytes: 30 }), { status: 200 }),
    );
    const api = new TaggingApi(fetchMock);
    expect(await api.proxyCache()).toEqual({ count: 2, bytes: 30 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/proxies', undefined);
    expect(await api.clearProxyCache()).toEqual({ removed: 2, bytes: 30 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/proxies', { method: 'DELETE' });
  });

  it('reads the run preview and the current run, which may be null', async () => {
    const fetchMock = vi.fn(async (url: string) => new Response(JSON.stringify(url.includes('/preview') ? { files: 2 } : null), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    expect(await api.runPreview()).toEqual({ files: 2 });
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/preview?mode=pending', undefined);
    await api.runPreview('retag');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/preview?mode=retag', undefined);
    expect(await api.currentRun()).toBeNull();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/current', undefined);
  });

  it('starts, pauses, resumes and stops a run', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: 1 }), { status: 200 }));
    const api = new TaggingApi(fetchMock);
    await api.startRun();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs', expect.objectContaining({ method: 'POST', body: JSON.stringify({ mode: 'pending' }) }));
    await api.startRun('all');
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs', expect.objectContaining({ method: 'POST', body: JSON.stringify({ mode: 'all' }) }));
    await api.pauseRun();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/current/pause', expect.objectContaining({ method: 'POST' }));
    await api.resumeRun();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/current/resume', expect.objectContaining({ method: 'POST' }));
    await api.stopRun();
    expect(fetchMock).toHaveBeenLastCalledWith('/api/tagging/runs/current/stop', expect.objectContaining({ method: 'POST' }));
  });
});
