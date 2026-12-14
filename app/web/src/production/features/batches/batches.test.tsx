import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import type { BatchListItem } from '../../lib/types';
import { makeCard } from '../../test/fixtures';
import { BatchBoardPage } from './BatchBoardPage';
import { BatchSidebar } from './BatchSidebar';

const row = (over: Partial<BatchListItem>): BatchListItem => ({
  id: 1, name: 'Coach', inputFolder: '/in/coach', pipelineName: 'Join clips', runNumber: 2, runAt: null,
  folderCount: 2, approvedCount: 0, failedCount: 0, status: 'review', ...over,
});

const sidebar = (items: BatchListItem[], extra: Partial<React.ComponentProps<typeof BatchSidebar>> = {}) => (
  <BatchSidebar items={items} selectedId={1} onSelect={() => undefined} onNew={() => undefined} onToggleChoosing={() => undefined} {...extra} />
);

describe('BatchSidebar', () => {
  it('shows each batch as a slim row and selects the one clicked', () => {
    const onSelect = vi.fn();
    const items = [row({ id: 1, name: 'Coach', folderCount: 3, approvedCount: 1 }), row({ id: 2, name: 'Camera', status: 'running', failedCount: 1 })];
    render(sidebar(items, { onSelect }));
    expect(screen.getByRole('button', { name: 'Coach, Review' })).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('button', { name: 'Coach, Review' })).toHaveTextContent('3 cards · 1 approved');
    expect(screen.getByRole('button', { name: 'Camera, Running' })).toHaveTextContent('1 failed');
    expect(screen.queryByRole('button', { name: /^(Pause|Stop|Delete|Edit)/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Camera, Running' }));
    expect(onSelect).toHaveBeenCalledWith(items[1]);
  });

  it('shows checkboxes and no current batch while choosing', () => {
    render(sidebar([row({ id: 1, name: 'Coach' }), row({ id: 2, name: 'Camera' })], { chosen: new Set([2]), footer: <p>bar</p> }));
    expect(screen.getByRole('button', { name: 'Camera, Review' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Coach, Review' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: 'Coach, Review' })).not.toHaveAttribute('aria-current');
    expect(screen.getByText('bar')).toBeInTheDocument();
  });

  it('shows how a watching batch is doing under its name', () => {
    render(sidebar([row({ watching: true, watchLine: 'Watching · waiting for 2026-11-14_b to settle' })]));
    expect(screen.getByText('Watching · waiting for 2026-11-14_b to settle')).toBeInTheDocument();
  });

  it('offers Select and New batch', () => {
    const onNew = vi.fn();
    const onToggleChoosing = vi.fn();
    render(sidebar([], { onNew, onToggleChoosing }));
    fireEvent.click(screen.getByRole('button', { name: 'New batch' }));
    fireEvent.click(screen.getByRole('button', { name: 'Select' }));
    expect(onNew).toHaveBeenCalled();
    expect(onToggleChoosing).toHaveBeenCalled();
  });
});

afterEach(() => {
  window.location.hash = '';
});

function apiWith(cards: ReturnType<typeof makeCard>[]) {
  return {
    cards: vi.fn().mockResolvedValue(cards),
    batchDetail: vi.fn().mockResolvedValue({ batch: { id: 1, name: 'Coach Saturdays', inputFolder: '/in', steps: [], runOn: 'any', outputRoot: '/out', createdAt: '' }, passes: [] }),
    runAgain: vi.fn().mockResolvedValue({ batch: {}, passes: [] }),
    updateBatch: vi.fn().mockResolvedValue({}),
    defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [] }),
    pipelines: vi.fn().mockResolvedValue([]),
    batchActions: vi.fn().mockResolvedValue({ results: [] }),
    cardActions: vi.fn().mockResolvedValue({ results: [] }),
    checkWatch: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
    processWatchFolder: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
  };
}

describe('BatchBoardPage', () => {
  beforeEach(() => window.localStorage.clear());

  it('shows only the cards of its own batch', { tags: ['full'] }, async () => {
    const api = apiWith([
      makeCard({ name: 'Coach Saturdays', status: 'review', batchId: 1, passId: 11, folder: '/in/a' }),
      makeCard({ name: 'Camera A', status: 'queued', batchId: 2, passId: 21 }),
    ]);
    render(<BatchBoardPage api={api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Kanban' }));
    const review = await screen.findByRole('region', { name: 'Review' });
    expect(within(review).getByRole('button', { name: /Coach Saturdays/ })).toBeInTheDocument();
    expect(screen.queryByText('Camera A')).toBeNull();
  });

  it('shows the waiting line for a card whose worker is away, and checks that worker now', async () => {
    const api = apiWith([makeCard({ name: 'Coach Saturdays', status: 'queued', batchId: 1, passId: 11, waitingWorker: 'ssh-1' })]);
    const workers = {
      list: vi.fn().mockResolvedValue([{ id: 'ssh-1', name: 'Mac', kind: 'ssh', addresses: ['lan.example'], sshUser: 'andy', port: 22, ffmpegPath: '', ffprobePath: '', position: 1, lastAddress: null, lastCheckedAt: new Date(Date.now() - 20000).toISOString(), lastCheckResult: 'unreachable' }]),
      check: vi.fn().mockResolvedValue({ result: 'unreachable', message: 'No address answered', address: null, checkedAt: '' }),
    };
    render(<BatchBoardPage api={api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>} batchId={1} onDeleted={() => undefined} workers={workers} />);
    expect((await screen.findAllByText('Waiting for Mac · checked 20s ago')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: 'Check now' }));
    await waitFor(() => expect(workers.check).toHaveBeenCalledWith('ssh-1'));
  });

  it('runs the batch again from its own page', { tags: ['full'] }, async () => {
    const api = apiWith([makeCard({ name: 'Coach Saturdays', status: 'approved', batchId: 1, passId: 11 })]);
    render(<BatchBoardPage api={api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Run again' }));
    await waitFor(() => expect(api.runAgain).toHaveBeenCalledWith(1));
  });

  it('opens a card on the review page by its card id', { tags: ['full'] }, async () => {
    const api = apiWith([makeCard({ name: 'Coach Saturdays', status: 'review', batchId: 1, passId: 11 })]);
    render(<BatchBoardPage api={api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: /Coach Saturdays/ }));
    await waitFor(() => expect(window.location.hash).toBe('#/production/cards/11'));
  });
  it('shows the cards as a grid by default, newest first, with each status pill', { tags: ['full'] }, async () => {
    const api = apiWith([
      makeCard({ name: 'Older', status: 'queued', batchId: 1, passId: 11, folder: '/in/older' }),
      makeCard({ name: 'Newer', status: 'running', batchId: 1, passId: 12, folder: '/in/newer', stageTitle: 'Stage 2' }),
    ]);
    render(<BatchBoardPage api={api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>} batchId={1} onDeleted={() => undefined} />);
    expect(await screen.findByRole('button', { name: 'Grid' })).toHaveAttribute('aria-pressed', 'true');
    const names = screen.getAllByRole('button', { name: /, (Queued|Running)$/ }).map((button) => button.getAttribute('aria-label'));
    expect(names).toEqual(['Newer, Running', 'Older, Queued']);
  });

  it('lists the cards as full-width rows when List is chosen, and remembers the choice', { tags: ['full'] }, async () => {
    const api = apiWith([makeCard({ name: 'Coach Saturdays', status: 'review', batchId: 1, passId: 11, folder: '/in/a' })]);
    const props = { api: api as unknown as Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>, batchId: 1, onDeleted: () => undefined };
    const { unmount } = render(<BatchBoardPage {...props} />);
    fireEvent.click(await screen.findByRole('button', { name: 'List' }));
    expect(screen.getByRole('button', { name: 'Coach Saturdays, Ready' })).toHaveTextContent('Ready');
    expect(screen.queryByRole('region', { name: 'Review' })).toBeNull();
    unmount();
    render(<BatchBoardPage {...props} />);
    expect(await screen.findByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');
  });
});

