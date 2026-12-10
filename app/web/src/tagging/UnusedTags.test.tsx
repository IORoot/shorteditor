import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { TagListCard } from './TagListCard';
import type { Tag, UnusedTag, UnusedTagList, UnusedTagsRemoved } from './lib/api';

function unused(id: number, name: string, extra: Partial<UnusedTag> = {}): UnusedTag {
  return { id, name, aliases: [], fileCount: 0, imported: false, offered: true, ...extra };
}

/** Behaves like the server: deleting removes the listed tags from both lists. */
function fakeApi(initial: UnusedTag[] = [], total = initial.length) {
  let list = [...initial];
  let all: Tag[] = initial.map((t) => ({ id: t.id, name: t.name, aliases: t.aliases, offered: true }));
  return {
    tags: vi.fn(async () => ({ tags: all, vocabularyVersion: 1 })),
    addTag: vi.fn(),
    changeTag: vi.fn(),
    addAlias: vi.fn(),
    removeAlias: vi.fn(),
    unusedTags: vi.fn(async (): Promise<UnusedTagList> => ({ tags: list, total: list.length === initial.length ? total : list.length, truncated: list.length === initial.length && total > list.length })),
    deleteUnusedTags: vi.fn(async (ids?: number[]): Promise<UnusedTagsRemoved> => {
      const gone = list.filter((t) => ids === undefined || ids.includes(t.id));
      list = list.filter((t) => !gone.includes(t));
      all = all.filter((t) => !gone.some((g) => g.id === t.id));
      return { removed: gone.length, names: gone.map((t) => t.name), skipped: 0 };
    }),
  };
}

const openButton = () => screen.getByRole('button', { name: /^Delete unused tags/ });

describe('Delete unused tags', () => {
  it('is disabled when no tag is unused', async () => {
    const api = fakeApi([]);
    render(<TagListCard api={api} />);
    await waitFor(() => expect(api.unusedTags).toHaveBeenCalled());
    await waitFor(() => expect(openButton()).toBeDisabled());
    expect(openButton()).toHaveTextContent('Delete unused tags');
  });

  it('shows how many tags are unused on the button', async () => {
    render(<TagListCard api={fakeApi([unused(1, 'a'), unused(2, 'b')])} />);
    await waitFor(() => expect(openButton()).toHaveTextContent('Delete unused tags (2)'));
    expect(openButton()).toBeEnabled();
  });

  it('lists the names with their aliases and says no files are touched, deleting nothing until confirmed', async () => {
    const api = fakeApi([unused(1, 'apple-beam', { imported: true }), unused(2, 'rail', { aliases: ['fence', 'bar'] })]);
    render(<TagListCard api={api} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    const dialog = screen.getByRole('dialog', { name: 'Delete unused tags' });
    expect(dialog).toHaveTextContent('Delete 2 tags that no file uses?');
    expect(dialog).toHaveTextContent('No files are changed');
    const list = within(dialog).getByRole('list', { name: 'Unused tags' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
    expect(list).toHaveTextContent('apple-beam');
    expect(list).toHaveTextContent('imported');
    expect(list).toHaveTextContent('rail');
    expect(list).toHaveTextContent('fence, bar');
    expect(api.deleteUnusedTags).not.toHaveBeenCalled();
  });

  it('warns that files tagged by the AI model will be marked out of date when a listed tag is offered to it', async () => {
    render(<TagListCard api={fakeApi([unused(1, 'a'), unused(2, 'apple-b', { imported: true, offered: false })])} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('Files tagged by the AI model will be marked out of date, because the tag list changes.');
  });

  it('does not warn about out of date files when no listed tag is offered to the AI model', async () => {
    render(<TagListCard api={fakeApi([unused(1, 'apple-a', { imported: true, offered: false })])} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    expect(screen.getByRole('dialog')).not.toHaveTextContent('marked out of date');
  });

  it('says every unused tag goes, including the unlisted ones, only when the list is cut short', async () => {
    const { unmount } = render(<TagListCard api={fakeApi([unused(1, 'a')])} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    expect(screen.getByRole('dialog')).not.toHaveTextContent('including the ones not listed');
    unmount();
    render(<TagListCard api={fakeApi([unused(1, 'a')], 700)} />);
    await waitFor(() => expect(openButton()).toHaveTextContent('(700)'));
    fireEvent.click(openButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('Every unused tag will be deleted, including the ones not listed.');
  });

  it('closes on Cancel without deleting', async () => {
    const api = fakeApi([unused(1, 'a')]);
    render(<TagListCard api={api} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(api.deleteUnusedTags).not.toHaveBeenCalled();
  });

  it('deletes the listed tags on confirm, reloads, tells the parent and shows the result', async () => {
    const api = fakeApi([unused(1, 'a'), unused(2, 'b')]);
    const onDeleted = vi.fn();
    render(<TagListCard api={api} onDeleted={onDeleted} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByText('Deleted 2 unused tags')).toBeInTheDocument();
    expect(api.deleteUnusedTags).toHaveBeenCalledWith([1, 2]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(onDeleted).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(screen.queryByRole('list', { name: 'Tags' })).not.toBeInTheDocument());
    expect(openButton()).toBeDisabled();
  });

  it('reports a tag that became used as skipped, using the server count of what was deleted', async () => {
    const api = fakeApi([unused(1, 'a')]);
    api.deleteUnusedTags.mockResolvedValueOnce({ removed: 0, names: [], skipped: 1 });
    render(<TagListCard api={api} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByText('Deleted 0 unused tags. 1 was used in the meantime and kept.')).toBeInTheDocument();
  });

  it('says one tag in the singular', async () => {
    render(<TagListCard api={fakeApi([unused(1, 'a')])} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('Delete 1 tag that no file uses?');
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByText('Deleted 1 unused tag')).toBeInTheDocument();
  });

  it('is busy while deleting and shows the error, keeping the dialog open, when it fails', async () => {
    const api = fakeApi([unused(1, 'a')]);
    let fail!: (error: Error) => void;
    api.deleteUnusedTags.mockImplementationOnce(() => new Promise<UnusedTagsRemoved>((_resolve, reject) => { fail = reject; }));
    render(<TagListCard api={api} />);
    await waitFor(() => expect(openButton()).toBeEnabled());
    fireEvent.click(openButton());
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    expect(await within(dialog).findByRole('button', { name: 'Deleting…' })).toBeDisabled();
    expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled();
    fail(new Error('database is locked'));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('database is locked');
    expect(within(dialog).getByRole('button', { name: 'Delete' })).toBeEnabled();
    expect(screen.queryByText(/^Deleted/)).not.toBeInTheDocument();
  });

  it('when the list is cut short, says how many more there are and deletes every unused tag', async () => {
    const shown = Array.from({ length: 3 }, (_, i) => unused(i + 1, `t${i}`));
    const api = fakeApi(shown, 700);
    render(<TagListCard api={api} />);
    await waitFor(() => expect(openButton()).toHaveTextContent('Delete unused tags (700)'));
    fireEvent.click(openButton());
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('Delete 700 tags that no file uses?');
    expect(dialog).toHaveTextContent('and 697 more');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(api.deleteUnusedTags).toHaveBeenCalledWith(undefined));
  });

  it('reads the unused tags again after a change made on the card, so the count stays right', async () => {
    const api = fakeApi([unused(1, 'a')]);
    const { rerender } = render(<TagListCard api={api} revision={0} />);
    await waitFor(() => expect(api.unusedTags).toHaveBeenCalledTimes(1));
    rerender(<TagListCard api={api} revision={1} />);
    await waitFor(() => expect(api.unusedTags).toHaveBeenCalledTimes(2));
  });
});
