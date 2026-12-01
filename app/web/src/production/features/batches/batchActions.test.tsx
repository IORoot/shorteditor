import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import { makeCard } from '../../test/fixtures';
import { BatchBoardPage } from './BatchBoardPage';

function apiWith(cards: ReturnType<typeof makeCard>[]) {
  return {
    cards: vi.fn().mockResolvedValue(cards),
    batchDetail: vi.fn().mockResolvedValue({ batch: { id: 1, name: 'Coach', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '' }, passes: [] }),
    runAgain: vi.fn().mockResolvedValue({ batch: {}, passes: [] }),
    updateBatch: vi.fn().mockResolvedValue({}),
    defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [] }),
    pipelines: vi.fn().mockResolvedValue([]),
    batchActions: vi.fn().mockResolvedValue({ results: [{ id: 1, ok: true, message: 'Paused 2 cards' }] }),
    cardActions: vi.fn().mockResolvedValue({ results: [{ id: 11, ok: true, message: 'Paused' }, { id: 12, ok: false, message: 'A approved card cannot be paused' }] }),
  };
}

type Api = Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions'>;

describe('BatchBoardPage actions', () => {
  it('chooses cards on the board and pauses them together', { tags: ['full'] }, async () => {
    const api = apiWith([
      makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11, folder: '/in/class-1' }),
      makeCard({ name: 'Coach', status: 'approved', batchId: 1, passId: 12, folder: '/in/class-2' }),
    ]);
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Select cards' }));
    fireEvent.click(screen.getByRole('button', { name: /Coach, Queued/ }));
    fireEvent.click(screen.getByRole('button', { name: /Coach, Approved/ }));
    expect(screen.getByRole('toolbar', { name: 'Chosen cards' })).toHaveTextContent('2 chosen');
    fireEvent.click(within(screen.getByRole('toolbar', { name: 'Chosen cards' })).getByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(api.cardActions).toHaveBeenCalledWith([11, 12], 'pause'));
    expect(await screen.findByRole('status')).toHaveTextContent('1 done, 1 not done');
    expect(screen.getByText('A approved card cannot be paused')).toBeInTheDocument();
  });

  it('asks before deleting chosen cards', { tags: ['full'] }, async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'review', batchId: 1, passId: 11, folder: '/in/class-1' })]);
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Select cards' }));
    fireEvent.click(screen.getByRole('button', { name: /Coach, Ready/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete 1' }));
    expect(api.cardActions).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog', { name: 'Delete 1 card?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete card' }));
    await waitFor(() => expect(api.cardActions).toHaveBeenCalledWith([11], 'delete'));
  });

  it('pauses the whole batch from its own header', { tags: ['full'] }, async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11 })]);
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(api.batchActions).toHaveBeenCalledWith([1], 'pause'));
  });

  it('deletes the batch only after the confirmation, then tells the page', { tags: ['full'] }, async () => {
    const onDeleted = vi.fn();
    const api = apiWith([makeCard({ name: 'Coach', status: 'review', batchId: 1, passId: 11 })]);
    api.batchActions.mockResolvedValue({ results: [{ id: 1, ok: true, message: 'Deleted' }] });
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={onDeleted} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    expect(api.batchActions).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete batch' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalled());
    expect(api.batchActions).toHaveBeenCalledWith([1], 'delete');
  });
});
