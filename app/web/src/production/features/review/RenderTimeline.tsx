import type { MouseEvent } from 'react';
import { clockLabel } from '../../lib/timeline';
import { timelineSource } from '../../lib/timelineSource';
import { lanesOf, outputAt, outputFor } from '../../lib/timelineLanes';
import type { StageRun } from '../../lib/types';

export interface RenderTimelineProps {
  /** The pass whose clips these are. */
  passId: number;
  /** The pass's stages, as the batch detail returns them. */
  stages: StageRun[];
  /** Where the output video is, in seconds of the output. */
  playhead?: number;
  /** Called with the output time to move the video to, when a clip row is clicked. */
  onSeek?: (output: number) => void;
}

/** One row per clip, each as long as the clip, with its segments drawn at their place in it. The playhead follows the output video. */
export function RenderTimeline({ passId: _passId, stages, playhead = 0, onSeek }: RenderTimelineProps) {
  const source = timelineSource(stages);
  if (source.videos.length === 0) return null;
  const { lanes, outputLength } = lanesOf(source.videos, source.pieces);
  const now = outputAt(lanes, playhead);

  return (
    <section aria-label="Render timeline" className="flex min-w-0 flex-col gap-3 rounded-[20px] bg-surface px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-body font-semibold">Final render timeline</h2>
        <p className="text-small text-text-2">{`${lanes.length} clip${lanes.length === 1 ? '' : 's'}  ·  ${clockLabel(outputLength)} rendered`}</p>
      </div>
      {lanes.map((lane) => {
        const percent = (seconds: number) => (lane.length > 0 ? (seconds / lane.length) * 100 : 0);
        const seek = (event: MouseEvent<HTMLButtonElement>) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const fraction = rect.width > 0 ? Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1) : 0;
          onSeek?.(outputFor(lanes, lane.name, fraction * lane.length));
        };
        return (
          <div key={lane.name} role="group" aria-label={`Timeline of ${lane.name}`} className="flex min-w-0 flex-col gap-1.5">
            <span title={lane.name} className="truncate px-1 text-caption font-semibold text-text">{lane.name}</span>
            <button type="button" aria-label={`Seek in ${lane.name}`} onClick={seek} className="relative block h-12 w-full overflow-hidden rounded-lg bg-fill-2 text-left">
              {lane.segments.map((segment) => (
                <span
                  key={`${segment.start}-${segment.end}`}
                  role="img"
                  aria-label={`Action clip ${clockLabel(segment.start)}–${clockLabel(segment.end)}`}
                  title={`${clockLabel(segment.start)}–${clockLabel(segment.end)}`}
                  style={{ left: `${percent(segment.start)}%`, width: `${percent(segment.end - segment.start)}%`, minWidth: 4 }}
                  className="absolute bottom-0 top-0 rounded-md border-2 border-accent bg-accent-soft"
                />
              ))}
              {now && now.name === lane.name ? (
                <span aria-label="Playhead" style={{ left: `${percent(now.time)}%` }} className="absolute bottom-0 top-0 w-0.5 bg-text" />
              ) : null}
            </button>
          </div>
        );
      })}
    </section>
  );
}
