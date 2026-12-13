import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ProductionApi } from '../../lib/api';
import { listRowsFor, makeCard } from '../../test/fixtures';
import { ProductionPage } from './ProductionPage';

const batch = {
  id: 1, name: 'Youth', inputFolder: '/in', pipelineId: 6, steps: [], runOn: 'any', outputRoot: '/out', folderTemplate: '{{name}}-{{id}}', createdAt: '',
  autoRun: true, folderPattern: '^youth-\\d+$', watching: true, watchIntervalMinutes: 7, watchSettleMinutes: 3, watchMaxPerCheck: 4,
};

describe('ProductionPage duplicate batch', () => {
  it('opens the settings filled from the batch, creates nothing until Create, then shows the copy', async () => {
    const cards = [makeCard({ name: 'Youth', status: 'approved', batchId: 1, passId: 11 })];
    const api = {
      cards: vi.fn().mockResolvedValue(cards),
      batchList: vi.fn().mockResolvedValue(listRowsFor(cards)),
      defaults: vi.fn().mockResolvedValue({ outputRoot: '/out', workers: [] }),
      pipelines: vi.fn().mockResolvedValue([{ id: 6, name: 'Random Join' }]),
      batchDetail: vi.fn().mockResolvedValue({ batch, passes: [] }),
      previewFolders: vi.fn().mockResolvedValue({ matches: [] }),
      createBatches: vi.fn().mockResolvedValue({ created: [{ ...batch, id: 2 }], skipped: [] }),
    };
    const onSelect = vi.fn();
    render(<ProductionPage api={api as unknown as ProductionApi} batchId={1} onSelect={onSelect} />);

    const duplicate = await screen.findByRole('button', { name: 'Duplicate' });
    await waitFor(() => expect(duplicate).toBeEnabled());
    fireEvent.click(duplicate);
    const dialog = screen.getByRole('dialog', { name: 'Duplicate batch' });
    expect(within(dialog).getByDisplayValue('Youth copy')).toBeInTheDocument();
    expect(within(dialog).getByLabelText('Parent folder')).toHaveValue('/in');
    expect(within(dialog).getByLabelText('Folder name pattern (regular expression)')).toHaveValue('^youth-\\d+$');
    expect(api.createBatches).not.toHaveBeenCalled();

    fireEvent.change(within(dialog).getByLabelText('Folder name pattern (regular expression)'), { target: { value: '^kids-\\d+$' } });
    const create = within(dialog).getByRole('button', { name: 'Create batch and start watching' });
    await waitFor(() => expect(create).toBeEnabled(), { timeout: 3000 });
    fireEvent.click(create);
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(2));
    expect(api.createBatches).toHaveBeenCalledWith(expect.objectContaining({
      name: 'Youth copy', parentFolder: '/in', pattern: '^kids-\\d+$', pipelineId: 6, outputRoot: '/out', autoRun: true,
      watching: true, watchIntervalMinutes: 7, watchSettleMinutes: 3, watchMaxPerCheck: 4,
    }));
  });
});
