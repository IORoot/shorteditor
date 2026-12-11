import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { ClearMissingFiles } from './MissingFilesCard';
import type { FileEntry, TaggingApi } from './lib/api';
import { confidenceText, inputSummary } from './lib/format';

export interface FileDetailsProps {
  api: Pick<TaggingApi, 'clearMissingFiles'>;
  /** The selected file, or null when none is selected. */
  file: FileEntry | null;
  /** The file being tagged now, and whether any tagging is running. */
  taggingId: number | null;
  tagBusy: boolean;
  onTag: (file: FileEntry) => void;
  /** Every missing file, for the Clear action of a missing file; null until it is first read. */
  missingTotal: number | null;
  /** Called after the missing files have been cleared. */
  onCleared: () => void;
}

/** The selected file's details, at the top of the tagging panel, with a placeholder where its preview will go. */
export function FileDetails({ api, file, taggingId, tagBusy, onTag, missingTotal, onCleared }: FileDetailsProps) {
  return (
    <SectionCard title="File details" description="The name, folder, status, tags and preview of the file selected in the list.">
      {file === null ? (
        <p className="text-small text-text-3">Choose a file in the list to see its details.</p>
      ) : (
        <div className="flex flex-col gap-3">
          <h3 className="truncate font-mono text-small font-semibold">{file.name}</h3>
          <div className="flex flex-wrap gap-2">
            {file.missing ? <span className="rounded-full bg-warn-soft px-2 py-0.5 text-caption font-semibold text-warn">Missing</span> : null}
            {file.stale ? <span className="rounded-full bg-warn-soft px-2 py-0.5 text-caption font-semibold text-warn">Out of date</span> : null}
          </div>
          <div className="flex items-center justify-center rounded-lg bg-fill-2 px-3 py-10 text-small text-text-3">Preview not available yet</div>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-small">
            <dt className="text-text-3">Folder</dt>
            <dd className="truncate">{file.folderPath ?? 'A folder that is no longer listed'}</dd>
            <dt className="text-text-3">Kind</dt>
            <dd>{file.kind}</dd>
            <dt className="text-text-3">Status</dt>
            <dd>{file.status}</dd>
          </dl>
          {file.stale && file.staleReason ? <p className="text-caption text-warn">{file.staleReason}</p> : null}
          {file.status === 'tagged' ? (
            <ul aria-label={`Tags of ${file.name}`} className="flex flex-wrap gap-2">
              {file.tags.map((t) => (
                <li key={t.name} className="rounded-full bg-surface px-2 py-0.5 font-mono text-caption">{t.name} {confidenceText(t.confidence)}</li>
              ))}
              {file.reviewTags.map((t) => (
                <li key={`review-${t.name}`} className="rounded-full border border-dashed border-text-3 px-2 py-0.5 font-mono text-caption text-text-2">{t.name} {confidenceText(t.confidence)} to review</li>
              ))}
            </ul>
          ) : null}
          {file.stamp ? <p className="truncate font-mono text-caption text-text-3">Model: {file.stamp.model}</p> : null}
          {file.stamp && inputSummary(file.stamp.inputSettings) ? <p className="truncate text-caption text-text-3">Input: {inputSummary(file.stamp.inputSettings)}</p> : null}
          <div className="flex flex-wrap gap-2">
            <Button disabled={tagBusy || file.missing} onClick={() => onTag(file)}>
              {taggingId === file.id ? 'Tagging…' : file.status === 'pending' ? 'Tag' : 'Re-tag'}
            </Button>
            {file.missing ? (
              <ClearMissingFiles
                api={api}
                missingTotal={missingTotal}
                scopeNote="This removes every missing file in the library, not only this one."
                onCleared={onCleared}
              />
            ) : null}
          </div>
        </div>
      )}
    </SectionCard>
  );
}
