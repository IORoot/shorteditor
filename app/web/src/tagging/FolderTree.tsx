import { ChevronDown, ChevronRight, Folder, ScanSearch, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { useLoad } from '../shared/hooks/useLoad';
import type { BrowseEntry, BrowseResult } from '../shared/lib/types';
import type { TaggingFolder } from './lib/api';

export interface FolderTreeProps {
  folders: TaggingFolder[];
  /** Lists the folders on disk under a path, as the folder picker does. */
  browse: (path?: string) => Promise<BrowseResult>;
  /** The folder whose files the centre shows, or null for every folder. */
  selectedId: number | null;
  onSelect: (id: number | null) => void;
  scanningId: number | null;
  /** True while another change to the folder list or a scan is running: Scan and Remove wait. */
  actionsDisabled: boolean;
  onScan: (id: number) => void;
  onRemove: (id: number) => void;
  /** The message after the last scan of a folder, shown under that folder. */
  scanned: { id: number; message: string } | null;
}

/** The explorer: the library at the top, then each added folder as a root that expands to the folders on disk under it. */
export function FolderTree({ folders, browse, selectedId, onSelect, scanningId, actionsDisabled, onScan, onRemove, scanned }: FolderTreeProps) {
  return (
    <div aria-label="Folder tree" className="flex min-w-0 flex-col gap-2">
      <button
        type="button"
        aria-pressed={selectedId === null}
        onClick={() => onSelect(null)}
        className={`rounded-lg px-3 py-2 text-left text-small font-semibold hover:bg-fill-2 ${selectedId === null ? 'bg-primary/10' : ''}`}
      >
        All folders
      </button>
      <ul aria-label="Tagging folders" className="flex min-w-0 flex-col gap-1">
        {folders.map((folder) => (
          <RootFolder
            key={folder.id}
            folder={folder}
            browse={browse}
            selected={folder.id === selectedId}
            onSelect={onSelect}
            scanning={scanningId === folder.id}
            actionsDisabled={actionsDisabled}
            onScan={onScan}
            onRemove={onRemove}
            scanned={scanned?.id === folder.id ? scanned.message : null}
          />
        ))}
      </ul>
    </div>
  );
}

interface RootFolderProps {
  folder: TaggingFolder;
  browse: (path?: string) => Promise<BrowseResult>;
  selected: boolean;
  onSelect: (id: number | null) => void;
  scanning: boolean;
  actionsDisabled: boolean;
  onScan: (id: number) => void;
  onRemove: (id: number) => void;
  scanned: string | null;
}

function RootFolder({ folder, browse, selected, onSelect, scanning, actionsDisabled, onScan, onRemove, scanned }: RootFolderProps) {
  const [open, setOpen] = useState(false);
  return (
    <li className={`flex min-w-0 flex-col gap-1 rounded-lg px-3 py-2 ${selected ? 'bg-primary/10' : 'bg-fill-2'}`}>
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <div className="flex min-w-0 flex-1 items-center gap-1">
          <Button
            variant="ghost"
            aria-label={`${open ? 'Collapse' : 'Expand'} ${folder.path}`}
            aria-expanded={open}
            icon={open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
            onClick={() => setOpen((value) => !value)}
          />
          <button
            type="button"
            aria-pressed={selected}
            onClick={() => onSelect(folder.id)}
            className="min-w-0 break-all text-left font-mono text-small font-semibold hover:underline"
          >
            {folder.path}
          </button>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="text-small text-text-3">{folder.pendingCount} pending</span>
          {folder.staleCount > 0 ? <span className="text-small text-warn">{folder.staleCount} out of date</span> : null}
          {folder.missingCount > 0 ? <span className="text-small text-warn">{folder.missingCount} missing</span> : null}
          <Button icon={<ScanSearch size={14} aria-hidden="true" />} aria-label={`Scan ${folder.path}`} disabled={actionsDisabled} onClick={() => onScan(folder.id)}>{scanning ? 'Scanning…' : 'Scan'}</Button>
          <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} aria-label={`Remove ${folder.path}`} disabled={actionsDisabled} onClick={() => onRemove(folder.id)}>Remove</Button>
        </div>
      </div>
      {scanned !== null ? <p role="status" className="text-small text-text-3">{scanned}</p> : null}
      {open ? <Subfolders path={folder.path} label={folder.path} browse={browse} /> : null}
    </li>
  );
}

interface SubfoldersProps {
  path: string;
  label: string;
  browse: (path?: string) => Promise<BrowseResult>;
}

/** The folders on disk under a path, read when the folder is expanded and read again each time it is. */
function Subfolders({ path, label, browse }: SubfoldersProps) {
  const listing = useLoad(() => browse(path), [path]);
  return (
    <div className="flex min-w-0 flex-col gap-1 pl-6">
      {listing.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {listing.state.status === 'error' ? <p role="alert" className="text-small text-bad">{listing.state.message}</p> : null}
      {listing.state.status === 'ready' ? (
        <ul aria-label={`Subfolders of ${label}`} className="flex min-w-0 flex-col gap-1">
          {listing.state.data.entries.map((entry) => <SubfolderNode key={entry.path} entry={entry} browse={browse} />)}
          {listing.state.data.entries.length === 0 ? <li className="text-small text-text-3">No subfolders.</li> : null}
        </ul>
      ) : null}
    </div>
  );
}

/** A folder under an added folder. It is included in its parent, so it cannot be added or scanned on its own, and it is not selectable: the file list filters by added folder only. */
function SubfolderNode({ entry, browse }: { entry: BrowseEntry; browse: (path?: string) => Promise<BrowseResult> }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="flex min-w-0 flex-col gap-1">
      <div className="flex min-w-0 items-center gap-1">
        <Button
          variant="ghost"
          aria-label={`${open ? 'Collapse' : 'Expand'} ${entry.name}`}
          aria-expanded={open}
          icon={open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
          onClick={() => setOpen((value) => !value)}
        />
        <Folder size={14} aria-hidden="true" className="shrink-0 text-text-2" />
        <span className="min-w-0 break-all font-mono text-small text-text-2">{entry.name}</span>
        <span className="shrink-0 text-caption text-text-3">included</span>
      </div>
      {open ? <Subfolders path={entry.path} label={entry.path} browse={browse} /> : null}
    </li>
  );
}
