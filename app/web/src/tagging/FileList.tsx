import { useEffect, useRef, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { Checkbox } from '../shared/components/ui/Checkbox';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { SelectField } from '../shared/components/ui/SelectField';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { FileEntry, FileKind, FileQuery, FileSort, FileStatus, SortDirection, TaggingApi, TaggingFolder } from './lib/api';
import { confidenceText, inputSummary } from './lib/format';
import { FileThumbnail } from './FileThumbnail';
import { FILE_VIEW_OPTIONS, FileTiles, readFileView, writeFileView, type FileView } from './FileViews';

export interface FileListProps {
  api: Pick<TaggingApi, 'files' | 'tags'>;
  folders: TaggingFolder[];
  /** Files tagged since the list was read, shown in place of the listed ones. */
  tagged: Record<number, FileEntry>;
  selectedId: number | null;
  /** The folder the list is filtered to (chosen in the explorer or the filter), or null for every folder. */
  folderId: number | null;
  /** With a folder: whether its subfolders are included. */
  subtree: boolean;
  onFolderChange: (folderId: number | null) => void;
  onSubtreeChange: (subtree: boolean) => void;
  /** Called with the file clicked, or with null when the selected file is clicked again. */
  onSelect: (file: FileEntry | null) => void;
  /** Called with the listed files each time the list is read, so the selection follows them. Includes any later pages read to find the selected file. */
  onListed: (files: FileEntry[]) => void;
  /** The file being tagged now, and whether any tagging is running. */
  taggingId: number | null;
  tagBusy: boolean;
  tagError: string | null;
  onTag: (file: FileEntry) => void;
  /** Each goes up when the other cards changed, so the list is read again. */
  reviewRevision: number;
  settingsRevision: number;
  vocabularyRevision: number;
}

const ALL = 'all';
const STALE = 'stale';  // a choice in the status filter too: tagged files that are out of date
const MISSING = 'missing';  // a choice in the status filter, though a file's missing mark is separate from its status

/** The filters and sort chosen in the list, as the user sees them (strings from the controls). The folder is chosen in the explorer. */
export interface FileFilters {
  status: string;
  kind: string;
  tag: string;
  /** Empty for the default order, newest first. */
  sort: string;
  direction: SortDirection;
}

export const NO_FILTERS: FileFilters = { status: ALL, kind: ALL, tag: ALL, sort: '', direction: 'asc' };

/** Whether any filter or sort is chosen, or a folder, so the empty list can say the filters leave nothing. */
export function isFiltered(filters: FileFilters, folderId: number | null): boolean {
  return folderId !== null || filters.status !== ALL || filters.kind !== ALL || filters.tag !== ALL || filters.sort !== '';
}

/** The file list query for the filters and folder chosen. Each filter is left out when it is not chosen. */
export function fileQuery(filters: FileFilters, folder: { folderId: number | null; subtree: boolean }): FileQuery {
  const folderId = folder.folderId ?? undefined;
  return {
    folderId,
    subtree: folderId !== undefined && folder.subtree ? true : undefined,
    status: filters.status === ALL || filters.status === MISSING || filters.status === STALE ? undefined : (filters.status as FileStatus),
    ...(filters.status === MISSING ? { missing: true } : {}),
    ...(filters.status === STALE ? { stale: true } : {}),
    kind: filters.kind === ALL ? undefined : (filters.kind as FileKind),
    tag: filters.tag === ALL ? undefined : Number(filters.tag),
    sort: filters.sort === '' ? undefined : (filters.sort as FileSort),
    direction: filters.sort === '' ? undefined : filters.direction,
  };
}

const SORTS: { value: string; label: string }[] = [
  { value: '', label: 'Newest first' },
  { value: 'name', label: 'Name' },
  { value: 'dateAdded', label: 'Date added' },
  { value: 'size', label: 'Size' },
  { value: 'status', label: 'Status' },
  { value: 'tagCount', label: 'Number of tags' },
];

/** Pages after the first, kept with the first page they follow, so changing a filter or reloading drops them. */
interface LaterPages {
  after: unknown;
  files: FileEntry[];
  hasMore: boolean;
  nextCursor: string | null;
}

export function FileList({ api, folders, tagged, selectedId, folderId, subtree, onFolderChange, onSubtreeChange, onSelect, onListed, taggingId, tagBusy, tagError, onTag, reviewRevision, settingsRevision, vocabularyRevision }: FileListProps) {
  const [filters, setFilters] = useState<FileFilters>(NO_FILTERS);
  // The view is the list, a grid of tiles or cards, and is remembered in the browser.
  const [view, setView] = useState<FileView>(readFileView);
  const chooseView = (next: FileView) => { setView(next); writeFileView(next); };
  const update = (change: Partial<FileFilters>) => setFilters((current) => ({ ...current, ...change }));
  const query = fileQuery(filters, { folderId, subtree });
  const queryKey = JSON.stringify(query);
  const first = useLoad(() => api.files(query), [api, queryKey, reviewRevision, settingsRevision]);
  const tagChoices = useLoad(() => api.tags(), [api, vocabularyRevision]);
  const [later, setLater] = useState<LaterPages | null>(null);
  const loadingMore = useAction();

  const firstPage = first.state.status === 'ready' ? first.state.data : null;
  const extra = later !== null && later.after === firstPage ? later : null;

  // When the list is read again, the selected file may sit on a later page that the reload dropped. Read on, from the new first page, until it is found or the query runs out, so the selection only goes when the query no longer returns it.
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  useEffect(() => {
    if (!firstPage) return;
    const id = selectedIdRef.current;
    if (id === null || firstPage.files.some((file) => file.id === id) || !firstPage.hasMore || firstPage.nextCursor === null) {
      onListed(firstPage.files);
      return;
    }
    let active = true;
    (async () => {
      let files = [...firstPage.files];
      let page = { hasMore: firstPage.hasMore, nextCursor: firstPage.nextCursor };
      const pages: FileEntry[] = [];
      while (active && page.hasMore && page.nextCursor !== null && !files.some((file) => file.id === id)) {
        const next = await api.files({ ...query, cursor: page.nextCursor });
        if (!active) return;
        pages.push(...next.files);
        files = [...files, ...next.files];
        page = { hasMore: next.hasMore, nextCursor: next.nextCursor };
      }
      if (!active) return;
      setLater({ after: firstPage, files: pages, hasMore: page.hasMore, nextCursor: page.nextCursor });
      onListed(files);
    })().catch(() => { /* A failed read leaves the selection as it is: the query may still return the file. */ });
    return () => { active = false; };
    // The query is read through queryKey; the selection is read through its ref so that choosing a file does not read the list again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [firstPage, onListed, queryKey]);

  const files = firstPage ? [...firstPage.files, ...(extra?.files ?? [])].map((file) => tagged[file.id] ?? file) : [];
  const hasMore = extra ? extra.hasMore : (firstPage?.hasMore ?? false);
  const nextCursor = extra ? extra.nextCursor : (firstPage?.nextCursor ?? null);

  const loadMore = async () => {
    if (!firstPage || nextCursor === null) return;
    await loadingMore.run(async () => {
      const page = await api.files({ ...query, cursor: nextCursor });
      setLater({ after: firstPage, files: [...(extra?.files ?? []), ...page.files], hasMore: page.hasMore, nextCursor: page.nextCursor });
    });
  };

  return (
    <SectionCard title="Files" description="The videos and images registered from the folders, newest first unless a sort is chosen. Tag sends an image, or frames taken from a video, to the AI model. Re-tag tags a tagged file again, replacing its tags.">
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <SelectField
            label="Filter by folder"
            value={folderId === null ? ALL : String(folderId)}
            options={[{ value: ALL, label: 'All folders' }, ...folders.map((f) => ({ value: String(f.id), label: f.path }))]}
            onChange={(folder) => onFolderChange(folder === ALL ? null : Number(folder))}
            className="min-w-0 max-w-full flex-1"
          />
          {folderId !== null ? <Checkbox label="Include subfolders" checked={subtree} onChange={onSubtreeChange} /> : null}
          <SelectField
            label="Filter by status"
            value={filters.status}
            options={[{ value: ALL, label: 'All statuses' }, { value: 'pending', label: 'Pending' }, { value: 'tagged', label: 'Tagged' }, { value: STALE, label: 'Out of date' }, { value: MISSING, label: 'Missing' }]}
            onChange={(status) => update({ status })}
          />
          <SelectField
            label="Filter by kind"
            value={filters.kind}
            options={[{ value: ALL, label: 'All kinds' }, { value: 'image', label: 'Images' }, { value: 'video', label: 'Videos' }]}
            onChange={(kind) => update({ kind })}
          />
          <SelectField
            label="Filter by tag"
            value={filters.tag}
            options={[{ value: ALL, label: 'All tags' }, ...(tagChoices.state.status === 'ready' ? tagChoices.state.data.tags.map((t) => ({ value: String(t.id), label: t.name })) : [])]}
            onChange={(tag) => update({ tag })}
          />
          <SelectField label="Sort by" value={filters.sort} options={SORTS} onChange={(sort) => update({ sort })} />
          <SelectField label="View" value={view} options={FILE_VIEW_OPTIONS} onChange={chooseView} />
          {filters.sort !== '' ? (
            <SelectField
              label="Sort direction"
              value={filters.direction}
              options={[{ value: 'asc', label: 'Ascending' }, { value: 'desc', label: 'Descending' }]}
              onChange={(direction) => update({ direction })}
            />
          ) : null}
          <Button
            variant="ghost"
            disabled={!isFiltered(filters, folderId)}
            onClick={() => { setFilters(NO_FILTERS); onFolderChange(null); onSubtreeChange(false); }}
          >
            Clear filters
          </Button>
        </div>
        {tagError ? <p role="alert" className="text-small text-bad">{tagError}</p> : null}
        {first.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
        {first.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the files</p> : null}
        {firstPage && files.length === 0 ? <p className="text-small text-text-3">{isFiltered(filters, folderId) ? 'No files match these filters.' : 'No files here yet. Scan a folder to register its files.'}</p> : null}
        {files.length > 0 && view !== 'list' ? (
          <FileTiles
            view={view}
            files={files}
            selectedId={selectedId}
            taggingId={taggingId}
            tagBusy={tagBusy}
            onSelect={onSelect}
            onTag={onTag}
          />
        ) : null}
        {files.length > 0 && view === 'list' ? (
          <ul aria-label="Files" className="flex flex-col gap-1">
            {files.map((file) => (
              <li key={file.id} className={`flex min-w-0 gap-3 rounded-lg px-3 py-2 ${file.id === selectedId ? 'bg-primary/10' : 'bg-fill-2'}`}>
                <FileThumbnail file={file} />
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <button
                      type="button"
                      aria-pressed={file.id === selectedId}
                      onClick={() => onSelect(file.id === selectedId ? null : file)}
                      className="min-w-0 truncate text-left font-mono text-small font-semibold hover:underline"
                    >
                      {file.name}
                    </button>
                    <div className="flex min-w-0 flex-wrap items-center justify-end gap-2">
                      <span className="text-small text-text-3">{file.kind}</span>
                      <span className="text-small text-text-3">{file.status}</span>
                      {file.missing ? <span className="rounded-full bg-warn-soft px-2 py-0.5 text-caption font-semibold text-warn">Missing</span> : null}
                      {file.stale ? <span className="rounded-full bg-warn-soft px-2 py-0.5 text-caption font-semibold text-warn">Out of date</span> : null}
                      <Button disabled={tagBusy || file.missing} aria-label={`${file.status === 'pending' ? 'Tag' : 'Re-tag'} ${file.name}`} onClick={() => onTag(file)}>
                        {taggingId === file.id ? 'Tagging…' : file.status === 'pending' ? 'Tag' : 'Re-tag'}
                      </Button>
                    </div>
                  </div>
                  {file.status === 'tagged' ? (
                    <ul aria-label={`Tags of ${file.name}`} className="flex flex-wrap gap-2">
                      {file.tags.length === 0 && file.reviewTags.length === 0 && !file.waitingForReview ? <li className="text-caption text-text-3">No tags fitted</li> : null}
                      {file.tags.map((t) => (
                        <li key={t.name} className="rounded-full bg-surface px-2 py-0.5 font-mono text-caption">{t.name} {confidenceText(t.confidence)}</li>
                      ))}
                      {file.waitingForReview && file.reviewTags.length === 0 ? <li className="text-caption text-text-3">Proposed tags waiting</li> : null}
                      {file.reviewTags.map((t) => (
                        <li key={`review-${t.name}`} className="rounded-full border border-dashed border-text-3 px-2 py-0.5 font-mono text-caption text-text-2">{t.name} {confidenceText(t.confidence)} to review</li>
                      ))}
                    </ul>
                  ) : null}
                  {file.stale && file.staleReason ? <p className="truncate text-caption text-warn">{file.staleReason}</p> : null}
                  {file.stamp ? <p className="truncate font-mono text-caption text-text-3">Model: {file.stamp.model}</p> : null}
                  {file.stamp && inputSummary(file.stamp.inputSettings) ? <p className="truncate text-caption text-text-3">Input: {inputSummary(file.stamp.inputSettings)}</p> : null}
                  <p className="truncate text-caption text-text-3">{file.folderPath ?? 'A folder that is no longer listed'}</p>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
        {loadingMore.error ? <p role="alert" className="text-small text-bad">{loadingMore.error}</p> : null}
        {hasMore ? <Button disabled={loadingMore.busy} onClick={() => void loadMore()}>{loadingMore.busy ? 'Loading…' : 'Load more'}</Button> : null}
      </div>
    </SectionCard>
  );
}
