import { COLUMNS, groupCards, type Column } from '../../lib/board';
import type { BatchCard as Card } from '../../lib/types';
import { BatchCard, pickingOf } from './BatchCard';
import { BoardColumn } from './BoardColumn';

const TITLE: Record<Column, string> = {
  queued: 'Queued',
  running: 'Running',
  review: 'Review',
  approved: 'Approved',
};

export interface BoardProps {
  cards: Card[];
  selectedBatchId: number | null;
  onOpen: (card: Card) => void;
  /** The cards chosen (by card id). Undefined while the board is not choosing. */
  chosen?: ReadonlySet<number>;
}

export function Board({ cards, selectedBatchId, onOpen, chosen }: BoardProps) {
  const groups = groupCards(cards);
  return (
    <div className="flex flex-1 flex-col gap-6">
      <div className="grid flex-1 grid-cols-4 items-stretch max-[1200px]:grid-cols-2 max-[1200px]:gap-y-6 [&>section]:px-4 [&>section:first-child]:pl-0 [&>section:last-child]:pr-0 min-[1201px]:[&>section:not(:first-child)]:border-l min-[1201px]:[&>section]:border-line max-[1200px]:[&>section:nth-child(even)]:pr-0 max-[1200px]:[&>section:nth-child(odd)]:pl-0 max-[1200px]:[&>section:nth-child(even)]:border-l max-[1200px]:[&>section]:border-line">
        {COLUMNS.map((column) => (
          <BoardColumn key={column} title={TITLE[column]} count={groups[column].length}>
            <div className="flex flex-col gap-3">
              {groups[column].map((card) => (
                <BatchCard key={card.passId} card={card} selected={card.batchId === selectedBatchId} onOpen={onOpen} picking={pickingOf(card, chosen)} />
              ))}
            </div>
          </BoardColumn>
        ))}
      </div>
    </div>
  );
}
