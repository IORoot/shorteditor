import { useState } from 'react';
import { stillUrl } from '../../lib/api';
import { clipRows, type ClipRow } from '../../lib/clips';
import { span } from '../../lib/passDetail';
import type { StageRun, Pass } from '../../lib/types';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';
type View = 'clips' | 'segments';
const VIEWS: { value: View; label: string }[] = [
  { value: 'clips', label: 'Clips' },
  { value: 'segments', label: 'Segments' },
];

export interface ClipLibraryProps {
  passId: number;
  stages: StageRun[];
  overrides: Pass['overrides'];
  /** The clip open in the editor, by file name. */
  selected: string | null;
  /** `at` is where the video should start: the start of the segment clicked. */
  onSelect: (name: string, at?: number) => void;
}

function tagOf(row: ClipRow): string {
  if (row.found === 'waiting') return 'Waiting';
  if (row.found === 'none') return 'No action';
  return `${row.parts.length} ${row.parts.length === 1 ? 'segment' : 'segments'}`;
}

/** Image tiles of the card's clips, filtered, each opening its clip in the editor. */
export function ClipLibrary({ passId, stages, overrides, selected, onSelect }: ClipLibraryProps) {
  const [view, setView] = useState<View>('clips');
  const rows = clipRows(stages, overrides);
  const segments = rows.flatMap((row) => row.parts.map((part, index) => ({ row, part, index })));
  const count = view === 'clips' ? rows.length : segments.length;

  return (
    <section aria-label="Clips" className="flex min-w-0 flex-col gap-3.5 rounded-[20px] bg-surface px-6 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={LABEL}>{view === 'clips' ? 'Clips' : 'Segments'} {count > 0 ? count : ''}</h2>
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1.5">
          {VIEWS.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={view === item.value}
              onClick={() => setView(item.value)}
              className={`rounded-full px-3 py-1 text-caption font-semibold ${view === item.value ? 'bg-primary text-on-accent' : 'bg-fill-2 text-text-2 hover:bg-fill-3'}`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
      {rows.length === 0 ? <p className="text-small text-text-3">No clips have been scanned yet.</p> : null}
      {rows.length > 0 && count === 0 ? <p className="text-small text-text-3">No segments have been found yet.</p> : null}
      <ul className="grid max-h-[560px] grid-cols-2 gap-3 overflow-auto md:grid-cols-3 2xl:grid-cols-4">
        {view === 'clips'
          ? rows.map((row) => (
              <li key={row.name} className="min-w-0">
                <Tile
                  passId={passId}
                  name={row.name}
                  stillAt={row.stillAt}
                  tag={tagOf(row)}
                  tagged={row.found === 'found'}
                  length={row.length}
                  edited={row.trims.length > 0}
                  open={selected === row.name}
                  onClick={() => onSelect(row.name)}
                />
              </li>
            ))
          : segments.map(({ row, part, index }) => (
              <li key={`${row.name}-${index}`} className="min-w-0">
                <Tile
                  passId={passId}
                  name={row.name}
                  stillAt={part.start}
                  tag={`Segment ${index + 1}`}
                  tagged
                  length={part.end - part.start}
                  edited={false}
                  open={selected === row.name}
                  onClick={() => onSelect(row.name, part.start)}
                />
              </li>
            ))}
      </ul>
    </section>
  );
}

interface TileProps {
  passId: number;
  name: string;
  stillAt: number;
  tag: string;
  tagged: boolean;
  length: number;
  edited: boolean;
  open: boolean;
  onClick: () => void;
}

function Tile({ passId, name, stillAt, tag, tagged, length, edited, open, onClick }: TileProps) {
  return (
    <button type="button" aria-pressed={open} onClick={onClick} className={`flex w-full min-w-0 flex-col gap-2 rounded-[12px] p-1 text-left ${open ? 'ring-2 ring-accent' : ''}`}>
      <ClipImage src={stillUrl(passId, name, stillAt)} />
      <span className="flex min-w-0 items-center justify-between gap-2">
        <span className={`rounded-full px-2 py-0.5 text-caption font-semibold ${tagged ? 'bg-accent-soft text-primary' : 'bg-fill-2 text-text-2'}`}>{tag}</span>
        <span className="text-caption font-semibold tabular-nums text-text-2">{span(length * 1000)}</span>
      </span>
      <span title={name} className="truncate text-caption text-text-2">
        {name}
        {edited ? <span className="ml-2 font-semibold text-primary">Edited</span> : null}
      </span>
    </button>
  );
}

/** The picture of a clip; a grey box stays in its place when no picture can be made. */
function ClipImage({ src }: { src: string }) {
  const [missing, setMissing] = useState(false);
  return (
    <span className="relative block h-[120px] overflow-hidden rounded-[10px] bg-fill-2">
      {missing ? null : <img src={src} alt="" loading="lazy" onError={() => setMissing(true)} className="h-full w-full object-cover" />}
    </span>
  );
}
