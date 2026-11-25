import { Check, CheckSquare, Plus } from 'lucide-react';
import type { ReactNode, Ref } from 'react';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import type { Tone } from '../../../shared/lib/types';
import { lastSegment } from '../../lib/board';
import { FILTERS, inFilter, type BatchFilter } from '../../lib/batchList';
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
  filter: BatchFilter;
  onFilter: (filter: BatchFilter) => void;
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
export function BatchSidebar({ items, selectedId, filter, onFilter, onSelect, onNew, newRef, chosen, onToggleChoosing, notices, footer }: BatchSidebarProps) {
  const shown = items.filter((item) => inFilter(item, filter));
  const choosing = chosen !== undefined;
  return (
    <div className="flex flex-col gap-1.5 pt-2">
      <div className="flex items-center justify-between px-3 pb-2.5 pt-1">
        <h2 className="text-small font-semibold uppercase tracking-wide text-text-2">Batches</h2>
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
      {items.length > 0 ? (
        <div role="group" aria-label="Filter batches" className="flex flex-wrap items-center gap-1.5 px-3 pb-1.5">
          {FILTERS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              aria-pressed={filter === tab.id}
              onClick={() => onFilter(tab.id)}
              className={`rounded-full px-2.5 py-1 text-caption font-semibold ${filter === tab.id ? 'bg-primary text-primary-content' : 'bg-fill-2 text-text-2 hover:bg-fill-3'}`}
            >
              {tab.label} {items.filter((item) => inFilter(item, tab.id)).length}
            </button>
          ))}
        </div>
      ) : null}
      {items.length > 0 && shown.length === 0 ? <p className="px-3 py-4 text-small text-text-3">No batches match this filter.</p> : null}
      {shown.map((item) => {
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
            className={`flex flex-col gap-2 rounded-[14px] p-3.5 text-left ${current || picked ? 'bg-surface shadow-sm' : 'hover:bg-fill-2'} ${picked ? 'outline outline-2 outline-primary' : ''}`}
          >
            <span className="flex w-full items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-2.5">
                {choosing ? (
                  <span className={`grid size-5 shrink-0 place-items-center rounded-md border ${picked ? 'border-primary bg-primary text-primary-content' : 'border-line'}`} aria-hidden="true">
                    {picked ? <Check size={13} /> : null}
                  </span>
                ) : null}
                <span className="truncate text-body font-semibold">{item.name}</span>
              </span>
              <StatusChip tone={TONE[item.status]}>{LABEL[item.status]}</StatusChip>
            </span>
            <span className="truncate text-caption text-text-2">{lastSegment(item.inputFolder)} · {item.pipelineName ?? 'No pipeline'}</span>
            {item.watching && item.watchLine ? <span className="truncate text-caption text-primary">{item.watchLine}</span> : null}
            <span className="text-caption font-medium text-text-3">
              {item.folderCount} {item.folderCount === 1 ? 'card' : 'cards'} · {item.approvedCount} approved{item.failedCount ? ` · ${item.failedCount} failed` : ''}
            </span>
          </button>
        );
      })}
      {choosing ? footer : null}
    </div>
  );
}
