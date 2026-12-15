import { Check, Film } from 'lucide-react';
import { useContext, useState } from 'react';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { formatMegabytes } from '../../../shared/lib/format';
import { chipLabel, clock, lastSegment, queueCaption, stageSegments, toneOf } from '../../lib/board';
import type { BatchCard as Card } from '../../lib/types';
import { waitingText } from '../../lib/waiting';
import type { WorkerRecord } from '../../../shared/lib/workersApi';
import { StageStrip } from './StageStrip';
import { WorkersContext } from './WorkersContext';

/** While the board is choosing cards: whether this one is chosen. */
export interface Picking {
  checked: boolean;
}

export interface BatchCardProps {
  card: Card;
  selected: boolean;
  onOpen: (card: Card) => void;
  picking?: Picking;
}

/** The part label of a card from a split video, such as "Part 2 of 3"; null for a video that was not split. */
export function partLabel(card: Card): string | null {
  return card.partCount ? `Part ${card.partNumber} of ${card.partCount}` : null;
}

/** The last export status as the board words it: the record's own status, capitalised. */
function exportStatus(status: string): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

export function caption(card: Card, workers: WorkerRecord[] = []): string {
  switch (card.status) {
    case 'running':
      return card.stageTitle;
    case 'queued':
      if (card.waitingReason) return card.waitingReason;
      if (card.waitingWorker) {
        const worker = workers.find((item) => item.id === card.waitingWorker);
        return waitingText(worker?.name ?? card.waitingWorker, worker?.lastCheckedAt ?? null);
      }
      return queueCaption(card);
    case 'blocked':
      return card.blockedReason ?? '';
    case 'failed':
      return card.error ?? '';
    default:
      return card.output ? `${formatMegabytes(card.output.sizeBytes)} · ${clock(card.output.duration)}` : '';
  }
}

/** A still from the batch's first clip; the film icon stays when there is no picture. */
export function Picture({ passId, className = 'h-24 w-full' }: { passId: number; className?: string }) {
  const [missing, setMissing] = useState(false);
  return (
    <span className={`flex items-center justify-center overflow-hidden bg-fill-2 text-text-3 ${className}`}>
      {missing ? <Film size={22} aria-hidden="true" /> : <img src={`/api/production/passes/${passId}/thumbnail`} alt="" onError={() => setMissing(true)} className="h-full w-full object-cover" />}
    </span>
  );
}

/** Whether a card is chosen. The set holds card ids (pass ids), since one batch can have many cards on the board. */
export function pickingOf(card: Card, chosen?: ReadonlySet<number>): Picking | undefined {
  if (!chosen) return undefined;
  return { checked: chosen.has(card.passId) };
}

export function BatchCard({ card, selected, onOpen, picking }: BatchCardProps) {
  const label = chipLabel(card);
  const { workers } = useContext(WorkersContext);
  const text = caption(card, workers);
  const ring = picking?.checked ? 'ring-2 ring-primary' : selected ? 'ring-2 ring-primary' : '';
  return (
    <button
      type="button"
      aria-label={`${card.name}, ${label}`}
      aria-current={selected ? 'true' : undefined}
      aria-pressed={picking ? picking.checked : undefined}
      data-batch-id={card.batchId}
      onClick={() => onOpen(card)}
      className={`relative flex w-full min-w-0 cursor-pointer flex-col overflow-hidden rounded-2xl border border-transparent text-left transition-[box-shadow,transform,border-color] duration-150 hover:border-primary hover:-translate-y-0.5 hover:shadow-[0_12px_28px_#00000040] disabled:cursor-default disabled:opacity-50 ${card.status === 'failed' ? 'bg-bad-soft' : 'bg-base-200'} ${ring}`}
    >
      {picking ? (
        <span aria-hidden="true" className={`absolute right-3 top-3 z-10 grid size-6 place-items-center rounded-full border-2 border-surface ${picking.checked ? 'bg-primary text-on-accent' : 'bg-surface text-transparent'}`}>
          <Check size={14} />
        </span>
      ) : null}
      <Picture passId={card.passId} />
      <span className="flex min-w-0 flex-col gap-2 p-3.5">
        <span className="flex min-w-0 flex-col gap-0.5">
          <span className="flex min-w-0 items-center gap-2">
            <span title={card.folder} className="truncate text-body font-semibold">{lastSegment(card.folder)}</span>
            {partLabel(card) ? (
              // a later part is a solid pill, so it stands out from the main card; part 1 is plain text
              <span data-part-pill={card.partNumber && card.partNumber > 1 ? 'true' : undefined} className={`shrink-0 text-caption font-semibold ${card.partNumber && card.partNumber > 1 ? 'rounded-full bg-primary px-2 py-0.5 text-on-accent' : 'text-text-2'}`}>{partLabel(card)}</span>
            ) : null}
            {card.splitOfPassNumber ? <span className="min-w-0 truncate text-caption text-text-3">from pass {card.splitOfPassNumber}</span> : null}
          </span>
          <span className="truncate text-caption text-text-2">{card.name} · {card.pipelineName ?? 'Own steps'} · {card.pipeline.length} {card.pipeline.length === 1 ? 'stage' : 'stages'}</span>
        </span>
        <StageStrip segments={stageSegments(card)} />
        <span className="flex min-w-0 items-center justify-between gap-2">
          <span title={text} className="truncate text-caption text-text-2">{text}</span>
          <span className="flex shrink-0 items-center gap-1.5">
            {card.lastExport ? (
              <>
                <span className="rounded-full bg-accent-soft px-2 py-0.5 text-caption font-semibold text-primary">Posted</span>
                <span className="text-caption text-text-2">{exportStatus(card.lastExport.status)}</span>
              </>
            ) : null}
            <StatusChip tone={toneOf(card)}>{label}</StatusChip>
          </span>
        </span>
      </span>
    </button>
  );
}
