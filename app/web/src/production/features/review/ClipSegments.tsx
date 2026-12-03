import { clipRows } from '../../lib/clips';
import { formatTime } from '../../lib/trims';
import type { Pass, StageRun } from '../../lib/types';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';

export interface ClipSegmentsProps {
  stages: StageRun[];
  overrides: Pass['overrides'];
}

/** Every clip of the card with its segments, in m:ss.s. A clip shows the card's own cut when it has one, otherwise the AI's. Read only. */
export function ClipSegments({ stages, overrides }: ClipSegmentsProps) {
  const rows = clipRows(stages, overrides);
  return (
    <section aria-label="Clips and segments" className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-surface px-6 py-4">
      <h2 className={LABEL}>Clips and segments</h2>
      {rows.length === 0 ? <p className="text-small text-text-3">No clips have been scanned yet.</p> : null}
      {rows.map((row) => {
        const own = row.trims.length > 0;
        const parts = own ? row.trims : row.parts;
        return (
          <div key={row.name} className="flex min-w-0 flex-col gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2.5">
              <h3 className="min-w-0 truncate text-small font-semibold">{row.name}</h3>
              <span className="text-caption text-text-3">{own ? 'Your cut' : 'AI cut'}</span>
            </div>
            {parts.length === 0 ? (
              <p className="text-small text-text-3">{row.found === 'waiting' ? 'Waiting for the AI to find segments' : 'No segments'}</p>
            ) : (
              <ul className="flex flex-col gap-1.5">
                {parts.map((part, index) => (
                  <li key={index} className="flex flex-wrap items-center gap-x-5 gap-y-1 text-small tabular-nums">
                    <span className="w-20 text-text-2">Segment {index + 1}</span>
                    <span><span className="mr-1.5 text-caption text-text-3">In</span>{formatTime(part.start)}</span>
                    <span><span className="mr-1.5 text-caption text-text-3">Out</span>{formatTime(part.end)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );
}
