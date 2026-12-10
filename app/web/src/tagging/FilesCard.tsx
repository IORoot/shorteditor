import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { SelectField } from '../shared/components/ui/SelectField';
import { useAction } from '../shared/hooks/useAction';
import { useLoad } from '../shared/hooks/useLoad';
import type { FileEntry, FileStatus, TaggingApi, TaggingFolder } from './lib/api';

export interface FilesCardProps {
  api: Pick<TaggingApi, 'files' | 'tagFile'>;
  folders: TaggingFolder[];
  /** Called after a file has been tagged, so the folders' pending counts and the review queue can be read again. */
  onTagged: () => void;
  /** Goes up each time the review queue changed elsewhere, so the list is read again. */
  reviewRevision?: number;
}

const ALL_FOLDERS = 'all';
const ALL_STATUSES = 'all';

/** A confidence from 0 to 1 as a whole percentage. */
export function confidenceText(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

/** The engine named in the stamp of a file Apple Vision tagged. */
const APPLE_ENGINE = 'apple';

/** What a file's tagging stamp says was sent to the model, for a video ("6 frames", "frame at 50%"), or null when there is nothing to add. */
export function inputSummary(settings: Record<string, unknown>): string | null {
  if (settings.kind !== 'video') return null;
  if (settings.mode === 'spread' && typeof settings.frames === 'number') return `${settings.frames} frames`;
  if (settings.mode === 'proxy' && typeof settings.quality === 'string') return `${settings.quality} quality proxy`;
  if (settings.mode === 'single' && typeof settings.position === 'number') return `frame at ${settings.position}%`;
  return null;
}

export function FilesCard({ api, folders, onTagged, reviewRevision = 0 }: FilesCardProps) {
  const [folder, setFolder] = useState<string>(ALL_FOLDERS);
  const [status, setStatus] = useState<string>(ALL_STATUSES);
  const query = { folderId: folder === ALL_FOLDERS ? undefined : Number(folder), status: status === ALL_STATUSES ? undefined : (status as FileStatus) };
  const first = useLoad(() => api.files(query), [api, folder, status, reviewRevision]);
  // Pages after the first, kept with the first page they follow, so changing the filter or reloading drops them.
  const [later, setLater] = useState<{ after: unknown; files: FileEntry[]; hasMore: boolean } | null>(null);
  // Files tagged since the list was read, so a row shows its new tags without reading the pages again.
  const [tagged, setTagged] = useState<Record<number, FileEntry>>({});
  // What the list says now is newer than those, so drop them when the review queue has changed.
  useEffect(() => setTagged({}), [reviewRevision]);
  const tagging = useAction();
  const loadingMore = useAction();
  const [taggingId, setTaggingId] = useState<number | null>(null);

  const firstPage = first.state.status === 'ready' ? first.state.data : null;
  const extra = later !== null && later.after === firstPage ? later : null;
  const files = firstPage ? [...firstPage.files, ...(extra?.files ?? [])].map((file) => tagged[file.id] ?? file) : [];
  const hasMore = extra ? extra.hasMore : (firstPage?.hasMore ?? false);

  const tag = async (file: FileEntry) => {
    setTaggingId(file.id);
    let result: FileEntry | null = null;
    const ok = await tagging.run(async () => { result = await api.tagFile(file.id); });
    setTaggingId(null);
    if (ok && result) {
      const done: FileEntry = result;
      setTagged((current) => ({ ...current, [done.id]: done }));
      onTagged();
    }
  };

  const loadMore = async () => {
    if (!firstPage || files.length === 0) return;
    const before = files[files.length - 1].id;
    await loadingMore.run(async () => {
      const page = await api.files({ ...query, before });
      setLater({ after: firstPage, files: [...(extra?.files ?? []), ...page.files], hasMore: page.hasMore });
    });
  };

  return (
    <SectionCard title="Files" description="The videos and images registered from the folders above, newest first. Tag sends an image, or frames taken from a video, to the AI model, which can only choose from the tags offered to it.">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-3">
          <SelectField
            label="Filter by folder"
            value={folder}
            options={[{ value: ALL_FOLDERS, label: 'All folders' }, ...folders.map((f) => ({ value: String(f.id), label: f.path }))]}
            onChange={setFolder}
            className="min-w-0 flex-1"
          />
          <SelectField
            label="Filter by status"
            value={status}
            options={[{ value: ALL_STATUSES, label: 'All statuses' }, { value: 'pending', label: 'Pending' }, { value: 'tagged', label: 'Tagged' }]}
            onChange={setStatus}
          />
        </div>
        {tagging.error ? <p role="alert" className="text-small text-bad">{tagging.error}</p> : null}
        {first.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
        {first.state.status === 'error' ? <p role="alert" className="text-small text-bad">Could not read the files</p> : null}
        {firstPage && files.length === 0 ? <p className="text-small text-text-3">No files here yet. Scan a folder to register its files.</p> : null}
        {files.length > 0 ? (
          <ul aria-label="Files" className="flex flex-col gap-1">
            {files.map((file) => (
              <li key={file.id} className="flex flex-col gap-1 rounded-lg bg-fill-2 px-3 py-2">
                <div className="flex items-center justify-between gap-3">
                  <span className="truncate font-mono text-small font-semibold">{file.name}</span>
                  <div className="flex shrink-0 items-center gap-2">
                    <span className="text-small text-text-3">{file.kind}</span>
                    <span className="text-small text-text-3">{file.status}</span>
                    <Button disabled={tagging.busy} aria-label={`${file.status === 'pending' ? 'Tag' : 'Tag again'} ${file.name}`} onClick={() => void tag(file)}>
                      {taggingId === file.id ? 'Tagging…' : file.status === 'pending' ? 'Tag' : 'Tag again'}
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
                {file.stamp?.engine === APPLE_ENGINE ? <p className="truncate text-caption text-text-3">Engine: Apple Vision</p> : null}
                {file.stamp && file.stamp.engine !== APPLE_ENGINE ? <p className="truncate font-mono text-caption text-text-3">Model: {file.stamp.model}</p> : null}
                {file.stamp && inputSummary(file.stamp.inputSettings) ? <p className="truncate text-caption text-text-3">Input: {inputSummary(file.stamp.inputSettings)}</p> : null}
                <p className="truncate text-caption text-text-3">{file.folderPath ?? 'A folder that is no longer listed'}</p>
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
