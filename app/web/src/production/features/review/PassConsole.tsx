import { type ReactNode, useEffect, useRef, useState } from 'react';
import { Bot, ChevronDown, Clapperboard, Terminal } from 'lucide-react';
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

type LogKind = 'pipeline' | 'ffmpeg' | 'ai_detect';

const TABS = [
  { kind: 'pipeline', title: 'Pipeline log', icon: <Terminal size={14} aria-hidden="true" /> },
  { kind: 'ffmpeg', title: 'FFmpeg log', icon: <Clapperboard size={14} aria-hidden="true" /> },
] as const;

/** The stage key of the Detect stage. Its model calls are logged under the AI detect tab. */
const DETECT_STAGE = 'detect_action';
const AI_TAB = { kind: 'ai_detect', title: 'AI detect', icon: <Bot size={14} aria-hidden="true" /> } as const;

/** The logs of the pass in one panel that starts closed: a tab for each log, the open tab read again while the pass runs. */
export function PassConsole({ api, card, now }: PassConsoleProps) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<LogKind>('pipeline');
  const tabs: readonly { kind: LogKind; title: string; icon: ReactNode }[] = card.pipelineKeys.includes(DETECT_STAGE) ? [...TABS, AI_TAB] : TABS;
  const active = tabs.find((tab) => tab.kind === kind) ?? tabs[0];
  return (
    <section aria-label="Console" className="flex min-w-0 flex-col gap-3 rounded-[20px] bg-surface px-5 py-3.5">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex items-center justify-between gap-2 text-left">
        <h2 className={LABEL}>Logs</h2>
        <ChevronDown size={16} aria-hidden="true" className={`text-text-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open ? (
        <div className="flex min-w-0 gap-4">
          <div role="tablist" aria-label="Logs" aria-orientation="vertical" className="flex w-36 shrink-0 flex-col gap-1.5">
            {tabs.map((tab) => (
              <button
                key={tab.kind}
                type="button"
                role="tab"
                aria-selected={active.kind === tab.kind}
                onClick={() => setKind(tab.kind)}
                className={`flex items-center gap-2 rounded-xl px-3 py-2 text-small font-semibold ${active.kind === tab.kind ? 'bg-accent-soft text-primary' : 'text-text-2 hover:bg-fill-2'}`}
              >
                {tab.icon}
                {tab.title}
              </button>
            ))}
          </div>
          <div role="tabpanel" className="min-w-0 flex-1">
            <LogPanel key={active.kind} api={api} card={card} kind={active.kind} title={active.title} now={now} />
          </div>
        </div>
      ) : null}
    </section>
  );
}

interface LogPanelProps extends PassConsoleProps {
  kind: LogKind;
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
            {kind === 'ai_detect' ? <AiCallView text={entry.text} /> : <span className="min-w-0 break-words">{entry.text}</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}

interface AiResponse {
  text: string;
  finish: string | null;
  /** The intervals read from the answer's JSON, or null when no list could be read. */
  sections: unknown[] | null;
}

/** One AI detect log entry, as the Detect stage writes it: the model call's settings, its raw answers and its intervals. */
interface AiCall {
  model: string;
  mode: string;
  chunk_start: number;
  chunk_end: number;
  overlap: number;
  attempt: number;
  frames: number | null;
  proxy: { height: number; crf: number; fps: number } | null;
  intervals: [number, number][];
  error: string | null;
  responses: AiResponse[];
}

function parseAiCall(text: string): AiCall | null {
  try {
    const data: unknown = JSON.parse(text);
    return data !== null && typeof data === 'object' && Array.isArray((data as AiCall).responses) ? (data as AiCall) : null;
  } catch {
    return null;
  }
}

/** One AI detect entry: its fields, then each raw answer and its parsed JSON in blocks that start closed. */
function AiCallView({ text }: { text: string }) {
  const call = parseAiCall(text);
  if (!call) return <span className="min-w-0 break-words">{text}</span>;
  const sent = call.proxy ? `Proxy ${call.proxy.height} p, CRF ${call.proxy.crf}, ${call.proxy.fps} fps` : `${call.frames ?? 0} frames`;
  const fields: [string, string][] = [
    ['Model', call.model],
    ['Send mode', call.mode],
    ['Sent', sent],
    ['Chunk', `${call.chunk_start} to ${call.chunk_end} s`],
    ['Overlap', `${call.overlap} s`],
    ['Attempt', String(call.attempt)],
    ['Intervals', call.intervals.length > 0 ? call.intervals.map(([start, end]) => `${start} to ${end} s`).join(', ') : 'none'],
  ];
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
        {fields.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-text-3">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
      {call.error ? <p className="break-words text-bad">{call.error}</p> : null}
      {call.responses.map((response, index) => (
        <div key={index} className="flex min-w-0 flex-col gap-1">
          <details className="min-w-0 rounded-lg bg-surface px-2 py-1">
            <summary className="cursor-pointer text-text-2">Raw response {index + 1}</summary>
            <pre className="mt-1 whitespace-pre-wrap break-words">{response.text}</pre>
          </details>
          <details className="min-w-0 rounded-lg bg-surface px-2 py-1">
            <summary className="cursor-pointer text-text-2">Parsed JSON {index + 1}</summary>
            <pre className="mt-1 whitespace-pre-wrap break-words">{response.sections === null ? 'No readable intervals' : JSON.stringify(response.sections, null, 2)}</pre>
          </details>
        </div>
      ))}
    </div>
  );
}

