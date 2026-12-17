/** One run drawn as a track: its proposed intervals as bars, and its chunk boundaries as faint marks. */
export interface TimelineRow {
  key: number;
  label: string;
  color: string;
  /** Proposed clips as [start, end] in seconds from the start of the video. */
  intervals: number[][];
  /** Chunk boundaries in seconds, from the run's model calls. */
  chunks: number[];
}

export interface AiTestTimelineProps {
  rows: TimelineRow[];
  /** The length of the video in seconds, shared by every row so runs line up. */
  seconds: number;
  /** True when the length was not read from the video and comes from the furthest clip end. */
  estimated?: boolean;
  /** Called with a clip's start in seconds when its bar is clicked. */
  onSeek?: (at: number) => void;
}

const percent = (value: number, seconds: number) => (seconds > 0 ? `${Math.min(100, Math.max(0, (value / seconds) * 100))}%` : '0%');

/** Rows of bars on one shared time axis. Each row is one run; each bar is one proposed clip. */
export function AiTestTimeline({ rows, seconds, estimated = false, onSeek }: AiTestTimelineProps) {
  return (
    <div className="flex flex-col gap-2">
      {rows.map((row) => (
        <div key={row.key} className="grid grid-cols-[9rem_1fr] items-center gap-3">
          <span className="truncate text-caption text-text-2" title={row.label}>{row.label}</span>
          <div className="relative h-8 overflow-hidden rounded-lg bg-fill-2">
            {row.chunks.map((boundary) => (
              <div
                key={`chunk-${boundary}`}
                aria-label={`Chunk boundary at ${boundary}s`}
                className="absolute top-0 h-full w-px bg-text-3/30"
                style={{ left: percent(boundary, seconds) }}
              />
            ))}
            {row.intervals.map(([start, end]) => (
              <button
                key={`${start}-${end}`}
                type="button"
                aria-label={`${start}s–${end}s`}
                title={`${start}s–${end}s`}
                onClick={() => onSeek?.(start)}
                className="absolute top-1 h-6 overflow-hidden rounded-md px-1 text-left font-mono text-[10px] text-white"
                style={{ left: percent(start, seconds), width: percent(end - start, seconds), backgroundColor: row.color }}
              >
                {start}s–{end}s
              </button>
            ))}
          </div>
        </div>
      ))}
      {estimated ? <p className="text-caption text-text-3">The length of the video could not be read, so the axis ends at the furthest clip end.</p> : null}
    </div>
  );
}
