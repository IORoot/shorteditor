import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TaggingPage } from './TaggingPage';
import type { ScanResult, Tag, TagList, TaggingFolder } from './lib/api';

function fakeApi(initial: TaggingFolder[] = []) {
  let folders = [...initial];
  let nextId = 100;
  return {
    ...fakeTagApi(),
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

function fakeTagApi(initial: Tag[] = [], initialVersion = 0) {
  let tags = [...initial];
  let version = initialVersion;
  let nextId = 200;
  const bump = () => { version += 1; };
  const replace = (tag: Tag) => { tags = tags.map((t) => (t.id === tag.id ? tag : t)); bump(); return tag; };
  const find = (id: number) => tags.find((t) => t.id === id)!;
  return {
    tags: vi.fn(async (search = '') => ({
      tags: tags.filter((t) => [t.name, ...t.aliases].some((n) => n.includes(search.toLowerCase()))),
      vocabularyVersion: version,
    })),
    addTag: vi.fn(async (name: string) => {
      const tag = { id: nextId++, name: name.trim().toLowerCase().replace(/\s+/g, '-'), aliases: [], offered: true };
      tags = [...tags, tag];
      bump();
      return tag;
    }),
    changeTag: vi.fn(async (id: number, change: { name?: string; offered?: boolean }) => replace({ ...find(id), ...change })),
    addAlias: vi.fn(async (id: number, alias: string) => replace({ ...find(id), aliases: [...find(id).aliases, alias] })),
    removeAlias: vi.fn(async (id: number, alias: string) => replace({ ...find(id), aliases: find(id).aliases.filter((a) => a !== alias) })),
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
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

describe('TaggingPage tag list', () => {
  const rail: Tag = { id: 1, name: 'rail', aliases: ['balance'], offered: true };

  function renderTags(tags: Tag[] = [rail], version = 3) {
    const api = { ...fakeApi(), ...fakeTagApi(tags, version) };
    render(<TaggingPage api={api} browse={browse} />);
    return api;
  }

  it('says so when there are no tags', async () => {
    renderTags([]);
    expect(await screen.findByText(/No tags yet/)).toBeInTheDocument();
  });

  it('lists each tag with its aliases, offered switch and the vocabulary version', async () => {
    renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: false }]);
    const list = await screen.findByRole('list', { name: 'Tags' });
    expect(within(list).getByText('rail')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Aliases of rail' })).getByText('balance')).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Offered to the AI model: rail' })).toBeChecked();
    expect(screen.getByRole('switch', { name: 'Offered to the AI model: vault' })).not.toBeChecked();
    expect(screen.getByText('Vocabulary version 3')).toBeInTheDocument();
  });

  it('adds a tag, shows its stored form, clears the field and shows the new version', async () => {
    const api = renderTags([]);
    await screen.findByText(/No tags yet/);
    expect(screen.getByRole('button', { name: 'Add tag' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('New tag'), { target: { value: 'Balance Beam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
    expect(await screen.findByText('balance-beam')).toBeInTheDocument();
    expect(api.addTag).toHaveBeenCalledWith('Balance Beam');
    expect(screen.getByLabelText('New tag')).toHaveValue('');
    expect(await screen.findByText('Vocabulary version 4')).toBeInTheDocument();
  });

  it('shows the server message and keeps what was typed when adding fails', async () => {
    const api = renderTags([rail]);
    api.addTag.mockRejectedValueOnce(new Error('rail is already a tag'));
    fireEvent.change(await screen.findByLabelText('New tag'), { target: { value: 'rail' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add tag' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('rail is already a tag');
    expect(screen.getByLabelText('New tag')).toHaveValue('rail');
    fireEvent.change(screen.getByLabelText('New tag'), { target: { value: 'rails' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('renames a tag and shows the stored name', async () => {
    const api = renderTags();
    fireEvent.click(await screen.findByRole('button', { name: 'Rename rail' }));
    fireEvent.change(screen.getByLabelText('New name for rail'), { target: { value: 'hand-rail' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save name for rail' }));
    expect(await screen.findByText('hand-rail')).toBeInTheDocument();
    expect(api.changeTag).toHaveBeenCalledWith(1, { name: 'hand-rail' });
    expect(screen.queryByLabelText('New name for rail')).not.toBeInTheDocument();
  });

  it('keeps the rename open and shows the message when it is refused, and can be cancelled', async () => {
    const api = renderTags();
    api.changeTag.mockRejectedValueOnce(new Error('vault is already a tag'));
    fireEvent.click(await screen.findByRole('button', { name: 'Rename rail' }));
    fireEvent.change(screen.getByLabelText('New name for rail'), { target: { value: 'vault' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save name for rail' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('vault is already a tag');
    expect(screen.getByLabelText('New name for rail')).toHaveValue('vault');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel renaming rail' }));
    expect(screen.queryByLabelText('New name for rail')).not.toBeInTheDocument();
    expect(screen.getByText('rail')).toBeInTheDocument();
  });

  it('adds and removes an alias', async () => {
    const api = renderTags();
    fireEvent.change(await screen.findByLabelText('Alias for rail'), { target: { value: 'Pole' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add alias to rail' }));
    await waitFor(() => expect(api.addAlias).toHaveBeenCalledWith(1, 'Pole'));
    expect(await screen.findByText('Pole')).toBeInTheDocument();
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('');
    fireEvent.click(screen.getByRole('button', { name: 'Remove alias balance from rail' }));
    await waitFor(() => expect(screen.queryByText('balance')).not.toBeInTheDocument());
    expect(api.removeAlias).toHaveBeenCalledWith(1, 'balance');
  });

  it('shows the message when an alias is refused', async () => {
    const api = renderTags();
    api.addAlias.mockRejectedValueOnce(new Error('vault is already a tag'));
    fireEvent.change(await screen.findByLabelText('Alias for rail'), { target: { value: 'vault' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add alias to rail' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('vault is already a tag');
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('vault');
  });

  it('switches the offered flag', async () => {
    const api = renderTags();
    fireEvent.click(await screen.findByRole('switch', { name: 'Offered to the AI model: rail' }));
    await waitFor(() => expect(api.changeTag).toHaveBeenCalledWith(1, { offered: false }));
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Offered to the AI model: rail' })).not.toBeChecked());
  });

  it('searches by name or alias', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    await screen.findByText('vault');
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'balan' } });
    await waitFor(() => expect(screen.queryByText('vault')).not.toBeInTheDocument());
    expect(api.tags).toHaveBeenLastCalledWith('balan');
    expect(screen.getByText('rail')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'zzz' } });
    expect(await screen.findByText('No tags match that search.')).toBeInTheDocument();
  });
  it('keeps an open rename and typed alias text while a search reloads the list', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    fireEvent.click(await screen.findByRole('button', { name: 'Rename rail' }));
    fireEvent.change(screen.getByLabelText('New name for rail'), { target: { value: 'half-typed' } });
    fireEvent.change(screen.getByLabelText('Alias for rail'), { target: { value: 'pending-alias' } });
    const gate = deferred<TagList>();
    api.tags.mockImplementationOnce(() => gate.promise);
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'ra' } });
    // while the search is in flight the old rows stay, with their edits
    expect(screen.getByLabelText('New name for rail')).toHaveValue('half-typed');
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('pending-alias');
    expect(screen.getByText('vault')).toBeInTheDocument();
    gate.resolve({ tags: [rail], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('vault')).not.toBeInTheDocument());
    expect(screen.getByLabelText('New name for rail')).toHaveValue('half-typed');
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('pending-alias');
  });

  it('does not flash Loading when searching after the first load', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    await screen.findByText('vault');
    const gate = deferred<TagList>();
    api.tags.mockImplementationOnce(() => gate.promise);
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'ra' } });
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
    expect(screen.getByText('vault')).toBeInTheDocument();
    gate.resolve({ tags: [rail], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('vault')).not.toBeInTheDocument());
  });

  it('ignores a slow older search answer that arrives after a newer one', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    await screen.findByText('vault');
    const slow = deferred<TagList>();
    const fast = deferred<TagList>();
    api.tags.mockImplementationOnce(() => slow.promise).mockImplementationOnce(() => fast.promise);
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'r' } });
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'va' } });
    fast.resolve({ tags: [{ id: 2, name: 'vault', aliases: [], offered: true }], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('rail')).not.toBeInTheDocument());
    slow.resolve({ tags: [rail], vocabularyVersion: 3 });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText('rail')).not.toBeInTheDocument();
    expect(screen.getByText('vault')).toBeInTheDocument();
  });
});
