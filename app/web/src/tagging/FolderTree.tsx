import { ChevronRight, Folder, Plus, ScanSearch, Trash2 } from 'lucide-react';
import { Fragment, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { type LoadState, useLoad } from '../shared/hooks/useLoad';
import type { BrowseResult } from '../shared/lib/types';
import type { TaggingFolder } from './lib/api';

export interface FolderTreeProps {
  folders: TaggingFolder[];
  /** Lists the folders on disk under a path, as the folder browser does. With no path it gives the top level the tree starts at. */
  browse: (path?: string) => Promise<BrowseResult>;
  /** The drill-down's trail and navigation, from useFolderTrail. The page owns it, so the added folders list shares it. */
  drill: FolderDrill;
  /** The added folder whose files the centre shows, or null for every folder. Its row is tinted strongly. */
  selectedId: number | null;
  onAdd: (path: string) => void;
  scanningId: number | null;
  /** True while another change to the folder list or a scan is running: Add, Scan and Remove wait. */
  actionsDisabled: boolean;
  onScan: (id: number) => void;
  onRemove: (id: number) => void;
  /** The message after the last scan of a folder, shown in the header while that folder is the current one. */
  scanned: { id: number; message: string } | null;
}

/** One folder the drill-down has opened: the name the breadcrumb shows and the path on disk. */
export interface Crumb {
  name: string;
  path: string;
}

/** The drill-down's trail and its navigation. Owned by the page, which passes it to the tree and to the added folders list. */
export interface FolderDrill {
  /** The folders opened from the root, the last one being the level shown. Empty at the root. */
  trail: Crumb[];
  /** The top level the folder browser starts at. It is read once, for the root list and for the trails the added folders list builds. */
  top: { state: LoadState<BrowseResult> };
  /** Goes to a level of the drill-down, and sets the centre's folder by the level's rule. */
  goTo: (trail: Crumb[]) => void;
  /** Enters an added folder: goes to the trail the tree builds by clicking through to it, and the centre follows. */
  enter: (folder: TaggingFolder) => void;
}

/** What every row and level needs: the props, plus the drill-down's navigation. */
interface TreeShared extends FolderTreeProps {
  /** Opens a folder: the list is replaced with its subfolders. */
  onOpen: (crumb: Crumb) => void;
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

/** The added folders that the browser's top level does not lead to. Each is shown at the root under its full path, so none is lost; a folder inside another of them is reached through it. */
function unreachedRoots(folders: TaggingFolder[], topPaths: string[]): TaggingFolder[] {
  return folders.filter((folder) =>
    !topPaths.some((top) => isWithin(folder.path, top))
    && !folders.some((other) => other.path !== folder.path && isWithin(folder.path, other.path)));
}

/** The trail the drill-down builds when an added folder is clicked in the list: the same crumbs as clicking through the tree from its root row. The root row is the longest top-level folder or unreached added folder that contains it, and each segment below that is one more crumb. */
function trailTo(folder: TaggingFolder, topEntries: { name: string; path: string }[], folders: TaggingFolder[]): Crumb[] {
  const candidates: Crumb[] = [
    ...topEntries.filter((entry) => isWithin(folder.path, entry.path)).map((entry) => ({ name: entry.name, path: entry.path })),
    ...unreachedRoots(folders, topEntries.map((entry) => entry.path))
      .filter((root) => isWithin(folder.path, root.path))
      .map((root) => ({ name: root.path, path: root.path })),
  ];
  const anchor = candidates.sort((a, b) => b.path.length - a.path.length)[0];
  if (anchor === undefined) return [{ name: folder.path, path: folder.path }];
  const trail = [anchor];
  let path = anchor.path;
  for (const segment of folder.path.slice(anchor.path.length).split('/').filter((part) => part !== '')) {
    path = path.endsWith('/') ? `${path}${segment}` : `${path}/${segment}`;
    trail.push({ name: segment, path });
  }
  return trail;
}

/** The folder the centre shows when a level is opened. The root shows every folder; an added folder shows its own files; a folder inside an added folder shows the files of the nearest added folder above it; any other folder keeps what the centre shows (null). */
function centreFor(path: string | null, folders: TaggingFolder[]): { folderId: number | null } | null {
  if (path === null) return { folderId: null };
  const own = folders.find((folder) => folder.path === path);
  if (own) return { folderId: own.id };
  const nearest = folders
    .filter((folder) => isWithin(path, folder.path))
    .sort((a, b) => b.path.length - a.path.length)[0];
  return nearest ? { folderId: nearest.id } : null;
}

/** The drill-down's trail, owned by the page. It reads the top level once, and going to a level sets the centre's folder by the level's rule (see centreFor); a level that keeps what the centre shows changes nothing. */
export function useFolderTrail({ folders, browse, onSelect }: {
  folders: TaggingFolder[];
  browse: (path?: string) => Promise<BrowseResult>;
  onSelect: (id: number | null) => void;
}): FolderDrill {
  const [trail, setTrail] = useState<Crumb[]>([]);
  const top = useLoad(() => browse(), []);
  const topEntries = top.state.status === 'ready' ? top.state.data.entries : [];

  const goTo = (next: Crumb[]) => {
    setTrail(next);
    const centre = centreFor(next.length === 0 ? null : next[next.length - 1].path, folders);
    if (centre !== null) onSelect(centre.folderId);
  };
  return { trail, top, goTo, enter: (folder) => goTo(trailTo(folder, topEntries, folders)) };
}

/** The explorer: a breadcrumb drill-down through the folders on disk. The root lists the top level the browser starts at, with added folders outside it; clicking a folder's name enters it, which replaces the list with its subfolders. The current folder's actions are in a header above the list. */
export function FolderTree(props: FolderTreeProps) {
  const { trail, top, goTo } = props.drill;

  const shared: TreeShared = {
    ...props,
    onOpen: (crumb) => goTo([...trail, crumb]),
  };
  const here = trail.length === 0 ? null : trail[trail.length - 1];
  const hereStatus = here === null ? null : statusOf(here.path, props.folders).kind;
  return (
    <div aria-label="Folder tree" className="flex min-w-0 flex-col gap-2">
      <nav aria-label="Breadcrumb" className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-small">
        <Breadcrumb trail={trail} onGo={(depth) => goTo(trail.slice(0, depth))} />
      </nav>
      {here === null ? null : <CurrentFolder path={here.path} tree={shared} />}
      {hereStatus === 'none' ? <p className="text-small text-text-3">Add this folder to see its files</p> : null}
      {here === null ? <RootLevel tree={shared} top={top} /> : <Level key={here.path} path={here.path} tree={shared} />}
    </div>
  );
}

/** The path from the root to the level shown. Every level but the last is a button that goes back to it. */
function Breadcrumb({ trail, onGo }: { trail: Crumb[]; onGo: (depth: number) => void }) {
  const crumbs = [{ name: 'Root' }, ...trail];
  return (
    <>
      {crumbs.map((crumb, depth) => {
        const current = depth === trail.length;
        return (
          <Fragment key={depth}>
            {depth > 0 ? <span aria-hidden="true" className="shrink-0 text-text-3">{' › '}</span> : null}
            {current ? (
              <span aria-current="page" className="min-w-0 max-w-full break-all font-mono font-semibold">{crumb.name}</span>
            ) : (
              <button type="button" onClick={() => onGo(depth)} className="min-w-0 max-w-full break-all font-mono text-text-2 hover:underline">{crumb.name}</button>
            )}
          </Fragment>
        );
      })}
    </>
  );
}

/** The header above the list for the folder the drill-down is in. An added folder shows its counts, Scan and Remove, and the last scan's message; a folder not added shows Add; a folder inside an added one shows "included" and no action. The root has no header. */
function CurrentFolder({ path, tree }: { path: string; tree: TreeShared }) {
  const status = statusOf(path, tree.folders);
  const added = status.kind === 'added' ? status.folder : null;
  const scanMessage = added !== null && tree.scanned?.id === added.id ? tree.scanned.message : null;
  return (
    <section aria-label="Current folder" className="flex min-w-0 flex-col gap-1">
      <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        {added !== null ? (
          <>
            <span className="text-small text-text-3">{added.pendingCount} pending</span>
            {added.staleCount > 0 ? <span className="text-small text-warn">{added.staleCount} out of date</span> : null}
            {added.missingCount > 0 ? <span className="text-small text-warn">{added.missingCount} missing</span> : null}
            <Button icon={<ScanSearch size={14} aria-hidden="true" />} aria-label={`Scan ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onScan(added.id)}>{tree.scanningId === added.id ? 'Scanning…' : 'Scan'}</Button>
            <Button variant="ghost" icon={<Trash2 size={14} aria-hidden="true" />} aria-label={`Remove ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onRemove(added.id)}>Remove</Button>
          </>
        ) : null}
        {status.kind === 'none' ? (
          <Button icon={<Plus size={14} aria-hidden="true" />} aria-label={`Add ${path}`} disabled={tree.actionsDisabled} onClick={() => tree.onAdd(path)}>Add</Button>
        ) : null}
        {status.kind === 'included' ? <span className="text-small text-text-3">included</span> : null}
      </div>
      {scanMessage !== null ? <p role="status" className="text-small text-text-3">{scanMessage}</p> : null}
    </section>
  );
}

/** The top level the folder browser starts at, with the added folders that top level does not lead to. */
function RootLevel({ tree, top }: { tree: TreeShared; top: { state: LoadState<BrowseResult> } }) {
  // Nothing is drawn until the top level is read, so no row is drawn twice; if it cannot be read, the added folders still show.
  const entries = top.state.status === 'ready' ? top.state.data.entries : [];
  const roots = unreachedRoots(tree.folders, entries.map((entry) => entry.path));
  return (
    <>
      {top.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {top.state.status === 'error' ? <p role="alert" className="text-small text-bad">{top.state.message}</p> : null}
      {top.state.status !== 'loading' ? (
        <ul aria-label="Tagging folders" className="flex min-w-0 flex-col gap-0.5">
          {entries.map((entry) => <FolderRow key={entry.path} path={entry.path} name={entry.name} tree={tree} />)}
          {roots.map((folder) => <FolderRow key={folder.path} path={folder.path} name={folder.path} tree={tree} />)}
        </ul>
      ) : null}
    </>
  );
}

/** The folders on disk under a folder, read when it is opened. */
function Level({ path, tree }: { path: string; tree: TreeShared }) {
  const listing = useLoad(() => tree.browse(path), [path]);
  return (
    <>
      {listing.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading…</p> : null}
      {listing.state.status === 'error' ? <p role="alert" className="text-small text-bad">{listing.state.message}</p> : null}
      {listing.state.status === 'ready' ? (
        <ul aria-label="Tagging folders" className="flex min-w-0 flex-col gap-0.5">
          {listing.state.data.entries.map((entry) => <FolderRow key={entry.path} path={entry.path} name={entry.name} tree={tree} />)}
          {listing.state.data.entries.length === 0 ? <li className="text-small text-text-3">No subfolders.</li> : null}
        </ul>
      ) : null}
    </>
  );
}

interface FolderRowProps {
  path: string;
  /** The folder's name, or its whole path for an added folder that is not under the top level. */
  name: string;
  tree: TreeShared;
}

/** One folder in a list. Its name enters it, and so does its chevron. The name has the row's full width. An added folder shows its counts under its name; an included one is marked. */
function FolderRow({ path, name, tree }: FolderRowProps) {
  const status = statusOf(path, tree.folders);
  const added = status.kind === 'added' ? status.folder : null;
  const selected = added !== null && added.id === tree.selectedId;
  const tint = selected ? 'bg-primary/30' : added !== null ? 'bg-primary/15' : status.kind === 'included' ? 'bg-fill-2' : '';
  const counts = added !== null ? (
    <>
      <span className="text-small text-text-3">{added.pendingCount} pending</span>
      {added.staleCount > 0 ? <span className="text-small text-warn">{added.staleCount} out of date</span> : null}
      {added.missingCount > 0 ? <span className="text-small text-warn">{added.missingCount} missing</span> : null}
    </>
  ) : null;

  return (
    <li data-status={status.kind} data-selected={selected ? 'true' : undefined} className="flex min-w-0 flex-col gap-0.5">
      <div className={`flex min-w-0 flex-col gap-1 rounded-md px-1 py-0.5 ${tint}`}>
        <div className="flex w-full min-w-0 items-center gap-1">
          <Button
            variant="ghost"
            aria-label={`Open ${path}`}
            icon={<ChevronRight size={14} aria-hidden="true" />}
            onClick={() => tree.onOpen({ name, path })}
          />
          {status.kind === 'included' ? <Folder size={14} aria-hidden="true" className="shrink-0 text-text-2" /> : null}
          <button
            type="button"
            title={path}
            onClick={() => tree.onOpen({ name, path })}
            className={`min-w-0 break-words text-left font-mono text-small leading-tight hover:underline ${added !== null ? 'font-semibold' : status.kind === 'included' ? 'text-text-2' : ''}`}
          >
            {name}
          </button>
          {status.kind === 'included' ? <span className="shrink-0 text-caption text-text-3">included</span> : null}
        </div>
        {counts !== null ? <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 pl-7">{counts}</div> : null}
      </div>
    </li>
  );
}
