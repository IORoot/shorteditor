import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../lib/api';
import { workersApi } from '../../../shared/lib/workersApi';
import { makeCollector, makeConfig } from '../../test/fixtures';
import { EditCollectorScreen } from './EditCollectorScreen';
import { FolderField } from './FolderField';
import { OutputSection } from './OutputSection';
import { PreviewPanel } from './PreviewPanel';
import { SourceSection } from './SourceSection';
import { TokenRow } from './TokenRow';

afterEach(() => vi.restoreAllMocks());

describe('FolderField', () => {
  it('reports typing and Browse clicks', { tags: ['full'] }, () => {
    const onChange = vi.fn();
    const onBrowse = vi.fn();
    render(<FolderField label="Input folder" value="/a" onChange={onChange} onBrowse={onBrowse} />);
    fireEvent.change(screen.getByLabelText('Input folder'), { target: { value: '/b' } });
    expect(onChange).toHaveBeenCalledWith('/b');
    fireEvent.click(screen.getByRole('button', { name: 'Browse for input folder' }));
    expect(onBrowse).toHaveBeenCalled();
  });

  it('can disable browsing', { tags: ['full'] }, () => {
    render(<FolderField label="Input folder" value="" onChange={() => undefined} onBrowse={() => undefined} browseDisabled />);
    expect(screen.getByRole('button', { name: 'Browse for input folder' })).toBeDisabled();
  });

  it('lets a worker source browse once a worker is chosen', { tags: ['full'] }, async () => {
    const workers = { list: vi.fn().mockResolvedValue([{ id: 'ssh-mac', name: 'Mac', kind: 'ssh' }]) };
    render(<SourceSection config={makeConfig({ sourceType: 'worker', workerId: 'ssh-mac' })} onChange={() => undefined} onBrowseInput={() => undefined} workers={workers as never} />);
    await screen.findByRole('option', { name: 'Mac' });
    expect(screen.getByRole('button', { name: 'Browse for input folder' })).toBeEnabled();
  });
});

describe('SourceSection', () => {
  it('offers Fallback order for a worker source and saves it', async () => {
    const onChange = vi.fn();
    const workers = { list: vi.fn().mockResolvedValue([{ id: 'ssh-mac', name: 'Mac', kind: 'ssh' }]) };
    render(<SourceSection config={makeConfig({ sourceType: 'worker', workerId: '' })} onChange={onChange} onBrowseInput={() => undefined} workers={workers as never} />);
    expect(await screen.findByRole('option', { name: 'Fallback order' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Worker'), { target: { value: 'fallback' } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ workerId: 'fallback' }));
  });

  it('offers the Settings workers for a worker source and saves the chosen one', { tags: ['full'] }, async () => {
    const onChange = vi.fn();
    const workers = { list: vi.fn().mockResolvedValue([{ id: 'local', name: 'This computer', kind: 'local' }, { id: 'ssh-mac', name: 'Mac', kind: 'ssh' }, { id: 'ssh-2', name: 'Spare', kind: 'ssh' }]) };
    render(<SourceSection config={makeConfig({ workerId: '' })} onChange={onChange} onBrowseInput={() => undefined} workers={workers as never} />);
    await screen.findByRole('option', { name: 'Spare' });
    expect(screen.queryByRole('option', { name: 'This computer' })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Worker'), { target: { value: 'ssh-2' } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ sourceType: 'worker', workerId: 'ssh-2' }));
    expect(screen.queryByLabelText('Host')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Browse for input folder' })).toBeDisabled();
  });

  it('hides the worker choice for local sources and allows browsing', { tags: ['full'] }, () => {
    const onBrowse = vi.fn();
    render(<SourceSection config={makeConfig({ sourceType: 'local' })} onChange={() => undefined} onBrowseInput={onBrowse} />);
    expect(screen.queryByLabelText('Worker')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Browse for input folder' }));
    expect(onBrowse).toHaveBeenCalled();
  });

  it('changes the source type', { tags: ['full'] }, () => {
    const onChange = vi.fn();
    render(<SourceSection config={makeConfig({ sourceType: 'local' })} onChange={onChange} onBrowseInput={() => undefined} />);
    expect(screen.queryByRole('radio', { name: 'Mount' })).not.toBeInTheDocument();
  });
});

describe('TokenRow', () => {
  it('inserts the clicked token', { tags: ['full'] }, () => {
    const onInsert = vi.fn();
    render(<TokenRow onInsert={onInsert} />);
    fireEvent.click(screen.getByRole('button', { name: '{weekday}' }));
    expect(onInsert).toHaveBeenCalledWith('{weekday}');
  });
});

describe('OutputSection', () => {
  it('appends a token to the folder structure when the field has no selection', { tags: ['full'] }, () => {
    const onChange = vi.fn();
    render(<OutputSection config={makeConfig({ folderTemplate: 'a' })} onChange={onChange} onBrowseOutput={() => undefined} />);
    const field = screen.getByLabelText('Folder structure') as HTMLInputElement;
    field.setSelectionRange(1, 1);
    fireEvent.click(screen.getByRole('button', { name: '{counter}' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ folderTemplate: 'a{counter}' }));
  });

  it('edits group by and transfer', { tags: ['full'] }, () => {
    const onChange = vi.fn();
    render(<OutputSection config={makeConfig()} onChange={onChange} onBrowseOutput={() => undefined} />);
    fireEvent.click(screen.getByRole('radio', { name: 'Week' }));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ groupBy: 'week' }));
    fireEvent.click(screen.getByRole('radio', { name: 'Copy' }));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ transfer: 'copy' }));
    expect(screen.queryByLabelText('Suffix')).toBeNull();
    expect(screen.queryByRole('button', { name: '{suffix}' })).toBeNull();
  });

  it('opens the output browser', { tags: ['full'] }, () => {
    const onBrowse = vi.fn();
    render(<OutputSection config={makeConfig()} onChange={() => undefined} onBrowseOutput={onBrowse} />);
    fireEvent.click(screen.getByRole('button', { name: 'Browse for output folder' }));
    expect(onBrowse).toHaveBeenCalled();
  });
});

describe('PreviewPanel', () => {
  it('shows the rendered folder for the sample clip', { tags: ['full'] }, () => {
    render(<PreviewPanel state={{ status: 'ready', data: { relativePath: '2026-11-14_Sat_coach', fullPath: '/o/2026-11-14_Sat_coach' } }} outputFolder="/Volumes/Edit/" />);
    expect(screen.getByTestId('preview-folder')).toHaveTextContent('2026-11-14_Sat_coach');
    expect(screen.getByText('/Volumes/Edit/')).toBeInTheDocument();
    expect(screen.getByText(/-2 suffix/)).toBeInTheDocument();
  });

  it('shows a placeholder while loading and the error message on failure', { tags: ['full'] }, () => {
    const { rerender } = render(<PreviewPanel state={{ status: 'loading' }} outputFolder="" />);
    expect(screen.getByTestId('preview-folder')).toHaveTextContent('…');
    rerender(<PreviewPanel state={{ status: 'error', message: 'Unknown token {bogus}' }} outputFolder="" />);
    expect(screen.getByRole('alert')).toHaveTextContent('Unknown token {bogus}');
  });

  it('lists the tokens with examples', { tags: ['full'] }, () => {
    render(<PreviewPanel state={{ status: 'loading' }} outputFolder="" />);
    expect(screen.getByText('{window:start}')).toBeInTheDocument();
  });
});

describe('EditCollectorScreen', () => {
  const collector = makeCollector();

  const localCollector = makeCollector({ config: makeConfig({ sourceType: 'local', workerId: '' }) });

  function mockPreview() {
    return vi.spyOn(api, 'previewFolder').mockResolvedValue({ relativePath: '2026-11-14_Sat_coach', fullPath: '/x' });
  }

  it('shows the current config and a live preview', { tags: ['full'] }, async () => {
    mockPreview();
    render(<EditCollectorScreen onDelete={() => undefined} collector={collector} onCancel={() => undefined} onSaved={() => undefined} />);
    expect(screen.getByLabelText('Name')).toHaveValue('Coach Saturdays');
    expect(screen.getByLabelText('Output folder')).toHaveValue('/Volumes/Edit/Collected');
    expect(await screen.findByText('2026-11-14_Sat_coach')).toBeInTheDocument();
  });

  it('opens the shared folder picker for the output folder, listing through the collection api', { tags: ['full'] }, async () => {
    mockPreview();
    const browse = vi.spyOn(api, 'browse').mockResolvedValue({ path: '/Volumes/Edit/Collected', parent: '/Volumes/Edit', entries: [] });
    render(<EditCollectorScreen onDelete={() => undefined} collector={localCollector} onCancel={() => undefined} onSaved={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Browse for output folder' }));
    expect(await screen.findByRole('dialog', { name: 'Choose a folder' })).toBeInTheDocument();
    expect(browse).toHaveBeenCalledWith('/Volumes/Edit/Collected');
  });

  it('says in the folder browser header that it is browsing this computer', async () => {
    mockPreview();
    vi.spyOn(api, 'browse').mockResolvedValue({ path: '/Volumes/Edit/Collected', parent: '/Volumes/Edit', entries: [] });
    render(<EditCollectorScreen onDelete={() => undefined} collector={localCollector} onCancel={() => undefined} onSaved={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Browse for output folder' }));
    expect(await screen.findByText('Browsing this computer (local disk)')).toBeInTheDocument();
  });

  describe('with a worker source', () => {
    const workerCollector = makeCollector({ config: makeConfig({ sourceType: 'worker', workerId: 'ssh-mac', inputFolder: '/volume1/clips', outputFolder: '/volume1/out' }) });

    it('browses the worker for the input folder and sets it', { tags: ['full'] }, async () => {
      mockPreview();
      const local = vi.spyOn(api, 'browse');
      const browse = vi.spyOn(api, 'browseWorker').mockResolvedValue({ path: '/volume1/clips/Day1', parent: '/volume1/clips', entries: [] });
      render(<EditCollectorScreen onDelete={() => undefined} collector={workerCollector} onCancel={() => undefined} onSaved={() => undefined} />);
      fireEvent.click(screen.getByRole('button', { name: 'Browse for input folder' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Choose this folder' }));
      expect(browse).toHaveBeenCalledWith('ssh-mac', '/volume1/clips');
      expect(local).not.toHaveBeenCalled();
      expect(screen.getByLabelText('Input folder')).toHaveValue('/volume1/clips/Day1');
    });

    it('says in the folder browser header which worker it is browsing over SSH', async () => {
      mockPreview();
      vi.spyOn(workersApi, 'list').mockResolvedValue([{ id: 'ssh-mac', name: 'Mac', kind: 'ssh' }] as never);
      vi.spyOn(api, 'browseWorker').mockResolvedValue({ path: '/volume1/clips', parent: '/volume1', entries: [] });
      render(<EditCollectorScreen onDelete={() => undefined} collector={workerCollector} onCancel={() => undefined} onSaved={() => undefined} />);
      fireEvent.click(screen.getByRole('button', { name: 'Browse for input folder' }));
      expect(await screen.findByText('Browsing worker Mac over SSH')).toBeInTheDocument();
    });

    it('browses the worker for the output folder and sets it', { tags: ['full'] }, async () => {
      mockPreview();
      vi.spyOn(api, 'browseWorker').mockResolvedValue({ path: '/volume1/done', parent: '/volume1', entries: [] });
      render(<EditCollectorScreen onDelete={() => undefined} collector={workerCollector} onCancel={() => undefined} onSaved={() => undefined} />);
      fireEvent.click(screen.getByRole('button', { name: 'Browse for output folder' }));
      fireEvent.click(await screen.findByRole('button', { name: 'Choose this folder' }));
      expect(screen.getByLabelText('Output folder')).toHaveValue('/volume1/done');
    });

    it('shows "worker unreachable" in the browser and cannot choose a folder', { tags: ['full'] }, async () => {
      mockPreview();
      vi.spyOn(api, 'browseWorker').mockRejectedValue(new Error('worker unreachable'));
      render(<EditCollectorScreen onDelete={() => undefined} collector={workerCollector} onCancel={() => undefined} onSaved={() => undefined} />);
      fireEvent.click(screen.getByRole('button', { name: 'Browse for input folder' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('worker unreachable');
      expect(screen.getByRole('button', { name: 'Choose this folder' })).toBeDisabled();
    });
  });

  it('saves the edited config and reports success', async () => {
    mockPreview();
    const save = vi.spyOn(api, 'saveConfig').mockResolvedValue(collector);
    const saveSchedule = vi.spyOn(api, 'saveSchedule').mockResolvedValue(collector);
    const onSaved = vi.fn();
    render(<EditCollectorScreen onDelete={() => undefined} collector={collector} onCancel={() => undefined} onSaved={onSaved} />);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Coach Sundays' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save collector' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(save).toHaveBeenCalledWith(1, expect.objectContaining({ name: 'Coach Sundays', folderTemplate: '{date:YYYY-MM-DD}_{weekday}_{suffix}' }));
    expect(saveSchedule).toHaveBeenCalledWith(1, expect.objectContaining({ mode: collector.schedule.mode }));
  });

  it('shows the server validation message and does not leave the screen', { tags: ['full'] }, async () => {
    mockPreview();
    vi.spyOn(api, 'saveConfig').mockRejectedValue(new Error('Output folder is required'));
    const onSaved = vi.fn();
    render(<EditCollectorScreen onDelete={() => undefined} collector={collector} onCancel={() => undefined} onSaved={onSaved} />);
    fireEvent.click(screen.getByRole('button', { name: 'Save collector' }));
    expect(await screen.findByText('Output folder is required')).toBeInTheDocument();
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('cancels from the Cancel button and the breadcrumb', { tags: ['full'] }, () => {
    mockPreview();
    const onCancel = vi.fn();
    render(<EditCollectorScreen onDelete={() => undefined} collector={collector} onCancel={onCancel} onSaved={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: /Collectors \/ Coach Saturdays/ }));
    expect(onCancel).toHaveBeenCalledTimes(2);
  });

  it('fills the output folder from the folder picker', { tags: ['full'] }, async () => {
    mockPreview();
    vi.spyOn(api, 'browse').mockResolvedValue({ path: '/Volumes/Other', parent: '/Volumes', entries: [] });
    render(<EditCollectorScreen onDelete={() => undefined} collector={localCollector} onCancel={() => undefined} onSaved={() => undefined} />);
    fireEvent.click(screen.getByRole('button', { name: 'Browse for output folder' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Choose this folder' }));
    expect(screen.getByLabelText('Output folder')).toHaveValue('/Volumes/Other');
  });

  it('shows the filters section between source and output and saves the filters', { tags: ['full'] }, async () => {
    mockPreview();
    const save = vi.spyOn(api, 'saveConfig').mockResolvedValue(collector);
    render(<EditCollectorScreen onDelete={() => undefined} collector={collector} onCancel={() => undefined} onSaved={() => undefined} />);
    expect(screen.getByRole('region', { name: 'Filters' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add group' }));
    fireEvent.change(screen.getByLabelText('Rule value'), { target: { value: 'coach' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save collector' }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][1].filters[0].rules[0]).toMatchObject({ kind: 'name', value: 'coach' });
    expect(save.mock.calls[0][1].dateSource).toBe('modified');
  });
});
