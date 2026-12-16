import { describe, expect, it, vi } from 'vitest';
import { WorkersApi } from './workersApi';

const mac = { id: 'ssh-1', name: 'Mac', kind: 'ssh', addresses: ['lan.example'], sshUser: 'andy', port: 22, ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process', position: 1, lastAddress: null, lastCheckedAt: null, lastCheckResult: null };
const settings = { name: 'Mac', addresses: ['lan.example'], sshUser: 'andy', port: 22, ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process' };

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('WorkersApi', () => {
  it('lists the workers from the production workers route', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json([mac]));
    expect(await new WorkersApi(fetchMock).list()).toEqual([mac]);
    expect(fetchMock).toHaveBeenCalledWith('/api/production/workers', undefined);
  });

  it('adds, edits and orders workers with the settings the server expects', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(json(mac, 201)).mockResolvedValueOnce(json(mac)).mockResolvedValueOnce(json([mac]));
    const api = new WorkersApi(fetchMock);
    await api.add(settings);
    await api.update('ssh-1', settings);
    await api.reorder(['ssh-1']);
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/production/workers', expect.objectContaining({ method: 'POST', body: JSON.stringify(settings) }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/production/workers/ssh-1', expect.objectContaining({ method: 'PUT', body: JSON.stringify(settings) }));
    expect(fetchMock).toHaveBeenNthCalledWith(3, '/api/production/workers/order', expect.objectContaining({ method: 'PUT', body: JSON.stringify({ ids: ['ssh-1'] }) }));
  });

  it('removes a worker, which answers with no body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    await new WorkersApi(fetchMock).removeWorker('ssh-1');
    expect(fetchMock).toHaveBeenCalledWith('/api/production/workers/ssh-1', { method: 'DELETE' });
  });

  it('checks a worker and returns what the check found', async () => {
    const check = { result: 'ok', message: 'Logged in', address: 'lan.example', checkedAt: '2026-12-14T10:00:00+00:00' };
    const fetchMock = vi.fn().mockResolvedValue(json(check));
    expect(await new WorkersApi(fetchMock).check('ssh-1')).toEqual(check);
    expect(fetchMock).toHaveBeenCalledWith('/api/production/workers/ssh-1/check', expect.objectContaining({ method: 'POST' }));
  });
});
