import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import type { BatchCard } from '../../lib/types';
import { listRowsFor, makeCard } from '../../test/fixtures';
import { ProductionPage } from './ProductionPage';

let defaultsOverride: (() => Promise<unknown>) | null = null;
let onSelect = vi.fn();

function setup(first: BatchCard[], ...rest: BatchCard[][]) {
  const cards = vi.fn().mockResolvedValueOnce(first);
  rest.forEach((list) => cards.mockResolvedValueOnce(list));
  cards.mockResolvedValue(rest.length ? rest[rest.length - 1] : first);
  const batchList = vi.fn(() => cards().then(listRowsFor));
  const api = {
    batchList,
    cards: vi.fn(() => cards()),
    batchActions: vi.fn().mockResolvedValue({ results: [] }),
    cardActions: vi.fn().mockResolvedValue({ results: [] }),
    deleteBatches: vi.fn(),
    previewFolders: vi.fn(),
    updateBatch: vi.fn(),
    approve: vi.fn().mockResolvedValue({}),
    runAgain: vi.fn().mockResolvedValue({}),
    resolve: vi.fn().mockResolvedValue({}),
    defaults: vi.fn(() => (defaultsOverride ? defaultsOverride() : Promise.resolve({ outputRoot: '/out', workers: [] }))),
    createBatch: vi.fn().mockResolvedValue({}),
    pipelines: vi.fn().mockResolvedValue([{ id: 1, name: 'Join clips', stageCount: 5 }]),
    outputUrl: (id: number) => `/api/production/passes/${id}/output`,
    batchDetail: vi.fn().mockResolvedValue({ batch: {}, passes: [] }),
    passLog: vi.fn().mockResolvedValue({ lines: [], entries: [] }),
  };
  render(<ProductionPage api={api as unknown as ProductionApi} batchId={null} onSelect={onSelect} />);
  return api;
}

afterEach(() => {
  vi.useRealTimers();
  defaultsOverride = null;
  onSelect = vi.fn();
});

describe('ProductionPage new batch', () => {
  it('leaves a half-filled New batch form alone when a refresh arrives', { tags: ['full'] }, async () => {
    vi.useFakeTimers();
    setup([makeCard({ name: 'H', status: 'running', stageTitle: 'Scan folder', stagePosition: 1, batchId: 8 })]);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(within(screen.getByRole('complementary', { name: 'Batches' })).getByRole('button', { name: 'New batch' }));
    fireEvent.change(screen.getByLabelText('Batch name'), { target: { value: 'Half typed' } });
    await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
    expect(screen.getByLabelText('Batch name')).toHaveValue('Half typed');
  });

  it('asks the server for the defaults again if the first try failed', { tags: ['full'] }, async () => {
    let calls = 0;
    defaultsOverride = () => (++calls === 1 ? Promise.reject(new Error('restarting')) : Promise.resolve({ outputRoot: '/out', workers: [{ id: 'local', label: 'This computer' }] }));
    const api = setup([makeCard({ name: 'I', status: 'queued' })]);
    fireEvent.click(await within(await screen.findByRole('complementary', { name: 'Batches' })).findByRole('button', { name: 'New batch' }));
    await act(async () => undefined);
    // the page's own first try, the open batch's copy, and the retry when New batch opens
    expect(api.defaults).toHaveBeenCalledTimes(3);
  });
});
