import { Copy, Eye, Play } from 'lucide-react';
import { Button } from '../../../shared/components/ui/Button';

export interface CollectorActionsProps {
  onDuplicate?: () => void;
  onDryRun?: () => void;
  onRun?: () => void;
  runDisabled?: boolean;
}

/** The run and copy actions for the open collector, shown in its edit page header. */
export function CollectorActions({ onDuplicate, onDryRun, onRun, runDisabled = false }: CollectorActionsProps) {
  return (
    <div role="group" aria-label="Collector actions" className="flex flex-wrap justify-end gap-2.5 whitespace-nowrap">
      <Button icon={<Copy size={15} aria-hidden="true" />} onClick={onDuplicate}>
        Duplicate
      </Button>
      <Button icon={<Eye size={15} aria-hidden="true" />} onClick={onDryRun}>
        Dry run
      </Button>
      <Button variant="primary" icon={<Play size={15} aria-hidden="true" />} onClick={onRun} disabled={runDisabled}>
        Run now
      </Button>
    </div>
  );
}
