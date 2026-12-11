import type { ReactNode } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FileThumbnail } from './FileThumbnail';
import type { FileEntry } from './lib/api';
import { confidenceText } from './lib/format';

/** The views of the file list. The list is the default. */
export const FILE_VIEWS = ['list', 'grid', 'card'] as const;
export type FileView = (typeof FILE_VIEWS)[number];

/** Where the chosen view is remembered in the browser. */
export const FILE_VIEW_KEY = 'tagging.fileView';

export const FILE_VIEW_OPTIONS: { value: FileView; label: string }[] = [
  { value: 'list', label: 'List' },
  { value: 'grid', label: 'Grid' },
  { value: 'card', label: 'Card' },
];

/** The view remembered in the browser, or the list when none is remembered or the storage cannot be read. */
export function readFileView(): FileView {
  try {
    const saved = window.localStorage.getItem(FILE_VIEW_KEY);
    return (FILE_VIEWS as readonly string[]).includes(saved ?? '') ? (saved as FileView) : 'list';
  } catch {
    return 'list';
  }
}

export function writeFileView(view: FileView): void {
  try {
    window.localStorage.setItem(FILE_VIEW_KEY, view);
  } catch {
    // The choice still applies for this visit when the browser will not store it.
  }
}

/** The status marker on a tile and in a card, in the same words as the list: missing and out of date win over the status. */
function statusWord(file: FileEntry): string {
  if (file.missing) return 'Missing';
  if (file.stale) return 'Out of date';
  return file.status;
}

export interface FileTilesProps {
  view: Exclude<FileView, 'list'>;
  files: FileEntry[];
  selectedId: number | null;
  taggingId: number | null;
  tagBusy: boolean;
  onSelect: (file: FileEntry | null) => void;
  onTag: (file: FileEntry) => void;
}

/** The grid of tiles or the cards of the file list. Each item selects its file, and keeps the Tag or Re-tag action beside it. */
export function FileTiles({ view, files, selectedId, taggingId, tagBusy, onSelect, onTag }: FileTilesProps) {
  return (
    <ul aria-label="Files" className={view === 'grid' ? 'grid grid-cols-[repeat(auto-fill,minmax(180px,1fr))] gap-3' : 'flex flex-col gap-2'}>
      {files.map((file) => {
        const selected = file.id === selectedId;
        const tagLabel = file.status === 'pending' ? 'Tag' : 'Re-tag';
        const action = (
          <Button disabled={tagBusy || file.missing} aria-label={`${tagLabel} ${file.name}`} onClick={() => onTag(file)}>
            {taggingId === file.id ? 'Tagging…' : tagLabel}
          </Button>
        );
        const select = (inner: ReactNode, className: string) => (
          <button
            type="button"
            aria-pressed={selected}
            aria-label={file.name}
            title={file.name}
            onClick={() => onSelect(selected ? null : file)}
            className={className}
          >
            {inner}
          </button>
        );
        if (view === 'grid') {
          return (
            <li key={file.id} className={`flex min-w-0 flex-col gap-2 rounded-lg p-2 ${selected ? 'bg-primary/10' : 'bg-fill-2'}`}>
              {select(
                <>
                  <span className="relative block">
                    <FileThumbnail file={file} size="aspect-video w-full" />
                    <span className="absolute left-1 top-1 rounded-full bg-surface px-2 py-0.5 text-caption font-semibold">{statusWord(file)}</span>
                  </span>
                  <span className="block truncate font-mono text-small font-semibold">{file.name}</span>
                </>,
                'flex min-w-0 flex-col gap-2 text-left hover:underline',
              )}
              <div className="flex justify-end">{action}</div>
            </li>
          );
        }
        const shown = file.tags.slice(0, 3);
        const more = file.tags.length - shown.length;
        return (
          <li key={file.id} className={`flex min-w-0 items-center gap-3 rounded-lg px-3 py-3 ${selected ? 'bg-primary/10' : 'bg-fill-2'}`}>
            {select(
              <>
                <FileThumbnail file={file} size="h-20 w-32" />
                <span className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="truncate font-mono text-small font-semibold">{file.name}</span>
                  <span className="flex flex-wrap items-center gap-2 text-caption text-text-3">
                    <span>{file.kind}</span>
                    <span>{statusWord(file)}</span>
                  </span>
                  {file.status === 'tagged' ? (
                    <span className="flex flex-wrap gap-1">
                      {shown.map((t) => (
                        <span key={t.name} className="rounded-full bg-surface px-2 py-0.5 font-mono text-caption">{t.name} {confidenceText(t.confidence)}</span>
                      ))}
                      {more > 0 ? <span className="text-caption text-text-3">+{more} more</span> : null}
                    </span>
                  ) : null}
                </span>
              </>,
              'flex min-w-0 flex-1 items-center gap-3 text-left',
            )}
            <div className="shrink-0">{action}</div>
          </li>
        );
      })}
    </ul>
  );
}
