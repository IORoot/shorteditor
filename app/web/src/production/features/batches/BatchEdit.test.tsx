import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import { makeCard } from '../../test/fixtures';
import { BatchBoardPage } from './BatchBoardPage';

afterEach(() => {
  window.location.hash = '';
});

const batch = { id: 1, name: 'Coach Saturdays', inputFolder: '/in', pipelineId: 1, steps: [], runOn: 'any', outputRoot: '/out', folderTemplate: '{{name}}-{{id}}', createdAt: '', autoRun: false };

function apiWith() {
  return {
    cards: vi.fn().mockResolvedValue([makeCard({ name: 'Coach Saturdays', status: 'approved', batchId: 1, passId: 11 })]),
    batchDetail: vi.fn().mockResolvedValue({ batch, passes: [] }),
    runAgain: vi.fn(),
    updateBatch: vi.fn().mockResolvedValue(batch),
    moveBatch: vi.fn(),
    planMove: vi.fn(),
    defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [{ id: 'local', label: 'This computer' }] }),
    pipelines: vi.fn().mockResolvedValue([{ id: 1, name: 'Join clips', stageCount: 5 }, { id: 2, name: 'Highlights', stageCount: 4 }]),
    batchActions: vi.fn().mockResolvedValue({ results: [] }),
    cardActions: vi.fn().mockResolvedValue({ results: [] }),
    checkWatch: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
    processWatchFolder: vi.fn().mockResolvedValue({ created: 0, waiting: [], error: null }),
  };
}
type Api = Pick<ProductionApi, 'cards' | 'batchDetail' | 'runAgain' | 'updateBatch' | 'moveBatch' | 'planMove' | 'defaults' | 'pipelines' | 'batchActions' | 'cardActions' | 'checkWatch' | 'processWatchFolder'>;

describe('editing a batch from its board', () => {
  it('Edit opens the whole batch in a dialog, not a panel above the cards, and saves what changed', async () => {
    const api = apiWith();
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    expect(await screen.findByRole('dialog', { name: 'Edit batch' })).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Edit batch' })).toBeNull();
    await waitFor(() => expect((screen.getByLabelText('Pipeline') as HTMLSelectElement).options.length).toBe(3));
    fireEvent.change(screen.getByLabelText('Pipeline'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Batch name'), { target: { value: 'Coach Tuesdays' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.updateBatch).toHaveBeenCalledWith(1, { name: 'Coach Tuesdays', pipelineId: 2 }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Edit batch' })).toBeNull());
  });

  it('has no Auto run switch in its header: Auto run is set in the dialog', async () => {
    const api = apiWith();
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    const dialog = await screen.findByRole('dialog', { name: 'Edit batch' });
    expect(screen.getAllByRole('switch', { name: 'Auto run' })).toHaveLength(1);
    fireEvent.click(within(dialog).getByRole('switch', { name: 'Auto run' }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.updateBatch).toHaveBeenCalledWith(1, { autoRun: true }));
  });

  it('keeps the dialog open with the server message when the save is refused', async () => {
    const api = apiWith();
    api.updateBatch.mockRejectedValue(new Error('This batch is waiting or running.'));
    render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.change(await screen.findByLabelText('Batch name'), { target: { value: 'X' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('waiting or running');
    expect(screen.getByRole('dialog', { name: 'Edit batch' })).toBeInTheDocument();
  });
});

/** Opens Edit on a batch running on Studio Mac, renames it, and asks to move it to PC with a NAS output folder. Stops at the Confirm move step. */
async function editAndMoveToPc(api: ReturnType<typeof apiWith>) {
  api.defaults.mockResolvedValue({ outputRoot: '/out', workers: [{ id: 'studio', label: 'Studio Mac' }, { id: 'pc', label: 'PC' }] });
  api.batchDetail.mockResolvedValue({ batch: { ...batch, runOn: 'studio' }, passes: [] });
  api.planMove.mockResolvedValue({ count: 2, totalBytes: 65, spaceNeeded: 72 });
  render(<BatchBoardPage api={api as unknown as Api} batchId={1} onDeleted={() => undefined} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
  const dialog = await screen.findByRole('dialog', { name: 'Edit batch' });
  await waitFor(() => expect(within(dialog).getByRole('option', { name: 'PC' })).toBeInTheDocument());
  fireEvent.change(within(dialog).getByLabelText('Batch name'), { target: { value: 'Coach Tuesdays' } });
  fireEvent.change(within(dialog).getByLabelText('Run on'), { target: { value: 'pc' } });
  fireEvent.change(within(dialog).getByLabelText('Output folder on the NAS'), { target: { value: '/nas/out' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
  fireEvent.click(await within(dialog).findByRole('button', { name: 'Confirm move' }));
  return dialog;
}

describe('saving a batch move with other edits', () => {
  it('does not move the batch when saving the other edits is refused', async () => {
    const api = apiWith();
    api.updateBatch.mockRejectedValue(new Error('This batch is waiting or running.'));
    const dialog = await editAndMoveToPc(api);
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('waiting or running');
    expect(api.moveBatch).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: 'Edit batch' })).toBeInTheDocument();
  });

  it('shows the refusal of a move after the other edits saved, keeps them, and a retry moves the batch', async () => {
    const api = apiWith();
    api.moveBatch.mockRejectedValueOnce(new Error('The destination has no room.')).mockResolvedValueOnce(batch);
    const dialog = await editAndMoveToPc(api);
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('no room');
    expect(api.updateBatch).toHaveBeenCalledWith(1, { name: 'Coach Tuesdays' });
    expect(within(dialog).getByLabelText('Batch name')).toHaveValue('Coach Tuesdays');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm move' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Edit batch' })).toBeNull());
    expect(api.moveBatch).toHaveBeenCalledTimes(2);
  });
});
