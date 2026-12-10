import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TaggingPage } from './TaggingPage';
import type { TaggingFolder } from './lib/api';

function fakeApi(initial: TaggingFolder[] = []) {
  let folders = [...initial];
  let nextId = 100;
  return {
    folders: vi.fn(async () => folders),
    addFolder: vi.fn(async (path: string) => {
      const folder = { id: nextId++, path };
      folders = [...folders, folder];
      return folder;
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
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a' }, { id: 2, path: '/Volumes/b' }])} browse={browse} />);
    const items = await screen.findAllByRole('listitem');
    expect(items.map((li) => li.textContent)).toEqual(['/Volumes/aRemove', '/Volumes/bRemove']);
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
    const api = fakeApi([{ id: 1, path: '/Volumes/a' }, { id: 2, path: '/Volumes/b' }]);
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
});
