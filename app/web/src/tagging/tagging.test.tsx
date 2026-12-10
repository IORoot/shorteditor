import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TaggingPage } from './TaggingPage';
import type { ScanResult, TaggingFolder } from './lib/api';

function fakeApi(initial: TaggingFolder[] = []) {
  let folders = [...initial];
  let nextId = 100;
  return {
    folders: vi.fn(async () => folders),
    addFolder: vi.fn(async (path: string) => {
      const folder = { id: nextId++, path, pendingCount: 0 };
      folders = [...folders, folder];
      return folder;
    }),
    scanFolder: vi.fn(async (id: number): Promise<ScanResult> => {
      folders = folders.map((f) => (f.id === id ? { ...f, pendingCount: f.pendingCount + 3 } : f));
      return { new: 3, moved: 0, alreadyKnown: 0, duplicateCopies: 0, unreadable: 0 };
    }),
    removeFolder: vi.fn(async (id: number) => {
      folders = folders.filter((f) => f.id !== id);
    }),
  };
}

const browse = vi.fn();

describe('TaggingPage', () => {
  it('says so when no folder has been added', async () => {
    render(<TaggingPage api={fakeApi()} browse={browse} />);
    expect(await screen.findByText(/No folders yet/)).toBeInTheDocument();
  });

  it('lists the saved folders', async () => {
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 4 }])} browse={browse} />);
    const items = await screen.findAllByRole('listitem');
    expect(items.map((li) => li.textContent)).toEqual(['/Volumes/a0 pendingScanRemove', '/Volumes/b4 pendingScanRemove']);
  });

  it('adds a typed folder, shows it and clears the field', async () => {
    const api = fakeApi();
    render(<TaggingPage api={api} browse={browse} />);
    await screen.findByText(/No folders yet/);
    expect(screen.getByRole('button', { name: 'Add folder' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Folder path'), { target: { value: '  /Volumes/new  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add folder' }));
    expect(await screen.findByText('/Volumes/new')).toBeInTheDocument();
    expect(api.addFolder).toHaveBeenCalledWith('/Volumes/new');
    expect(screen.getByLabelText('Folder path')).toHaveValue('');
  });

  it('shows the server message in plain words and keeps what was typed when adding fails', async () => {
    const api = fakeApi();
    api.addFolder.mockRejectedValueOnce(new Error('That folder does not exist'));
    render(<TaggingPage api={api} browse={browse} />);
    fireEvent.change(await screen.findByLabelText('Folder path'), { target: { value: '/nope' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add folder' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('That folder does not exist');
    expect(screen.getByLabelText('Folder path')).toHaveValue('/nope');
    fireEvent.change(screen.getByLabelText('Folder path'), { target: { value: '/yes' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('removes a folder from the list', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 4 }]);
    render(<TaggingPage api={api} browse={browse} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove /Volumes/a' }));
    await waitFor(() => expect(screen.queryByText('/Volumes/a')).not.toBeInTheDocument());
    expect(api.removeFolder).toHaveBeenCalledWith(1);
    expect(screen.getByText('/Volumes/b')).toBeInTheDocument();
  });

  it('fills the field from the folder picker', async () => {
    const pick = vi.fn(async (path?: string) =>
      path === '/Volumes/Footage'
        ? { path, parent: '/Volumes', entries: [] }
        : { path: '/Volumes', parent: null, entries: [{ name: 'Footage', path: '/Volumes/Footage' }] },
    );
    render(<TaggingPage api={fakeApi()} browse={pick} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Browse for folder path' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Footage' }));
    await screen.findByText('No subfolders.');
    fireEvent.click(screen.getByRole('button', { name: 'Choose this folder' }));
    expect(screen.getByLabelText('Folder path')).toHaveValue('/Volumes/Footage');
  });

  it('shows the pending count for each folder', async () => {
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 12 }])} browse={browse} />);
    expect(await screen.findByText('12 pending')).toBeInTheDocument();
    expect(screen.getByText('0 pending')).toBeInTheDocument();
  });

  it('scans a folder, shows Scanning while it runs, then the result and the new pending count', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }]);
    let finish: (result: ScanResult) => void = () => {};
    api.scanFolder.mockImplementationOnce(() => new Promise<ScanResult>((resolve) => { finish = resolve; }));
    render(<TaggingPage api={api} browse={browse} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByRole('button', { name: 'Scan /Volumes/a' })).toHaveTextContent('Scanning…');
    expect(screen.getByRole('button', { name: 'Scan /Volumes/a' })).toBeDisabled();
    expect(api.scanFolder).toHaveBeenCalledWith(1);
    api.folders.mockImplementationOnce(async () => [{ id: 1, path: '/Volumes/a', pendingCount: 5 }]);
    finish({ new: 5, moved: 0, alreadyKnown: 2, duplicateCopies: 0, unreadable: 0 });
    expect(await screen.findByText('Scan finished: 5 new, 2 already known.')).toBeInTheDocument();
    expect(await screen.findByText('5 pending')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Scan /Volumes/a' })).toHaveTextContent('Scan');
  });

  it('mentions moved files, copies and unreadable files in the scan result', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }]);
    api.scanFolder.mockResolvedValueOnce({ new: 0, moved: 2, alreadyKnown: 1, duplicateCopies: 1, unreadable: 3 });
    render(<TaggingPage api={api} browse={browse} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText('Scan finished: 0 new, 2 moved or renamed, 1 already known, 1 skipped as a copy, 3 could not be read.')).toBeInTheDocument();
  });

  it('shows a plain message when the folder has gone and leaves the list usable', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0 }]);
    api.scanFolder.mockRejectedValueOnce(new Error('That folder is no longer on disk'));
    render(<TaggingPage api={api} browse={browse} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('That folder is no longer on disk');
    expect(screen.getByRole('button', { name: 'Scan /Volumes/a' })).toBeEnabled();
  });
});
