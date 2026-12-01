import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react';
import { Button } from '../../../shared/components/ui/Button';
import type { ProductionApi } from '../../lib/api';
import type { ClipRow } from '../../lib/clips';
import { snapToFrame, stepFrame } from '../../lib/frames';
import { addRange, dragEdge, removeRange, sameRanges, seconds, type Range } from '../../lib/trims';
import { TrimTimeline } from './TrimTimeline';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';
type Basis = 'ai' | 'mine' | 'whole';

/** The card's source video: the videos its folder offers, the one it uses now, and the one picked here (null: not changed). */
export interface SourcePick {
  current: string;
  options: string[];
  picked: string | null;
  onPick: (name: string) => void;
}

/** On a sent card: whether the saved trims or the source changed since the last run, and what Repost does. */
export interface RepostPick {
  changed: boolean;
  onRepost: () => void;
  onRollBack?: () => void;
  source?: SourcePick;
}

export interface ClipEditorOptions {
  api: Pick<ProductionApi, 'saveTrims' | 'resetTrims'>;
  passId: number;
  /** The clip open in the editor, or null when none is open. */
  row: ClipRow | null;
  /** The card is running: its trims cannot change until it stops. */
  running: boolean;
  /** Called after a save or reset, so the card's data is read again. */
  onSaved: () => void;
  /** Move the video to this time, in seconds, when `key` changes. */
  seek?: { at: number; key: number } | null;
}

/** Everything the open clip's player and settings share: its parts, its selection, and saving or resetting them. */
export interface ClipEditorState {
  video: RefObject<HTMLVideoElement | null>;
  basis: Basis;
  draft: Range[];
  selected: number | null;
  setSelected: (index: number | null) => void;
  pending: number | null;
  error: string | null;
  setError: (message: string | null) => void;
  locked: boolean;
  unchanged: boolean;
  choose: (next: Basis) => void;
  scrub: (at: number) => void;
  setDraft: (next: Range[]) => void;
  setEdge: (index: number, edge: 'start' | 'end', value: number) => void;
  removePart: (index: number) => void;
  stepFrames: (event: KeyboardEvent<HTMLDivElement>) => void;
  markStart: () => void;
  markEnd: () => void;
  save: () => Promise<void>;
  reset: () => Promise<void>;
}

const basisParts = (row: ClipRow, basis: Basis): Range[] => (basis === 'ai' ? row.parts : basis === 'mine' ? row.trims : [{ start: 0, end: row.length }]);

// Stands in for no open clip, so the hook always has a row; nothing is drawn from it while no clip is open.
const NO_CLIP: ClipRow = { name: '', length: 0, fps: null, parts: [], trims: [], stillAt: 0, found: 'none' };

/** The state of the open clip's editor. It is held by the page, so the player and the settings can sit in different places. */
export function useClipEditor({ api, passId, row, running, onSaved, seek }: ClipEditorOptions): ClipEditorState {
  const r = row ?? NO_CLIP;
  const [basis, setBasis] = useState<Basis>(r.trims.length > 0 ? 'mine' : 'ai');
  const [draft, setDraft] = useState<Range[]>(() => basisParts(r, basis));
  const [selected, setSelected] = useState<number | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const video = useRef<HTMLVideoElement>(null);

  // another clip was opened, or this one was closed: start the editor from its own parts
  useEffect(() => {
    setBasis(r.trims.length > 0 ? 'mine' : 'ai');
    setDraft(basisParts(r, r.trims.length > 0 ? 'mine' : 'ai'));
    setSelected(null);
    setPending(null);
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [r.name]);

  const choose = (next: Basis) => {
    setBasis(next);
    setDraft(basisParts(r, next));
    setSelected(null);
    setError(null);
  };

  // a segment was clicked: start the video at that segment (once the video knows its length)
  useEffect(() => {
    const el = video.current;
    if (!seek || !el) return;
    const go = () => {
      el.currentTime = seek.at;
    };
    if (el.readyState >= 1) go();
    else el.addEventListener('loadedmetadata', go, { once: true });
    return () => el.removeEventListener('loadedmetadata', go);
  }, [seek?.key, r.name]); // eslint-disable-line react-hooks/exhaustive-deps

  const scrub = (at: number) => {
    if (video.current) video.current.currentTime = at;
  };

  const playhead = () => snapToFrame(video.current?.currentTime ?? 0, r.fps, r.length);

  const stepFrames = (event: KeyboardEvent<HTMLDivElement>) => {
    if (r.fps === null || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return;
    const el = video.current;
    if (!el) return;
    event.preventDefault();
    el.currentTime = stepFrame(el.currentTime, event.key === 'ArrowRight' ? 1 : -1, r.fps, r.length);
  };

  const markStart = () => {
    setPending(playhead());
    setError(null);
  };

  const markEnd = () => {
    if (pending === null) return;
    const next = addRange(draft, pending, playhead(), r.length);
    if (next) {
      setDraft(next);
      setPending(null);
    } else {
      setError('That part is too short, or it overlaps another part. Move the video and try again.');
    }
  };

  const save = async () => {
    setError(null);
    if (draft.length === 0) {
      setError('Keep at least one part, or use Reset to AI.');
      return;
    }
    setBusy(true);
    try {
      // a list the same as the AI's parts is not a trim of your own, so it is dropped
      if (sameRanges(draft, r.parts)) await api.resetTrims(passId, r.name);
      else await api.saveTrims(passId, r.name, draft);
      setBasis(sameRanges(draft, r.parts) ? 'ai' : 'mine');
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The trims could not be saved.');
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    setError(null);
    setBusy(true);
    try {
      await api.resetTrims(passId, r.name);
      setBasis('ai');
      setDraft(r.parts);
      setSelected(null);
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The trims could not be reset.');
    } finally {
      setBusy(false);
    }
  };

  const setEdge = (index: number, edge: 'start' | 'end', value: number) => {
    if (Number.isFinite(value)) setDraft(dragEdge(draft, index, edge, value, r.length));
  };

  const removePart = (index: number) => {
    setDraft(removeRange(draft, index));
    setSelected(null);
  };

  const locked = running || busy;
  // nothing to save when the parts are the ones already saved (or the AI's, when none are saved)
  const unchanged = sameRanges(draft, r.trims.length > 0 ? r.trims : r.parts);

  return {
    video, basis, draft, selected, setSelected, pending, error, setError, locked, unchanged,
    choose, scrub, setDraft, setEdge, removePart, stepFrames, markStart, markEnd, save, reset,
  };
}

/** The open clip's video, its timeline and its notes: the top panel while a clip is open. */
export function ClipPlayer({ api, passId, row, editor }: { api: Pick<ProductionApi, 'clipUrl'>; passId: number; row: ClipRow; editor: ClipEditorState }): ReactNode {
  return (
    <div role="region" aria-label="Clip player" onKeyDown={editor.stepFrames} className="flex min-w-0 flex-col gap-4">
      <div className="flex min-w-0 flex-col gap-1">
        <h2 title={row.name} className="truncate text-body font-semibold">{row.name}</h2>
        <p className="text-caption text-text-2">{seconds(row.length)} long · {editor.draft.length} {editor.draft.length === 1 ? 'part' : 'parts'} in the render</p>
      </div>

      <video ref={editor.video} controls preload="metadata" src={api.clipUrl(passId, row.name)} className="h-[min(70vh,640px)] w-full rounded-xl bg-black" />

      <TrimTimeline
        length={row.length}
        fps={row.fps}
        aiParts={row.parts}
        draft={editor.draft}
        selected={editor.selected}
        disabled={editor.locked}
        onChange={editor.setDraft}
        onSelect={editor.setSelected}
        onRefused={editor.setError}
        onScrub={editor.scrub}
      />
      {row.fps === null ? <p className="text-caption text-warn">The frame rate is not known for this clip, so the handles do not snap to frames and the arrow keys do not step frames.</p> : null}
      <p className="text-caption text-text-3">Drag across empty space to add a part. Drag a blue box's ends to move them. Select a part and press Delete to remove it. Dashed outlines are the AI's parts.</p>
    </div>
  );
}

/** The open clip's settings: its parts, saving or resetting them, and on a sent card the repost. The right column while a clip is open. */
export function ClipSettings({ row, running, editor, onClose, repost }: { row: ClipRow; running: boolean; editor: ClipEditorState; onClose: () => void; repost?: RepostPick }): ReactNode {
  const { basis, draft, pending, error, locked, unchanged } = editor;
  return (
    <div role="region" aria-label="Clip settings" className="flex min-w-0 flex-col gap-4 border-t border-fill-2 pt-4">
      <div className="flex justify-end">
        <Button onClick={onClose}>Back to output</Button>
      </div>

      <div role="group" aria-label="Parts shown" className="flex flex-wrap gap-1.5">
        {([['ai', 'AI parts'], ['mine', 'My trims'], ['whole', 'Whole clip']] as [Basis, string][]).map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={basis === value}
            disabled={locked}
            onClick={() => editor.choose(value)}
            className={`rounded-full px-3 py-1 text-caption font-semibold ${basis === value ? 'bg-primary text-on-accent' : 'bg-fill-2 text-text-2 hover:bg-fill-3'} disabled:opacity-50`}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap gap-2">
        <Button disabled={locked} onClick={editor.markStart}>Start at playhead</Button>
        <Button disabled={locked || pending === null} onClick={editor.markEnd}>End at playhead</Button>
        {pending !== null ? <span className="self-center text-caption text-text-2">Starts at {seconds(pending)}</span> : null}
      </div>

      <div className="flex flex-col gap-2">
        <h3 className={LABEL}>Parts</h3>
        {draft.length === 0 ? <p className="text-small text-text-3">No parts. Add one, or use Reset to AI.</p> : null}
        <ol aria-label="Parts list" className="flex flex-col gap-1.5">
          {draft.map((part, index) => (
            <li key={index} className="grid grid-cols-[auto_1fr_1fr_auto_auto] items-center gap-2 rounded-xl bg-fill-2 px-3 py-2 text-caption">
              <span className="font-semibold">{index + 1}</span>
              <label className="flex items-center gap-1.5">
                <span className="text-text-3">From</span>
                <input
                  type="number"
                  step={0.1}
                  min={0}
                  max={row.length}
                  disabled={locked}
                  aria-label={`Start of part ${index + 1}`}
                  value={Number(part.start.toFixed(2))}
                  onChange={(event) => editor.setEdge(index, 'start', Number(event.target.value))}
                  className="w-20 rounded-md bg-surface px-2 py-1 tabular-nums"
                />
              </label>
              <label className="flex items-center gap-1.5">
                <span className="text-text-3">to</span>
                <input
                  type="number"
                  step={0.1}
                  min={0}
                  max={row.length}
                  disabled={locked}
                  aria-label={`End of part ${index + 1}`}
                  value={Number(part.end.toFixed(2))}
                  onChange={(event) => editor.setEdge(index, 'end', Number(event.target.value))}
                  className="w-20 rounded-md bg-surface px-2 py-1 tabular-nums"
                />
              </label>
              <span className="tabular-nums text-text-2">{seconds(part.end - part.start)}</span>
              <button
                type="button"
                disabled={locked}
                aria-label={`Delete part ${index + 1}`}
                onClick={() => editor.removePart(index)}
                className="rounded-full px-2 py-0.5 text-text-2 hover:bg-surface disabled:opacity-50"
              >
                Delete
              </button>
            </li>
          ))}
        </ol>
      </div>

      {running ? <p role="status" className="text-small text-text-2">The card is running. Its trims can change when it stops.</p> : null}
      {error ? <p role="alert" className="break-words rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}

      <div className="flex flex-wrap gap-2.5 pt-1">
        <Button variant="primary" disabled={locked || unchanged} onClick={editor.save}>
          Save trims
        </Button>
        <Button disabled={locked || row.trims.length === 0} onClick={editor.reset}>Reset to AI</Button>
      </div>

      {repost ? (
        <div className="flex flex-col gap-2 border-t border-fill-2 pt-4">
          {repost.source ? (
            <label className="flex flex-col gap-1.5 text-caption text-text-2">
              <span className={LABEL}>Source video</span>
              <select
                aria-label="Source video"
                disabled={running}
                value={repost.source.picked ?? repost.source.current}
                onChange={(event) => repost.source?.onPick(event.target.value)}
                className="rounded-md bg-surface px-2 py-1.5 text-small text-text-1"
              >
                <option value="">Every video in the folder</option>
                {repost.source.options.map((name) => <option key={name} value={name}>{name}</option>)}
              </select>
            </label>
          ) : null}
          <p className="text-caption text-text-2">Repost re-cuts this card from its saved trims and replaces the video on its queued posts. Posts already out are not changed.</p>
          <Button variant="primary" disabled={running || !repost.changed} onClick={repost.onRepost}>Repost</Button>
          {repost.onRollBack ? <Button disabled={running} onClick={repost.onRollBack}>Roll back to the previous cut</Button> : null}
        </div>
      ) : null}
    </div>
  );
}
