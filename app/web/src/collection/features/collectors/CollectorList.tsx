import { Plus, RotateCw } from 'lucide-react';
import type { Collector } from '../../lib/types';
import type { LoadState } from '../../../shared/hooks/useLoad';
import { Button } from '../../../shared/components/ui/Button';
import { CollectorRow } from './CollectorRow';

export interface CollectorListProps {
  state: LoadState<Collector[]>;
  onOpen: (id: number) => void;
  onToggle: (id: number, enabled: boolean) => void;
  onRetry: () => void;
  onNew: () => void;
}

/** Every collector as a full-width row. A row opens its edit page. */
export function CollectorList({ state, onOpen, onToggle, onRetry, onNew }: CollectorListProps) {
  return (
    <div className="flex flex-col gap-3">
      {state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading collectors…</p> : null}
      {state.status === 'error' ? (
        <div role="alert" className="flex flex-col items-start gap-2">
          <p className="text-small text-bad">Couldn’t reach the backend. {state.message}</p>
          <Button icon={<RotateCw size={15} aria-hidden="true" />} onClick={onRetry}>Try again</Button>
        </div>
      ) : null}
      {state.status === 'ready' && state.data.length === 0 ? <p className="text-body text-text-3">No collectors yet. Create one to start.</p> : null}
      {state.status === 'ready' && state.data.length > 0 ? (
        <ul className="flex flex-col gap-3">
          {state.data.map((collector) => (
            <CollectorRow key={collector.id} collector={collector} onOpen={onOpen} onToggle={onToggle} />
          ))}
        </ul>
      ) : null}
      <div className="flex justify-center pt-2">
        <Button variant="primary" className="!px-8 !py-3 !text-body" icon={<Plus size={18} aria-hidden="true" />} onClick={onNew}>New collector</Button>
      </div>
    </div>
  );
}
