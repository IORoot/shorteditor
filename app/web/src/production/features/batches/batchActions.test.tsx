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
    moveBatch: vi.fn(),
    planMove: vi.fn(),
    defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [] }),
    pipelines: vi.fn().mockResolvedValue([]),
    batchActions: vi.fn().mockResolvedValue({ results: [{ id: 1, ok: true, message: 'Paused 2 cards' }] }),
    cardActions: vi.fn().mockResolvedValue({ results: [{ id: 11, ok: true, message: 'Paused' }, { id: 12, ok: false, message: 'A approved card cannot be paused' }] }),
    checkWatch: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
    processWatchFolder: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
  };
}

type Api = Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'moveBatch' | 'planMove' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>;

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

  it('checks a watching batch now and says what it added and what is still settling', async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11 })]);
    api.batchDetail = vi.fn().mockResolvedValue({ batch: { id: 1, name: 'Coach', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '', watching: true, watchWaiting: [] }, passes: [] });
    api.checkWatch = vi.fn().mockResolvedValue({ created: 1, waiting: ['/in/2026-11-08_b'], error: null });
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Check now' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Added 1 card. Still settling: 2026-11-08_b.');
    expect(api.checkWatch).toHaveBeenCalledWith(1);
  });

  it('shows a ghost card for each folder still settling, and Process now adds that folder', async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11 })]);
    api.batchDetail = vi.fn().mockResolvedValue({ batch: { id: 1, name: 'Coach', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '', watching: true, watchWaiting: ['/in/2026-11-08_b'] }, passes: [] });
    api.processWatchFolder = vi.fn().mockResolvedValue({ created: 1, waiting: [], error: null });
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    const ghost = await screen.findByLabelText('2026-11-08_b, not processed yet');
    // in the same grid as the real cards, not in a section of its own
    expect(ghost.parentElement).toContainElement(await screen.findByRole('button', { name: /Coach, Queued/ }));
    fireEvent.click(within(ghost).getByRole('button', { name: 'Process now' }));
    await waitFor(() => expect(api.processWatchFolder).toHaveBeenCalledWith(1, '/in/2026-11-08_b'));
  });

  it('has no checkbox for settling: waiting folders are ghost cards only', async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11 })]);
    api.batchDetail = vi.fn().mockResolvedValue({ batch: { id: 1, name: 'Coach', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '', watching: true, watchWaiting: [] }, passes: [] });
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    await screen.findByRole('button', { name: 'Check now' });
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('does not offer Check now for a batch that is not watching', async () => {
    const api = apiWith([makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11 })]);
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    await screen.findByRole('button', { name: 'Edit' });
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull();
  });

  it('selects every card with Select all, and none with Select none', async () => {
    const api = apiWith([
      makeCard({ name: 'Coach', status: 'queued', batchId: 1, passId: 11, folder: '/in/class-1' }),
      makeCard({ name: 'Coach', status: 'approved', batchId: 1, passId: 12, folder: '/in/class-2' }),
    ]);
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Select cards' }));
    const bar = screen.getByRole('toolbar', { name: 'Chosen cards' });
    fireEvent.click(within(bar).getByRole('button', { name: 'Select all' }));
    expect(bar).toHaveTextContent('2 chosen');
    expect(within(bar).getByRole('button', { name: 'Select all' })).toBeDisabled();
    fireEvent.click(within(bar).getByRole('button', { name: 'Select none' }));
    expect(bar).toHaveTextContent('Click the cards to choose them');
    expect(within(bar).getByRole('button', { name: 'Select none' })).toBeDisabled();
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
    api.batchDetail.mockResolvedValue({ batch: { id: 1, name: 'Coach', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', folderTemplate: '{{name}}-{{id}}', createdAt: '', autoRun: false }, passes: [] });
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={onDeleted} />);
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Edit batch' })).getByRole('button', { name: 'Delete batch' }));
    expect(api.batchActions).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('dialog', { name: /Delete/ })).getByRole('button', { name: 'Delete batch' }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalled());
    expect(api.batchActions).toHaveBeenCalledWith([1], 'delete');
  });
});
