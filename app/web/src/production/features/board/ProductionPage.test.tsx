import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeCard, listRowsFor } from '../../test/fixtures';
import { ProductionPage } from './ProductionPage';
import type { ProductionApi } from '../../lib/api';
import type { BatchCard } from '../../lib/types';

export const apiOf = (cards: () => Promise<BatchCard[]>) => ({
  batchList: vi.fn(async () => listRowsFor(await cards())),
  cards: vi.fn(() => cards()),
  batchDetail: vi.fn(async (id: number) => ({ batch: { id, name: `Detail ${id}`, inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '' }, passes: [] })),
  defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [] }),
  pipelines: vi.fn().mockResolvedValue([{ id: 1, name: 'Join clips', stageCount: 5 }]),
  batchActions: vi.fn().mockResolvedValue({ results: [{ id: 1, ok: true, message: 'Deleted' }] }),
  cardActions: vi.fn().mockResolvedValue({ results: [] }),
  deleteBatches: vi.fn().mockResolvedValue({ deleted: 1 }),
  createBatches: vi.fn(),
  runAgain: vi.fn(),
  updateBatch: vi.fn(),
  previewFolders: vi.fn(),
}) as unknown as ProductionApi & { batchDetail: ReturnType<typeof vi.fn>; batchActions: ReturnType<typeof vi.fn> };

const sidebar = () => within(screen.getByRole('complementary', { name: 'Batches' }));
const page = (api: ReturnType<typeof apiOf>, batchId: number | null = null, onSelect: (id: number | null) => void = () => undefined) =>
  render(<ProductionPage api={api} batchId={batchId} onSelect={onSelect} />);

describe('ProductionPage', () => {
  it('lists the batches in the sidebar once loaded', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'Coach Saturdays', status: 'review', batchId: 1 }), makeCard({ name: 'Camera A', status: 'queued', batchId: 2 })]);
    page(apiOf(cards));
    expect(sidebar().getByRole('status')).toHaveTextContent('Loading');
    expect(await sidebar().findByRole('button', { name: 'Coach Saturdays, Review' })).toBeInTheDocument();
    expect(sidebar().getByRole('button', { name: 'Camera A, Queued' })).toBeInTheDocument();
  });

  it('puts the page title above the sidebar, in the header across the page, and the batch name inside the page', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1 })]);
    page(apiOf(cards), 1);
    const heading = await screen.findByRole('heading', { name: 'Production', level: 1 });
    expect(await within(screen.getByRole('main')).findByRole('heading', { name: 'Detail 1', level: 2 })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Detail 1', level: 1 })).not.toBeInTheDocument();
    const side = screen.getByRole('complementary', { name: 'Batches' });
    expect(heading.compareDocumentPosition(side) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(side).not.toContainElement(heading);
    expect(screen.getByRole('main')).not.toContainElement(heading);
  });

  it('shows the first batch when the address names none', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1 }), makeCard({ name: 'B', batchId: 2 })]);
    const api = apiOf(cards);
    const onSelect = vi.fn();
    page(api, null, onSelect);
    expect(await screen.findByRole('heading', { name: 'Detail 1', level: 2 })).toBeInTheDocument();
    expect(sidebar().getByRole('button', { name: 'A, Queued' })).toHaveAttribute('aria-current', 'true');
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('shows the batch the address names, and the first one when that batch is gone', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1 }), makeCard({ name: 'B', batchId: 2 })]);
    const first = page(apiOf(cards), 2);
    expect(await screen.findByRole('heading', { name: 'Detail 2', level: 2 })).toBeInTheDocument();
    expect(sidebar().getByRole('button', { name: 'B, Queued' })).toHaveAttribute('aria-current', 'true');
    first.unmount();
    page(apiOf(cards), 99);
    expect(await screen.findByRole('heading', { name: 'Detail 1', level: 2 })).toBeInTheDocument();
  });

  it('puts the clicked batch in the address instead of changing it itself', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1 }), makeCard({ name: 'B', batchId: 2 })]);
    const onSelect = vi.fn();
    page(apiOf(cards), 1, onSelect);
    fireEvent.click(await sidebar().findByRole('button', { name: 'B, Queued' }));
    expect(onSelect).toHaveBeenCalledWith(2);
  });

  it('shows only the cards of the selected batch beside the sidebar', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'Own card', batchId: 1, passId: 11, status: 'review' }), makeCard({ name: 'Other card', batchId: 2, passId: 21 })]);
    page(apiOf(cards), 1);
    expect(await within(screen.getByRole('main')).findByRole('button', { name: /Own card/ })).toBeInTheDocument();
    expect(within(screen.getByRole('main')).queryByRole('button', { name: /Other card/ })).toBeNull();
  });

  it('shows the empty state with a New batch button', { tags: ['full'] }, async () => {
    page(apiOf(vi.fn().mockResolvedValue([])));
    expect(await screen.findByText('No batches yet. Create one to start.')).toBeInTheDocument();
  });

  it('shows the error with a Retry button that loads again', { tags: ['full'] }, async () => {
    const cards = vi.fn().mockRejectedValueOnce(new Error('Couldn’t reach the backend')).mockResolvedValue([makeCard({ name: 'Back again' })]);
    page(apiOf(cards));
    expect(await screen.findByRole('alert')).toHaveTextContent('Couldn’t reach the backend');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await sidebar().findByRole('button', { name: 'Back again, Queued' })).toBeInTheDocument();
  });

  it('tells the user when the list on screen may be out of date', { tags: ['full'] }, async () => {
    vi.useFakeTimers();
    try {
      const cards = vi.fn().mockResolvedValueOnce([makeCard({ name: 'Still here', status: 'running' })]).mockRejectedValue(new Error('offline'));
      page(apiOf(cards));
      await vi.advanceTimersByTimeAsync(2100);
      expect(sidebar().getByRole('button', { name: 'Still here, Running' })).toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent('Showing the last list');
    } finally {
      vi.useRealTimers();
    }
  });

  it('opens the new batch dialog from the New batch button and closes it again', async () => {
    page(apiOf(vi.fn().mockResolvedValue([])));
    fireEvent.click(await sidebar().findByRole('button', { name: 'New batch' }));
    expect(screen.getByRole('dialog', { name: 'New batch' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog', { name: 'New batch' })).toBeNull();
  });

  it('moves to the next batch down when the selected one is deleted from its page', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1, status: 'review' }), makeCard({ name: 'B', batchId: 2, status: 'review' }), makeCard({ name: 'C', batchId: 3 })]);
    const api = apiOf(cards);
    const onSelect = vi.fn();
    page(api, 2, onSelect);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete batch' }));
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(3));
  });

  it('moves to the batch above when the last one is deleted, and to nothing when none is left', async () => {
    const two = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1, status: 'review' }), makeCard({ name: 'B', batchId: 2, status: 'review' })]);
    const onSelect = vi.fn();
    const first = page(apiOf(two), 2, onSelect);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete batch' }));
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(1));
    first.unmount();
    const one = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1, status: 'review' })]);
    const onSelectLast = vi.fn();
    page(apiOf(one), 1, onSelectLast);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete batch' }));
    await waitFor(() => expect(onSelectLast).toHaveBeenCalledWith(null));
  });

  it('refreshes the sidebar after an action in the batch page', async () => {
    const cards = vi.fn().mockResolvedValue([makeCard({ name: 'A', batchId: 1, status: 'queued' })]);
    const api = apiOf(cards);
    page(api, 1);
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(api.batchActions).toHaveBeenCalledWith([1], 'pause'));
    await waitFor(() => expect((api.batchList as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(1));
  });
});
