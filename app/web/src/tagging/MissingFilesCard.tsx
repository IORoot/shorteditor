import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import type { TaggingApi, TaggingFolder } from './lib/api';

/** Every missing file, which is what clearing removes, read again when the folders or the review queue change. Null until it is first read; the last count stays on show while the next is read. */
export function useMissingTotal(api: Pick<TaggingApi, 'missingFilesCount'>, folders: TaggingFolder[], reviewRevision: number): number | null {
  const [missingTotal, setMissingTotal] = useState<number | null>(null);
  // The folder rows leave out those of folders no longer on the list, so the count is read from the server.
  const foldersKey = folders.map((f) => `${f.id}:${f.missingCount}`).join(',');
  useEffect(() => {
    let active = true;
    api.missingFilesCount().then((result) => { if (active) setMissingTotal(result.count); }, () => {});
    return () => { active = false; };
  }, [api, reviewRevision, foldersKey]);
  return missingTotal;
}

interface ClearMissingDialogProps {
  count: number;
  /** Said after the count, when the control sits beside one file and clearing removes every missing file, not only that one. */
  scopeNote?: string;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}

function ClearMissingDialog({ count, scopeNote, busy, onConfirm, onClose }: ClearMissingDialogProps) {
  return (
    <dialog open aria-label="Clear missing files" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">Clear missing files?</h2>
        <p className="text-small text-text-2">Remove {count} missing {count === 1 ? 'file' : 'files'} from the list? Their tags are removed from the library. Nothing on disk is touched.</p>
        {scopeNote ? <p className="text-small text-text-2">{scopeNote}</p> : null}
        <div className="flex justify-end gap-2.5">
          <Button disabled={busy} onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={busy} onClick={onConfirm}>{busy ? 'Removing…' : 'Remove missing files'}</Button>
        </div>
      </div>
    </dialog>
  );
}

export interface ClearMissingFilesProps {
  api: Pick<TaggingApi, 'clearMissingFiles'>;
  /** Every missing file, which is what clearing removes; null until it is first read. */
  missingTotal: number | null;
  scopeNote?: string;
  /** Called after the missing files have been cleared, so the folder counts, the queues and the file list can be read again. */
  onCleared: () => void;
}

/** The Clear missing files button, its confirmation dialog and any error. Used by the missing files card and by a missing file's details. */
export function ClearMissingFiles({ api, missingTotal, scopeNote, onCleared }: ClearMissingFilesProps) {
  const clearing = useAction();
  const [confirming, setConfirming] = useState(false);

  const clearMissing = async () => {
    const ok = await clearing.run(() => api.clearMissingFiles());
    setConfirming(false);
    if (ok) onCleared();
  };

  return (
    <>
      <Button disabled={clearing.busy || !missingTotal} onClick={() => setConfirming(true)}>Clear missing files</Button>
      {clearing.error ? <p role="alert" className="text-small text-bad">{clearing.error}</p> : null}
      {confirming ? <ClearMissingDialog count={missingTotal ?? 0} scopeNote={scopeNote} busy={clearing.busy} onConfirm={() => void clearMissing()} onClose={() => setConfirming(false)} /> : null}
    </>
  );
}

export interface MissingFilesCardProps {
  api: Pick<TaggingApi, 'clearMissingFiles'>;
  missingTotal: number | null;
  /** Called after the missing files have been cleared. */
  onCleared: () => void;
}

/** The missing files and clearing them, in the tagging panel. */
export function MissingFilesCard({ api, missingTotal, onCleared }: MissingFilesCardProps) {
  return (
    <SectionCard title="Missing files" description="Files a scan could not find. They keep their tags until they are cleared. Clearing removes them from the library; nothing on disk is touched.">
      <div className="flex flex-col gap-4">
        <p className="text-small text-text-2">{missingTotal === null ? '' : missingTotal === 0 ? 'No files are missing.' : `${missingTotal} ${missingTotal === 1 ? 'file is' : 'files are'} missing. They keep their tags until cleared.`}</p>
        <ClearMissingFiles api={api} missingTotal={missingTotal} onCleared={onCleared} />
      </div>
    </SectionCard>
  );
}
