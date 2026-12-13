import { Check } from 'lucide-react';
import type { ReactNode } from 'react';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { chipLabel, lastSegment, newestFirstCards, stageSegments, toneOf } from '../../lib/board';
import type { BatchCard as Card } from '../../lib/types';
import { BatchCard, caption, Picture, pickingOf, type Picking } from './BatchCard';
import { StageStrip } from './StageStrip';

export interface CardViewProps {
  cards: Card[];
  onOpen: (card: Card) => void;
  /** The cards chosen (by pass id). Undefined while the board is not choosing. */
  chosen?: ReadonlySet<number>;
  /** Ghost cards for folders not processed yet. They come first, as the newest. */
  ghosts?: ReactNode;
}

/** Every card in one grid, newest first. A card stays put; its status pill changes as it moves on. */
export function CardGrid({ cards, onOpen, chosen, ghosts }: CardViewProps) {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-4">
      {ghosts}
      {newestFirstCards(cards).map((card) => (
        <BatchCard key={card.passId} card={card} selected={false} onOpen={onOpen} picking={pickingOf(card, chosen)} />
      ))}
    </div>
  );
}

/** The same cards as a log: one full-width row each, newest at the top. */
export function CardList({ cards, onOpen, chosen, ghosts }: CardViewProps) {
  return (
    <div className="flex flex-col gap-2">
      {ghosts}
      {newestFirstCards(cards).map((card) => (
        <BatchRow key={card.passId} card={card} onOpen={onOpen} picking={pickingOf(card, chosen)} />
      ))}
    </div>
  );
}

interface BatchRowProps {
  card: Card;
  onOpen: (card: Card) => void;
  picking?: Picking;
}

function BatchRow({ card, onOpen, picking }: BatchRowProps) {
  const label = chipLabel(card);
  const text = caption(card);
  return (
    <button
      type="button"
      aria-label={`${card.name}, ${label}`}
      aria-pressed={picking ? picking.checked : undefined}
      data-batch-id={card.batchId}
      onClick={() => onOpen(card)}
      className={`flex w-full min-w-0 cursor-pointer items-center gap-4 rounded-2xl border border-transparent p-3 text-left transition-[box-shadow,transform,border-color] duration-150 hover:border-primary hover:-translate-y-0.5 hover:shadow-[0_12px_28px_#00000040] disabled:cursor-default disabled:opacity-50 ${card.status === 'failed' ? 'bg-bad-soft' : 'bg-base-200'} ${picking?.checked ? 'ring-2 ring-primary' : ''}`}
    >
      {picking ? (
        <span aria-hidden="true" className={`grid size-6 shrink-0 place-items-center rounded-full border-2 border-surface ${picking.checked ? 'bg-primary text-on-accent' : 'bg-surface text-transparent'}`}>
          <Check size={14} />
        </span>
      ) : null}
      <Picture passId={card.passId} className="h-14 w-24 shrink-0 rounded-lg" />
      <span className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span className="flex min-w-0 items-baseline gap-2">
          <span title={card.folder} className="truncate text-body font-semibold">{lastSegment(card.folder)}</span>
          <span className="shrink-0 truncate text-caption text-text-2">{card.name} · {card.pipelineName ?? 'Own steps'} · {card.pipeline.length} {card.pipeline.length === 1 ? 'stage' : 'stages'}</span>
        </span>
        <StageStrip segments={stageSegments(card)} />
        <span title={text} className="truncate text-caption text-text-2">{text}</span>
      </span>
      <span className="shrink-0"><StatusChip tone={toneOf(card)}>{label}</StatusChip></span>
    </button>
  );
}
