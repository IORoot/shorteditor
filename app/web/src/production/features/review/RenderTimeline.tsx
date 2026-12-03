import { useRef, useState, type MouseEvent, type PointerEvent } from 'react';
import { stillUrl } from '../../lib/api';
import { clipRows, cutIn } from '../../lib/clips';
import { clockLabel } from '../../lib/timeline';
import { timelineSource } from '../../lib/timelineSource';
import { lanesOf, outputAt, outputFor } from '../../lib/timelineLanes';
import type { Pass, StageRun } from '../../lib/types';
import { dragEdge, moveRange, type Range } from '../../lib/trims';
import { Button } from '../../../shared/components/ui/Button';

/** How wide the strip is, as a multiple of the panel's width, at each zoom step. */
const ZOOMS = [1, 1.5, 2, 3, 4, 6, 8, 12, 16, 20];

export interface RenderTimelineProps {
  /** The pass whose clips these are: its pictures are taken from it. */
  passId: number;
  /** The pass's stages, as the batch detail returns them. */
  stages: StageRun[];
  /** The card's saved trims, read with the stages to find each clip's cut. */
  overrides: Pass['overrides'];
  /** The cuts being edited, by clip name. A clip with no entry shows its saved cut. */
  drafts: Record<string, Range[]>;
  /** Called with a clip's new cut when one of its segment edges is dragged. */
  onDraft: (name: string, parts: Range[], group?: boolean) => void;
  /** Called when a drag of an edge ends, so the drag is one undo step. */
  onDraftDone?: () => void;
  /** The card is running: its cut cannot change, so the edges cannot be dragged. */
  disabled: boolean;
  /** Called with the clip and the time of a point while it is dragged, so the preview can show it. */
  onPoint?: (name: string, seconds: number) => void;
  /** Where the output video is, in seconds of the output. */
  playhead?: number;
  /** Called with the output time to move the video to, when a video's strip is clicked. */
  onSeek?: (output: number) => void;
}

interface Drag {
  name: string;
  index: number;
  /** A point's edge, or 'move' to slide the whole segment along its clip. */
  edge: 'start' | 'end' | 'move';
  length: number;
  /** For 'move': how far into the segment the pointer went down, in seconds. */
  offset: number;
}

/** A time as a percentage of its video's length. */
const percentOf = (seconds: number, length: number): number => (length > 0 ? (seconds / length) * 100 : 0);

/**
 * Every source video of the card back to back at its true length, with its name and start and end times,
 * and a blue box over each segment the render keeps. Dragging a box's edge moves that segment's in or out point.
 * Shown only once the scan has listed the videos.
 */
export function RenderTimeline({ passId, stages, overrides, drafts, onDraft, onDraftDone, onPoint, disabled, playhead = 0, onSeek }: RenderTimelineProps) {
  const [drag, setDrag] = useState<Drag | null>(null);
  // which step of ZOOMS the strip is at
  const [zoom, setZoom] = useState(0);
  // a pointer that moved is the end of a drag, not a click to seek
  const moved = useRef(false);
  const source = timelineSource(stages);
  const rows = clipRows(stages, overrides);
  if (source.videos.length === 0) return null;

  const cutOf = (name: string): Range[] => {
    const row = rows.find((r) => r.name === name);
    return row ? cutIn(row, drafts) : [];
  };
  // the segments as the card will render them now, in the order the videos are laid out
  const pieces = source.videos.flatMap((video) => cutOf(video.name).map((part) => ({ name: video.name, start: part.start, end: part.end })));
  const { lanes, outputLength } = lanesOf(source.videos, pieces);
  const now = outputAt(lanes, playhead);
  const sourceTotal = source.videos.reduce((sum, video) => sum + video.length, 0);
  const count = source.videos.length;

  // seconds into a video for a pointer position over its strip
  const secondsAt = (strip: HTMLElement, clientX: number, length: number) => {
    const rect = strip.getBoundingClientRect();
    const fraction = rect.width > 0 ? Math.min(Math.max((clientX - rect.left) / rect.width, 0), 1) : 0;
    return fraction * length;
  };

  const down = (event: PointerEvent<HTMLDivElement>, name: string, length: number) => {
    const target = event.target as HTMLElement;
    const edge = target.dataset.edge as 'start' | 'end' | 'move' | undefined;
    if (disabled || edge === undefined) return;
    const index = Number(target.dataset.index);
    event.currentTarget.setPointerCapture?.(event.pointerId);
    moved.current = false;
    const offset = edge === 'move' ? secondsAt(event.currentTarget, event.clientX, length) - cutOf(name)[index].start : 0;
    setDrag({ name, index, edge, length, offset });
  };

  const move = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag) return;
    const seconds = secondsAt(event.currentTarget, event.clientX, drag.length);
    moved.current = true;
    const edge = drag.edge;
    if (edge === 'move') {
      const next = moveRange(cutOf(drag.name), drag.index, seconds - drag.offset, drag.length);
      onDraft(drag.name, next, true);
      onPoint?.(drag.name, next[drag.index].start);
      return;
    }
    const next = dragEdge(cutOf(drag.name), drag.index, edge, seconds, drag.length);
    onDraft(drag.name, next, true);
    onPoint?.(drag.name, next[drag.index][edge]);
  };

  const click = (event: MouseEvent<HTMLDivElement>, name: string, length: number) => {
    if (moved.current) {
      moved.current = false;
      return;
    }
    if (!onSeek) return;
    onSeek(outputFor(lanes, name, secondsAt(event.currentTarget, event.clientX, length)));
  };

  return (
    <section aria-label="Render timeline" className="flex min-w-0 flex-col gap-3 rounded-[20px] bg-surface px-5 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-body font-semibold">Final render timeline</h2>
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-small text-text-2">{`${count} video${count === 1 ? '' : 's'}  ·  ${clockLabel(sourceTotal)} of source  →  ${clockLabel(outputLength)} rendered`}</p>
          <div className="flex items-center gap-1.5">
            <Button aria-label="Zoom out timeline" disabled={zoom === 0} onClick={() => setZoom((level) => Math.max(level - 1, 0))}>−</Button>
            <Button aria-label="Zoom in timeline" disabled={zoom === ZOOMS.length - 1} onClick={() => setZoom((level) => Math.min(level + 1, ZOOMS.length - 1))}>+</Button>
            <Button aria-label="Reset timeline zoom" disabled={zoom === 0} onClick={() => setZoom(0)}>Reset</Button>
            <span aria-live="polite" className="min-w-[3ch] text-caption tabular-nums text-text-2">{`${ZOOMS[zoom]}×`}</span>
          </div>
        </div>
      </div>
      <div className="min-w-0 overflow-x-auto pb-1">
      <div style={{ width: `${ZOOMS[zoom] * 100}%` }} className="flex items-start">
        {source.videos.map((video, index) => (
          <div
            key={`${index}-${video.name}`}
            style={{ width: `${percentOf(video.length, sourceTotal)}%` }}
            className={`flex min-w-0 flex-col gap-1.5 ${index > 0 ? 'border-l-2 border-surface' : ''}`}
          >
            <span title={video.name} className="truncate px-1 text-caption font-semibold text-text">{video.name}</span>
            <div
              role="group"
              aria-label={`Timeline of ${video.name}`}
              onPointerDown={(event) => down(event, video.name, video.length)}
              onPointerMove={move}
              onPointerUp={() => { setDrag(null); onDraftDone?.(); }}
              onPointerCancel={() => { setDrag(null); onDraftDone?.(); }}
              onClick={(event) => click(event, video.name, video.length)}
              className="relative block h-16 w-full touch-none select-none overflow-hidden rounded-lg bg-fill-2"
            >
              {cutOf(video.name).map((part, at) => (
                <div
                  key={at}
                  role="img"
                  data-edge={disabled ? undefined : 'move'}
                  data-index={at}
                  aria-label={`Action clip ${clockLabel(part.start)}–${clockLabel(part.end)}`}
                  title={`${clockLabel(part.start)}–${clockLabel(part.end)}`}
                  style={{ left: `${percentOf(part.start, video.length)}%`, width: `${percentOf(part.end - part.start, video.length)}%`, minWidth: 4 }}
                  className={`absolute bottom-0 top-0 overflow-hidden rounded-md border-2 border-accent bg-accent-soft ${disabled ? '' : 'cursor-move'}`}
                >
                  <img src={stillUrl(passId, video.name, part.start)} alt="" loading="lazy" draggable={false} className="pointer-events-none h-full w-full object-cover" />
                  {disabled ? null : (
                    <>
                      <span data-edge="start" data-index={at} title="Drag to move the in point" style={{ cursor: 'ew-resize' }} className="absolute bottom-0 left-0 top-0 w-2.5 bg-accent hover:bg-text" />
                      <span data-edge="end" data-index={at} title="Drag to move the out point" style={{ cursor: 'ew-resize' }} className="absolute bottom-0 right-0 top-0 w-2.5 bg-accent hover:bg-text" />
                    </>
                  )}
                </div>
              ))}
              {now && now.name === video.name ? (
                <span aria-label="Playhead" style={{ left: `${percentOf(now.time, video.length)}%` }} className="pointer-events-none absolute bottom-0 top-0 w-0.5 bg-text" />
              ) : null}
            </div>
            <div className="flex justify-between px-0.5 text-caption text-text-3">
              <span>{clockLabel(0)}</span>
              <span>{clockLabel(video.length)}</span>
            </div>
          </div>
        ))}
      </div>
      </div>
      <div className="flex flex-wrap items-center gap-4 text-caption text-text-2">
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className="size-3.5 rounded border-2 border-accent bg-accent-soft" />
          Action clip in render
        </span>
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className="size-3.5 rounded bg-fill-2" />
          Not used
        </span>
        <span>{disabled ? 'The cuts are locked while the card runs.' : 'Drag the edge of a blue box to move its in or out point. Click a video to move the output.'}</span>
      </div>
    </section>
  );
}
