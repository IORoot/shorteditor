import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Clapperboard, Terminal } from 'lucide-react';
import { useLoad } from '../../../shared/hooks/useLoad';
import type { ProductionApi } from '../../lib/api';
import { clock, span, waitingSince } from '../../lib/passDetail';
import type { BatchCard, LogEntry } from '../../lib/types';
import { LIVE_MS } from './usePassLive';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';

export interface PassConsoleProps {
  api: Pick<ProductionApi, 'passLog'>;
  card: BatchCard;
  now: number;
}

const TABS = [
  { kind: 'pipeline', title: 'Pipeline log', icon: <Terminal size={14} aria-hidden="true" /> },
  { kind: 'ffmpeg', title: 'FFmpeg log', icon: <Clapperboard size={14} aria-hidden="true" /> },
] as const;

/** The logs of the pass in one panel that starts closed: a tab for each log, the open tab read again while the pass runs. */
export function PassConsole({ api, card, now }: PassConsoleProps) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<'pipeline' | 'ffmpeg'>('pipeline');
  return (
    <section aria-label="Console" className="flex min-w-0 flex-col gap-3 rounded-[20px] bg-surface px-5 py-3.5">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex items-center justify-between gap-2 text-left">
        <h2 className={LABEL}>Logs</h2>
        <ChevronDown size={16} aria-hidden="true" className={`text-text-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open ? (
        <div className="flex min-w-0 gap-4">
          <div role="tablist" aria-label="Logs" aria-orientation="vertical" className="flex w-36 shrink-0 flex-col gap-1.5">
            {TABS.map((tab) => (
              <button
                key={tab.kind}
                type="button"
                role="tab"
                aria-selected={kind === tab.kind}
                onClick={() => setKind(tab.kind)}
                className={`flex items-center gap-2 rounded-xl px-3 py-2 text-small font-semibold ${kind === tab.kind ? 'bg-accent-soft text-primary' : 'text-text-2 hover:bg-fill-2'}`}
              >
                {tab.icon}
                {tab.title}
              </button>
            ))}
          </div>
          <div role="tabpanel" className="min-w-0 flex-1">
            <LogPanel key={kind} api={api} card={card} kind={kind} title={TABS.find((tab) => tab.kind === kind)!.title} now={now} />
          </div>
        </div>
      ) : null}
    </section>
  );
}

interface LogPanelProps extends PassConsoleProps {
  kind: 'pipeline' | 'ffmpeg';
  title: string;
}

function LogPanel({ api, card, kind, title, now }: LogPanelProps) {
  const running = card.status === 'running';
  const log = useLoad(() => api.passLog(card.passId, kind), [card.passId, kind]);
  const { reload } = log;
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, LIVE_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  const entries: LogEntry[] = log.state.status === 'ready' ? log.state.data.entries : [];
  const listRef = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (running && listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [entries.length, running]);

  const waiting = kind === 'pipeline' ? waitingSince(entries) : null;

  return (
    <div className="flex min-w-0 flex-col gap-2.5">
      {waiting ? (
        <p role="status" className="text-small font-semibold text-primary tabular-nums">
          Waiting for the AI since {clock(waiting)} · {span(now - Date.parse(waiting))}
        </p>
      ) : null}
      {log.state.status === 'error' ? <p role="alert" className="text-small text-bad">{log.state.message}</p> : null}
      {entries.length === 0 && log.state.status === 'ready' ? <p className="text-small text-text-3">Nothing logged yet.</p> : null}
      <ol ref={listRef} aria-label={`${title} lines`} className="max-h-[320px] min-h-[120px] overflow-auto rounded-xl bg-fill-2 p-3 font-mono text-caption">
        {entries.map((entry, index) => (
          <li key={index} className="flex min-w-0 gap-3">
            <span className="shrink-0 text-text-3 tabular-nums">{clock(entry.at)}</span>
            <span className="min-w-0 break-words">{entry.text}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
