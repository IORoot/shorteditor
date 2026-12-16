import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Batch } from '../../lib/types';
import { EditBatchDialog } from './EditBatchDialog';

const batch: Batch = {
  id: 7, name: 'Coach', inputFolder: '/Volumes/Edit/Sat', steps: [], pipelineId: 1, runOn: 'any', outputRoot: '/Volumes/Edit/output',
  folderTemplate: '{{name}}-{{id}}', createdAt: '2026-11-20T10:00:00Z', autoRun: false,
  folderPattern: '^.+$', watching: false, watchIntervalMinutes: 5, watchSettleMinutes: 10, watchMaxPerCheck: 20,
};
const defaults = { outputRoot: '/out', workers: [{ id: 'local', label: 'This computer' }, { id: 'studio', label: 'Studio Mac' }] };
const pipelines = [{ id: 1, name: 'Join clips', stageCount: 5 }, { id: 2, name: 'Highlights', stageCount: 4 }];
const browse = vi.fn();
const workerDefaults = { outputRoot: '/out', workers: [{ id: 'local', label: 'This computer' }, { id: 'studio', label: 'Studio Mac' }, { id: 'pc', label: 'PC' }] };
const planned = { count: 2, totalBytes: 65, spaceNeeded: 72 };

function show(over: Partial<Parameters<typeof EditBatchDialog>[0]> = {}) {
  const props = { batch, defaults, pipelines, browse, busy: false, error: null, onSave: vi.fn(), onClose: vi.fn(), planMove: vi.fn().mockResolvedValue(planned), ...over };
  render(<EditBatchDialog {...props} />);
  return props;
}

describe('EditBatchDialog', () => {
  it('opens with everything the batch is set up with', () => {
    show();
    expect(screen.getByRole('dialog', { name: 'Edit batch' })).toBeInTheDocument();
    expect(screen.getByLabelText('Batch name')).toHaveValue('Coach');
    expect(screen.getByLabelText('Pipeline')).toHaveValue('1');
    expect(screen.queryByLabelText('Run on')).not.toBeInTheDocument();
    expect(screen.getByText(/A batch stays on the worker it was made on/)).toBeInTheDocument();
    expect(screen.getByLabelText('Output folder')).toHaveValue('/Volumes/Edit/output');
    expect(screen.getByLabelText('Folder name')).toHaveValue('{{name}}-{{id}}');
    expect(screen.getByRole('switch', { name: 'Auto run' })).not.toBeChecked();
    expect(screen.getByLabelText('Input folder')).toHaveValue('/Volumes/Edit/Sat');
  });

  it('shows an old batch set to Any as it is, without offering a choice', () => {
    show();
    expect(screen.getByText(/Any worker, files on the NAS disk/)).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: /Any/ })).not.toBeInTheDocument();
  });

  it('a normal batch on a worker offers the other workers, not this computer', () => {
    show({ batch: { ...batch, runOn: 'studio' }, defaults: workerDefaults });
    expect(screen.getByLabelText('Run on')).toHaveValue('studio');
    expect(screen.getByRole('option', { name: 'PC' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'This computer' })).not.toBeInTheDocument();
  });

  it.each([['pc'], ['fallback'], ['any']])('switches a process-on-worker batch to %s and saves it with the other edits', (choice) => {
    const props = show({ batch: { ...batch, runOn: 'studio', mode: 'process_on_worker' }, defaults: workerDefaults });
    expect(screen.getByLabelText('Run on')).toHaveValue('studio');
    expect(screen.queryByRole('option', { name: 'This computer' })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Run on'), { target: { value: choice } });
    fireEvent.change(screen.getByLabelText('Batch name'), { target: { value: 'Renamed' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ name: 'Renamed', runOn: choice });
    expect(props.planMove).not.toHaveBeenCalled();
  });

  it.each([['fallback'], ['any']])('switches a move back from a %s batch to one worker', (runOn) => {
    show({ batch: { ...batch, runOn, mode: 'process_on_worker' }, defaults: workerDefaults });
    fireEvent.click(screen.getByRole('switch', { name: 'Move back to a normal batch' }));
    expect(screen.getByLabelText('Run on')).toHaveValue('studio');
    expect(screen.queryByRole('option', { name: 'Fallback order' })).not.toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Any worker' })).not.toBeInTheDocument();
  });

  it('saves only what changed', () => {
    const props = show();
    fireEvent.change(screen.getByLabelText('Batch name'), { target: { value: 'Coach Tuesdays' } });
    fireEvent.change(screen.getByLabelText('Pipeline'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('switch', { name: 'Auto run' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ name: 'Coach Tuesdays', pipelineId: 2, autoRun: true });
  });

  it('sends the output folder and folder name when they change', () => {
    const props = show();
    fireEvent.change(screen.getByLabelText('Output folder'), { target: { value: '/Volumes/Edit/results' } });
    fireEvent.change(screen.getByLabelText('Folder name'), { target: { value: 'b-{{id}}' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ outputRoot: '/Volumes/Edit/results', folderTemplate: 'b-{{id}}' });
  });

  it('sends the input folder when it changes', () => {
    const props = show();
    fireEvent.change(screen.getByLabelText('Input folder'), { target: { value: '/Volumes/Edit/Sun' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ inputFolder: '/Volumes/Edit/Sun' });
  });

  it('keeps Save off for an empty name, shows the server message, and closes on Cancel', () => {
    const props = show({ error: 'This batch is waiting or running.' });
    expect(screen.getByRole('alert')).toHaveTextContent('waiting or running');
    fireEvent.change(screen.getByLabelText('Batch name'), { target: { value: '  ' } });
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(props.onClose).toHaveBeenCalled();
  });

  it('switches watching on, with its timing, for a batch made from subfolders', () => {
    const props = show();
    expect(screen.getByRole('switch', { name: 'Keep watching this folder' })).not.toBeChecked();
    expect(screen.queryByLabelText('Check every (minutes)')).toBeNull();
    fireEvent.click(screen.getByRole('switch', { name: 'Keep watching this folder' }));
    expect(screen.getByLabelText('Check every (minutes)')).toHaveValue('5');
    fireEvent.change(screen.getByLabelText('Check every (minutes)'), { target: { value: '15' } });
    fireEvent.change(screen.getByLabelText('Wait until nothing has changed for (minutes)'), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText('Most new folders per check'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ watching: true, watchIntervalMinutes: 15, watchSettleMinutes: 3, watchMaxPerCheck: 7 });
  });

  it('shows the watch settings of a batch that is already watching, and switches it off', () => {
    const props = show({ batch: { ...batch, watching: true, watchIntervalMinutes: 9 } });
    expect(screen.getByRole('switch', { name: 'Keep watching this folder' })).toBeChecked();
    expect(screen.getByLabelText('Check every (minutes)')).toHaveValue('9');
    fireEvent.click(screen.getByRole('switch', { name: 'Keep watching this folder' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(props.onSave).toHaveBeenCalledWith({ watching: false });
  });

  it('keeps Save off for a timing number the server would refuse', () => {
    show({ batch: { ...batch, watching: true } });
    fireEvent.change(screen.getByLabelText('Check every (minutes)'), { target: { value: '0' } });
    expect(screen.getByText('Use a whole number from 1 to 1440')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });

  it('says a batch of one folder cannot watch, and offers no switch', () => {
    show({ batch: { ...batch, folderPattern: null } });
    expect(screen.queryByRole('switch', { name: 'Keep watching this folder' })).toBeNull();
    expect(screen.getByText(/Only a batch made from subfolders can watch/)).toBeInTheDocument();
  });

  describe('moving a batch to another worker', () => {
    it('a normal batch changing its worker asks for a NAS output folder and hides its worker input folder', () => {
      show({ batch: { ...batch, runOn: 'studio' }, defaults: workerDefaults });
      fireEvent.change(screen.getByLabelText('Run on'), { target: { value: 'pc' } });
      expect(screen.getByLabelText('Output folder on the NAS')).toBeInTheDocument();
      expect(screen.queryByLabelText('Input folder')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
      fireEvent.change(screen.getByLabelText('Output folder on the NAS'), { target: { value: '/nas/out' } });
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
    });

    it('shows the amount to copy first, and saves only after Confirm move', async () => {
      const props = show({ batch: { ...batch, runOn: 'studio' }, defaults: workerDefaults });
      fireEvent.change(screen.getByLabelText('Run on'), { target: { value: 'pc' } });
      fireEvent.change(screen.getByLabelText('Output folder on the NAS'), { target: { value: '/nas/out' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));

      expect(await screen.findByText(/copies 2 files, 65 B in all/)).toBeInTheDocument();
      expect(props.planMove).toHaveBeenCalledWith({ runOn: 'pc', outputRoot: '/nas/out' });
      expect(props.onSave).not.toHaveBeenCalled();

      fireEvent.click(screen.getByRole('button', { name: 'Confirm move' }));
      expect(props.onSave).toHaveBeenCalledWith({}, { runOn: 'pc', outputRoot: '/nas/out' });
    });

    it('a process-on-worker batch moves back to a normal batch on chosen worker folders', async () => {
      const onWorker = { ...batch, mode: 'process_on_worker' as const, runOn: 'studio', inputFolder: '/nas/source', outputRoot: '/nas/out' };
      const props = show({ batch: onWorker, defaults: workerDefaults });
      expect(screen.getByLabelText('Run on')).toHaveValue('studio');

      fireEvent.click(screen.getByRole('switch', { name: 'Move back to a normal batch' }));
      expect(screen.getByLabelText('Run on')).toHaveValue('studio');
      fireEvent.change(screen.getByLabelText('Input folder on the worker'), { target: { value: '/Volumes/Studio/in' } });
      fireEvent.change(screen.getByLabelText('Output folder on the worker'), { target: { value: '/Volumes/Studio/out' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));

      expect(await screen.findByText(/copies 2 files, 65 B in all/)).toBeInTheDocument();
      expect(props.planMove).toHaveBeenCalledWith({ runOn: 'studio', inputFolder: '/Volumes/Studio/in', outputRoot: '/Volumes/Studio/out' });
      expect(props.onSave).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'Confirm move' }));
      expect(props.onSave).toHaveBeenCalledWith({}, { runOn: 'studio', inputFolder: '/Volumes/Studio/in', outputRoot: '/Volumes/Studio/out' });
    });

    it('shows the refusal in the dialog and does not save', async () => {
      const planMove = vi.fn().mockRejectedValue(new Error('The destination needs 72 bytes free to take this move, but has 10'));
      const props = show({ batch: { ...batch, runOn: 'studio' }, defaults: workerDefaults, planMove });
      fireEvent.change(screen.getByLabelText('Run on'), { target: { value: 'pc' } });
      fireEvent.change(screen.getByLabelText('Output folder on the NAS'), { target: { value: '/nas/out' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));

      expect(await screen.findByRole('alert')).toHaveTextContent('needs 72 bytes free');
      expect(props.onSave).not.toHaveBeenCalled();
    });

    it('shows a refusal from the move itself in the dialog', async () => {
      show({ batch: { ...batch, runOn: 'studio' }, defaults: workerDefaults, error: 'This batch is waiting or running. Pause or stop it first' });
      expect(screen.getByRole('alert')).toHaveTextContent('waiting or running');
    });
  });
});
