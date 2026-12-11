import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ProposalsCard } from './ProposalsCard';
import { ProxyCacheCard } from './ProxyCacheCard';
import { TaggingPage } from './TaggingPage';
import { fakeRunApi, makeRun } from './testing/fakeRunApi';
import type { FileEntry, FilePage, FileQuery, ModelSuggestions, ProxyCacheCleared, ProxyCacheStats, ProposalQuery, ProposedTag, ReviewItem, ReviewQuery, ScanResult, Tag, TagList, TaggingFolder, TaggingOptions, TaggingOptionsChange } from './lib/api';

function fakeApi(initial: TaggingFolder[] = []) {
  let folders = [...initial];
  let nextId = 100;
  return {
    ...fakeTagApi(),
    ...fakeFileApi(),
    ...fakeReviewApi(),
    ...fakeProposalApi(),
    ...fakeProxyApi(),
    ...fakeRunApi(),
    folders: vi.fn(async () => folders),
    addFolder: vi.fn(async (path: string) => {
      const folder = { id: nextId++, path, pendingCount: 0, staleCount: 0, missingCount: 0 };
      folders = [...folders, folder];
      return folder;
    }),
    scanFolder: vi.fn(async (id: number): Promise<ScanResult> => {
      folders = folders.map((f) => (f.id === id ? { ...f, pendingCount: f.pendingCount + 3 } : f));
      return { new: 3, moved: 0, alreadyKnown: 0, duplicateCopies: 0, unreadable: 0, missing: 0, foundAgain: 0, folderFound: true, incomplete: false, emptyFolder: false };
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
    unusedTags: vi.fn(async () => ({ tags: [], total: 0, truncated: false })),
    deleteUnusedTags: vi.fn(async (_ids?: number[]) => ({ removed: 0, names: [], skipped: 0 })),
  };
}

function fakeProxyApi(initial: ProxyCacheStats = { count: 0, bytes: 0 }) {
  let stats = initial;
  return {
    proxyCache: vi.fn(async (): Promise<ProxyCacheStats> => stats),
    clearProxyCache: vi.fn(async (): Promise<ProxyCacheCleared> => {
      const cleared = { removed: stats.count, bytes: stats.bytes };
      stats = { count: 0, bytes: 0 };
      return cleared;
    }),
  };
}

function file(id: number, extra: Partial<FileEntry> = {}): FileEntry {
  return { id, name: `clip-${id}.jpg`, path: `/Volumes/a/clip-${id}.jpg`, folderId: 1, folderPath: '/Volumes/a', kind: 'image', status: 'pending', missing: false, tags: [], reviewTags: [], waitingForReview: false, stamp: null, stale: false, staleReason: null, ...extra };
}

const VIDEO_DEFAULTS = { videoFrameMode: 'spread', videoFrameCount: 6, videoFramePosition: 50, videoInput: 'frames', proxyQuality: 'low', concurrency: 2, autoResume: true } as const;
// What a save sends in spread mode: only the field for the mode.
const SPREAD_CHANGE = { videoInput: 'frames', videoFrameMode: 'spread', videoFrameCount: 6 } as const;

function fakeFileApi(initial: FileEntry[] = [], options: TaggingOptions = { maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, ...VIDEO_DEFAULTS, defaultModel: 'nvidia/nemotron-3.5-super-vl' }) {
  let current = options;
  return {
    files: vi.fn(async (_query: FileQuery = {}): Promise<FilePage> => ({ files: initial, hasMore: false, nextCursor: null })),
    clearMissingFiles: vi.fn(async (_folderId?: number) => ({ removed: 0 })),
    missingFilesCount: vi.fn(async () => ({ count: 0 })),
    tagFile: vi.fn(async (id: number): Promise<FileEntry> => file(id, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }] })),
    models: vi.fn(async (): Promise<ModelSuggestions> => ({ models: [{ id: 'vendor/vision', name: 'Vendor Vision', video: true }, { id: 'other/seer', name: 'Other Seer', video: false }], note: null })),
    options: vi.fn(async () => current),
    changeOptions: vi.fn(async (change: TaggingOptionsChange) => (current = { ...current, ...change })),
  };
}

function reviewItem(fileId: number, tagId: number, extra: Partial<ReviewItem> = {}): ReviewItem {
  return { fileId, fileName: `clip-${fileId}.jpg`, filePath: `/Volumes/a/clip-${fileId}.jpg`, folderPath: '/Volumes/a', tagId, tagName: `tag-${tagId}`, confidence: 0.3, ...extra };
}

/** A queue that behaves like the server's: newest first, shrinking as items are approved or rejected. */
function fakeReviewApi(initial: ReviewItem[] = []) {
  let queue = [...initial];
  const key = (item: ReviewItem) => `${item.fileId}:${item.tagId}`;
  return {
    reviewQueue: vi.fn(async (query: ReviewQuery = {}) => {
      const start = query.before === undefined ? 0 : queue.findIndex((i) => key(i) === query.before) + 1;
      const limit = query.limit ?? 50;
      return { items: queue.slice(start, start + limit), total: queue.length, hasMore: start + limit < queue.length };
    }),
    approveReview: vi.fn(async (fileId: number, tagId: number) => { queue = queue.filter((i) => !(i.fileId === fileId && i.tagId === tagId)); return { total: queue.length }; }),
    rejectReview: vi.fn(async (fileId: number, tagId: number) => { queue = queue.filter((i) => !(i.fileId === fileId && i.tagId === tagId)); return { total: queue.length }; }),
    approveAllReview: vi.fn(async (fileId?: number) => { const before = queue.length; queue = queue.filter((i) => fileId !== undefined && i.fileId !== fileId); return { changed: before - queue.length, total: queue.length }; }),
    rejectAllReview: vi.fn(async (fileId?: number) => { const before = queue.length; queue = queue.filter((i) => fileId !== undefined && i.fileId !== fileId); return { changed: before - queue.length, total: queue.length }; }),
  };
}

function proposedTag(name: string, extra: Partial<ProposedTag> = {}): ProposedTag {
  return { name, suggestedPrimaryId: null, suggestedPrimaryName: null, fileCount: 1, confidence: 0.7, examples: ['clip-1.jpg'], ...extra };
}

/** A proposal list that behaves like the server's: in name order, shrinking as they are decided. */
function fakeProposalApi(initial: ProposedTag[] = []) {
  let list = [...initial];
  const decide = async (name: string) => { list = list.filter((p) => p.name !== name); return { total: list.length }; };
  return {
    proposals: vi.fn(async (query: ProposalQuery = {}) => {
      const start = query.before === undefined ? 0 : list.findIndex((p) => p.name === query.before) + 1;
      const limit = query.limit ?? 50;
      return { items: list.slice(start, start + limit), total: list.length, hasMore: start + limit < list.length };
    }),
    approveProposal: vi.fn(async (name: string, _primaryTagId: number | null) => decide(name)),
    rejectProposal: vi.fn(async (name: string) => decide(name)),
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

const browse = vi.fn(async () => ({ path: '/Volumes', parent: null, entries: [] }));

/** The folder list only: a folder's path also appears as a choice in the Files card's folder filter. */
const folderList = () => within(screen.getByRole('list', { name: 'Tagging folders' }));

/** Enters a folder by clicking its name in the list. Its Scan, Remove or Add action then shows in the header for the current folder. */
async function enter(name: string) {
  const list = await screen.findByRole('list', { name: 'Tagging folders' });
  fireEvent.click(await within(list).findByRole('button', { name }));
}

describe('TaggingPage', () => {
  it('says so when no folder has been added', async () => {
    render(<TaggingPage api={fakeApi()} browse={browse} />);
    expect(await screen.findByText(/No folders yet/)).toBeInTheDocument();
  });

  it('lists the saved folders', async () => {
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 4, staleCount: 0, missingCount: 0 }])} browse={browse} />);
    const items = await within(await screen.findByRole('list', { name: 'Tagging folders' })).findAllByRole('listitem');
    expect(items.map((li) => li.textContent)).toEqual(['/Volumes/a0 pending', '/Volumes/b4 pending']);
  });

  it('shows Scan and Remove in the header for the folder entered, and none on the root rows', async () => {
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 4, staleCount: 0, missingCount: 0 }])} browse={browse} />);
    await screen.findByRole('list', { name: 'Tagging folders' });
    expect(screen.queryByRole('button', { name: /^(Scan|Remove) / })).toBeNull();
    await enter('/Volumes/b');
    const header = within(screen.getByRole('region', { name: 'Current folder' }));
    expect(header.getByRole('button', { name: 'Scan /Volumes/b' })).toBeInTheDocument();
    expect(header.getByRole('button', { name: 'Remove /Volumes/b' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Scan|Remove) \/Volumes\/a/ })).toBeNull();
  });

  it('adds a typed folder, shows it and clears the field', async () => {
    const api = fakeApi();
    render(<TaggingPage api={api} browse={browse} />);
    await screen.findByText(/No folders yet/);
    expect(screen.getByRole('button', { name: 'Add folder' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Folder path'), { target: { value: '  /Volumes/new  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add folder' }));
    await screen.findByRole('list', { name: 'Tagging folders' });
    expect(await folderList().findByText('/Volumes/new')).toBeInTheDocument();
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
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 4, staleCount: 0, missingCount: 0 }]);
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Remove /Volumes/a' }));
    await waitFor(() => expect(api.removeFolder).toHaveBeenCalledWith(1));
    // The folder stays the current one, now unadded, so its header offers Add.
    expect(await screen.findByRole('button', { name: 'Add /Volumes/a' })).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByRole('button', { name: 'Root' }));
    await waitFor(() => expect(folderList().queryByText('/Volumes/a')).not.toBeInTheDocument());
    expect(folderList().getByText('/Volumes/b')).toBeInTheDocument();
  });

  it('shows the pending count for each folder', async () => {
    render(<TaggingPage api={fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 12, staleCount: 0, missingCount: 0 }])} browse={browse} />);
    const treeEl = within(await screen.findByLabelText('Folder tree'));
    expect(await treeEl.findByText('12 pending')).toBeInTheDocument();
    expect(treeEl.getByText('0 pending')).toBeInTheDocument();
  });

  it('scans a folder, shows Scanning while it runs, then the result and the new pending count', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]);
    let finish: (result: ScanResult) => void = () => {};
    api.scanFolder.mockImplementationOnce(() => new Promise<ScanResult>((resolve) => { finish = resolve; }));
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByRole('button', { name: 'Scan /Volumes/a' })).toHaveTextContent('Scanning…');
    expect(screen.getByRole('button', { name: 'Scan /Volumes/a' })).toBeDisabled();
    expect(api.scanFolder).toHaveBeenCalledWith(1);
    api.folders.mockImplementationOnce(async () => [{ id: 1, path: '/Volumes/a', pendingCount: 5, staleCount: 0, missingCount: 0 }]);
    finish({ new: 5, moved: 0, alreadyKnown: 2, duplicateCopies: 0, unreadable: 0, missing: 0, foundAgain: 0, folderFound: true, incomplete: false, emptyFolder: false });
    expect(await screen.findByText('Scan finished: 5 new, 2 already known.')).toBeInTheDocument();
    expect(await within(screen.getByLabelText('Folder tree')).findByText('5 pending')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Scan /Volumes/a' })).toHaveTextContent('Scan');
  });

  it('mentions moved files, copies and unreadable files in the scan result', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]);
    api.scanFolder.mockResolvedValueOnce({ new: 0, moved: 2, alreadyKnown: 1, duplicateCopies: 1, unreadable: 3, missing: 0, foundAgain: 0, folderFound: true, incomplete: false, emptyFolder: false });
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText('Scan finished: 0 new, 2 moved or renamed, 1 already known, 1 skipped as a copy, 3 could not be read.')).toBeInTheDocument();
  });

  it('shows a plain message when the folder has gone and leaves the list usable', async () => {
    const api = fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]);
    api.scanFolder.mockRejectedValueOnce(new Error('That folder is no longer on disk'));
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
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
    expect(within(list).getByText('rail', { ignore: 'option' })).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Aliases of rail' })).getByText('balance', { ignore: 'option' })).toBeInTheDocument();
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
    expect(await screen.findByText('balance-beam', { ignore: 'option' })).toBeInTheDocument();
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
    expect(await screen.findByText('hand-rail', { ignore: 'option' })).toBeInTheDocument();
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
    expect(screen.getByText('rail', { ignore: 'option' })).toBeInTheDocument();
  });

  it('adds and removes an alias', async () => {
    const api = renderTags();
    fireEvent.change(await screen.findByLabelText('Alias for rail'), { target: { value: 'Pole' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add alias to rail' }));
    await waitFor(() => expect(api.addAlias).toHaveBeenCalledWith(1, 'Pole'));
    expect(await screen.findByText('Pole', { ignore: 'option' })).toBeInTheDocument();
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('');
    fireEvent.click(screen.getByRole('button', { name: 'Remove alias balance from rail' }));
    await waitFor(() => expect(screen.queryByText('balance', { ignore: 'option' })).not.toBeInTheDocument());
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
    await screen.findByText('vault', { ignore: 'option' });
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'balan' } });
    await waitFor(() => expect(screen.queryByText('vault', { ignore: 'option' })).not.toBeInTheDocument());
    expect(api.tags).toHaveBeenLastCalledWith('balan');
    expect(screen.getByText('rail', { ignore: 'option' })).toBeInTheDocument();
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
    expect(screen.getByText('vault', { ignore: 'option' })).toBeInTheDocument();
    gate.resolve({ tags: [rail], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('vault', { ignore: 'option' })).not.toBeInTheDocument());
    expect(screen.getByLabelText('New name for rail')).toHaveValue('half-typed');
    expect(screen.getByLabelText('Alias for rail')).toHaveValue('pending-alias');
  });

  it('does not flash Loading when searching after the first load', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    await screen.findByText('vault', { ignore: 'option' });
    const gate = deferred<TagList>();
    api.tags.mockImplementationOnce(() => gate.promise);
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'ra' } });
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
    expect(screen.getByText('vault', { ignore: 'option' })).toBeInTheDocument();
    gate.resolve({ tags: [rail], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('vault', { ignore: 'option' })).not.toBeInTheDocument());
  });

  it('ignores a slow older search answer that arrives after a newer one', async () => {
    const api = renderTags([rail, { id: 2, name: 'vault', aliases: [], offered: true }]);
    await screen.findByText('vault', { ignore: 'option' });
    const slow = deferred<TagList>();
    const fast = deferred<TagList>();
    api.tags.mockImplementationOnce(() => slow.promise).mockImplementationOnce(() => fast.promise);
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'r' } });
    fireEvent.change(screen.getByLabelText('Search tags'), { target: { value: 'va' } });
    fast.resolve({ tags: [{ id: 2, name: 'vault', aliases: [], offered: true }], vocabularyVersion: 3 });
    await waitFor(() => expect(screen.queryByText('rail', { ignore: 'option' })).not.toBeInTheDocument());
    slow.resolve({ tags: [rail], vocabularyVersion: 3 });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText('rail', { ignore: 'option' })).not.toBeInTheDocument();
    expect(screen.getByText('vault', { ignore: 'option' })).toBeInTheDocument();
  });

  describe('Files card', () => {
    const folders: TaggingFolder[] = [{ id: 1, path: '/Volumes/a', pendingCount: 2, staleCount: 0, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 0, staleCount: 0, missingCount: 0 }];

    function pageApi(files: FileEntry[]) {
      const api = { ...fakeApi(folders), ...fakeFileApi(files) };
      return api;
    }

    it('lists files with their kind, status, tags with confidence and folder', async () => {
      const api = pageApi([
        file(2, { kind: 'video', name: 'run.mp4' }),
        file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }, { name: 'rail', confidence: 0.45 }] }),
      ]);
      render(<TaggingPage api={api} browse={browse} />);
      const list = await screen.findByRole('list', { name: 'Files' });
      const rows = within(list).getAllByRole('listitem').filter((li) => li.closest('ul') === list);
      expect(rows).toHaveLength(2);
      expect(rows[0]).toHaveTextContent('run.mp4');
      expect(rows[0]).toHaveTextContent('video');
      expect(rows[1]).toHaveTextContent('clip-1.jpg');
      expect(rows[1]).toHaveTextContent('tagged');
      expect(within(screen.getByRole('list', { name: 'Tags of clip-1.jpg' })).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['balance 90%', 'rail 45%']);
      expect(rows[1]).toHaveTextContent('/Volumes/a');
    });

    it('shows the model id a tagged file was tagged with, under its tags', async () => {
      const stamp = { engine: 'openrouter', model: 'vendor/vision', vocabularyVersion: 1, inputSettings: {}, taggedAt: '2026-12-10T10:00:00+00:00' };
      const api = pageApi([file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }], stamp }), file(2)]);
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Model: vendor/vision')).toBeInTheDocument();
      expect(screen.getAllByText(/^Model: /)).toHaveLength(1);
    });

    it('says so when there are no files', async () => {
      render(<TaggingPage api={pageApi([])} browse={browse} />);
      expect(await screen.findByText(/No files here yet/)).toBeInTheDocument();
    });

    it('tags a pending image, showing Tagging while it runs, then its tags, and reads the pending counts again', async () => {
      const api = pageApi([file(1)]);
      const pending = deferred<FileEntry>();
      api.tagFile.mockImplementationOnce(() => pending.promise);
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Tag clip-1.jpg' }));
      expect(await screen.findByRole('button', { name: 'Tag clip-1.jpg' })).toHaveTextContent('Tagging…');
      expect(screen.getByRole('button', { name: 'Tag clip-1.jpg' })).toBeDisabled();
      const callsBefore = api.folders.mock.calls.length;
      pending.resolve(file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }] }));
      expect(await screen.findByText('balance 90%')).toBeInTheDocument();
      expect(api.tagFile).toHaveBeenCalledWith(1);
      expect(screen.getByRole('button', { name: 'Re-tag clip-1.jpg' })).toBeEnabled();
      await waitFor(() => expect(api.folders.mock.calls.length).toBeGreaterThan(callsBefore));
    });

    it('shows the plain message when tagging fails and keeps the file pending', async () => {
      const api = pageApi([file(1)]);
      api.tagFile.mockRejectedValueOnce(new Error('Add your OpenRouter key in Settings'));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Tag clip-1.jpg' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Add your OpenRouter key in Settings');
      expect(screen.getByRole('button', { name: 'Tag clip-1.jpg' })).toBeEnabled();
      expect(screen.queryByRole('list', { name: 'Tags of clip-1.jpg' })).not.toBeInTheDocument();
    });

    it('tags a video like an image, with the Tag button enabled and the same busy and error states', async () => {
      const api = pageApi([file(3, { kind: 'video', name: 'run.mp4' })]);
      const pending = deferred<FileEntry>();
      api.tagFile.mockImplementationOnce(() => pending.promise);
      render(<TaggingPage api={api} browse={browse} />);
      const button = await screen.findByRole('button', { name: 'Tag run.mp4' });
      expect(button).toBeEnabled();
      expect(button).not.toHaveAttribute('title');
      fireEvent.click(button);
      expect(await screen.findByRole('button', { name: 'Tag run.mp4' })).toHaveTextContent('Tagging…');
      pending.resolve(file(3, { kind: 'video', name: 'run.mp4', status: 'tagged', tags: [{ name: 'balance', confidence: 2 / 3 }] }));
      expect(await screen.findByText('balance 67%')).toBeInTheDocument();
      expect(api.tagFile).toHaveBeenCalledWith(3);
      expect(screen.getByRole('button', { name: 'Re-tag run.mp4' })).toBeEnabled();
    });

    it('shows the plain message when tagging a video fails and keeps it pending', async () => {
      const api = pageApi([file(3, { kind: 'video', name: 'run.mp4' })]);
      api.tagFile.mockRejectedValueOnce(new Error('That video could not be read'));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Tag run.mp4' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That video could not be read');
      expect(screen.getByRole('button', { name: 'Tag run.mp4' })).toBeEnabled();
    });

    it('says in the stamp line what a video was tagged with', async () => {
      const stamp = (inputSettings: Record<string, unknown>) => ({ engine: 'openrouter', model: 'vendor/vision', vocabularyVersion: 1, inputSettings, taggedAt: '2026-12-10T10:00:00+00:00' });
      const api = pageApi([
        file(1, { kind: 'video', name: 'a.mp4', status: 'tagged', stamp: stamp({ kind: 'video', mode: 'spread', frames: 6, maxEdge: 1024 }) }),
        file(2, { kind: 'video', name: 'b.mp4', status: 'tagged', stamp: stamp({ kind: 'video', mode: 'single', position: 50, maxEdge: 1024 }) }),
        file(3, { status: 'tagged', stamp: stamp({ kind: 'image', maxEdge: 1024 }) }),
      ]);
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Input: 6 frames')).toBeInTheDocument();
      expect(screen.getByText('Input: frame at 50%')).toBeInTheDocument();
      expect(screen.getAllByText(/^Input: /)).toHaveLength(2);
    });

    it('loads more files after the last one shown, and hides the button when there are no more', async () => {
      const api = pageApi([]);
      api.files.mockImplementation(async (query: FileQuery = {}) =>
        query.cursor === undefined ? { files: [file(3), file(2)], hasMore: true, nextCursor: 'after-2' } : { files: [file(1)], hasMore: false, nextCursor: null },
      );
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
      expect(await screen.findByText('clip-1.jpg')).toBeInTheDocument();
      expect(api.files).toHaveBeenLastCalledWith({ folderId: undefined, status: undefined, cursor: 'after-2' });
      expect(screen.getByText('clip-3.jpg')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
    });

    it('filters by folder and by status', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: '2' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({ folderId: 2, status: undefined }));
      fireEvent.change(screen.getByLabelText('Filter by status'), { target: { value: 'tagged' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({ folderId: 2, status: 'tagged' }));
    });
  });

  describe('Out of date files', () => {
    const folders: TaggingFolder[] = [{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 3, missingCount: 0 }, { id: 2, path: '/Volumes/b', pendingCount: 0, staleCount: 0, missingCount: 0 }];
    const stale = file(1, { status: 'tagged', stale: true, staleReason: 'tagged with another model', tags: [{ name: 'balance', confidence: 0.9 }] });
    const current = file(2, { status: 'tagged', tags: [{ name: 'rail', confidence: 0.9 }] });

    function pageApi(files: FileEntry[]) {
      return { ...fakeApi(folders), ...fakeFileApi(files) };
    }

    it('marks a file that is out of date with a badge giving the reason, and no other file', async () => {
      render(<TaggingPage api={pageApi([current, stale])} browse={browse} />);
      const list = await screen.findByRole('list', { name: 'Files' });
      expect(within(list).getAllByText('Out of date')).toHaveLength(1);
      expect(within(list).getByText('tagged with another model')).toBeInTheDocument();
    });

    it('can show only the files that are out of date', async () => {
      const api = pageApi([stale]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      fireEvent.change(screen.getByLabelText('Filter by status'), { target: { value: 'stale' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({ folderId: undefined, status: undefined, stale: true }));
    });

    it('offers Tag for a pending file and Re-tag for a tagged one, current or not', async () => {
      render(<TaggingPage api={pageApi([file(3), current, stale])} browse={browse} />);
      expect(await screen.findByRole('button', { name: 'Tag clip-3.jpg' })).toHaveTextContent('Tag');
      expect(screen.getByRole('button', { name: 'Re-tag clip-2.jpg' })).toHaveTextContent('Re-tag');
      expect(screen.getByRole('button', { name: 'Re-tag clip-1.jpg' })).toHaveTextContent('Re-tag');
    });

    it('re-tags one chosen file and shows it as current when the server says so', async () => {
      const api = pageApi([stale]);
      api.tagFile.mockResolvedValueOnce(file(1, { status: 'tagged', tags: [{ name: 'rail', confidence: 0.8 }] }));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Re-tag clip-1.jpg' }));
      expect(await screen.findByText('rail 80%')).toBeInTheDocument();
      expect(api.tagFile).toHaveBeenCalledWith(1);
      expect(within(screen.getByRole('list', { name: 'Files' })).queryByText('Out of date')).toBeNull();
    });

    it('says how many files of a folder are out of date, only when there are some', async () => {
      render(<TaggingPage api={pageApi([])} browse={browse} />);
      const treeEl = within(await screen.findByLabelText('Folder tree'));
      expect(await treeEl.findByText('3 out of date')).toBeInTheDocument();
      expect(treeEl.getAllByText(/out of date$/)).toHaveLength(1);
    });

    it('reads the folders and the files again after the options are saved', async () => {
      const api = pageApi([current]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText('clip-2.jpg');
      const filesBefore = api.files.mock.calls.length;
      const foldersBefore = api.folders.mock.calls.length;
      fireEvent.change(await screen.findByLabelText('Tags per file'), { target: { value: '3' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      await screen.findByText('Options saved.');
      await waitFor(() => expect(api.files.mock.calls.length).toBeGreaterThan(filesBefore));
      expect(api.folders.mock.calls.length).toBeGreaterThan(foldersBefore);
    });
  });

  describe('Tagging options card', () => {
    it('shows the saved options and saves a change', async () => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByLabelText('Tags per file')).toHaveValue(5);
      expect(screen.getByLabelText('Image longest edge (px)')).toHaveValue(1024);
      const save = screen.getByRole('button', { name: 'Save options' });
      expect(save).toBeDisabled();
      fireEvent.change(screen.getByLabelText('Tags per file'), { target: { value: '3' } });
      fireEvent.click(save);
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 3, imageMaxEdge: 1024, threshold: 0.6, model: null, ...SPREAD_CHANGE });
    });

    it('shows the run settings with their defaults', async () => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      expect(await screen.findByLabelText('Files tagged at the same time')).toHaveValue(2);
      expect(screen.getByRole('checkbox', { name: 'Resume interrupted runs automatically' })).toBeChecked();
    });

    it('saves a changed concurrency and auto resume, and sends them only when changed', async () => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Files tagged at the same time'), { target: { value: '4' } });
      fireEvent.click(screen.getByRole('checkbox', { name: 'Resume interrupted runs automatically' }));
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, ...SPREAD_CHANGE, concurrency: 4, autoResume: false });
      expect(screen.getByLabelText('Files tagged at the same time')).toHaveValue(4);
      expect(screen.getByRole('checkbox', { name: 'Resume interrupted runs automatically' })).not.toBeChecked();
    });

    it.each(['0', '9', '', '2.5'])('refuses a concurrency of "%s" before saving', async (value) => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Files tagged at the same time'), { target: { value } });
      expect(screen.getByText('Enter a whole number from 1 to 8')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
    });

    it('shows the server message when the options are refused', async () => {
      const api = fakeApi();
      api.changeOptions.mockRejectedValueOnce(new Error('Tags per file must be between 1 and 20'));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Tags per file'), { target: { value: '99' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Tags per file must be between 1 and 20');
    });

    describe('Video options', () => {
      it('shows the spread frame count by default, with how many images each video sends', async () => {
        render(<TaggingPage api={fakeApi()} browse={browse} />);
        expect(await screen.findByLabelText('Video frames')).toHaveValue('spread');
        expect(screen.getByLabelText('Frames per video')).toHaveValue(6);
        expect(screen.queryByLabelText('Frame position (%)')).not.toBeInTheDocument();
        expect(screen.getByText(/Each video sends 6 images to the model per tag request/)).toBeInTheDocument();
      });

      it('switches to the position field for one frame, and back', async () => {
        render(<TaggingPage api={fakeApi()} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Video frames'), { target: { value: 'single' } });
        expect(screen.getByLabelText('Frame position (%)')).toHaveValue(50);
        expect(screen.queryByLabelText('Frames per video')).not.toBeInTheDocument();
        expect(screen.getByText(/Each video sends 1 image to the model per tag request/)).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Video frames'), { target: { value: 'spread' } });
        expect(screen.getByLabelText('Frames per video')).toBeInTheDocument();
      });

      it('saves the chosen mode and values', async () => {
        const api = fakeApi();
        render(<TaggingPage api={api} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Video frames'), { target: { value: 'single' } });
        fireEvent.change(screen.getByLabelText('Frame position (%)'), { target: { value: '25' } });
        fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
        expect(await screen.findByText('Options saved.')).toBeInTheDocument();
        expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, videoInput: 'frames', videoFrameMode: 'single', videoFramePosition: 25 });
        expect(screen.getByLabelText('Frame position (%)')).toHaveValue(25);
      });

      it('does not send, or hold up saving for, an invalid value in the field that is no longer shown', async () => {
        const api = fakeApi();
        render(<TaggingPage api={api} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Video frames'), { target: { value: 'single' } });
        fireEvent.change(screen.getByLabelText('Frame position (%)'), { target: { value: '150' } });
        expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
        fireEvent.change(screen.getByLabelText('Video frames'), { target: { value: 'spread' } });
        fireEvent.change(screen.getByLabelText('Frames per video'), { target: { value: '8' } });
        const save = screen.getByRole('button', { name: 'Save options' });
        expect(save).toBeEnabled();
        fireEvent.click(save);
        expect(await screen.findByText('Options saved.')).toBeInTheDocument();
        const sent = api.changeOptions.mock.calls[0][0];
        expect(sent).toMatchObject({ videoFrameMode: 'spread', videoFrameCount: 8 });
        expect(sent).not.toHaveProperty('videoFramePosition');
      });

      it('shows the last saved value when switching back to a field whose draft was invalid', async () => {
        render(<TaggingPage api={fakeApi()} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Video frames'), { target: { value: 'single' } });
        fireEvent.change(screen.getByLabelText('Frame position (%)'), { target: { value: '150' } });
        fireEvent.change(screen.getByLabelText('Video frames'), { target: { value: 'spread' } });
        fireEvent.change(screen.getByLabelText('Video frames'), { target: { value: 'single' } });
        expect(screen.getByLabelText('Frame position (%)')).toHaveValue(50);
        expect(screen.queryByText('Enter a number from 0 to 100')).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Save options' })).toBeEnabled(); // the mode differs from the saved one, and the shown value is valid
      });

      it('shows the saved one-frame mode when the options load', async () => {
        const api = fakeApi();
        api.options.mockResolvedValue({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, videoFrameMode: 'single', videoFrameCount: 6, videoFramePosition: 80, videoInput: 'frames', proxyQuality: 'low', concurrency: 2, autoResume: true, defaultModel: 'pipe/model' });
        render(<TaggingPage api={api} browse={browse} />);
        expect(await screen.findByLabelText('Frame position (%)')).toHaveValue(80);
      });

      it('will not save a frame count outside 2 to 16 or a position outside 0 to 100', async () => {
        render(<TaggingPage api={fakeApi()} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Frames per video'), { target: { value: '17' } });
        expect(screen.getByText('Enter a whole number from 2 to 16')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
        fireEvent.change(screen.getByLabelText('Frames per video'), { target: { value: '1' } });
        expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
        fireEvent.change(screen.getByLabelText('Video frames'), { target: { value: 'single' } });
        fireEvent.change(screen.getByLabelText('Frame position (%)'), { target: { value: '101' } });
        expect(screen.getByText('Enter a number from 0 to 100')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
      });

      it('shows the server message when a video option is refused', async () => {
        const api = fakeApi();
        api.changeOptions.mockRejectedValueOnce(new Error('Frames per video must be between 2 and 16'));
        render(<TaggingPage api={api} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Frames per video'), { target: { value: '8' } });
        fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('Frames per video must be between 2 and 16');
      });
    });

    const suggestions = () => Array.from(document.querySelectorAll('datalist option')).map((o) => o.getAttribute('value'));

    it('shows that the pipeline model is used when no model is chosen, and offers suggestions', async () => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      const model = await screen.findByLabelText('Model');
      expect(model).toHaveValue('');
      expect(model).toHaveAttribute('placeholder', 'nvidia/nemotron-3.5-super-vl');
      expect(screen.getByText(/Using the pipeline's model: nvidia\/nemotron-3\.5-super-vl/)).toBeInTheDocument();
      await waitFor(() => expect(suggestions()).toEqual(['vendor/vision', 'other/seer']));
      expect(screen.getByRole('button', { name: "Use the pipeline's model" })).toBeDisabled();
    });

    it('saves a chosen model and then shows it', async () => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Model'), { target: { value: '  vendor/vision ' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: 'vendor/vision', ...SPREAD_CHANGE });
      expect(screen.getByLabelText('Model')).toHaveValue('vendor/vision');
      expect(screen.getByText(/Using vendor\/vision for tagging/)).toBeInTheDocument();
    });

    it('says a typed model will be used once saved, not before', async () => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'vendor/vision' } });
      expect(screen.getByText(/Will use vendor\/vision once saved/)).toBeInTheDocument();
      expect(screen.queryByText(/Using vendor\/vision/)).not.toBeInTheDocument();
    });

    it('says the pipeline model will be used once saved when a saved model is cleared', async () => {
      const api = fakeApi();
      api.options.mockResolvedValue({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: 'vendor/vision', ...VIDEO_DEFAULTS, defaultModel: 'pipe/model' });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText(/Using vendor\/vision for tagging/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: "Use the pipeline's model" }));
      expect(screen.getByText(/Will use the pipeline's model once saved: pipe\/model/)).toBeInTheDocument();
    });

    it('shows a saved model and clears it back to the pipeline model', async () => {
      const api = fakeApi();
      api.options.mockResolvedValue({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: 'vendor/vision', ...VIDEO_DEFAULTS, defaultModel: 'pipe/model' });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByLabelText('Model')).toHaveValue('vendor/vision');
      fireEvent.click(screen.getByRole('button', { name: "Use the pipeline's model" }));
      expect(screen.getByLabelText('Model')).toHaveValue('');
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      await waitFor(() => expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, ...SPREAD_CHANGE }));
    });

    it('does not save a model id with spaces', async () => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'two words' } });
      expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
      expect(screen.getByText('A model id has no spaces')).toBeInTheDocument();
    });

    it.each([['a zero-width space', 'a\u200bb'], ['a no-break space', 'a\u00a0b'], ['a control character', 'a\u0001b'], ['a line separator', 'a\u2028b']])('does not save a model id with %s', async (_name, bad) => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Model'), { target: { value: bad } });
      expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
      expect(screen.getByText('A model id has no spaces')).toBeInTheDocument();
    });

    it('shows the note when the live list could not be loaded, and still lists the fallback', async () => {
      const api = fakeApi();
      api.models.mockResolvedValue({ models: [{ id: 'nvidia/nemotron-3.5-super-vl', name: 'Nemotron', video: true }], note: 'The live list of models could not be loaded' });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('The live list of models could not be loaded')).toBeInTheDocument();
      expect(suggestions()).toEqual(['nvidia/nemotron-3.5-super-vl']);
    });

    it('still lets a model be typed when the suggestions cannot be read', async () => {
      const api = fakeApi();
      api.models.mockRejectedValue(new Error('down'));
      render(<TaggingPage api={api} browse={browse} />);
      const model = await screen.findByLabelText('Model');
      expect(model).toBeEnabled();
      fireEvent.change(model, { target: { value: 'typed/model' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: 'typed/model', ...SPREAD_CHANGE });
    });

    it('shows the server message when a model is refused', async () => {
      const api = fakeApi();
      api.changeOptions.mockRejectedValueOnce(new Error('Model must not contain spaces'));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'a/b' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Model must not contain spaces');
    });
  });

  describe('Threshold option', () => {
    it('shows the threshold as a percentage and saves it as a number from 0 to 1', async () => {
      const api = fakeApi();
      render(<TaggingPage api={api} browse={browse} />);
      const field = await screen.findByLabelText('Review threshold (%)');
      expect(field).toHaveValue(60);
      expect(screen.getByText(/does not move tags already stored/)).toBeInTheDocument();
      fireEvent.change(field, { target: { value: '75' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.75, model: null, ...SPREAD_CHANGE });
      expect(screen.getByLabelText('Review threshold (%)')).toHaveValue(75);
    });

    it.each(['101', '-1', ''])('does not save a threshold of "%s"', async (bad) => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Review threshold (%)'), { target: { value: bad } });
      expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
    });

    it('shows the server message when a threshold is refused', async () => {
      const api = fakeApi();
      api.changeOptions.mockRejectedValueOnce(new Error('Threshold must be a number between 0 and 1'));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Review threshold (%)'), { target: { value: '50' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Threshold must be a number between 0 and 1');
    });
  });

  describe('Review card', () => {
    const queueList = () => screen.findByRole('list', { name: 'Review queue' });

    function reviewPageApi(items: ReviewItem[], files: FileEntry[] = []) {
      return { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]), ...fakeFileApi(files), ...fakeReviewApi(items) };
    }

    it('says so when nothing is waiting for review', async () => {
      render(<TaggingPage api={reviewPageApi([])} browse={browse} />);
      expect(await screen.findByText(/Nothing is waiting for review/)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Approve all' })).not.toBeInTheDocument();
    });

    it('shows the count and each queued tag with its file and confidence', async () => {
      render(<TaggingPage api={reviewPageApi([reviewItem(2, 7, { tagName: 'rail', confidence: 0.45 }), reviewItem(1, 8, { tagName: 'vault', confidence: 0.3 })])} browse={browse} />);
      const rows = within(await queueList()).getAllByRole('listitem');
      expect(rows.map((r) => r.textContent)).toEqual(['clip-2.jpgrail 45%ApproveReject', 'clip-1.jpgvault 30%ApproveReject']);
      expect(screen.getByText('2 tags waiting for review')).toBeInTheDocument();
    });

    it('approves one tag: it leaves the queue and the count drops', async () => {
      const api = reviewPageApi([reviewItem(2, 7, { tagName: 'rail' }), reviewItem(1, 8, { tagName: 'vault' })]);
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve rail on clip-2.jpg' }));
      await waitFor(() => expect(screen.queryByText('rail 30%')).not.toBeInTheDocument());
      expect(api.approveReview).toHaveBeenCalledWith(2, 7);
      expect(screen.getByText('1 tag waiting for review')).toBeInTheDocument();
      expect(screen.getByText('vault 30%')).toBeInTheDocument();
    });

    it('rejects one tag the same way', async () => {
      const api = reviewPageApi([reviewItem(2, 7, { tagName: 'rail' })]);
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Reject rail on clip-2.jpg' }));
      expect(await screen.findByText(/Nothing is waiting for review/)).toBeInTheDocument();
      expect(api.rejectReview).toHaveBeenCalledWith(2, 7);
    });

    it('shows the plain message when an action fails and keeps the item', async () => {
      const api = reviewPageApi([reviewItem(2, 7, { tagName: 'rail' })]);
      api.approveReview.mockRejectedValueOnce(new Error('That tag is not waiting for review'));
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve rail on clip-2.jpg' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That tag is not waiting for review');
      expect(screen.getByText('rail 30%')).toBeInTheDocument();
    });

    it('disables the buttons while an action runs', async () => {
      const api = reviewPageApi([reviewItem(2, 7, { tagName: 'rail' }), reviewItem(1, 8, { tagName: 'vault' })]);
      const pending = deferred<{ total: number }>();
      api.approveReview.mockImplementationOnce(() => pending.promise);
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve rail on clip-2.jpg' }));
      expect(screen.getByRole('button', { name: 'Reject vault on clip-1.jpg' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Approve all' })).toBeDisabled();
      pending.resolve({ total: 1 });
      await waitFor(() => expect(screen.getByRole('button', { name: 'Reject vault on clip-1.jpg' })).toBeEnabled());
    });

    it('approves everything in one action', async () => {
      const api = reviewPageApi([reviewItem(2, 7), reviewItem(1, 8)]);
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve all' }));
      expect(await screen.findByText(/Nothing is waiting for review/)).toBeInTheDocument();
      expect(api.approveAllReview).toHaveBeenCalledWith();
    });

    it('asks before rejecting everything, and does nothing when cancelled', async () => {
      const api = reviewPageApi([reviewItem(2, 7), reviewItem(1, 8)]);
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Reject all' }));
      const dialog = screen.getByRole('dialog', { name: 'Reject all queued tags' });
      expect(dialog).toHaveTextContent('2 tags');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(api.rejectAllReview).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole('button', { name: 'Reject all' }));
      fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reject all tags' }));
      expect(await screen.findByText(/Nothing is waiting for review/)).toBeInTheDocument();
      expect(api.rejectAllReview).toHaveBeenCalledWith();
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('loads more after the last item shown', async () => {
      const api = reviewPageApi([reviewItem(3, 1), reviewItem(2, 2), reviewItem(1, 3)]);
      api.reviewQueue.mockImplementation(async (query: ReviewQuery = {}) =>
        query.before === undefined
          ? { items: [reviewItem(3, 1), reviewItem(2, 2)], total: 3, hasMore: true }
          : { items: [reviewItem(1, 3)], total: 3, hasMore: false },
      );
      render(<TaggingPage api={api} browse={browse} />);
      await queueList();
      fireEvent.click(screen.getByRole('button', { name: 'Load more tags' }));
      expect(await screen.findByText('clip-1.jpg')).toBeInTheDocument();
      expect(api.reviewQueue).toHaveBeenLastCalledWith({ before: '2:2' });
      expect(screen.queryByRole('button', { name: 'Load more tags' })).not.toBeInTheDocument();
    });

    it('says when the queue cannot be read', async () => {
      const api = reviewPageApi([]);
      api.reviewQueue.mockRejectedValue(new Error('down'));
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Could not read the review queue')).toBeInTheDocument();
    });

    it('updates the Files card after an approval', async () => {
      const api = reviewPageApi([reviewItem(1, 7, { tagName: 'rail', confidence: 0.3 })]);
      let approved = false;
      api.files.mockImplementation(async () => ({
        files: [file(1, { status: 'tagged', tags: approved ? [{ name: 'rail', confidence: 0.3 }] : [], reviewTags: approved ? [] : [{ name: 'rail', confidence: 0.3 }], waitingForReview: !approved })],
        hasMore: false,
        nextCursor: null,
      }));
      api.approveReview.mockImplementation(async () => { approved = true; return { total: 0 }; });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('rail 30% to review')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Approve rail on clip-1.jpg' }));
      await waitFor(() => expect(screen.queryByText('rail 30% to review')).not.toBeInTheDocument());
      const tags = within(screen.getByRole('list', { name: 'Tags of clip-1.jpg' }));
      expect(tags.getByText('rail 30%')).toBeInTheDocument();
    });

    it('reads the queue again after a file is tagged', async () => {
      const api = reviewPageApi([], [file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText(/Nothing is waiting for review/);
      const calls = api.reviewQueue.mock.calls.length;
      fireEvent.click(await screen.findByRole('button', { name: 'Tag clip-1.jpg' }));
      await waitFor(() => expect(api.reviewQueue.mock.calls.length).toBeGreaterThan(calls));
    });
  });

  describe('Files card queued tags', () => {
    it('shows queued tags apart from applied ones, with the words to review', async () => {
      const api = { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]), ...fakeFileApi([file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }], reviewTags: [{ name: 'rail', confidence: 0.4 }], waitingForReview: true })]) };
      render(<TaggingPage api={api} browse={browse} />);
      const tags = within(await screen.findByRole('list', { name: 'Tags of clip-1.jpg' }));
      expect(tags.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['balance 90%', 'rail 40% to review']);
    });

    it('does not say "No tags fitted" when only queued tags exist', async () => {
      const api = { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]), ...fakeFileApi([file(1, { status: 'tagged', reviewTags: [{ name: 'rail', confidence: 0.4 }], waitingForReview: true })]) };
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText('rail 40% to review');
      expect(screen.queryByText('No tags fitted')).not.toBeInTheDocument();
    });
  });

  describe('Proposed tags card', () => {
    const balance: Tag = { id: 7, name: 'balance', aliases: [], offered: true };
    const rail: Tag = { id: 8, name: 'rail', aliases: [], offered: true };
    const proposalList = () => screen.findByRole('list', { name: 'Proposed tags' });

    function proposalPageApi(items: ProposedTag[], files: FileEntry[] = []) {
      return { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]), ...fakeTagApi([balance, rail]), ...fakeFileApi(files), ...fakeProposalApi(items) };
    }
    const wording = proposedTag('balancing-on-a-rail', { suggestedPrimaryId: 7, suggestedPrimaryName: 'balance', fileCount: 3, confidence: 0.82, examples: ['a.jpg', 'b.jpg', 'c.jpg'] });

    it('says so when nothing is proposed', async () => {
      render(<TaggingPage api={proposalPageApi([])} browse={browse} />);
      expect(await screen.findByText(/No tags are proposed/)).toBeInTheDocument();
    });

    it('shows each proposal with its files, examples, the suggested tag chosen and what approving will do', async () => {
      render(<TaggingPage api={proposalPageApi([wording, proposedTag('kerb', { fileCount: 5, examples: ['x.jpg', 'y.jpg', 'z.jpg'] })])} browse={browse} />);
      const rows = within(await proposalList()).getAllByRole('listitem');
      expect(rows).toHaveLength(2);
      expect(rows[0]).toHaveTextContent('balancing-on-a-rail');
      expect(rows[0]).toHaveTextContent('3 files, up to 82%');
      expect(rows[0]).toHaveTextContent('a.jpg, b.jpg, c.jpg');
      expect(within(rows[0]).getByRole('combobox', { name: 'Rewrite balancing-on-a-rail to' })).toHaveDisplayValue('balance');
      expect(rows[0]).toHaveTextContent("Add 'balancing-on-a-rail' as another wording for 'balance'");
      expect(screen.getByText('2 proposed tags waiting')).toBeInTheDocument();
    });

    it('offers every tag and a way to add a new one, and says how many more files there are', async () => {
      render(<TaggingPage api={proposalPageApi([proposedTag('kerb', { fileCount: 5, examples: ['x.jpg', 'y.jpg', 'z.jpg'] })])} browse={browse} />);
      const select = await screen.findByRole('combobox', { name: 'Rewrite kerb to' });
      await waitFor(() => expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual(['None, add as a new tag', 'balance', 'rail']));
      expect(select).toHaveDisplayValue('None, add as a new tag');
      expect(screen.getByText('x.jpg, y.jpg, z.jpg and 2 more')).toBeInTheDocument();
      expect(screen.getByText("Add 'kerb' as a new tag")).toBeInTheDocument();
    });

    it('approves as the suggested tag, and the proposal leaves, the count drops and the tag list and files are read again', async () => {
      const api = proposalPageApi([wording, proposedTag('kerb')]);
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      const tagCalls = api.tags.mock.calls.length;
      const fileCalls = api.files.mock.calls.length;
      fireEvent.click(screen.getByRole('button', { name: 'Approve balancing-on-a-rail' }));
      await waitFor(() => expect(screen.queryByText('balancing-on-a-rail')).not.toBeInTheDocument());
      expect(api.approveProposal).toHaveBeenCalledWith('balancing-on-a-rail', 7);
      expect(screen.getByText('1 proposed tag waiting')).toBeInTheDocument();
      await waitFor(() => expect(api.tags.mock.calls.length).toBeGreaterThan(tagCalls));
      await waitFor(() => expect(api.files.mock.calls.length).toBeGreaterThan(fileCalls));
    });

    it('shows the new alias in the tag list after approving', async () => {
      const api = proposalPageApi([wording]);
      api.approveProposal.mockImplementation(async (name: string) => { await api.addAlias(7, name); return { total: 0 }; });
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve balancing-on-a-rail' }));
      const tagList = await screen.findByRole('list', { name: 'Tags' });
      await waitFor(() => expect(within(tagList).getByText('balancing-on-a-rail')).toBeInTheDocument());
    });

    it('approves as another tag when the user picks one, and as a new tag when they pick none', async () => {
      const api = proposalPageApi([wording, proposedTag('kerb', { suggestedPrimaryId: 7, suggestedPrimaryName: 'balance' })]);
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      const first = await screen.findByRole('combobox', { name: 'Rewrite balancing-on-a-rail to' });
      await waitFor(() => expect(within(first).getAllByRole('option')).toHaveLength(3));
      fireEvent.change(first, { target: { value: '8' } });
      expect(screen.getByText("Add 'balancing-on-a-rail' as another wording for 'rail'")).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Approve balancing-on-a-rail' }));
      await waitFor(() => expect(api.approveProposal).toHaveBeenCalledWith('balancing-on-a-rail', 8));
      fireEvent.change(await screen.findByRole('combobox', { name: 'Rewrite kerb to' }), { target: { value: 'new' } });
      expect(screen.getByText("Add 'kerb' as a new tag")).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Approve kerb' }));
      await waitFor(() => expect(api.approveProposal).toHaveBeenCalledWith('kerb', null));
    });

    describe('when the list is read again', () => {
      function reloadable(suggestedPrimaryId: number | null, suggestedPrimaryName: string | null) {
        let current = proposedTag('kerb', { suggestedPrimaryId, suggestedPrimaryName });
        const api = { ...fakeTagApi([balance, rail]), ...fakeProposalApi([]) };
        api.proposals.mockImplementation(async () => ({ items: [current], total: 1, hasMore: false }));
        const ui = (revision: number) => <ProposalsCard api={api} taggedRevision={revision} vocabularyRevision={0} onChanged={() => {}} />;
        return { ui, suggest: (id: number | null, name: string | null) => { current = proposedTag('kerb', { suggestedPrimaryId: id, suggestedPrimaryName: name }); } };
      }

      it('follows a changed suggestion while the user has not touched the choice', async () => {
        const { ui, suggest } = reloadable(7, 'balance');
        const { rerender } = render(ui(0));
        expect(await screen.findByRole('combobox', { name: 'Rewrite kerb to' })).toHaveDisplayValue('balance');
        suggest(8, 'rail');
        rerender(ui(1));
        await waitFor(() => expect(screen.getByRole('combobox', { name: 'Rewrite kerb to' })).toHaveDisplayValue('rail'));
        suggest(null, null);
        rerender(ui(2));
        await waitFor(() => expect(screen.getByRole('combobox', { name: 'Rewrite kerb to' })).toHaveDisplayValue('None, add as a new tag'));
      });

      it('keeps the choice the user made by hand', async () => {
        const { ui, suggest } = reloadable(7, 'balance');
        const { rerender } = render(ui(0));
        fireEvent.change(await screen.findByRole('combobox', { name: 'Rewrite kerb to' }), { target: { value: 'new' } });
        suggest(8, 'rail');
        rerender(ui(1));
        await waitFor(() => expect(screen.getByRole('combobox', { name: 'Rewrite kerb to' })).toBeInTheDocument());
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(screen.getByRole('combobox', { name: 'Rewrite kerb to' })).toHaveDisplayValue('None, add as a new tag');
      });
    });

    it('rejects a proposal: it leaves and the count drops', async () => {
      const api = proposalPageApi([proposedTag('kerb')]);
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      fireEvent.click(screen.getByRole('button', { name: 'Reject kerb' }));
      expect(await screen.findByText(/No tags are proposed/)).toBeInTheDocument();
      expect(api.rejectProposal).toHaveBeenCalledWith('kerb');
    });

    it('keeps the proposal and shows the message when the server refuses', async () => {
      const api = proposalPageApi([proposedTag('kerb')]);
      api.approveProposal.mockRejectedValueOnce(new Error('kerb is already a tag'));
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      fireEvent.click(screen.getByRole('button', { name: 'Approve kerb' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('kerb is already a tag');
      expect(screen.getByRole('button', { name: 'Approve kerb' })).toBeEnabled();
    });

    it('disables the buttons while a decision is being made', async () => {
      const api = proposalPageApi([proposedTag('kerb'), proposedTag('ledge')]);
      const pending = deferred<{ total: number }>();
      api.rejectProposal.mockImplementationOnce(() => pending.promise);
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      fireEvent.click(screen.getByRole('button', { name: 'Reject kerb' }));
      await waitFor(() => expect(screen.getByRole('button', { name: 'Approve ledge' })).toBeDisabled());
      pending.resolve({ total: 1 });
      await waitFor(() => expect(screen.getByRole('button', { name: 'Approve ledge' })).toBeEnabled());
    });

    it('loads more proposals after the last one shown', async () => {
      const api = proposalPageApi([proposedTag('b', { fileCount: 2 }), proposedTag('a', { fileCount: 1 }), proposedTag('c', { fileCount: 1 })]);
      api.proposals.mockImplementation(async (query: ProposalQuery = {}) =>
        query.before === undefined
          ? { items: [proposedTag('b', { fileCount: 2 }), proposedTag('a', { fileCount: 1 })], total: 3, hasMore: true }
          : { items: [proposedTag('c', { fileCount: 1 })], total: 3, hasMore: false },
      );
      render(<TaggingPage api={api} browse={browse} />);
      await proposalList();
      fireEvent.click(screen.getByRole('button', { name: 'Load more proposed tags' }));
      await waitFor(() => expect(within(screen.getByRole('list', { name: 'Proposed tags' })).getAllByRole('listitem')).toHaveLength(3));
      expect(api.proposals).toHaveBeenLastCalledWith({ before: 'a' });
      expect(screen.queryByRole('button', { name: 'Load more proposed tags' })).not.toBeInTheDocument();
    });

    it('says so when the proposals cannot be read', async () => {
      const api = proposalPageApi([]);
      api.proposals.mockRejectedValue(new Error('down'));
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Could not read the proposed tags')).toBeInTheDocument();
    });

    it('reads the proposals again after a file is tagged', async () => {
      const api = proposalPageApi([], [file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText(/No tags are proposed/);
      const calls = api.proposals.mock.calls.length;
      fireEvent.click(await screen.findByRole('button', { name: 'Tag clip-1.jpg' }));
      await waitFor(() => expect(api.proposals.mock.calls.length).toBeGreaterThan(calls));
    });

    it('does not say "No tags fitted" for a file that only has proposed tags waiting', async () => {
      const api = proposalPageApi([], [file(1, { status: 'tagged', waitingForReview: true })]);
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Proposed tags waiting')).toBeInTheDocument();
      expect(screen.queryByText('No tags fitted')).not.toBeInTheDocument();
    });
  });

  describe('Proxy video options', () => {
    const chooseProxy = async (api = fakeApi()) => {
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Video input'), { target: { value: 'proxy' } });
      return api;
    };

    it('sends sampled frames by default, with no proxy quality shown', async () => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      expect(await screen.findByLabelText('Video input')).toHaveValue('frames');
      expect(screen.queryByLabelText('Proxy quality')).not.toBeInTheDocument();
      expect(screen.getByLabelText('Video frames')).toBeInTheDocument();
    });

    it('shows the proxy quality, and says its scores are less reliable, once a proxy is chosen', async () => {
      await chooseProxy();
      expect(screen.getByLabelText('Proxy quality')).toHaveValue('low');
      expect(screen.getByText(/Scores from a whole-video proxy are less reliable than the share of frames/)).toBeInTheDocument();
      expect(screen.queryByLabelText('Video frames')).not.toBeInTheDocument();
      expect(screen.queryByLabelText('Frames per video')).not.toBeInTheDocument();
    });

    it('offers the three qualities with their size', async () => {
      await chooseProxy();
      const options = within(screen.getByLabelText('Proxy quality')).getAllByRole('option').map((o) => o.textContent);
      expect(options).toEqual(['Low (240 px tall, 4 frames a second)', 'Medium (360 px tall, 6 frames a second)', 'High (480 px tall, 8 frames a second)']);
    });

    it('saves the input and quality, and only those of the video settings', async () => {
      const api = await chooseProxy();
      fireEvent.change(screen.getByLabelText('Proxy quality'), { target: { value: 'medium' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByText('Options saved.')).toBeInTheDocument();
      expect(api.changeOptions).toHaveBeenCalledWith({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, videoInput: 'proxy', proxyQuality: 'medium' });
      expect(screen.getByLabelText('Proxy quality')).toHaveValue('medium');
    });

    it('is not held up by a bad frame count that is no longer shown', async () => {
      render(<TaggingPage api={fakeApi()} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Frames per video'), { target: { value: '99' } });
      fireEvent.change(screen.getByLabelText('Video input'), { target: { value: 'proxy' } });
      expect(screen.getByRole('button', { name: 'Save options' })).toBeEnabled();
    });

    it('shows a saved proxy choice when the options load', async () => {
      const api = fakeApi();
      api.options.mockResolvedValue({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, ...VIDEO_DEFAULTS, videoInput: 'proxy', proxyQuality: 'high', defaultModel: 'pipe/model' });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByLabelText('Video input')).toHaveValue('proxy');
      expect(screen.getByLabelText('Proxy quality')).toHaveValue('high');
      expect(screen.getByRole('button', { name: 'Save options' })).toBeDisabled();
    });

    it('shows the server message when the options are refused', async () => {
      const api = await chooseProxy();
      api.changeOptions.mockRejectedValueOnce(new Error('Proxy quality must be one of: low, medium, high'));
      fireEvent.click(screen.getByRole('button', { name: 'Save options' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Proxy quality must be one of');
    });

    describe('the model may not accept video', () => {
      const HINT = 'This model may not accept video. Use frames instead, or pick another model.';

      it('warns when the chosen model is known not to take video', async () => {
        await chooseProxy();
        fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'other/seer' } });
        expect(await screen.findByText(HINT)).toBeInTheDocument();
      });

      it('does not warn for a model that takes video', async () => {
        await chooseProxy();
        fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'vendor/vision' } });
        await waitFor(() => expect(screen.getByLabelText('Model')).toHaveValue('vendor/vision'));
        expect(screen.queryByText(HINT)).not.toBeInTheDocument();
      });

      it('does not warn for a model that is not on the list', async () => {
        await chooseProxy();
        fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'typed/unknown' } });
        expect(screen.queryByText(HINT)).not.toBeInTheDocument();
      });

      it('warns about the pipeline model when no model is chosen and the list says it takes no video', async () => {
        const api = fakeApi();
        api.options.mockResolvedValue({ maxTags: 5, imageMaxEdge: 1024, threshold: 0.6, model: null, ...VIDEO_DEFAULTS, videoInput: 'proxy', defaultModel: 'other/seer' });
        render(<TaggingPage api={api} browse={browse} />);
        expect(await screen.findByText(HINT)).toBeInTheDocument();
      });

      it('says nothing while frames are chosen', async () => {
        render(<TaggingPage api={fakeApi()} browse={browse} />);
        fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'other/seer' } });
        expect(screen.queryByText(HINT)).not.toBeInTheDocument();
      });
    });
  });

  describe('Proxy cache card', () => {
    const cachePageApi = (stats: ProxyCacheStats) => ({ ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 0, staleCount: 0, missingCount: 0 }]), ...fakeFileApi([file(1, { kind: 'video', name: 'run.mp4' })]), ...fakeProxyApi(stats) });

    it('says how many proxies are kept and their size', async () => {
      render(<TaggingPage api={cachePageApi({ count: 3, bytes: 5 * 1024 * 1024 })} browse={browse} />);
      expect(await screen.findByText('3 proxies, 5.0 MB')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Clear proxy cache' })).toBeEnabled();
    });

    it('says so, and cannot clear, when none are kept', async () => {
      render(<TaggingPage api={cachePageApi({ count: 0, bytes: 0 })} browse={browse} />);
      expect(await screen.findByText('No proxies kept.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Clear proxy cache' })).toBeDisabled();
    });

    it('asks first, then clears and shows the empty cache', async () => {
      const api = cachePageApi({ count: 1, bytes: 2048 });
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear proxy cache' }));
      expect(api.clearProxyCache).not.toHaveBeenCalled();
      fireEvent.click(within(screen.getByRole('dialog', { name: 'Clear proxy cache' })).getByRole('button', { name: 'Clear proxies' }));
      expect(await screen.findByText('No proxies kept.')).toBeInTheDocument();
      expect(api.clearProxyCache).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('dialog', { name: 'Clear proxy cache' })).not.toBeInTheDocument();
    });

    it('keeps the proxies when the question is cancelled', async () => {
      const api = cachePageApi({ count: 1, bytes: 2048 });
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear proxy cache' }));
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(api.clearProxyCache).not.toHaveBeenCalled();
      expect(screen.getByText('1 proxy, 2.0 KB')).toBeInTheDocument();
    });

    it('is busy while clearing, and shows the message when it fails', async () => {
      const api = cachePageApi({ count: 1, bytes: 2048 });
      let fail: (error: Error) => void = () => {};
      api.clearProxyCache.mockImplementationOnce(() => new Promise<ProxyCacheCleared>((_resolve, reject) => { fail = reject; }));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear proxy cache' }));
      fireEvent.click(screen.getByRole('button', { name: 'Clear proxies' }));
      expect(await screen.findByRole('button', { name: 'Clearing…' })).toBeDisabled();
      fail(new Error('Could not clear'));
      expect(await screen.findByRole('alert')).toHaveTextContent('Could not clear');
      expect(screen.getByText('1 proxy, 2.0 KB')).toBeInTheDocument();
    });

    it('keeps the last count on screen, and Clear enabled, while it is read again', async () => {
      const api = fakeProxyApi({ count: 2, bytes: 4096 });
      let resolve: (stats: ProxyCacheStats) => void = () => {};
      const { rerender } = render(<ProxyCacheCard api={api} revision={0} />);
      expect(await screen.findByText('2 proxies, 4.0 KB')).toBeInTheDocument();
      api.proxyCache.mockImplementationOnce(() => new Promise<ProxyCacheStats>((r) => { resolve = r; }));
      rerender(<ProxyCacheCard api={api} revision={1} />);
      await waitFor(() => expect(api.proxyCache).toHaveBeenCalledTimes(2));
      expect(screen.getByText('2 proxies, 4.0 KB')).toBeInTheDocument();
      expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Clear proxy cache' })).toBeEnabled();
      resolve({ count: 1, bytes: 2048 });
      expect(await screen.findByText('1 proxy, 2.0 KB')).toBeInTheDocument();
    });

    it('reads the cache again after a file is tagged', async () => {
      const api = cachePageApi({ count: 0, bytes: 0 });
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText('No proxies kept.');
      const before = api.proxyCache.mock.calls.length;
      fireEvent.click(await screen.findByRole('button', { name: 'Tag run.mp4' }));
      await waitFor(() => expect(api.proxyCache.mock.calls.length).toBeGreaterThan(before));
    });

    it('shows a proxy file as tagged from a proxy', async () => {
      const api = cachePageApi({ count: 0, bytes: 0 });
      api.files.mockResolvedValue({ files: [file(2, { kind: 'video', name: 'p.mp4', status: 'tagged', stamp: { engine: 'openrouter', model: 'vendor/vision', vocabularyVersion: 1, inputSettings: { kind: 'video', mode: 'proxy', quality: 'low', maxHeight: 240, fps: 4 }, taggedAt: '2026-12-10T10:00:00+00:00' } })], hasMore: false, nextCursor: null });
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText('Input: low quality proxy')).toBeInTheDocument();
    });
  });
});

describe('Run card on the page', () => {
  it('is the first card under the file details, at the top of the tagging panel', async () => {
    render(<TaggingPage api={fakeApi()} browse={browse} />);
    await screen.findByRole('button', { name: 'Tag now' });
    const panel = within(screen.getByRole('region', { name: 'Tagging panel' }));
    expect(panel.getAllByRole('region').slice(0, 2).map((region) => region.getAttribute('aria-label'))).toEqual(['File details', 'Run']);
  });

  describe('while a run is going', () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); });

    it('reads the folder counts and the files again as files are tagged', async () => {
      const runs = fakeRunApi(makeRun({ total: 10, done: 0, queued: 10 }));
      const api = { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 10, staleCount: 0, missingCount: 0 }]), ...runs };
      render(<TaggingPage api={api} browse={browse} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      const folderReads = api.folders.mock.calls.length;
      const fileReads = api.files.mock.calls.length;
      const reviewReads = api.reviewQueue.mock.calls.length;
      runs.set(makeRun({ total: 10, done: 4, queued: 6 }));
      await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
      expect(api.folders.mock.calls.length).toBeGreaterThan(folderReads);
      expect(api.files.mock.calls.length).toBeGreaterThan(fileReads);
      expect(api.reviewQueue.mock.calls.length).toBeGreaterThan(reviewReads);
    });

    it('does not keep reading while nothing changes', async () => {
      const runs = fakeRunApi(makeRun({ total: 10, done: 4, queued: 6 }));
      const api = { ...fakeApi([{ id: 1, path: '/Volumes/a', pendingCount: 10, staleCount: 0, missingCount: 0 }]), ...runs };
      render(<TaggingPage api={api} browse={browse} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      const folderReads = api.folders.mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
      expect(api.folders.mock.calls.length).toBe(folderReads);
    });
  });
});

describe('Missing files', () => {
  const SCAN: ScanResult = { new: 0, moved: 0, alreadyKnown: 2, duplicateCopies: 0, unreadable: 0, missing: 0, foundAgain: 0, folderFound: true, incomplete: false, emptyFolder: false };

  /** A page with files, some missing, and a folder list that goes down as the missing files are cleared. */
  function missingApi(missingCount: number, files: FileEntry[] = [file(2, { name: 'gone.mp4', kind: 'video', missing: true }), file(1)], removedFolderMissing = 0) {
    let orphans = removedFolderMissing; // missing files of a folder no longer on the list: counted by the server, in no folder row
    let folders: TaggingFolder[] = [{ id: 1, path: '/Volumes/a', pendingCount: 1, staleCount: 0, missingCount }, { id: 2, path: '/Volumes/b', pendingCount: 0, staleCount: 0, missingCount: 0 }];
    return {
      ...fakeApi(),
      ...fakeFileApi(files),
      folders: vi.fn(async () => folders),
      missingFilesCount: vi.fn(async () => ({ count: folders.reduce((sum, f) => sum + f.missingCount, 0) + orphans })),
      clearMissingFiles: vi.fn(async (_folderId?: number) => {
        const removed = folders.reduce((sum, f) => sum + f.missingCount, 0) + orphans;
        orphans = 0;
        folders = folders.map((f) => ({ ...f, missingCount: 0 }));
        return { removed };
      }),
    };
  }

  it('shows how many files are missing in a folder, only when there are some', async () => {
    render(<TaggingPage api={missingApi(3)} browse={browse} />);
    await screen.findByRole('list', { name: 'Tagging folders' });
    const rows = within(screen.getByRole('list', { name: 'Tagging folders' })).getAllByRole('listitem');
    expect(rows[0]).toHaveTextContent('3 missing');
    expect(rows[1]).not.toHaveTextContent('missing');
  });

  it('marks a missing file with a Missing badge and does not offer to tag it', async () => {
    render(<TaggingPage api={missingApi(1)} browse={browse} />);
    const list = await screen.findByRole('list', { name: 'Files' });
    const rows = within(list).getAllByRole('listitem').filter((li) => li.closest('ul') === list);
    expect(within(rows[0]).getByText('Missing')).toBeInTheDocument();
    expect(within(rows[0]).getByRole('button', { name: 'Tag gone.mp4' })).toBeDisabled();
    expect(within(rows[1]).queryByText('Missing')).not.toBeInTheDocument();
    expect(within(rows[1]).getByRole('button', { name: 'Tag clip-1.jpg' })).toBeEnabled();
  });

  it('keeps the tags of a missing file on show', async () => {
    const api = missingApi(1, [file(2, { name: 'gone.mp4', status: 'tagged', missing: true, tags: [{ name: 'balance', confidence: 0.9 }] })]);
    render(<TaggingPage api={api} browse={browse} />);
    expect(await screen.findByRole('list', { name: 'Tags of gone.mp4' })).toHaveTextContent('balance 90%');
  });

  it('can show only the missing files', async () => {
    const api = missingApi(1);
    render(<TaggingPage api={api} browse={browse} />);
    await screen.findByText('gone.mp4');
    fireEvent.change(screen.getByLabelText('Filter by status'), { target: { value: 'missing' } });
    await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({ folderId: undefined, status: undefined, missing: true }));
  });

  it('says in the scan result that files were marked missing or found again', async () => {
    const api = missingApi(0);
    api.scanFolder.mockResolvedValueOnce({ ...SCAN, missing: 2, foundAgain: 1 });
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText('Scan finished: 0 new, 2 already known, 2 marked missing, 1 found again.')).toBeInTheDocument();
  });

  it('says plainly when the folder was not found and its files are marked missing', async () => {
    const api = missingApi(0);
    api.scanFolder.mockResolvedValueOnce({ ...SCAN, folderFound: false, missing: 4 });
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText('Folder not found; its files are marked missing.')).toBeInTheDocument();
  });

  it('says plainly when the folder was empty, so nothing was marked missing', async () => {
    const api = missingApi(0);
    api.scanFolder.mockResolvedValueOnce({ ...SCAN, alreadyKnown: 0, emptyFolder: true });
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText('That folder is empty, so nothing was marked missing. If the drive is not connected, connect it and scan again.')).toBeInTheDocument();
  });

  it('says when a part of the folder could not be read, so no file was marked missing', async () => {
    const api = missingApi(0);
    api.scanFolder.mockResolvedValueOnce({ ...SCAN, incomplete: true });
    render(<TaggingPage api={api} browse={browse} />);
    await enter('/Volumes/a');
    fireEvent.click(await screen.findByRole('button', { name: 'Scan /Volumes/a' }));
    expect(await screen.findByText(/Part of the folder could not be read, so no file was marked missing/)).toBeInTheDocument();
  });

  describe('Clear missing files', () => {
    it('cannot be used when no file is missing', async () => {
      render(<TaggingPage api={missingApi(0, [file(1)])} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      expect(screen.getByRole('button', { name: 'Clear missing files' })).toBeDisabled();
    });

    it('asks first, in plain words, and keeps everything when cancelled', async () => {
      const api = missingApi(12);
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear missing files' }));
      const dialog = screen.getByRole('dialog', { name: 'Clear missing files' });
      expect(dialog).toHaveTextContent('Remove 12 missing files from the list? Their tags are removed from the library. Nothing on disk is touched.');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
      expect(api.clearMissingFiles).not.toHaveBeenCalled();
      expect(screen.queryByRole('dialog', { name: 'Clear missing files' })).not.toBeInTheDocument();
    });

    it('counts every missing file, including those of a folder no longer on the list, in the line and the dialog', async () => {
      const api = missingApi(2, undefined, 3);
      render(<TaggingPage api={api} browse={browse} />);
      expect(await screen.findByText(/5 files are missing/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Clear missing files' }));
      expect(screen.getByRole('dialog', { name: 'Clear missing files' })).toHaveTextContent('Remove 5 missing files from the list?');
      expect(within(screen.getByLabelText('Folder tree')).getByText('2 missing')).toBeInTheDocument();  // the folder row keeps its own count
    });

    it('can clear when only a removed folder had missing files', async () => {
      const api = missingApi(0, [file(1)], 4);
      render(<TaggingPage api={api} browse={browse} />);
      await waitFor(() => expect(screen.getByRole('button', { name: 'Clear missing files' })).toBeEnabled());
      fireEvent.click(screen.getByRole('button', { name: 'Clear missing files' }));
      expect(screen.getByRole('dialog', { name: 'Clear missing files' })).toHaveTextContent('Remove 4 missing files from the list?');
    });

    it('keeps the last count on screen while it is read again', async () => {
      const api = missingApi(2);
      render(<TaggingPage api={api} browse={browse} />);
      expect(await within(await screen.findByLabelText('Folder tree')).findByText('2 missing')).toBeInTheDocument();  // the added folders list repeats the count, so this reads the tree
      expect(await screen.findByText(/2 files are missing/)).toBeInTheDocument();
      await waitFor(() => expect(api.missingFilesCount).toHaveBeenCalledTimes(2));  // when the page opened, and when the folders came in
      let release: (value: { count: number }) => void = () => {};
      api.missingFilesCount.mockImplementationOnce(() => new Promise((resolve) => { release = resolve; })).mockResolvedValue({ count: 7 });
      api.folders.mockResolvedValue([{ id: 1, path: '/Volumes/a', pendingCount: 1, staleCount: 0, missingCount: 7 }, { id: 2, path: '/Volumes/b', pendingCount: 0, staleCount: 0, missingCount: 0 }]);  // the scan changes the folder's count
      await enter('/Volumes/a');
      fireEvent.click(screen.getByRole('button', { name: 'Scan /Volumes/a' }));
      await waitFor(() => expect(api.missingFilesCount).toHaveBeenCalledTimes(3));
      expect(screen.getByText(/2 files are missing/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Clear missing files' })).toBeEnabled();
      await act(async () => { release({ count: 7 }); });
      expect(await screen.findByText(/7 files are missing/)).toBeInTheDocument();
    });

    it('says "file" for one', async () => {
      render(<TaggingPage api={missingApi(1)} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear missing files' }));
      expect(screen.getByRole('dialog', { name: 'Clear missing files' })).toHaveTextContent('Remove 1 missing file from the list?');
    });

    it('removes them once confirmed and reads the folders and files again', async () => {
      const api = missingApi(2);
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear missing files' }));
      const filesBefore = api.files.mock.calls.length;
      fireEvent.click(within(screen.getByRole('dialog', { name: 'Clear missing files' })).getByRole('button', { name: 'Remove missing files' }));
      await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Clear missing files' })).not.toBeInTheDocument());
      expect(api.clearMissingFiles).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(screen.queryByText('2 missing')).not.toBeInTheDocument());
      expect(api.files.mock.calls.length).toBeGreaterThan(filesBefore);
      expect(screen.getByRole('button', { name: 'Clear missing files' })).toBeDisabled();
    });

    it('is busy while clearing, and shows the message when it fails', async () => {
      const api = missingApi(2);
      let fail: (error: Error) => void = () => {};
      api.clearMissingFiles.mockImplementationOnce(() => new Promise<{ removed: number }>((_resolve, reject) => { fail = reject; }));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Clear missing files' }));
      const dialog = screen.getByRole('dialog', { name: 'Clear missing files' });
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove missing files' }));
      expect(await within(dialog).findByRole('button', { name: 'Removing…' })).toBeDisabled();
      await act(async () => { fail(new Error('The database is locked')); });
      expect(await screen.findByRole('alert')).toHaveTextContent('The database is locked');
      expect(screen.queryByRole('dialog', { name: 'Clear missing files' })).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Clear missing files' })).toBeEnabled();
    });
  });

  describe('Clear from a selected missing file', () => {
    const detailsRegion = () => within(screen.getByRole('region', { name: 'File details' }));

    /** Renders the page with the missing file selected, and waits until its Clear button can be used. */
    async function selectMissing(api: ReturnType<typeof missingApi>) {
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'gone.mp4' }));
      await waitFor(() => expect(detailsRegion().getByRole('button', { name: 'Clear missing files' })).toBeEnabled());
    }

    it('offers Clear missing files in the details of a selected missing file', async () => {
      await selectMissing(missingApi(2));
      expect(detailsRegion().getByRole('heading', { name: 'gone.mp4' })).toBeInTheDocument();
    });

    it('says it removes every missing file, not only this one, and asks first', async () => {
      const api = missingApi(2);
      await selectMissing(api);
      fireEvent.click(detailsRegion().getByRole('button', { name: 'Clear missing files' }));
      const dialog = screen.getByRole('dialog', { name: 'Clear missing files' });
      expect(dialog).toHaveTextContent('Remove 2 missing files from the list?');
      expect(dialog).toHaveTextContent('This removes every missing file in the library, not only this one.');
      expect(api.clearMissingFiles).not.toHaveBeenCalled();
    });

    it('calls nothing when cancelled', async () => {
      const api = missingApi(2);
      await selectMissing(api);
      fireEvent.click(detailsRegion().getByRole('button', { name: 'Clear missing files' }));
      fireEvent.click(within(screen.getByRole('dialog', { name: 'Clear missing files' })).getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('dialog', { name: 'Clear missing files' })).not.toBeInTheDocument();
      expect(api.clearMissingFiles).not.toHaveBeenCalled();
    });

    it('clears through the same call once confirmed, and the file leaves the details', async () => {
      const api = missingApi(2);
      await selectMissing(api);
      api.files.mockResolvedValue({ files: [file(1)], hasMore: false, nextCursor: null });
      fireEvent.click(detailsRegion().getByRole('button', { name: 'Clear missing files' }));
      fireEvent.click(within(screen.getByRole('dialog', { name: 'Clear missing files' })).getByRole('button', { name: 'Remove missing files' }));
      await waitFor(() => expect(api.clearMissingFiles).toHaveBeenCalledTimes(1));
      expect(await detailsRegion().findByText('Choose a file in the list to see its details.')).toBeInTheDocument();
    });

    it('shows no Clear missing files in the details of a file that is present', async () => {
      render(<TaggingPage api={missingApi(2)} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'clip-1.jpg' }));
      expect(detailsRegion().getByRole('heading', { name: 'clip-1.jpg' })).toBeInTheDocument();
      expect(detailsRegion().queryByRole('button', { name: 'Clear missing files' })).not.toBeInTheDocument();
    });
  });
});

describe('Three-column page', () => {
  const folders: TaggingFolder[] = [{ id: 1, path: '/Volumes/a', pendingCount: 1, staleCount: 0, missingCount: 0 }];
  const balance: Tag = { id: 7, name: 'balance', aliases: [], offered: true };

  function pageApi(files: FileEntry[], tags: Tag[] = [balance]) {
    return { ...fakeApi(folders), ...fakeFileApi(files), ...fakeTagApi(tags) };
  }

  /** The three columns, found by their names. */
  const explorer = () => within(screen.getByRole('region', { name: 'Explorer' }));
  const filesColumn = () => within(screen.getByRole('region', { name: 'Files' }));
  const panel = () => within(screen.getByRole('region', { name: 'Tagging panel' }));
  const details = () => within(screen.getByRole('region', { name: 'File details' }));

  describe('layout', () => {
    it('has the explorer on the left, the files in the middle and the tagging panel on the right, in that order', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      const left = screen.getByRole('region', { name: 'Explorer' });
      const centre = screen.getByRole('region', { name: 'Files' });
      const right = screen.getByRole('region', { name: 'Tagging panel' });
      expect(left.compareDocumentPosition(centre) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(centre.compareDocumentPosition(right) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('keeps the folders in the explorer, the file list in the files column and the cards in the panel', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      expect(await explorer().findByRole('list', { name: 'Tagging folders' })).toBeInTheDocument();
      expect(filesColumn().getByRole('list', { name: 'Files' })).toHaveTextContent('clip-1.jpg');
      expect(panel().getByRole('button', { name: 'Tag now' })).toBeInTheDocument();
      expect(panel().getByRole('region', { name: 'Review' })).toBeInTheDocument();
      expect(panel().getByRole('button', { name: 'Clear missing files' })).toBeInTheDocument();
      expect(explorer().queryByRole('list', { name: 'Files' })).toBeNull();
    });
  });

  describe('file details', () => {
    it('shows the details of the file clicked in the list', async () => {
      render(<TaggingPage api={pageApi([file(1), file(2, { kind: 'video', name: 'run.mp4', folderPath: '/Volumes/a', status: 'tagged', tags: [{ name: 'balance', confidence: 0.8 }], stamp: { engine: 'openrouter', model: 'vendor/vision', vocabularyVersion: 1, inputSettings: {}, taggedAt: '2026-12-10T10:00:00+00:00' } })])} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'run.mp4' }));
      const region = screen.getByRole('region', { name: 'File details' });
      expect(details().getByRole('heading', { name: 'run.mp4' })).toBeInTheDocument();
      expect(region).toHaveTextContent('/Volumes/a');
      expect(region).toHaveTextContent('video');
      expect(region).toHaveTextContent('tagged');
      expect(within(details().getByRole('list', { name: 'Tags of run.mp4' })).getByText('balance 80%')).toBeInTheDocument();
      expect(region).toHaveTextContent('Model: vendor/vision');
    });

    it('shows a placeholder where the preview will go', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-1.jpg' }));
      expect(details().getByText('Preview not available yet')).toBeInTheDocument();
    });

    it('says to choose a file while none is selected', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      expect(details().getByText('Choose a file in the list to see its details.')).toBeInTheDocument();
    });

    it('goes back to no file when the selected file is clicked again', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      const name = await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      fireEvent.click(name);
      expect(details().getByRole('heading', { name: 'clip-1.jpg' })).toBeInTheDocument();
      fireEvent.click(name);
      expect(details().getByText('Choose a file in the list to see its details.')).toBeInTheDocument();
    });

    it('re-tags the selected file from the details and shows its new tags there and in the list', async () => {
      const api = pageApi([file(1)]);
      api.tagFile.mockResolvedValueOnce(file(1, { status: 'tagged', tags: [{ name: 'rail', confidence: 0.8 }] }));
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-1.jpg' }));
      fireEvent.click(details().getByRole('button', { name: 'Tag' }));
      expect(await details().findByText('rail 80%')).toBeInTheDocument();
      expect(api.tagFile).toHaveBeenCalledWith(1);
      expect(filesColumn().getByRole('button', { name: 'Re-tag clip-1.jpg' })).toBeEnabled();
    });

    it('keeps a missing file selected with Re-tag unavailable', async () => {
      render(<TaggingPage api={pageApi([file(2, { name: 'gone.mp4', kind: 'video', missing: true, status: 'tagged' })])} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'gone.mp4' }));
      expect(details().getByText('Missing')).toBeInTheDocument();
      expect(details().getByRole('button', { name: 'Re-tag' })).toBeDisabled();
    });

    it('keeps the selected file on show when the list is read again', async () => {
      const api = { ...pageApi([file(1), file(2)]), ...fakeReviewApi([reviewItem(2, 9, { tagName: 'rail' })]) };
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-1.jpg' }));
      api.files.mockResolvedValue({ files: [file(1, { status: 'tagged', tags: [{ name: 'rail', confidence: 0.8 }] }), file(2)], hasMore: false, nextCursor: null });
      fireEvent.click(within(panel().getByRole('region', { name: 'Review' })).getByRole('button', { name: 'Approve all' }));
      expect(await details().findByText('rail 80%')).toBeInTheDocument();
      expect(details().getByRole('heading', { name: 'clip-1.jpg' })).toBeInTheDocument();
    });

    it('keeps a file selected on a later page when the list is read again', async () => {
      const api = { ...pageApi([]), ...fakeReviewApi([reviewItem(1, 9, { tagName: 'rail' })]) };
      api.files.mockImplementation(async (query: FileQuery = {}) =>
        query.cursor === undefined ? { files: [file(1), file(2)], hasMore: true, nextCursor: 'after-2' } : { files: [file(3)], hasMore: false, nextCursor: null },
      );
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-3.jpg' }));
      expect(details().getByRole('heading', { name: 'clip-3.jpg' })).toBeInTheDocument();
      fireEvent.click(within(panel().getByRole('region', { name: 'Review' })).getByRole('button', { name: 'Approve all' }));
      await waitFor(() => expect(api.approveAllReview).toHaveBeenCalled());
      await waitFor(() => expect(api.files.mock.calls.filter(([query]) => query?.cursor === undefined)).toHaveLength(2));
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(filesColumn().getByRole('button', { name: 'clip-3.jpg' })).toBeInTheDocument();
      expect(details().getByRole('heading', { name: 'clip-3.jpg' })).toBeInTheDocument();
    });

    it('drops a file selected on a later page when a filter no longer shows it', async () => {
      const api = pageApi([]);
      api.files.mockImplementation(async (query: FileQuery = {}) => {
        if (query.kind === 'video') return { files: [file(1, { kind: 'video', name: 'a.mp4' })], hasMore: false, nextCursor: null };
        return query.cursor === undefined ? { files: [file(1), file(2)], hasMore: true, nextCursor: 'after-2' } : { files: [file(3)], hasMore: false, nextCursor: null };
      });
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-3.jpg' }));
      expect(details().getByRole('heading', { name: 'clip-3.jpg' })).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText('Filter by kind'), { target: { value: 'video' } });
      expect(await details().findByText('Choose a file in the list to see its details.')).toBeInTheDocument();
      expect(details().queryByRole('heading', { name: 'clip-3.jpg' })).not.toBeInTheDocument();
    });

    it('drops the selected file when a list read no longer shows it', async () => {
      const api = { ...pageApi([file(1), file(2)]), ...fakeReviewApi([reviewItem(2, 9, { tagName: 'rail' })]) };
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.click(await filesColumn().findByRole('button', { name: 'clip-1.jpg' }));
      expect(details().getByRole('heading', { name: 'clip-1.jpg' })).toBeInTheDocument();
      api.files.mockResolvedValue({ files: [file(2)], hasMore: false, nextCursor: null });
      fireEvent.click(within(panel().getByRole('region', { name: 'Review' })).getByRole('button', { name: 'Approve all' }));
      await waitFor(() => expect(filesColumn().queryByRole('button', { name: 'clip-1.jpg' })).not.toBeInTheDocument());
      expect(await details().findByText('Choose a file in the list to see its details.')).toBeInTheDocument();
      expect(details().queryByRole('heading', { name: 'clip-1.jpg' })).not.toBeInTheDocument();
    });
  });

  describe('collapsing the tagging panel', () => {
    it('hides the panel when collapsed and shows it again when expanded, with what was typed kept', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      const tagsPerFile = await screen.findByLabelText('Tags per file');
      fireEvent.change(tagsPerFile, { target: { value: '3' } });
      fireEvent.click(screen.getByRole('button', { name: 'Collapse tagging panel' }));
      expect(screen.getByRole('button', { name: 'Expand tagging panel' })).toHaveAttribute('aria-expanded', 'false');
      expect(panel().getByRole('region', { name: 'Run', hidden: true })).not.toBeVisible();
      fireEvent.click(screen.getByRole('button', { name: 'Expand tagging panel' }));
      expect(screen.getByRole('button', { name: 'Collapse tagging panel' })).toHaveAttribute('aria-expanded', 'true');
      expect(panel().getByRole('region', { name: 'Run' })).toBeVisible();
      expect(screen.getByLabelText('Tags per file')).toHaveValue(3);
    });

    it('leaves the files column and the explorer in place while the panel is collapsed', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      await screen.findByText('clip-1.jpg');
      fireEvent.click(screen.getByRole('button', { name: 'Collapse tagging panel' }));
      expect(filesColumn().getByRole('button', { name: 'clip-1.jpg' })).toBeVisible();
      expect(explorer().getByRole('list', { name: 'Tagging folders' })).toBeVisible();
    });
  });

  describe('existing tagging cards in the panel', () => {
    it('runs tagging from the panel and the progress reads the same cards', async () => {
      render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
      expect(await panel().findByRole('button', { name: 'Tag now' })).toBeEnabled();
    });

    it('approves queued tags from the review card in the panel', async () => {
      const api = { ...pageApi([file(1)]), ...fakeReviewApi([reviewItem(1, 9, { tagName: 'rail' })]) };
      render(<TaggingPage api={api} browse={browse} />);
      const review = await panel().findByRole('region', { name: 'Review' });
      await within(review).findByText(/rail/);
      fireEvent.click(within(review).getByRole('button', { name: 'Approve all' }));
      await waitFor(() => expect(api.approveAllReview).toHaveBeenCalled());
    });

    it('deletes unused tags from the tag list card in the panel', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await panel().findByRole('region', { name: 'Tags' });
      expect(panel().getByRole('button', { name: /Delete unused tags/ })).toBeInTheDocument();
    });
  });

  describe('filters and sort after the move', () => {
    it('filters the list by kind and sends the kind with the query', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      fireEvent.change(screen.getByLabelText('Filter by kind'), { target: { value: 'video' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'video' })));
    });

    it('filters by a tag chosen from the tags that exist', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      const tag = screen.getByLabelText('Filter by tag');
      expect(within(tag).getByRole('option', { name: 'balance' })).toBeInTheDocument();
      fireEvent.change(tag, { target: { value: '7' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ tag: 7 })));
    });

    it('includes subfolders only when a folder is chosen, and sends the subtree choice', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      expect(screen.queryByLabelText('Include subfolders')).toBeNull();
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: '1' } });
      fireEvent.click(await screen.findByLabelText('Include subfolders'));
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1, subtree: true })));
    });

    it('sorts by a field, then in the chosen direction', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'size' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ sort: 'size' })));
      fireEvent.change(screen.getByLabelText('Sort direction'), { target: { value: 'desc' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ sort: 'size', direction: 'desc' })));
    });

    it('clears every filter and sort in one action', async () => {
      const api = pageApi([file(1)]);
      render(<TaggingPage api={api} browse={browse} />);
      await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
      fireEvent.change(screen.getByLabelText('Filter by kind'), { target: { value: 'image' } });
      fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'name' } });
      fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({}));
      expect(screen.getByLabelText('Filter by kind')).toHaveValue('all');
      expect(screen.getByLabelText('Sort by')).toHaveValue('');
    });

    it('says no file matches when the filters leave none', async () => {
      const api = pageApi([]);
      render(<TaggingPage api={api} browse={browse} />);
      await screen.findByText(/No files here yet/);
      fireEvent.change(screen.getByLabelText('Filter by kind'), { target: { value: 'video' } });
      expect(await screen.findByText('No files match these filters.')).toBeInTheDocument();
    });

    it('keeps the filter on the next page when more files load', async () => {
      const api = pageApi([]);
      api.files.mockImplementation(async (query: FileQuery = {}) => {
        if (query.kind !== 'video') return { files: [file(3, { kind: 'image' })], hasMore: false, nextCursor: null };
        return query.cursor === undefined ? { files: [file(2, { kind: 'video', name: 'b.mp4' })], hasMore: true, nextCursor: 'c' } : { files: [file(1, { kind: 'video', name: 'a.mp4' })], hasMore: false, nextCursor: null };
      });
      render(<TaggingPage api={api} browse={browse} />);
      fireEvent.change(await screen.findByLabelText('Filter by kind'), { target: { value: 'video' } });
      fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
      expect(await screen.findByRole('button', { name: 'a.mp4' })).toBeInTheDocument();
      expect(api.files).toHaveBeenLastCalledWith({ kind: 'video', cursor: 'c' });
    });
  });
});

describe('Folder explorer', () => {
  const roots: TaggingFolder[] = [
    { id: 1, path: '/Volumes/a', pendingCount: 2, staleCount: 0, missingCount: 0 },
    { id: 2, path: '/Volumes/b', pendingCount: 0, staleCount: 0, missingCount: 0 },
  ];
  // What the folder browser lists under each path on disk. Its top level, with no path, is where the tree starts.
  const disk: Record<string, { name: string; path: string }[]> = {
    '/Volumes': [{ name: 'a', path: '/Volumes/a' }, { name: 'b', path: '/Volumes/b' }, { name: 'c', path: '/Volumes/c' }],
    '/Volumes/a': [{ name: 'Sub1', path: '/Volumes/a/Sub1' }, { name: 'Sub2', path: '/Volumes/a/Sub2' }],
    '/Volumes/a/Sub1': [{ name: 'Deep', path: '/Volumes/a/Sub1/Deep' }],
    '/Volumes/a/Sub2': [],
    '/Volumes/c': [],
  };
  const diskBrowse = vi.fn(async (path?: string) => {
    if (path === '/Volumes/b') throw new Error('That folder cannot be read');
    const at = path ?? '/Volumes';
    return { path: at, parent: null, entries: disk[at] ?? [] };
  });

  function treeApi(files: FileEntry[] = [file(1)], folders: TaggingFolder[] = roots) {
    return { ...fakeApi(folders), ...fakeFileApi(files), ...fakeTagApi() };
  }

  /** The explorer's tree, found by its name. The breadcrumb is part of it. */
  const tree = () => within(screen.getByLabelText('Folder tree'));
  const explorer = () => within(screen.getByRole('region', { name: 'Explorer' }));
  const filesColumn = () => within(screen.getByRole('region', { name: 'Files' }));
  const breadcrumb = () => screen.getByRole('navigation', { name: 'Breadcrumb' });
  /** The row of a folder in the tree, from one of its controls. */
  const rowOf = (control: HTMLElement) => control.closest('li') as HTMLElement;
  /** Every Add button for a folder on the page. The typed-path button is 'Add folder' and is not one of these. */
  const addButtons = () => screen.queryAllByRole('button', { name: /^Add \// });

  /** The header above the list, for the current folder: its counts and actions, or Add, or nothing at the root. */
  const current = () => within(screen.getByRole('region', { name: 'Current folder' }));
  /** Enters a folder by clicking its name: its subfolders replace the list. */
  const enter = async (name: string) => fireEvent.click(await tree().findByRole('button', { name }));
  /** Opens a folder by its chevron: the list is replaced with its subfolders. */
  const open = async (path: string) => fireEvent.click(await tree().findByRole('button', { name: `Open ${path}` }));

  /** Renders the page and waits until the folder tree is drawn, which is after the folder list is read. */
  async function renderTree(api: ReturnType<typeof treeApi>) {
    render(<TaggingPage api={api} browse={diskBrowse} />);
    await screen.findByLabelText('Folder tree');
  }

  beforeEach(() => { diskBrowse.mockClear(); });

  describe('root list', () => {
    it('lists the top-level folders the browser starts at, and reads nothing deeper until a folder is opened', async () => {
      await renderTree(treeApi());
      await tree().findByRole('button', { name: 'Open /Volumes/c' });
      expect(diskBrowse).toHaveBeenCalledWith();
      expect(diskBrowse).not.toHaveBeenCalledWith('/Volumes/a/Sub1');
      expect(tree().getByRole('button', { name: 'a' })).toBeInTheDocument();
      expect(tree().getByRole('button', { name: 'c' })).toBeInTheDocument();
    });

    it('shows an added folder outside the top level at the root, by its full path, and it can be opened', async () => {
      const api = treeApi([file(1)], [...roots, { id: 3, path: '/Users/me/Footage', pendingCount: 0, staleCount: 0, missingCount: 0 }]);
      await renderTree(api);
      const row = rowOf(await tree().findByRole('button', { name: '/Users/me/Footage' }));
      expect(row).toHaveAttribute('data-status', 'added');
      await open('/Users/me/Footage');
      expect(await tree().findByText('No subfolders.')).toBeInTheDocument();
      expect(diskBrowse).toHaveBeenCalledWith('/Users/me/Footage');
      expect(breadcrumb()).toHaveTextContent('Root › /Users/me/Footage');
    });

    it('shows no folder action at the root: no Add, Scan or Remove, and no header', async () => {
      await renderTree(treeApi());
      await tree().findByRole('button', { name: 'Open /Volumes/c' });
      expect(addButtons()).toHaveLength(0);
      expect(tree().queryByRole('button', { name: /^(Scan|Remove) / })).toBeNull();
      expect(screen.queryByRole('region', { name: 'Current folder' })).toBeNull();
    });

    it('shows the counts of an added root row, but no Scan or Remove on it', async () => {
      await renderTree(treeApi());
      expect(await tree().findByText('2 pending')).toBeInTheDocument();
      expect(tree().queryByRole('button', { name: /^(Scan|Remove) / })).toBeNull();
    });
  });

  describe('current folder header', () => {
    it('an added folder entered shows its counts, Scan and Remove in the header', async () => {
      await renderTree(treeApi());
      await enter('a');
      expect(await current().findByRole('button', { name: 'Remove /Volumes/a' })).toBeInTheDocument();
      expect(current().getByRole('button', { name: 'Scan /Volumes/a' })).toBeInTheDocument();
      expect(current().getByText('2 pending')).toBeInTheDocument();
      expect(current().queryByRole('button', { name: /^Add / })).toBeNull();
      expect(addButtons()).toHaveLength(0);
    });

    it('an unadded folder entered shows Add in the header and no Scan or Remove', async () => {
      await renderTree(treeApi());
      await enter('c');
      expect(await current().findByRole('button', { name: 'Add /Volumes/c' })).toBeInTheDocument();
      expect(current().queryByRole('button', { name: /^(Remove|Scan) / })).toBeNull();
      expect(addButtons()).toHaveLength(1);
    });

    it('Add in the header adds the folder, and the header then shows Remove and Scan', async () => {
      const api = treeApi();
      await renderTree(api);
      await enter('c');
      fireEvent.click(await current().findByRole('button', { name: 'Add /Volumes/c' }));
      await waitFor(() => expect(api.addFolder).toHaveBeenCalledWith('/Volumes/c'));
      expect(await current().findByRole('button', { name: 'Remove /Volumes/c' })).toBeInTheDocument();
      expect(current().getByRole('button', { name: 'Scan /Volumes/c' })).toBeInTheDocument();
      expect(addButtons()).toHaveLength(0);
    });

    it('an included folder entered shows included and no action', async () => {
      await renderTree(treeApi());
      await open('/Volumes/a');
      await enter('Sub1');
      expect(await current().findByText('included')).toBeInTheDocument();
      expect(current().queryByRole('button', { name: /^(Add|Remove|Scan) / })).toBeNull();
      expect(tree().queryByRole('button', { name: /^(Add|Remove|Scan) / })).toBeNull();
    });
  });

  describe('drilling down', () => {
    it('clicking a folder name enters it: its subfolders replace the list and the breadcrumb extends', async () => {
      await renderTree(treeApi());
      await enter('a');
      expect(await tree().findByRole('button', { name: 'Sub1' })).toBeInTheDocument();
      expect(tree().queryByRole('button', { name: 'b' })).toBeNull();
      expect(diskBrowse).toHaveBeenCalledWith('/Volumes/a');
      expect(breadcrumb()).toHaveTextContent('Root › a');
      fireEvent.click(within(breadcrumb()).getByRole('button', { name: 'Root' }));
      expect(await tree().findByRole('button', { name: 'b' })).toBeInTheDocument();
    });

    it('opening a folder replaces the list with its subfolders and shows it in the breadcrumb', async () => {
      await renderTree(treeApi());
      await open('/Volumes/a');
      expect(await tree().findByRole('button', { name: 'Sub1' })).toBeInTheDocument();
      expect(tree().queryByRole('button', { name: 'b' })).toBeNull();
      expect(tree().queryByRole('button', { name: 'c' })).toBeNull();
      expect(diskBrowse).toHaveBeenCalledWith('/Volumes/a');
      expect(breadcrumb()).toHaveTextContent('Root › a');
    });

    it('a breadcrumb click goes back up to that level, and Root goes back to the top', async () => {
      await renderTree(treeApi());
      await open('/Volumes/a');
      await open('/Volumes/a/Sub1');
      expect(await tree().findByText('Deep')).toBeInTheDocument();
      expect(breadcrumb()).toHaveTextContent('Root › a › Sub1');
      fireEvent.click(within(breadcrumb()).getByRole('button', { name: 'a' }));
      expect(await tree().findByRole('button', { name: 'Sub2' })).toBeInTheDocument();
      expect(tree().queryByText('Deep')).toBeNull();
      expect(breadcrumb()).toHaveTextContent('Root › a');
      fireEvent.click(within(breadcrumb()).getByRole('button', { name: 'Root' }));
      expect(await tree().findByRole('button', { name: 'b' })).toBeInTheDocument();
      expect(tree().queryByRole('button', { name: 'Sub2' })).toBeNull();
      expect(within(breadcrumb()).queryByRole('button', { name: 'a' })).toBeNull();
    });

    it('an included folder can be opened to browse further, with no action on its row', async () => {
      await renderTree(treeApi());
      await open('/Volumes/a');
      await open('/Volumes/a/Sub1');
      const deep = rowOf(await tree().findByRole('button', { name: 'Deep' }));
      expect(deep).toHaveAttribute('data-status', 'included');
      expect(within(deep).queryByRole('button', { name: /^(Add|Remove|Scan) / })).toBeNull();
      await open('/Volumes/a/Sub1/Deep');
      expect(await tree().findByText('No subfolders.')).toBeInTheDocument();
      expect(diskBrowse).toHaveBeenCalledWith('/Volumes/a/Sub1/Deep');
      expect(breadcrumb()).toHaveTextContent('Root › a › Sub1 › Deep');
    });

    it('a folder that cannot be read shows a message, and the breadcrumb still goes back to the top', async () => {
      await renderTree(treeApi());
      await open('/Volumes/b');
      expect(await tree().findByRole('alert')).toHaveTextContent('That folder cannot be read');
      fireEvent.click(within(breadcrumb()).getByRole('button', { name: 'Root' }));
      expect(await tree().findByRole('button', { name: 'Open /Volumes/a' })).toBeInTheDocument();
      expect(tree().queryByRole('alert')).toBeNull();
    });

    it('entering an added folder by its name asks the file list for its files', async () => {
      const api = treeApi();
      await renderTree(api);
      await enter('a');
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1 })));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('1');
    });

    it('going to the root shows all files again', async () => {
      const api = treeApi();
      await renderTree(api);
      await open('/Volumes/a');
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1 })));
      fireEvent.click(within(breadcrumb()).getByRole('button', { name: 'Root' }));
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith({}));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('all');
    });

    it('entering an included folder keeps the parent folder files in the centre', async () => {
      const api = treeApi();
      await renderTree(api);
      await open('/Volumes/a');
      await open('/Volumes/a/Sub1');
      await tree().findByText('Deep');
      expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1 }));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('1');
    });

    it('entering an unadded folder asks for none of its files and keeps the centre as it was', async () => {
      const api = treeApi();
      await renderTree(api);
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: '2' } });
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 2 })));
      await open('/Volumes/c');
      expect(await tree().findByText('Add this folder to see its files')).toBeInTheDocument();
      expect(await tree().findByText('No subfolders.')).toBeInTheDocument();
      expect(diskBrowse).toHaveBeenCalledWith('/Volumes/c');
      expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 2 }));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('2');
    });
  });

  describe('selection', () => {
    it('entering an added folder selects it: the file list is asked for its files and the filter follows', async () => {
      const api = treeApi();
      await renderTree(api);
      await enter('a');
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1 })));
      expect(api.files).toHaveBeenLastCalledWith(expect.not.objectContaining({ subtree: true }));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('1');
    });

    it('the Filter by folder select moves the strong highlight in the tree', async () => {
      await renderTree(treeApi());
      await tree().findByRole('button', { name: 'a' });
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: '2' } });
      expect(rowOf(tree().getByRole('button', { name: 'b' }))).toHaveAttribute('data-selected', 'true');
      expect(rowOf(tree().getByRole('button', { name: 'a' }))).not.toHaveAttribute('data-selected');
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: 'all' } });
      expect(rowOf(tree().getByRole('button', { name: 'b' }))).not.toHaveAttribute('data-selected');
    });

    it('asks for the subfolders too when the include option is on for the selected folder', async () => {
      const api = treeApi();
      await renderTree(api);
      await enter('a');
      fireEvent.click(await screen.findByLabelText('Include subfolders'));
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1, subtree: true })));
    });

    it('keeps the folder filter in step with the tree', async () => {
      await renderTree(treeApi());
      await enter('b');
      expect(await screen.findByLabelText('Filter by folder')).toHaveValue('2');
    });

    it('has no All folders row in the tree and no Browse button on the page', async () => {
      await renderTree(treeApi());
      await tree().findByRole('button', { name: 'Open /Volumes/a' });
      expect(tree().queryByRole('button', { name: 'All folders' })).toBeNull();
      expect(screen.queryByRole('button', { name: /browse/i })).toBeNull();
    });
  });

  describe('added folders list', () => {
    const unreached: TaggingFolder = { id: 3, path: '/Users/me/Footage', pendingCount: 0, staleCount: 0, missingCount: 0 };
    const nested: TaggingFolder = { id: 4, path: '/Volumes/a/Sub1', pendingCount: 1, staleCount: 0, missingCount: 0 };
    const addedRegion = () => screen.getByRole('region', { name: 'Added folders' });
    const addedList = () => within(addedRegion());
    /** The list item of an added folder, found by its full path, which is the title of its button. */
    const addedItem = (path: string) => addedList().getByTitle(path).closest('li') as HTMLElement;
    const addedItems = () => addedList().queryAllByRole('listitem');

    it('sits in the left column beneath the explorer, as a card of its own with its own heading, not inside the explorer', async () => {
      await renderTree(treeApi());
      const explorer = screen.getByRole('region', { name: 'Explorer' });
      const region = addedRegion();
      expect(explorer).toContainElement(screen.getByLabelText('Folder tree'));
      expect(explorer).not.toContainElement(region);
      expect(explorer.compareDocumentPosition(region) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(region.parentElement).toBe(explorer.parentElement);
      expect(region.parentElement).not.toContainElement(screen.getByRole('region', { name: 'Tagging panel' }));
      expect(within(region).getByRole('heading', { name: 'Added folders' })).toBeInTheDocument();
    });

    it('reads the top level once, and clicking an added folder does not read it again', async () => {
      await renderTree(treeApi());
      fireEvent.click(await addedList().findByTitle('/Volumes/a'));
      await tree().findByRole('button', { name: 'Sub1' });
      expect(diskBrowse.mock.calls.filter((call) => call.length === 0)).toHaveLength(1);
    });

    it('lists every added folder, with its name first, its full path as the title and its counts', async () => {
      await renderTree(treeApi([file(1)], [...roots, unreached, nested]));
      await addedList().findByTitle('/Volumes/a');
      expect(addedItems()).toHaveLength(4);
      expect(addedList().getByTitle('/Users/me/Footage')).toHaveTextContent('Footage');
      expect(addedList().getByTitle('/Users/me/Footage')).toHaveTextContent('/Users/me/Footage');
      expect(addedItem('/Volumes/a')).toHaveTextContent('2 pending');
      expect(addedItem('/Volumes/a/Sub1')).toHaveTextContent('1 pending');
      expect(addedItem('/Volumes/a').textContent?.startsWith('a')).toBe(true);
    });

    it('has no Scan, Remove or Add button in the list', async () => {
      await renderTree(treeApi());
      await addedList().findByTitle('/Volumes/a');
      expect(addedList().queryByRole('button', { name: /^(Scan|Remove|Add) /i })).toBeNull();
    });

    it('clicking an added folder enters it in the tree: the breadcrumb shows its path and its subfolders show', async () => {
      await renderTree(treeApi());
      fireEvent.click(await addedList().findByTitle('/Volumes/a'));
      expect(await tree().findByRole('button', { name: 'Sub1' })).toBeInTheDocument();
      expect(tree().queryByRole('button', { name: 'b' })).toBeNull();
      expect(breadcrumb()).toHaveTextContent('Root › a');
      expect(diskBrowse).toHaveBeenCalledWith('/Volumes/a');
    });

    it('clicking an added folder selects it: the file list is asked for its files and the filter follows', async () => {
      const api = treeApi();
      await renderTree(api);
      fireEvent.click(await addedList().findByTitle('/Volumes/a'));
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 1 })));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('1');
    });

    it('clicking an added folder outside the top level enters it at the root by its full path', async () => {
      const api = treeApi([file(1)], [...roots, unreached]);
      await renderTree(api);
      fireEvent.click(await addedList().findByTitle('/Users/me/Footage'));
      expect(await tree().findByText('No subfolders.')).toBeInTheDocument();
      expect(breadcrumb()).toHaveTextContent('Root › /Users/me/Footage');
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 3 })));
    });

    it('clicking a nested added folder enters it through its parent, so the breadcrumb shows its whole path', async () => {
      const api = treeApi([file(1)], [...roots, nested]);
      await renderTree(api);
      fireEvent.click(await addedList().findByTitle('/Volumes/a/Sub1'));
      expect(await tree().findByText('Deep')).toBeInTheDocument();
      expect(breadcrumb()).toHaveTextContent('Root › a › Sub1');
      await waitFor(() => expect(api.files).toHaveBeenLastCalledWith(expect.objectContaining({ folderId: 4 })));
      expect(screen.getByLabelText('Filter by folder')).toHaveValue('4');
    });

    it('marks the item of the selected folder, and only that one', async () => {
      await renderTree(treeApi());
      fireEvent.click(await addedList().findByTitle('/Volumes/a'));
      await waitFor(() => expect(addedItem('/Volumes/a')).toHaveAttribute('data-selected', 'true'));
      expect(addedItem('/Volumes/b')).not.toHaveAttribute('data-selected');
    });

    it('marks the item when the folder is selected by the filter instead', async () => {
      await renderTree(treeApi());
      await addedList().findByTitle('/Volumes/b');
      fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: '2' } });
      expect(addedItem('/Volumes/b')).toHaveAttribute('data-selected', 'true');
      expect(addedItem('/Volumes/a')).not.toHaveAttribute('data-selected');
    });

    it('says so when no folder has been added', async () => {
      await renderTree(treeApi([file(1)], []));
      expect(addedRegion()).toHaveTextContent('No folders added yet');
      expect(addedItems()).toHaveLength(0);
    });
  });

  describe('thumbnails', () => {
    it('shows a thumbnail from the thumbnail route, loaded lazily, in each file row', async () => {
      await renderTree(treeApi([file(1), file(2, { kind: 'video', name: 'run.mp4' })]));
      await screen.findByLabelText('Folder tree');
      const thumb = await filesColumn().findByRole('img', { name: 'Thumbnail of clip-1.jpg' });
      expect(thumb).toHaveAttribute('src', '/api/tagging/files/1/thumbnail');
      expect(thumb).toHaveAttribute('loading', 'lazy');
      expect(filesColumn().getByRole('img', { name: 'Thumbnail of run.mp4' })).toHaveAttribute('src', '/api/tagging/files/2/thumbnail');
    });

    it('shows the placeholder when the thumbnail fails, and the rest of the list still shows', async () => {
      await renderTree(treeApi([file(1), file(2)]));
      await screen.findByLabelText('Folder tree');
      fireEvent.error(await filesColumn().findByRole('img', { name: 'Thumbnail of clip-1.jpg' }));
      expect(filesColumn().getByRole('img', { name: 'No thumbnail for clip-1.jpg' })).toBeInTheDocument();
      expect(filesColumn().queryByRole('img', { name: 'Thumbnail of clip-1.jpg' })).toBeNull();
      expect(filesColumn().getByRole('img', { name: 'Thumbnail of clip-2.jpg' })).toBeInTheDocument();
    });

    it('shows the placeholder for a missing file without asking for its thumbnail', async () => {
      await renderTree(treeApi([file(3, { name: 'gone.jpg', missing: true })]));
      await screen.findByLabelText('Folder tree');
      expect(await filesColumn().findByRole('img', { name: 'No thumbnail for gone.jpg' })).toBeInTheDocument();
      expect(filesColumn().queryByRole('img', { name: 'Thumbnail of gone.jpg' })).toBeNull();
    });
  });

  describe('layout', () => {
    it('keeps the explorer to its own column at wide widths, with its long paths inside it', async () => {
      await renderTree(treeApi());
      await screen.findByLabelText('Folder tree');
      await tree().findByRole('button', { name: 'Open /Volumes/a' });
      const region = screen.getByRole('region', { name: 'Explorer' });
      // The left column scrolls as one, so the explorer and the added folders list beneath it share the height limit.
      const column = region.parentElement as HTMLElement;
      expect(column.className).toContain('min-[1200px]:max-h-[calc(100vh-8rem)]');
      expect(column.className).toContain('min-[1200px]:overflow-y-auto');
      expect(region.className).toContain('min-w-0');
      expect(explorer().getByLabelText('Folder tree').className).toContain('min-w-0');
    });

    it('gives the explorer 360px at wide widths, and the three columns still fit beside it', async () => {
      await renderTree(treeApi());
      await tree().findByRole('button', { name: 'Open /Volumes/a' });
      const grid = (screen.getByRole('region', { name: 'Explorer' }).parentElement as HTMLElement).parentElement as HTMLElement;
      expect(grid.className).toContain('min-[1200px]:grid-cols-[360px_minmax(0,1fr)_380px]');
    });

    it('spaces the breadcrumb crumbs and their separators with a gap, and lets a long trail wrap', async () => {
      await renderTree(treeApi());
      expect(breadcrumb().className).toMatch(/\bgap-x-/);
      expect(breadcrumb().className).toContain('flex-wrap');
    });

    it('stacks the typed folder path over its Add folder button, both full width', async () => {
      await renderTree(treeApi());
      const input = screen.getByLabelText('Folder path');
      const button = screen.getByRole('button', { name: 'Add folder' });
      const form = button.parentElement as HTMLElement;
      expect(form.contains(input)).toBe(true);
      expect(form.className).toContain('flex-col');
      expect(form.className).not.toContain('flex-wrap');
      expect(button.className).toContain('w-full');
      expect((input.parentElement?.parentElement as HTMLElement).className).toContain('w-full');
    });

    it('puts the header actions of the current folder in a wrapping line of their own, not on a list row', async () => {
      await renderTree(treeApi());
      await enter('a');
      const scan = await current().findByRole('button', { name: 'Scan /Volumes/a' });
      expect(scan.closest('li')).toBeNull();
      expect((scan.parentElement as HTMLElement).className).toContain('flex-wrap');
    });
  });
});

describe('File views', () => {
  const folders: TaggingFolder[] = [{ id: 1, path: '/Volumes/a', pendingCount: 1, staleCount: 0, missingCount: 0 }];
  const balance: Tag = { id: 7, name: 'balance', aliases: [], offered: true };
  const VIEWS = ['list', 'grid', 'card'] as const;

  beforeEach(() => { window.localStorage.clear(); });
  afterEach(() => { window.localStorage.clear(); });

  function pageApi(files: FileEntry[]) {
    return { ...fakeApi(folders), ...fakeFileApi(files), ...fakeTagApi([balance]) };
  }

  const filesColumn = () => within(screen.getByRole('region', { name: 'Files' }));
  const details = () => within(screen.getByRole('region', { name: 'File details' }));
  const chooseView = (view: string) => fireEvent.change(screen.getByLabelText('View'), { target: { value: view } });
  /** The list item that holds a file's select button, in any view. */
  const itemOf = (name: string) => filesColumn().getByRole('button', { name }).closest('li') as HTMLElement;

  it('offers list, grid and card in a View control, starting on list', async () => {
    render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    const view = screen.getByLabelText('View');
    expect(within(view).getAllByRole('option').map((option) => option.textContent)).toEqual(['List', 'Grid', 'Card']);
    expect(view).toHaveValue('list');
  });

  it('keeps the list view as it was: a row per file with its tags, select button and Re-tag action', async () => {
    render(<TaggingPage api={pageApi([file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }] })])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    const list = filesColumn().getByRole('list', { name: 'Files' });
    expect(list.className).toBe('flex flex-col gap-1');
    const row = within(list).getAllByRole('listitem')[0];
    expect(row).toHaveTextContent('clip-1.jpg');
    expect(within(row).getByRole('list', { name: 'Tags of clip-1.jpg' })).toHaveTextContent('balance 90%');
    expect(within(row).getByRole('button', { name: 'Re-tag clip-1.jpg' })).toBeEnabled();
  });

  it('shows a tile per file in the grid, with its thumbnail, name and status marker', async () => {
    render(<TaggingPage api={pageApi([file(1), file(2, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }], stale: true, staleReason: 'Settings changed' })])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    chooseView('grid');
    const tiles = within(filesColumn().getByRole('list', { name: 'Files' })).getAllByRole('listitem');
    expect(tiles).toHaveLength(2);
    expect(within(tiles[0]).getByRole('img', { name: 'Thumbnail of clip-1.jpg' })).toHaveAttribute('src', '/api/tagging/files/1/thumbnail');
    expect(within(tiles[0]).getByRole('button', { name: 'clip-1.jpg' })).toHaveAttribute('title', 'clip-1.jpg');
    expect(within(tiles[0]).getByText('pending')).toBeInTheDocument();
    expect(within(tiles[1]).getByText('Out of date')).toBeInTheDocument();
  });

  it('shows the card with its thumbnail, kind, status, tag summary and Tag or Re-tag action', async () => {
    render(<TaggingPage api={pageApi([file(1, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }] }), file(2, { kind: 'video', name: 'run.mp4' })])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    chooseView('card');
    const card = itemOf('clip-1.jpg');
    expect(within(card).getByRole('img', { name: 'Thumbnail of clip-1.jpg' })).toBeInTheDocument();
    expect(within(card).getByText('image')).toBeInTheDocument();
    expect(within(card).getByText('tagged')).toBeInTheDocument();
    expect(within(card).getByText('balance 90%')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Re-tag clip-1.jpg' })).toBeEnabled();
    const video = itemOf('run.mp4');
    expect(within(video).getByText('video')).toBeInTheDocument();
    expect(within(video).getByRole('button', { name: 'Tag run.mp4' })).toBeEnabled();
  });

  it.each(['grid', 'card'] as const)('selects a file when its %s item is clicked, and shows its details', async (view) => {
    render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    chooseView(view);
    fireEvent.click(filesColumn().getByRole('button', { name: 'clip-1.jpg' }));
    expect(details().getByRole('heading', { name: 'clip-1.jpg' })).toBeInTheDocument();
    expect(filesColumn().getByRole('button', { name: 'clip-1.jpg' })).toHaveAttribute('aria-pressed', 'true');
  });

  it.each(['grid', 'card'] as const)('tags a pending file from its %s item', async (view) => {
    const api = pageApi([file(2)]);
    api.tagFile.mockResolvedValueOnce(file(2, { status: 'tagged', tags: [{ name: 'balance', confidence: 0.9 }] }));
    render(<TaggingPage api={api} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-2.jpg' });
    chooseView(view);
    fireEvent.click(filesColumn().getByRole('button', { name: 'Tag clip-2.jpg' }));
    expect(api.tagFile).toHaveBeenCalledWith(2);
    expect(await filesColumn().findByRole('button', { name: 'Re-tag clip-2.jpg' })).toBeInTheDocument();
  });

  it('remembers the chosen view in the browser, so the page opens in it after a re-mount', async () => {
    const first = render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    chooseView('card');
    expect(window.localStorage.getItem('tagging.fileView')).toBe('card');
    first.unmount();
    render(<TaggingPage api={pageApi([file(1)])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'clip-1.jpg' });
    expect(screen.getByLabelText('View')).toHaveValue('card');
    expect(within(itemOf('clip-1.jpg')).getByRole('button', { name: 'Tag clip-1.jpg' })).toBeInTheDocument();
  });

  it.each(VIEWS)('loads more and applies the filters in the %s view', async (view) => {
    const api = pageApi([]);
    api.files.mockImplementation(async (query: FileQuery = {}) => {
      if (query.kind === 'video') return { files: [file(5, { kind: 'video', name: 'run.mp4' })], hasMore: false, nextCursor: null };
      return query.cursor === undefined ? { files: [file(1)], hasMore: true, nextCursor: 'after-1' } : { files: [file(2)], hasMore: false, nextCursor: null };
    });
    render(<TaggingPage api={api} browse={browse} />);
    chooseView(view);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
    expect(await filesColumn().findByRole('button', { name: 'clip-2.jpg' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Filter by kind'), { target: { value: 'video' } });
    expect(await filesColumn().findByRole('button', { name: 'run.mp4' })).toBeInTheDocument();
    expect(filesColumn().queryByRole('button', { name: 'clip-1.jpg' })).toBeNull();
  });

  it.each(VIEWS)('keeps Re-tag disabled for a missing file in the %s view', async (view) => {
    render(<TaggingPage api={pageApi([file(3, { name: 'gone.mp4', kind: 'video', missing: true, status: 'tagged' })])} browse={browse} />);
    await filesColumn().findByRole('button', { name: 'gone.mp4' });
    chooseView(view);
    expect(filesColumn().getByRole('button', { name: 'Re-tag gone.mp4' })).toBeDisabled();
  });
});
