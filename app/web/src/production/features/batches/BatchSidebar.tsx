import { Check, CheckSquare, Plus } from 'lucide-react';
import type { ReactNode, Ref } from 'react';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { SIDEBAR_CARD_META_CLASS, SIDEBAR_CARD_SUBLINE_CLASS, SIDEBAR_CARD_TITLE_CLASS, SIDEBAR_HEADING_CLASS, SIDEBAR_LIST_CLASS, sidebarCardClass } from '../../../shared/components/ui/sidebarCard';
import type { Tone } from '../../../shared/lib/types';
import { lastSegment } from '../../lib/board';
import type { BatchListItem } from '../../lib/types';

const TONE: Record<BatchListItem['status'], Tone> = {
  empty: 'warn',
  queued: 'info',
  held: 'warn',
  paused: 'warn',
  running: 'info',
  review: 'ok',
  failed: 'bad',
  stopped: 'warn',
  approved: 'ok',
};

const LABEL: Record<BatchListItem['status'], string> = {
  empty: 'No cards',
  queued: 'Queued',
  held: 'Not started',
  paused: 'Paused',
  running: 'Running',
  review: 'Review',
  failed: 'Failed',
  stopped: 'Stopped',
  approved: 'Approved',
};

export interface BatchSidebarProps {
  items: BatchListItem[];
  /** The batch shown in the main area. */
  selectedId: number | null;
  /** Called with the batch clicked: it is shown, or while choosing it is added to or taken off the choice. */
  onSelect: (item: BatchListItem) => void;
  onNew: () => void;
  newRef?: Ref<HTMLButtonElement>;
  /** The batches chosen for an action. Undefined while the sidebar is not choosing. */
  chosen?: ReadonlySet<number>;
  onToggleChoosing: () => void;
  /** Loading, error and refresh notices, shown under the header. */
  notices?: ReactNode;
  /** Shown under the rows while choosing: the bar with the actions for the chosen batches. */
  footer?: ReactNode;
}

/** Every batch as a slim row: its name, status and card counts. The batch's own actions are in the main area. */
export function BatchSidebar({ items, selectedId, onSelect, onNew, newRef, chosen, onToggleChoosing, notices, footer }: BatchSidebarProps) {
  const choosing = chosen !== undefined;
  return (
    <div className={SIDEBAR_LIST_CLASS}>
      <div className="flex items-center justify-between px-3 pb-2.5 pt-1">
        <h2 className={SIDEBAR_HEADING_CLASS}>Batches</h2>
        <div className="flex items-center gap-1.5">
          <button type="button" aria-pressed={choosing} onClick={onToggleChoosing} className={`flex items-center gap-1 rounded-full px-2.5 py-1 text-caption font-semibold ${choosing ? 'bg-accent-soft text-primary' : 'bg-fill-2 text-text hover:bg-fill-3'}`}>
            <CheckSquare size={14} aria-hidden="true" />{choosing ? 'Done' : 'Select'}
          </button>
          <button type="button" ref={newRef} onClick={onNew} className="flex items-center gap-1 rounded-full bg-primary px-2.5 py-1 text-caption font-semibold text-primary-content hover:opacity-90">
            <Plus size={14} aria-hidden="true" />New batch
          </button>
        </div>
      </div>
      {notices}
      {items.map((item) => {
        const picked = chosen?.has(item.id) ?? false;
        const current = !choosing && item.id === selectedId;
        return (
          <button
            key={item.id}
            type="button"
            aria-label={`${item.name}, ${LABEL[item.status]}`}
            aria-pressed={choosing ? picked : undefined}
            aria-current={current ? 'true' : undefined}
            onClick={() => onSelect(item)}
            className={`${sidebarCardClass({ highlighted: current || picked })} ${picked ? 'outline outline-2 outline-primary' : ''}`}
          >
            <span className="flex w-full items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-2.5">
                {choosing ? (
                  <span className={`grid size-5 shrink-0 place-items-center rounded-md border ${picked ? 'border-primary bg-primary text-primary-content' : 'border-line'}`} aria-hidden="true">
                    {picked ? <Check size={13} /> : null}
                  </span>
                ) : null}
                <span className={SIDEBAR_CARD_TITLE_CLASS}>{item.name}</span>
              </span>
              <StatusChip tone={TONE[item.status]}>{LABEL[item.status]}</StatusChip>
            </span>
            <span className={SIDEBAR_CARD_SUBLINE_CLASS}>{lastSegment(item.inputFolder)} · {item.pipelineName ?? 'No pipeline'}</span>
            {item.watching && item.watchLine ? <span className="truncate text-caption text-primary">{item.watchLine}</span> : null}
            <span className={SIDEBAR_CARD_META_CLASS}>
              {item.folderCount} {item.folderCount === 1 ? 'card' : 'cards'} · {item.approvedCount} approved{item.failedCount ? ` · ${item.failedCount} failed` : ''}
            </span>
          </button>
        );
      })}
      {choosing ? footer : null}
    </div>
  );
}
