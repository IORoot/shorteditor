import { Hourglass } from 'lucide-react';
import { Button } from '../../../shared/components/ui/Button';
import { lastSegment } from '../../lib/board';

export interface GhostCardProps {
  /** The folder's path. The watch has found it and is waiting for it to go quiet. */
  path: string;
  busy: boolean;
  onProcess: (path: string) => void;
  /** Drawn as a full-width row, for the list view. */
  row?: boolean;
}

/** A folder found but not processed yet: the same shape as a card, as a silhouette. Dashed edge, no picture and no steps. */
export function GhostCard({ path, busy, onProcess, row = false }: GhostCardProps) {
  const name = lastSegment(path);
  return (
    <div
      aria-label={`${name}, not processed yet`}
      className={`flex w-full min-w-0 overflow-hidden rounded-2xl border-2 border-dashed border-primary/50 ${row ? 'items-center gap-4 p-3' : 'flex-col'}`}
    >
      <span aria-hidden="true" className={`flex shrink-0 items-center justify-center bg-fill-2/50 text-text-3 ${row ? 'h-14 w-24 rounded-lg' : 'h-24 w-full'}`}>
        <Hourglass size={22} />
      </span>
      <span className={`flex min-w-0 flex-1 flex-col gap-2 ${row ? '' : 'p-3.5'}`}>
        <span className="flex min-w-0 flex-col gap-0.5">
          <span title={path} className="truncate text-body font-semibold text-text-2">{name}</span>
          <span className="truncate text-caption text-text-3">Waiting for the folder to settle</span>
        </span>
        <span aria-hidden="true" className="h-1.5 w-full rounded-full bg-fill-2" />
        <span className="flex min-w-0 items-center justify-between gap-2">
          <span className="rounded-full border border-dashed border-primary/50 px-2 py-0.5 text-caption font-semibold text-text-2">Not processed</span>
          <Button disabled={busy} onClick={() => onProcess(path)}>Process now</Button>
        </span>
      </span>
    </div>
  );
}
