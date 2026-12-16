import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { WorkerRecord } from '../shared/lib/workersApi';
import { WorkersSection } from './WorkersSection';

const SECRET_HINT = 'Set SHORT_EDITOR_SECRET before pasting a key, so that the key can be stored encrypted';
const PEM = '-----BEGIN OPENSSH PRIVATE KEY-----\nkey-body-marker\n-----END OPENSSH PRIVATE KEY-----';

const thisComputer: WorkerRecord = { id: 'local', name: 'This computer', kind: 'local', addresses: [], sshUser: '', port: 22, ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process', position: 0, lastAddress: null, lastCheckedAt: null, lastCheckResult: null };
const mac: WorkerRecord = { id: 'ssh-1', name: 'Mac', kind: 'ssh', addresses: ['lan.example', 'tailnet.example'], sshUser: 'andy', port: 22, ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process', position: 1, lastAddress: null, lastCheckedAt: null, lastCheckResult: null };
const spare: WorkerRecord = { ...mac, id: 'ssh-2', name: 'Spare', addresses: ['spare.example'], position: 2 };

function workers(over: Record<string, unknown> = {}) {
  return {
    list: vi.fn().mockResolvedValue([thisComputer, mac]),
    add: vi.fn().mockResolvedValue(mac),
    update: vi.fn().mockResolvedValue(mac),
    reorder: vi.fn().mockResolvedValue([mac, spare]),
    removeWorker: vi.fn().mockResolvedValue(undefined),
    check: vi.fn().mockResolvedValue({ result: 'ok', message: 'Logged in at tailnet.example; FFmpeg and FFprobe run', address: 'tailnet.example', checkedAt: '2026-12-14T10:00:00+00:00' }),
    ...over,
  };
}

function keys(over: Record<string, unknown> = {}) {
  return {
    sshKey: vi.fn().mockResolvedValue({ source: 'none', keyType: null, fingerprint: null, error: null, pasteBlocked: null }),
    pasteSshKey: vi.fn().mockResolvedValue({ source: 'pasted', keyType: 'ed25519', fingerprint: 'SHA256:xyz', error: null, pasteBlocked: null }),
    removeSshKey: vi.fn().mockResolvedValue({ source: 'none', keyType: null, fingerprint: null, error: null, pasteBlocked: null }),
    workerKeys: vi.fn().mockResolvedValue([{ workerId: 'ssh-1', keySet: false, keyType: null, fingerprint: null, error: null }]),
    pasteWorkerKey: vi.fn().mockResolvedValue({ workerId: 'ssh-1', keySet: true, keyType: 'ssh-ed25519', fingerprint: 'SHA256:own', error: null }),
    removeWorkerKey: vi.fn().mockResolvedValue({ workerId: 'ssh-1', keySet: false, keyType: null, fingerprint: null, error: null }),
    ...over,
  };
}

function renderSection(workerApi = workers(), keyApi = keys()) {
  render(<WorkersSection workers={workerApi} keys={keyApi} />);
  return { workerApi, keyApi, region: screen.getByRole('region', { name: 'Workers' }) };
}

describe('WorkersSection', () => {
  it('always lists This computer, and offers no remove for it', async () => {
    const { region } = renderSection();
    expect(await within(region).findByText('This computer')).toBeInTheDocument();
    expect(within(region).queryByRole('button', { name: 'Remove This computer' })).toBeNull();
    expect(within(region).getByRole('button', { name: 'Remove Mac' })).toBeInTheDocument();
  });

  it('lists the SSH workers in the order they are tried, with their addresses', async () => {
    const { region } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, mac, spare]) }));
    const items = await within(region).findAllByRole('listitem');
    expect(items.map((item) => item.textContent)).toEqual(expect.arrayContaining([expect.stringContaining('Mac'), expect.stringContaining('Spare')]));
    expect(items[0]).toHaveTextContent('lan.example');
    expect(items[0]).toHaveTextContent('tailnet.example');
  });

  it('pins This computer at the bottom of the fallback order, with no way to move it', async () => {
    const { region } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, mac, spare]) }));
    const items = await within(region).findAllByRole('listitem');
    expect(items.map((item) => item.querySelector('span')?.textContent)).toEqual(['Mac', 'Spare', 'This computer']);
    expect(within(region).queryByRole('button', { name: 'Move This computer up' })).toBeNull();
    expect(within(region).getByRole('button', { name: 'Move Spare down' })).toBeDisabled();
  });

  it('shows the address that last worked', async () => {
    const { region } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, { ...mac, lastAddress: 'tailnet.example' }]) }));
    expect(await within(region).findByText('Last worked at tailnet.example')).toBeInTheDocument();
  });

  it('adds a worker and sends its addresses in the order typed', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Add a worker' }));
    fireEvent.change(within(region).getByLabelText('Name'), { target: { value: 'Studio Mac' } });
    fireEvent.change(within(region).getByLabelText('Addresses'), { target: { value: 'lan.example, tailnet.example' } });
    fireEvent.change(within(region).getByLabelText('SSH user'), { target: { value: 'andy' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save worker' }));
    await waitFor(() => expect(workerApi.add).toHaveBeenCalledWith({
      name: 'Studio Mac', addresses: ['lan.example', 'tailnet.example'], sshUser: 'andy', port: 22,
      ffmpegPath: '/opt/homebrew/bin/ffmpeg', ffprobePath: '/opt/homebrew/bin/ffprobe', concurrency: 2, workFolder: '/tmp/short-editor-process',
    }));
  });

  it('a new worker runs two process-on-worker cards at once by default, and a changed limit is saved', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Add a worker' }));
    expect(within(region).getByLabelText('Cards at once')).toHaveValue('2');
    fireEvent.change(within(region).getByLabelText('Name'), { target: { value: 'Studio Mac' } });
    fireEvent.change(within(region).getByLabelText('Addresses'), { target: { value: 'lan.example' } });
    fireEvent.change(within(region).getByLabelText('SSH user'), { target: { value: 'andy' } });
    fireEvent.change(within(region).getByLabelText('Cards at once'), { target: { value: '3' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save worker' }));
    await waitFor(() => expect(workerApi.add).toHaveBeenCalledWith(expect.objectContaining({ concurrency: 3 })));
  });

  it.each(['0', '11', '2.5', 'abc'])('refuses a limit of %s with a message, and saves nothing', async (value) => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Add a worker' }));
    fireEvent.change(within(region).getByLabelText('Name'), { target: { value: 'Studio Mac' } });
    fireEvent.change(within(region).getByLabelText('Addresses'), { target: { value: 'lan.example' } });
    fireEvent.change(within(region).getByLabelText('SSH user'), { target: { value: 'andy' } });
    fireEvent.change(within(region).getByLabelText('Cards at once'), { target: { value: value } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save worker' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent('Cards at once must be a whole number from 1 to 10');
    expect(workerApi.add).not.toHaveBeenCalled();
  });

  it('edit shows the limit the worker has saved', async () => {
    const { region } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, { ...mac, concurrency: 4 }]) }));
    fireEvent.click(await within(region).findByRole('button', { name: 'Edit Mac' }));
    expect(within(region).getByLabelText('Cards at once')).toHaveValue('4');
  });

  it('pre-fills the default work folder for a worker that has none saved', async () => {
    const { region } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, { ...mac, workFolder: '' }]) }));
    fireEvent.click(await within(region).findByRole('button', { name: 'Edit Mac' }));
    expect(within(region).getByLabelText('Work folder')).toHaveValue('/tmp/short-editor-process');
  });

  it('saves a custom work folder', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Edit Mac' }));
    fireEvent.change(within(region).getByLabelText('Work folder'), { target: { value: ' /Volumes/Fast/scratch ' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save worker' }));
    await waitFor(() => expect(workerApi.update).toHaveBeenCalledWith('ssh-1', expect.objectContaining({ workFolder: '/Volumes/Fast/scratch' })));
  });

  it('edits a worker and saves the change to it', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Edit Mac' }));
    fireEvent.change(within(region).getByLabelText('Name'), { target: { value: 'Mac mini' } });
    fireEvent.click(within(region).getByRole('button', { name: 'Save worker' }));
    await waitFor(() => expect(workerApi.update).toHaveBeenCalledWith('ssh-1', expect.objectContaining({ name: 'Mac mini', addresses: ['lan.example', 'tailnet.example'] })));
  });

  it('moves a worker up the order', async () => {
    const { region, workerApi } = renderSection(workers({ list: vi.fn().mockResolvedValue([thisComputer, mac, spare]) }));
    fireEvent.click(await within(region).findByRole('button', { name: 'Move Spare up' }));
    await waitFor(() => expect(workerApi.reorder).toHaveBeenCalledWith(['ssh-2', 'ssh-1']));
  });

  it('removes a worker', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Remove Mac' }));
    expect(workerApi.removeWorker).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove worker' }));
    await waitFor(() => expect(workerApi.removeWorker).toHaveBeenCalledWith('ssh-1'));
  });

  it('Test connection shows the address that answered', async () => {
    const { region, workerApi } = renderSection();
    fireEvent.click(await within(region).findByRole('button', { name: 'Test connection' }));
    await waitFor(() => expect(workerApi.check).toHaveBeenCalledWith('ssh-1'));
    expect(await within(region).findByRole('status')).toHaveTextContent('Logged in at tailnet.example; FFmpeg and FFprobe run');
  });

  it('Test connection says what failed', async () => {
    const { region } = renderSection(workers({ check: vi.fn().mockResolvedValue({ result: 'unreachable', message: 'No address answered: lan.example, tailnet.example', address: null, checkedAt: '2026-12-14T10:00:00+00:00' }) }));
    fireEvent.click(await within(region).findByRole('button', { name: 'Test connection' }));
    expect(await within(region).findByRole('alert')).toHaveTextContent('No address answered: lan.example, tailnet.example');
  });

  describe("a worker's own SSH key", () => {
    it('says a worker without one uses the shared key, and offers no key for This computer', async () => {
      const { region } = renderSection();
      expect(await within(region).findByText('Uses the shared SSH key')).toBeInTheDocument();
      expect(within(region).queryByLabelText('Paste SSH key for This computer')).not.toBeInTheDocument();
    });

    it('sends a pasted key for that worker once, clears the field, and shows only the fingerprint', async () => {
      const { region, keyApi } = renderSection();
      fireEvent.change(await within(region).findByLabelText('Paste SSH key for Mac'), { target: { value: PEM } });
      fireEvent.click(within(region).getByRole('button', { name: 'Save key for Mac' }));
      await waitFor(() => expect(keyApi.pasteWorkerKey).toHaveBeenCalledWith('ssh-1', PEM));
      expect(await within(region).findByText('Has its own SSH key: ssh-ed25519 · SHA256:own')).toBeInTheDocument();
      expect(within(region).getByLabelText('Paste SSH key for Mac')).toHaveValue('');
      expect(document.body.innerHTML).not.toContain('key-body-marker');
    });

    it("removes a worker's own key", async () => {
      const set = { workerId: 'ssh-1', keySet: true, keyType: 'ssh-ed25519', fingerprint: 'SHA256:own', error: null };
      const { region, keyApi } = renderSection(undefined, keys({ workerKeys: vi.fn().mockResolvedValue([set]) }));
      fireEvent.click(await within(region).findByRole('button', { name: 'Remove key for Mac' }));
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove key' }));
      await waitFor(() => expect(keyApi.removeWorkerKey).toHaveBeenCalledWith('ssh-1'));
      expect(await within(region).findByText('Uses the shared SSH key')).toBeInTheDocument();
    });
  });

  describe('SSH key', () => {
    it('shows where the key comes from, its type and fingerprint, never the key', async () => {
      const { region } = renderSection(undefined, keys({ sshKey: vi.fn().mockResolvedValue({ source: 'file', keyType: 'ed25519', fingerprint: 'SHA256:abc', error: null, pasteBlocked: null }) }));
      expect(await within(region).findByText('From the key file in the data folder')).toBeInTheDocument();
      expect(within(region).getByText(/ed25519/)).toBeInTheDocument();
      expect(within(region).getByText(/SHA256:abc/)).toBeInTheDocument();
    });

    it('turns pasting off, with the reason, when the secret is not set', async () => {
      const { region } = renderSection(undefined, keys({ sshKey: vi.fn().mockResolvedValue({ source: 'none', keyType: null, fingerprint: null, error: null, pasteBlocked: SECRET_HINT }) }));
      expect(await within(region).findByText(SECRET_HINT)).toBeInTheDocument();
      fireEvent.change(within(region).getByLabelText('Paste SSH key'), { target: { value: PEM } });
      expect(within(region).getByRole('button', { name: 'Save pasted key' })).toBeDisabled();
    });

    it('sends a pasted key once, clears the field, and never shows the key again', async () => {
      const { region, keyApi } = renderSection();
      const field = await within(region).findByLabelText('Paste SSH key');
      fireEvent.change(field, { target: { value: PEM } });
      fireEvent.click(within(region).getByRole('button', { name: 'Save pasted key' }));
      await waitFor(() => expect(keyApi.pasteSshKey).toHaveBeenCalledWith(PEM));
      expect(await within(region).findByText(/SHA256:xyz/)).toBeInTheDocument();
      expect(within(region).getByLabelText('Paste SSH key')).toHaveValue('');
      expect(document.body.innerHTML).not.toContain('key-body-marker');
    });

    it('removes a pasted key', async () => {
      const { region, keyApi } = renderSection(undefined, keys({ sshKey: vi.fn().mockResolvedValue({ source: 'pasted', keyType: 'ed25519', fingerprint: 'SHA256:xyz', error: null, pasteBlocked: null }) }));
      fireEvent.click(await within(region).findByRole('button', { name: 'Remove pasted key' }));
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove key' }));
      await waitFor(() => expect(keyApi.removeSshKey).toHaveBeenCalled());
    });
  });
});
