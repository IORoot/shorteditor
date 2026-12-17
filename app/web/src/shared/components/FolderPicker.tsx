import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, CornerLeftUp, File, Folder, X } from 'lucide-react';
import { useLoad } from '../hooks/useLoad';
import type { BrowseResult } from '../lib/types';
import { Button } from './ui/Button';

export interface FolderPickerProps {
  startPath: string;
  browse: (path?: string) => Promise<BrowseResult>;
  onChoose: (path: string) => void;
  onClose: () => void;
  /** Says where the folders are, shown in the header so it is never out of sight. */
  location?: string;
  /** folders chooses a folder. videos also lists the video files, which are picked and then chosen with the button. */
  mode?: 'folders' | 'videos';
}

function parentOf(path: string): string {
  return path.replace(/\/[^/]*$/, '') || '/';
}

export function FolderPicker({ startPath, browse, onChoose, onClose, location, mode = 'folders' }: FolderPickerProps) {
  const [path, setPath] = useState<string | undefined>(startPath || undefined);
  const [picked, setPicked] = useState<string | null>(null);
  const listing = useLoad(() => browse(path), [path]);
  const videos = mode === 'videos';
  const goTo = (next: string | undefined) => {
    setPicked(null);
    setPath(next);
  };
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeRef.current();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);
  const current = listing.state.status === 'ready' ? listing.state.data : null;

  // Rendered on the page itself: inside another dialog, that dialog's transform would make it the box this one is fixed to, and clip it.
  return createPortal(
    <dialog open aria-label={videos ? 'Choose a video' : 'Choose a folder'} className="modal modal-open" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex max-h-[80vh] w-[520px] max-w-full flex-col gap-4 rounded-[20px] bg-surface p-6">
        <header className="flex shrink-0 flex-col gap-1">
          <h2 className="text-h3 font-semibold">{videos ? 'Choose a video' : 'Choose a folder'}</h2>
          {location ? <p className="text-small font-medium text-text-2">{location}</p> : null}
        </header>
        <p className="shrink-0 truncate font-mono text-small text-text-2">{current?.path ?? path ?? '…'}</p>
        <div className="min-h-40 flex-1 overflow-y-auto">
          {listing.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
          {listing.state.status === 'error' ? (
            <div className="flex flex-col items-start gap-2">
              <p role="alert" className="text-small text-bad">{listing.state.message}</p>
              {path && path !== '/' ? <Button icon={<CornerLeftUp size={15} aria-hidden="true" />} onClick={() => setPath(parentOf(path))}>Go to parent folder</Button> : null}
            </div>
          ) : null}
          {current ? (
            <ul className="flex flex-col">
              {current.parent ? (
                <li>
                  <button type="button" onClick={() => goTo(current.parent ?? undefined)} className="w-full rounded-lg px-2 py-2 text-left text-small text-text-2 hover:bg-fill-2">
                    ..
                  </button>
                </li>
              ) : null}
              {current.entries.filter((entry) => !entry.isFile).map((entry) => (
                <li key={entry.path}>
                  <button type="button" onClick={() => goTo(entry.path)} className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-small hover:bg-fill-2">
                    <Folder size={14} aria-hidden="true" className="text-text-2" />
                    {entry.name}
                  </button>
                </li>
              ))}
              {videos ? current.entries.filter((entry) => entry.isFile).map((entry) => (
                <li key={entry.path}>
                  <button type="button" aria-pressed={picked === entry.path} onClick={() => setPicked(entry.path)} className={`flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-small hover:bg-fill-2 ${picked === entry.path ? 'bg-fill-2 font-semibold' : ''}`}>
                    <File size={14} aria-hidden="true" className="text-text-2" />
                    {entry.name}
                  </button>
                </li>
              )) : null}
              {current.entries.length === 0 ? <li className="px-2 py-2 text-small text-text-3">{videos ? 'No videos or subfolders.' : 'No subfolders.'}</li> : null}
            </ul>
          ) : null}
        </div>
        <div className="flex shrink-0 justify-end gap-2">
          <Button icon={<X size={15} aria-hidden="true" />} onClick={onClose}>Cancel</Button>
          {videos ? (
            <Button variant="primary" icon={<Check size={15} aria-hidden="true" />} disabled={!picked} onClick={() => picked && onChoose(picked)}>
              Choose this video
            </Button>
          ) : (
            <Button variant="primary" icon={<Check size={15} aria-hidden="true" />} disabled={!current} onClick={() => current && onChoose(current.path)}>
              Choose this folder
            </Button>
          )}
        </div>
      </div>
    </dialog>,
    document.body,
  );
}
