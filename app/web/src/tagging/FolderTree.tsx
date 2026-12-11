import { ChevronDown, ChevronRight, Folder, Plus, ScanSearch, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { useLoad } from '../shared/hooks/useLoad';
import type { BrowseResult } from '../shared/lib/types';
import type { TaggingFolder } from './lib/api';

export interface FolderTreeProps {
  folders: TaggingFolder[];
  /** Lists the folders on disk under a path, as the folder browser does. With no path it gives the top level the tree starts at. */
  browse: (path?: string) => Promise<BrowseResult>;
  /** The added folder whose files the centre shows, or null for every folder. */
  selectedId: number | null;
  onSelect: (id: number | null) => void;
  onAdd: (path: string) => void;
  scanningId: number | null;
  /** True while another change to the folder list or a scan is running: Add, Scan and Remove wait. */
  actionsDisabled: boolean;
  onScan: (id: number) => void;
  onRemove: (id: number) => void;
  /** The message after the last scan of a folder, shown under that folder. */
  scanned: { id: number; message: string } | null;
}

/** Whether a path is the ancestor itself or lies somewhere under it. Compared by whole path segments. */
function isWithin(path: string, ancestor: string): boolean {
  return path === ancestor || path.startsWith(ancestor.endsWith('/') ? ancestor : `${ancestor}/`);
}

/** How a folder on disk stands with the list: added itself, inside an added folder, or neither. Matched by path. */
function statusOf(path: string, folders: TaggingFolder[]): { kind: 'added'; folder: TaggingFolder } | { kind: 'included' } | { kind: 'none' } {
  const own = folders.find((folder) => folder.path === path);
  if (own) return { kind: 'added', folder: own };
  if (folders.some((folder) => isWithin(path, folder.path))) return { kind: 'included' };
  return { kind: 'none' };
}

/** The added folders that the browser's top level does not lead to. Each is shown as a root of its own, so none is lost; a folder inside another of them is reached through it. */
function unreachedRoots(folders: TaggingFolder[], topPaths: string[]): TaggingFolder[] {
  return folders.filter((folder) =>
    !topPaths.some((top) => isWithin(folder.path, top))
    && !folders.some((other) => other.path !== folder.path && isWithin(folder.path, other.path)));
}

/** The explorer: one tree of folders on disk, starting at the browser's top level. Added folders are highlighted and can be scanned or removed; folders inside them are included; any other folder can be added. */
export function FolderTree(props: FolderTreeProps) {
  const top = useLoad(() => props.browse(), []);
  // Nothing is drawn until the top level is read, so no row is drawn twice; if it cannot be read, the added folders still show.
  const entries = top.state.status === 'ready' ? top.state.data.entries : [];
  const roots = unreachedRoots(props.folders, entries.map((entry) => entry.path));
  return (
    <div aria-label="Folder tree" className="flex min-w-0 flex-col gap-2">
      {top.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {top.state.status === 'error' ? <p role="alert" className="text-small text-bad">{top.state.message}</p> : null}
      {top.state.status !== 'loading' ? (
        <ul aria-label="Tagging folders" className="flex min-w-0 flex-col gap-1">
          {entries.map((entry) => <FolderNode key={entry.path} path={entry.path} name={entry.name} tree={props} />)}
          {roots.map((folder) => <FolderNode key={folder.path} path={folder.path} name={folder.path} tree={props} />)}
        </ul>
      ) : null}
    </div>
  );
}

interface FolderNodeProps {
  path: string;
  /** The folder's name, or its whole path for an added folder that is not under the top level. */
  name: string;
  tree: FolderTreeProps;
}

function FolderNode({ path, name, tree }: FolderNodeProps) {
  const [open, setOpen] = useState(false);
  const [askedToAdd, setAskedToAdd] = useState(false);
  const status = statusOf(path, tree.folders);
  const added = status.kind === 'added' ? status.folder : null;
  const selected = added !== null && added.id === tree.selectedId;
  const scanMessage = added !== null && tree.scanned?.id === added.id ? tree.scanned.message : null;

  // An added folder's name chooses it for the centre; any other folder only opens or closes.
  const onName = () => {
    if (added !== null) {
      tree.onSelect(selected ? null : added.id);
      return;
    }
    setAskedToAdd(true);
    setOpen((value) => !value);
  };

  const tint = added !== null ? 'bg-primary/15' : status.kind === 'included' ? 'bg-fill-2' : '';
  return (
    <li data-status={status.kind} className="flex min-w-0 flex-col gap-1">
      <div className={`flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-lg px-2 py-1.5 ${tint} ${selected ? 'bg-primary/30' : ''}`}>
        <div className="flex min-w-0 flex-1 items-center gap-1">
          <Button
            variant="ghost"
            aria-label={`${open ? 'Collapse' : 'Expand'} ${path}`}
            aria-expanded={open}
            icon={open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
            onClick={() => setOpen((value) => !value)}
          />
          {status.kind === 'included' ? <Folder size={14} aria-hidden="true" className="shrink-0 text-text-2" /> : null}
          <button
            type="button"
            title={path}
            aria-pressed={added !== null ? selected : undefined}
            onClick={onName}
            className={`min-w-0 break-all text-left font-mono text-small hover:underline ${added !== null ? 'font-semibold' : status.kind === 'included' ? 'text-text-2' : ''}`}
          >
            {name}
          </button>
          {status.kind === 'included' ? <span className="shrink-0 text-caption text-text-3">included</span> : null}
        </div>
        {added !== null ? (
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="text-small text-text-3">{added.pendingCount} pending</span>
            {added.staleCount > 0 ? <span className="text-small text-warn">{added.staleCount} out of date</span> : null}
            {added.missingCount > 0 ? <span className="text-small text-warn">{added.missingCount} missing</span> : null}
            <Button icon={<ScanSearch size={14} aria-hidden="true" />} aria-label={`Scan ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onScan(added.id)}>{tree.scanningId === added.id ? 'Scanning…' : 'Scan'}</Button>
            <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} aria-label={`Remove ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onRemove(added.id)}>Remove</Button>
          </div>
        ) : null}
        {status.kind === 'none' ? (
          <Button icon={<Plus size={14} aria-hidden="true" />} aria-label={`Add ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onAdd(path)}>Add</Button>
        ) : null}
      </div>
      {scanMessage !== null ? <p role="status" className="text-small text-text-3">{scanMessage}</p> : null}
      {askedToAdd && status.kind === 'none' ? <p className="pl-8 text-small text-text-3">Add this folder to see its files</p> : null}
      {open ? <Subfolders path={path} tree={tree} /> : null}
    </li>
  );
}

/** The folders on disk under a folder, read when it is opened and read again each time it is. */
function Subfolders({ path, tree }: { path: string; tree: FolderTreeProps }) {
  const listing = useLoad(() => tree.browse(path), [path]);
  return (
    <div className="flex min-w-0 flex-col gap-1 pl-6">
      {listing.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {listing.state.status === 'error' ? <p role="alert" className="text-small text-bad">{listing.state.message}</p> : null}
      {listing.state.status === 'ready' ? (
        <ul aria-label={`Subfolders of ${path}`} className="flex min-w-0 flex-col gap-1">
          {listing.state.data.entries.map((entry) => <FolderNode key={entry.path} path={entry.path} name={entry.name} tree={tree} />)}
          {listing.state.data.entries.length === 0 ? <li className="text-small text-text-3">No subfolders.</li> : null}
        </ul>
      ) : null}
    </div>
  );
}
