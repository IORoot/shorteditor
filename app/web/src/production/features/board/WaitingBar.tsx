import { useContext } from 'react';
import { Button } from '../../../shared/components/ui/Button';
import { waitingText } from '../../lib/waiting';
import type { BatchCard as Card } from '../../lib/types';
import { WorkersContext } from './WorkersContext';

/** One line per SSH worker that cards wait for, with Check now. Empty when no card waits. */
export function WaitingBar({ cards }: { cards: Card[] }) {
  const { workers, checkNow, checking } = useContext(WorkersContext);
  const waitingFor = [...new Set(cards.map((card) => card.waitingWorker).filter((id): id is string => Boolean(id)))];
  if (waitingFor.length === 0) return null;
  return (
    <div role="status" className="flex flex-col gap-2 rounded-xl bg-surface-2 px-4 py-3">
      {waitingFor.map((workerId) => {
        const worker = workers.find((item) => item.id === workerId);
        return (
          <div key={workerId} className="flex items-center justify-between gap-3">
            <span className="text-small text-text-2">{waitingText(worker?.name ?? workerId, worker?.lastCheckedAt ?? null)}</span>
            <Button disabled={checking !== null} onClick={() => void checkNow(workerId)}>Check now</Button>
          </div>
        );
      })}
    </div>
  );
}
