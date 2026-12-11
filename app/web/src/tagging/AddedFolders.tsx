import { SectionCard } from '../shared/components/ui/SectionCard';
import type { TaggingFolder } from './lib/api';

export interface AddedFoldersProps {
  folders: TaggingFolder[];
  selectedId: number | null;
  /** Enters an added folder in the tree and selects it. */
  onEnter: (folder: TaggingFolder) => void;
}

/** The name of a folder's last segment, as the browser names it. */
function baseName(path: string): string {
  const parts = path.split('/').filter((part) => part !== '');
  return parts.length === 0 ? path : parts[parts.length - 1];
}

/** Every added folder, in a card of its own beneath the explorer: a flat list by name with its full path as the title, and its counts. Clicking one enters it in the tree and selects it; the selected folder's item is marked. */
export function AddedFolders({ folders, selectedId, onEnter }: AddedFoldersProps) {
  const sorted = [...folders].sort((a, b) => a.path.localeCompare(b.path));
  return (
    <SectionCard title="Added folders" description="Every folder you have added, by its path. Click one to open it in the tree and select it.">
      {sorted.length === 0 ? <p className="text-small text-text-3">No folders added yet</p> : null}
      {sorted.length > 0 ? (
        <ul className="flex min-w-0 flex-col gap-0.5">
          {sorted.map((folder) => {
            const selected = folder.id === selectedId;
            return (
              <li key={folder.id} data-selected={selected ? 'true' : undefined} className="min-w-0">
                <button
                  type="button"
                  title={folder.path}
                  aria-current={selected ? 'true' : undefined}
                  onClick={() => onEnter(folder)}
                  className={`flex w-full min-w-0 flex-col rounded-md px-1 py-0.5 text-left hover:bg-fill-2 ${selected ? 'bg-primary/30' : ''}`}
                >
                  <span className="min-w-0 break-words font-mono text-small font-semibold leading-tight">{baseName(folder.path)}</span>
                  <span className="min-w-0 break-all font-mono text-caption leading-tight text-text-3">{folder.path}</span>
                  <span className="flex flex-wrap gap-x-2 text-caption text-text-3">
                    <span>{folder.pendingCount} pending</span>
                    {folder.staleCount > 0 ? <span className="text-warn">{folder.staleCount} out of date</span> : null}
                    {folder.missingCount > 0 ? <span className="text-warn">{folder.missingCount} missing</span> : null}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </SectionCard>
  );
}
