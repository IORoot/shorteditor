import { ChevronRight, Timer } from 'lucide-react';
import type { Collector } from '../../lib/types';
import { StatusChip } from '../../../shared/components/ui/StatusChip';
import { Toggle } from '../../../shared/components/ui/Toggle';

export interface CollectorRowProps {
  collector: Collector;
  /** The row was clicked: opens the collector's edit page. */
  onOpen: (id: number) => void;
  onToggle: (id: number, enabled: boolean) => void;
}

/** "12s ago", "3 min ago": how long since the collector last looked at its source. */
function ago(iso: string): string {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return seconds < 90 ? `${seconds}s ago` : `${Math.round(seconds / 60)} min ago`;
}

export function CollectorRow({ collector, onOpen, onToggle }: CollectorRowProps) {
  const { schedule, statusNote, active } = collector;
  const scheduled = schedule.enabled || schedule.mode === 'auto';
  return (
    <li className={`group flex items-center gap-5 rounded-[16px] border border-transparent bg-surface px-5 py-4 transition-[box-shadow,border-color] hover:border-primary hover:shadow-[0_10px_26px_#00000033] ${active ? '' : 'opacity-70'}`}>
      <Toggle label={`Turn on ${collector.name}`} checked={active} onChange={(enabled) => onToggle(collector.id, enabled)} />
      <button type="button" onClick={() => onOpen(collector.id)} className="flex min-w-0 flex-1 cursor-pointer flex-col items-start gap-0.5 rounded-lg px-2 py-1 -mx-2 text-left focus-visible:outline-2 focus-visible:outline-primary">
        <span className="flex max-w-full items-center gap-1.5 text-body font-semibold text-primary group-hover:underline group-hover:decoration-2 group-hover:underline-offset-4">
          <span className="truncate">{collector.name}</span>
          <ChevronRight size={16} aria-hidden="true" className="shrink-0 text-text-3 transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
        </span>
        <span className="max-w-full truncate text-small text-text-2">{collector.source}</span>
      </button>
      <div className="flex shrink-0 items-center gap-6 text-small text-text-2">
        <span className={`flex items-center gap-1.5 text-caption font-medium ${scheduled && active ? 'text-base-content' : 'text-text-3'}`}>
          <Timer size={13} aria-hidden="true" className={scheduled && active ? 'text-primary' : 'text-text-3'} />
          {!active ? 'Turned off' : schedule.mode === 'auto' ? `Auto-collecting · ${schedule.lastChecked ? `checked ${ago(schedule.lastChecked)}` : 'not checked yet'}` : schedule.enabled && schedule.nextRun ? `Next · ${schedule.nextRun}` : 'Schedule off'}
        </span>
        {statusNote ? <StatusChip tone={statusNote.tone}>{statusNote.text}</StatusChip> : null}
      </div>
    </li>
  );
}
