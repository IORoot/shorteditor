import { Check, Pencil, Plus, Search, Tag as TagIcon, Trash2, X } from 'lucide-react';
import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { Toggle } from '../shared/components/ui/Toggle';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { Tag, TagList, TaggingApi, UnusedTagList, UnusedTagsRemoved } from './lib/api';

export interface TagListCardProps {
  api: Pick<TaggingApi, 'tags' | 'addTag' | 'changeTag' | 'addAlias' | 'removeAlias' | 'unusedTags' | 'deleteUnusedTags'>;
  /** Goes up each time the tag list changed elsewhere (a proposed tag was approved), so the list is read again. */
  revision?: number;
  /** Called after the user changed the list here. */
  onChanged?: () => void;
  /** Called after unused tags were deleted, which can change what the review queue and proposed tags show. Called instead of onChanged. */
  onDeleted?: () => void;
}

const SMALL_INPUT = 'input input-sm rounded-[10px] border-0 bg-fill-2 px-3 text-body focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/40';

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

interface DeleteUnusedDialogProps {
  unused: UnusedTagList;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onClose: () => void;
}

function DeleteUnusedDialog({ unused, busy, error, onConfirm, onClose }: DeleteUnusedDialogProps) {
  const more = unused.total - unused.tags.length;
  const changesVocabulary = unused.tags.some((tag) => tag.offered);
  return (
    <dialog open aria-label="Delete unused tags" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">Delete unused tags?</h2>
        <p className="text-small text-text-2">
          Delete {unused.total === 1 ? '1 tag that no file uses' : `${unused.total} tags that no file uses`}? Their aliases are deleted with them. No files are changed.
          {changesVocabulary ? ' Files tagged by the AI model will be marked out of date, because the tag list changes.' : null}
          {unused.truncated ? ' Every unused tag will be deleted, including the ones not listed.' : null}
        </p>
        <ul aria-label="Unused tags" className="flex max-h-64 flex-col gap-1 overflow-y-auto">
          {unused.tags.map((tag) => (
            <li key={tag.id} className="flex flex-wrap items-center gap-2 rounded-lg bg-fill-2 px-3 py-1.5">
              <span className="font-mono text-small font-semibold">{tag.name}</span>
              {tag.imported ? <span className="rounded-full bg-surface px-2 py-0.5 text-caption text-text-3">imported</span> : null}
              {tag.aliases.length > 0 ? <span className="font-mono text-caption text-text-3">{tag.aliases.join(', ')}</span> : null}
              <span className="ml-auto text-caption text-text-3">{plural(tag.fileCount, 'file', 'files')}</span>
            </li>
          ))}
        </ul>
        {more > 0 ? <p className="text-small text-text-3">and {more} more</p> : null}
        {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
        <div className="flex justify-end gap-2.5">
          <Button disabled={busy} onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{busy ? 'Deleting…' : 'Delete'}</Button>
        </div>
      </div>
    </dialog>
  );
}

interface TagRowProps {
  tag: Tag;
  busy: boolean;
  /** Runs the change, then reloads the list when it worked. Resolves to whether it worked. */
  run: (change: () => Promise<unknown>) => Promise<boolean>;
  api: TagListCardProps['api'];
}

function TagRow({ tag, busy, run, api }: TagRowProps) {
  const [renaming, setRenaming] = useState<string | null>(null);
  const [alias, setAlias] = useState('');

  const rename = async () => {
    if (renaming !== null && (await run(() => api.changeTag(tag.id, { name: renaming })))) setRenaming(null);
  };
  const addAlias = async () => {
    if (await run(() => api.addAlias(tag.id, alias))) setAlias('');
  };

  return (
    <li className="flex flex-col gap-2 rounded-lg bg-fill-2 px-3 py-2">
      <div className="flex items-center justify-between gap-3">
        {renaming === null ? (
          <span className="truncate font-mono text-small font-semibold">{tag.name}</span>
        ) : (
          <div className="flex items-center gap-2">
            <input
              aria-label={`New name for ${tag.name}`}
              className={`${SMALL_INPUT} font-mono`}
              value={renaming}
              onChange={(event) => setRenaming(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter' && renaming.trim() !== '' && !busy) void rename(); }}
            />
            <Button variant="primary" icon={<Check size={14} aria-hidden="true" />} aria-label={`Save name for ${tag.name}`} disabled={busy || renaming.trim() === ''} onClick={() => void rename()}>Save</Button>
            <Button variant="ghost" aria-label={`Cancel renaming ${tag.name}`} onClick={() => setRenaming(null)}>Cancel</Button>
          </div>
        )}
        <div className="flex shrink-0 items-center gap-3">
          <label className="flex items-center gap-2 text-small text-text-2">
            Offered to the AI model
            <Toggle label={`Offered to the AI model: ${tag.name}`} checked={tag.offered} disabled={busy} onChange={(offered) => void run(() => api.changeTag(tag.id, { offered }))} />
          </label>
          {renaming === null ? (
            <Button variant="ghost" icon={<Pencil size={14} aria-hidden="true" />} aria-label={`Rename ${tag.name}`} disabled={busy} onClick={() => setRenaming(tag.name)}>Rename</Button>
          ) : null}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <ul aria-label={`Aliases of ${tag.name}`} className="flex flex-wrap items-center gap-2">
          {tag.aliases.map((name) => (
            <li key={name} className="flex items-center gap-1 rounded-full bg-surface px-2 py-0.5 font-mono text-caption">
              {name}
              <button type="button" aria-label={`Remove alias ${name} from ${tag.name}`} disabled={busy} className="text-text-3 hover:text-bad" onClick={() => void run(() => api.removeAlias(tag.id, name))}>
                <X size={12} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
        <input
          aria-label={`Alias for ${tag.name}`}
          placeholder="New alias"
          className={`${SMALL_INPUT} w-36 font-mono`}
          value={alias}
          onChange={(event) => setAlias(event.target.value)}
          onKeyDown={(event) => { if (event.key === 'Enter' && alias.trim() !== '' && !busy) void addAlias(); }}
        />
        <Button icon={<Plus size={14} aria-hidden="true" />} aria-label={`Add alias to ${tag.name}`} disabled={busy || alias.trim() === ''} onClick={() => void addAlias()}>Add alias</Button>
      </div>
    </li>
  );
}

export function TagListCard({ api, revision = 0, onChanged, onDeleted }: TagListCardProps) {
  const [search, setSearch] = useState('');
  const list = useLoad(() => api.tags(search.trim()), [api, search, revision]);
  const unused = useLoad(() => api.unusedTags(), [api, revision]);
  const change = useAction();
  const deleting = useAction();
  const [draft, setDraft] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [deletedMessage, setDeletedMessage] = useState<string | null>(null);

  const run = async (action: () => Promise<unknown>) => {
    const ok = await change.run(action);
    if (ok) {
      list.reload();
      unused.reload();
      onChanged?.();
    }
    return ok;
  };
  const add = async () => {
    if (await run(() => api.addTag(draft))) setDraft('');
  };

  const unusedList = unused.state.status === 'ready' ? unused.state.data : null;
  const deleteUnused = async () => {
    if (!unusedList) return;
    // A list cut short cannot name every tag, so then every tag that is unused now goes; otherwise only the tags the user saw.
    const ids = unusedList.truncated ? undefined : unusedList.tags.map((tag) => tag.id);
    let result: UnusedTagsRemoved | null = null;
    const ok = await deleting.run(async () => { result = await api.deleteUnusedTags(ids); });
    if (!ok || !result) return;
    const done: UnusedTagsRemoved = result;
    setConfirming(false);
    setDeletedMessage(`Deleted ${plural(done.removed, 'unused tag', 'unused tags')}${done.skipped > 0 ? `. ${done.skipped} ${done.skipped === 1 ? 'was' : 'were'} used in the meantime and kept.` : ''}`);
    list.reload();
    unused.reload();
    onDeleted?.();
  };

  // Keep the last answer on screen while a newer one loads, so rows stay mounted with their unsaved edits.
  const [shown, setShown] = useState<TagList | null>(null);
  if (list.state.status === 'ready' && list.state.data !== shown) setShown(list.state.data);
  const data = list.state.status === 'error' ? null : shown;
  return (
    <SectionCard title="Tags" description="The controlled list of tags. A tag's aliases are other wordings that will be rewritten to it; they are never put on files. Names are kept in lowercase with hyphens for spaces.">
      <div className="flex flex-col gap-4">
        <div className="flex items-end gap-3">
          <FormField
            label="New tag"
            value={draft}
            placeholder="balance-beam"
            icon={<TagIcon size={14} aria-hidden="true" />}
            onChange={(event) => { setDraft(event.target.value); change.clear(); }}
            onKeyDown={(event) => { if (event.key === 'Enter' && draft.trim() !== '' && !change.busy) void add(); }}
            className="flex-1 font-mono"
          />
          <Button variant="primary" icon={<Plus size={15} aria-hidden="true" />} disabled={change.busy || draft.trim() === ''} onClick={() => void add()}>Add tag</Button>
        </div>
        <FormField label="Search tags" value={search} placeholder="Search names and aliases" icon={<Search size={14} aria-hidden="true" />} onChange={(event) => setSearch(event.target.value)} />
        <div className="flex items-center justify-between gap-3">
          <Button
            variant="ghost"
            icon={<Trash2 size={14} aria-hidden="true" />}
            disabled={change.busy || deleting.busy || !unusedList || unusedList.total === 0}
            onClick={() => { deleting.clear(); setDeletedMessage(null); setConfirming(true); }}
          >
            {unusedList && unusedList.total > 0 ? `Delete unused tags (${unusedList.total})` : 'Delete unused tags'}
          </Button>
          {deletedMessage ? <p role="status" className="text-small text-text-3">{deletedMessage}</p> : null}
        </div>
        {change.error ? <p role="alert" className="text-small text-bad">{change.error}</p> : null}
        {list.state.status === 'loading' && data === null ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
        {list.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the tag list</p> : null}
        {data && data.tags.length === 0 ? (
          <p className="text-small text-text-3">{search.trim() === '' ? 'No tags yet. Add one to get started.' : 'No tags match that search.'}</p>
        ) : null}
        {data && data.tags.length > 0 ? (
          <ul aria-label="Tags" className="flex flex-col gap-1">
            {data.tags.map((tag) => <TagRow key={tag.id} tag={tag} busy={change.busy} run={run} api={api} />)}
          </ul>
        ) : null}
        {data ? <p className="text-caption text-text-3">Vocabulary version {data.vocabularyVersion}</p> : null}
      </div>
      {confirming && unusedList ? <DeleteUnusedDialog unused={unusedList} busy={deleting.busy} error={deleting.error} onConfirm={() => void deleteUnused()} onClose={() => setConfirming(false)} /> : null}
    </SectionCard>
  );
}
