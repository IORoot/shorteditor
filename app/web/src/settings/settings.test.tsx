import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsPage } from './SettingsPage';

const DEFAULT = 'nvidia/nemotron-3.5-super-vl';

function api(over: Record<string, unknown> = {}) {
  return {
    aiKey: vi.fn().mockResolvedValue({ keySet: true, keyHint: '...1234', model: DEFAULT }),
    saveAiKey: vi.fn().mockResolvedValue({ keySet: true, keyHint: '...1234', model: DEFAULT }),
    saveAiModel: vi.fn().mockResolvedValue({ keySet: true, keyHint: '...1234', model: 'openai/gpt-6.2-astra' }),
    testAi: vi.fn().mockResolvedValue({ keyAccepted: { passed: true, error: null }, modelExists: { passed: true, error: null }, inputTypes: ['text', 'image', 'video'] }),
    postiz: vi.fn().mockResolvedValue({ url: null, localUrl: null, keySet: false, keyHint: null }),
    savePostiz: vi.fn().mockResolvedValue({ url: 'https://postiz.example/api', localUrl: null, keySet: true, keyHint: '...9876' }),
    testPostiz: vi.fn().mockResolvedValue({ channels: [{ id: 'c1', name: 'London Parkour', identifier: 'instagram' }], folders: 4 }),
    postedCount: vi.fn().mockResolvedValue(0),
    forgetPosted: vi.fn().mockResolvedValue(0),
    exportBackup: vi.fn().mockResolvedValue({ blob: new Blob(['database']), fileName: 'short_editor-export-2026-12-14_101500.db' }),
    importBackup: vi.fn().mockResolvedValue({ backupName: 'short_editor-import-2026-12-14_101500000000.db' }),
    sshKey: vi.fn().mockResolvedValue({ source: 'none', keyType: null, fingerprint: null, error: null, pasteBlocked: null }),
    pasteSshKey: vi.fn(),
    removeSshKey: vi.fn(),
    workerKeys: vi.fn().mockResolvedValue([]),
    pasteWorkerKey: vi.fn(),
    removeWorkerKey: vi.fn(),
    version: vi.fn().mockResolvedValue({ commit: '3861e84a9c1f0d2b7e6a5f4c3b2a1908f7e6d5c4', build: 42 }),
    browseVideos: vi.fn().mockResolvedValue({ path: '/nas', parent: null, entries: [] }),
    allowVideoFolder: vi.fn(),
    aiTestRun: vi.fn(),
    detectDefaults: vi.fn().mockResolvedValue({ prompt: 'Find the jumps.', sendMode: 'frames', framesPerSecond: 1 }),
    ...over,
  };
}

describe('SettingsPage', () => {
  it('shows the backend status at the top of Settings', () => {
    render(<SettingsPage api={api()} />);
    expect(screen.getByText('Backend online')).toBeInTheDocument();
  });

  it('saves a new key and shows only its last four characters', async () => {
    const a = api({ aiKey: vi.fn().mockResolvedValue({ keySet: false, keyHint: null, model: DEFAULT }) });
    render(<SettingsPage api={a} />);
    expect(await screen.findByText('No key saved yet')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('OpenRouter API key'), { target: { value: 'sk-or-1234' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save key' }));
    await waitFor(() => expect(a.saveAiKey).toHaveBeenCalledWith('sk-or-1234'));
    expect(await screen.findByText('A key is saved (...1234)')).toBeInTheDocument();
  });

  it('opens Test model from the AI card, with the saved model, and closes it', async () => {
    const a = api();
    render(<SettingsPage api={a} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test model' }));
    expect(await screen.findByLabelText('Prompt')).toHaveValue('Find the jumps.');
    expect(screen.getByLabelText('Model')).toHaveValue(DEFAULT);
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog', { name: 'Test model' })).not.toBeInTheDocument();
  });

  it('shows the saved model, and saves a different one typed in', async () => {
    const a = api();
    render(<SettingsPage api={a} />);
    const model = await screen.findByLabelText('Model');
    expect(model).toHaveValue(DEFAULT);
    expect(screen.getByRole('button', { name: 'Save model' })).toBeDisabled();
    fireEvent.change(model, { target: { value: 'openai/gpt-6.2-astra' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save model' }));
    await waitFor(() => expect(a.saveAiModel).toHaveBeenCalledWith('openai/gpt-6.2-astra'));
  });

  it('sends an empty model when the default is typed back in', async () => {
    const a = api({ aiKey: vi.fn().mockResolvedValue({ keySet: true, keyHint: '...1234', model: 'openai/gpt-6.2-astra' }) });
    render(<SettingsPage api={a} />);
    fireEvent.change(await screen.findByLabelText('Model'), { target: { value: DEFAULT } });
    fireEvent.click(screen.getByRole('button', { name: 'Save model' }));
    await waitFor(() => expect(a.saveAiModel).toHaveBeenCalledWith(''));
  });

  describe('AI test connection', () => {
    it('shows the key, the model and the input types, one per line', async () => {
      const a = api();
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test AI connection' }));
      expect(await screen.findByText('Key accepted')).toBeInTheDocument();
      expect(screen.getByText('Model found')).toBeInTheDocument();
      expect(screen.getByText('Input types: text, image, video')).toBeInTheDocument();
      expect(a.testAi).toHaveBeenCalledTimes(1);
    });

    it('says not reported when the model lists no input types', async () => {
      const a = api({ testAi: vi.fn().mockResolvedValue({ keyAccepted: { passed: true, error: null }, modelExists: { passed: true, error: null }, inputTypes: [] }) });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test AI connection' }));
      expect(await screen.findByText('Input types: not reported')).toBeInTheDocument();
    });

    it('shows the error text from the route for a refused key and an unknown model', async () => {
      const a = api({
        testAi: vi.fn().mockResolvedValue({
          keyAccepted: { passed: false, error: 'OpenRouter did not accept the key: Invalid API key' },
          modelExists: { passed: false, error: 'OpenRouter does not know the model nvidia/nemotron-3.5-super-vl. Check the model in Settings' },
          inputTypes: [],
        }),
      });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test AI connection' }));
      expect(await screen.findByText('OpenRouter did not accept the key: Invalid API key')).toBeInTheDocument();
      expect(screen.getByText('OpenRouter does not know the model nvidia/nemotron-3.5-super-vl. Check the model in Settings')).toBeInTheDocument();
    });

    it('shows the error text when the request itself fails', async () => {
      const a = api({ testAi: vi.fn().mockRejectedValue(new Error('Backend unreachable')) });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test AI connection' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Backend unreachable');
    });
  });

  describe('Post-iz', () => {
    const saved = { url: 'https://postiz.example/api', localUrl: null, keySet: true, keyHint: '...9876' };

    it('shows the saved address and a key hint, never the key', async () => {
      render(<SettingsPage api={api({ postiz: vi.fn().mockResolvedValue(saved) })} />);
      expect(await screen.findByLabelText('Postiz address')).toHaveValue('https://postiz.example/api');
      expect(screen.getByText('A Postiz key is saved (...9876)')).toBeInTheDocument();
      expect(screen.getByLabelText('Postiz API key')).toHaveValue('');
    });

    it('saves a new address and key', async () => {
      const a = api();
      render(<SettingsPage api={a} />);
      fireEvent.change(await screen.findByLabelText('Postiz address'), { target: { value: 'postiz.example' } });
      fireEvent.change(screen.getByLabelText('Postiz API key'), { target: { value: 'abc9876' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Post-iz' }));
      await waitFor(() => expect(a.savePostiz).toHaveBeenCalledWith({ url: 'postiz.example', key: 'abc9876' }));
      expect(await screen.findByText('A Postiz key is saved (...9876)')).toBeInTheDocument();
      expect(screen.getByLabelText('Postiz API key')).toHaveValue('');
    });

    it('saves a local address on its own', async () => {
      const a = api();
      render(<SettingsPage api={a} />);
      fireEvent.change(await screen.findByLabelText('Postiz local address'), { target: { value: '192.168.1.20:5000' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Post-iz' }));
      await waitFor(() => expect(a.savePostiz).toHaveBeenCalledWith({ localUrl: '192.168.1.20:5000' }));
    });

    it('sends only what changed', async () => {
      const a = api({ postiz: vi.fn().mockResolvedValue(saved) });
      render(<SettingsPage api={a} />);
      fireEvent.change(await screen.findByLabelText('Postiz API key'), { target: { value: 'newkey1' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Post-iz' }));
      await waitFor(() => expect(a.savePostiz).toHaveBeenCalledWith({ key: 'newkey1' }));
    });

    it('removes the key', async () => {
      const a = api({ postiz: vi.fn().mockResolvedValue(saved), savePostiz: vi.fn().mockResolvedValue({ ...saved, keySet: false, keyHint: null }) });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Remove Postiz key' }));
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove key' }));
      await waitFor(() => expect(a.savePostiz).toHaveBeenCalledWith({ key: '' }));
      expect(await screen.findByText('No Postiz key saved yet')).toBeInTheDocument();
    });

    it('forgets the posted videos after a confirmation that says how many', async () => {
      const a = api({ postiz: vi.fn().mockResolvedValue(saved), postedCount: vi.fn().mockResolvedValue(3), forgetPosted: vi.fn().mockResolvedValue(3) });
      render(<SettingsPage api={a} />);
      expect(await screen.findByText(/remembers 3 posted videos/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Forget posted videos' }));
      const dialog = within(screen.getByRole('dialog'));
      expect(dialog.getByText(/forgets all 3 posted videos/)).toBeInTheDocument();
      fireEvent.click(dialog.getByRole('button', { name: 'Forget posted videos' }));
      await waitFor(() => expect(a.forgetPosted).toHaveBeenCalledTimes(1));
      expect(await screen.findByText(/remembers 0 posted videos/)).toBeInTheDocument();
    });

    it('is not testable until an address and key are saved', async () => {
      render(<SettingsPage api={api()} />);
      expect(await screen.findByRole('button', { name: 'Test connection' })).toBeDisabled();
    });

    it('Test connection shows the channels found', async () => {
      const a = api({ postiz: vi.fn().mockResolvedValue(saved) });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
      expect(await screen.findByText(/Connected/)).toHaveTextContent('London Parkour (instagram)');
      expect(screen.getByRole('status')).toHaveTextContent('4 media folders');
    });

    it('Test connection shows the error text on a refusal', async () => {
      const a = api({ postiz: vi.fn().mockResolvedValue(saved), testPostiz: vi.fn().mockRejectedValue(new Error('Postiz said 401 for /public/v1/integrations')) });
      render(<SettingsPage api={a} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Postiz said 401');
    });
  });

  describe('Backup', () => {
    const file = () => new File(['SQLite format 3'], 'backup.db', { type: 'application/x-sqlite3' });

    beforeEach(() => {
      URL.createObjectURL = vi.fn(() => 'blob:backup');
      URL.revokeObjectURL = vi.fn();
    });

    it('Export backup downloads the database copy the API returns', async () => {
      const a = api();
      const downloads: string[] = [];
      const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
        downloads.push(this.download);
      });
      render(<SettingsPage api={a} />);
      fireEvent.click(screen.getByRole('button', { name: 'Export backup' }));
      await waitFor(() => expect(a.exportBackup).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(downloads).toEqual(['short_editor-export-2026-12-14_101500.db']));
      click.mockRestore();
    });

    it('Export backup uses the fixed name only when the server sends no file name', async () => {
      const a = api({ exportBackup: vi.fn().mockResolvedValue({ blob: new Blob(['database']), fileName: null }) });
      const downloads: string[] = [];
      const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
        downloads.push(this.download);
      });
      render(<SettingsPage api={a} />);
      fireEvent.click(screen.getByRole('button', { name: 'Export backup' }));
      await waitFor(() => expect(downloads).toEqual(['short_editor-export.db']));
      click.mockRestore();
    });

    it('Import backup asks first, and sends nothing when the user says no', async () => {
      const a = api();
      const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
      render(<SettingsPage api={a} />);
      fireEvent.change(screen.getByLabelText('Backup file'), { target: { files: [file()] } });
      fireEvent.click(screen.getByRole('button', { name: 'Import backup' }));
      expect(ask).toHaveBeenCalledTimes(1);
      expect(a.importBackup).not.toHaveBeenCalled();
      ask.mockRestore();
    });

    it('Import backup sends the chosen file once the user confirms, and names the copy kept from before', async () => {
      const a = api();
      const ask = vi.spyOn(window, 'confirm').mockReturnValue(true);
      render(<SettingsPage api={a} />);
      const chosen = file();
      fireEvent.change(screen.getByLabelText('Backup file'), { target: { files: [chosen] } });
      fireEvent.click(screen.getByRole('button', { name: 'Import backup' }));
      await waitFor(() => expect(a.importBackup).toHaveBeenCalledWith(chosen));
      expect(await screen.findByText(/short_editor-import-2026-12-14_101500000000\.db/)).toBeInTheDocument();
      ask.mockRestore();
    });

    it('Import backup shows the refusal', async () => {
      const a = api({ importBackup: vi.fn().mockRejectedValue(new Error('That file is not a database')) });
      const ask = vi.spyOn(window, 'confirm').mockReturnValue(true);
      render(<SettingsPage api={a} />);
      fireEvent.change(screen.getByLabelText('Backup file'), { target: { files: [file()] } });
      fireEvent.click(screen.getByRole('button', { name: 'Import backup' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That file is not a database');
      ask.mockRestore();
    });

    it('Import backup is disabled until a file is chosen', async () => {
      render(<SettingsPage api={api()} />);
      expect(screen.getByRole('button', { name: 'Import backup' })).toBeDisabled();
    });
  });
});
