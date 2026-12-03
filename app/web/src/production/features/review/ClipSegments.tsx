import { useState, type Dispatch, type SetStateAction } from 'react';
import { Sparkles } from 'lucide-react';
import { Button } from '../../../shared/components/ui/Button';
import type { ProductionApi } from '../../lib/api';
import { clipRows, cutIn, savedCut, type ClipRow } from '../../lib/clips';
import type { Pass, StageRun } from '../../lib/types';
import { formatTime, gapRange, nudgeEdge, parseTime, removeRange, sameRanges, sortRanges, typeEdge, type Range } from '../../lib/trims';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';
// how long a segment added by hand is, in seconds, before the user moves its points
const NEW_SEGMENT = 5;

export interface ClipSegmentsProps {
  api: Pick<ProductionApi, 'saveTrims' | 'resetTrims'>;
  passId: number;
  stages: StageRun[];
  overrides: Pass['overrides'];
  /** The cuts being edited, by clip name. Shared with the timeline, which drags the same edges. */
  drafts: Record<string, Range[]>;
  setDrafts: Dispatch<SetStateAction<Record<string, Range[]>>>;
  /** The card is running: its cuts cannot change until it stops. */
  running: boolean;
  /** Called after a save, so the card's data is read again. */
  onSaved: () => void;
  /** Re-renders this card from its saved cuts. When not given, the button is not shown. */
  onRender?: () => void;
  /** The pipeline has an Apply my trims stage, so the cuts can change the output. When false, the cuts are shown but cannot be edited. */
  editable: boolean;
  /** Called with the clip and the time of a point when it is nudged or typed, so the preview can show it. */
  onPoint?: (clip: string, seconds: number) => void;
}

interface PointProps {
  clip: string;
  number: number;
  edge: 'start' | 'end';
  text: string;
  error: string | null;
  locked: boolean;
  onNudge: (direction: 1 | -1) => void;
  onType: (text: string) => void;
  onCommit: () => void;
}

/** One in or out point: a typed m:ss.s field with minus and plus buttons that move it a tenth of a second. */
function Point({ clip, number, edge, text, error, locked, onNudge, onType, onCommit }: PointProps) {
  const kind = edge === 'start' ? 'In' : 'Out';
  const where = `${clip} segment ${number}`;
  return (
    <span className="flex flex-col gap-1">
      <span className="flex items-center gap-1.5">
        <span className="mr-1 text-caption text-text-3">{kind}</span>
        <button type="button" aria-label={`Minus 0.1 second, ${kind.toLowerCase()} point, ${where}`} disabled={locked} onClick={() => onNudge(-1)} className="size-7 rounded-full bg-fill-2 text-small font-semibold text-text-2 hover:bg-fill-3 disabled:opacity-50">-</button>
        <input
          aria-label={`${kind} point, ${where}`}
          value={text}
          disabled={locked}
          onChange={(event) => onType(event.target.value)}
          onBlur={onCommit}
          onKeyDown={(event) => { if (event.key === 'Enter') onCommit(); }}
          className="w-20 rounded-[8px] border-0 bg-fill-2 px-2 py-1 text-center text-small tabular-nums text-base-content disabled:opacity-50"
        />
        <button type="button" aria-label={`Plus 0.1 second, ${kind.toLowerCase()} point, ${where}`} disabled={locked} onClick={() => onNudge(1)} className="size-7 rounded-full bg-fill-2 text-small font-semibold text-text-2 hover:bg-fill-3 disabled:opacity-50">+</button>
      </span>
      {error ? <span role="alert" className="text-caption text-bad">{error}</span> : null}
    </span>
  );
}

/**
 * Every clip of the card with its segments, in m:ss.s. A clip shows the card's own cut when it has one, otherwise the AI's.
 * Points are typed or nudged into a draft; Save stores only the clips that changed, without re-rendering.
 */
export function ClipSegments({ api, passId, stages, overrides, drafts, setDrafts, running, onSaved, onRender, onPoint, editable }: ClipSegmentsProps) {
  const rows = clipRows(stages, overrides);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const locked = running || busy || !editable;

  const partsOf = (row: ClipRow): Range[] => cutIn(row, drafts);
  const changed = rows.filter((row) => !sameRanges(partsOf(row), savedCut(row)));
  const keyOf = (clip: string, index: number, edge: 'start' | 'end') => `${clip}|${index}|${edge}`;

  // the point's text and error are dropped once the point itself changes
  const forget = (key: string) => {
    setTyped((current) => { const next = { ...current }; delete next[key]; return next; });
    setErrors((current) => { const next = { ...current }; delete next[key]; return next; });
  };

  const setPart = (row: ClipRow, next: Range[]) => setDrafts((current) => ({ ...current, [row.name]: next }));

  const nudge = (row: ClipRow, index: number, edge: 'start' | 'end', direction: 1 | -1) => {
    forget(keyOf(row.name, index, edge));
    const next = nudgeEdge(partsOf(row), index, edge, direction, row.length);
    setPart(row, next);
    onPoint?.(row.name, next[index][edge]);
  };

  const commit = (row: ClipRow, index: number, edge: 'start' | 'end') => {
    const key = keyOf(row.name, index, edge);
    const text = typed[key];
    if (text === undefined) return;
    const parsed = parseTime(text);
    const result = parsed.ok ? typeEdge(partsOf(row), index, edge, parsed.seconds, row.length) : parsed;
    if (!result.ok) {
      setErrors((current) => ({ ...current, [key]: result.reason }));
      return;
    }
    forget(key);
    setPart(row, result.ranges);
    onPoint?.(row.name, result.ranges[index][edge]);
  };

  // a clip's cut is the card's own when it has saved trims for the clip
  const resetClip = async (row: ClipRow) => {
    setBusy(true);
    setSaveError(null);
    try {
      if (row.trims.length > 0) await api.resetTrims(passId, row.name);
      setDrafts((current) => { const next = { ...current }; delete next[row.name]; return next; });
      onSaved();
    } catch (failure) {
      setSaveError(failure instanceof Error ? failure.message : 'The cut could not be reset.');
    } finally {
      setBusy(false);
    }
  };

  // a segment goes back to the AI segment that starts nearest to it; a segment the AI did not find is removed
  const resetSegment = (row: ClipRow, index: number) => {
    const parts = partsOf(row);
    const current = parts[index];
    const ai = row.parts.reduce<Range | null>((nearest, part) => (nearest === null || Math.abs(part.start - current.start) < Math.abs(nearest.start - current.start) ? part : nearest), null);
    const next = ai === null ? parts.filter((_, position) => position !== index) : parts.map((part, position) => (position === index ? ai : part));
    const overlaps = ai !== null && parts.some((part, position) => position !== index && ai.start < part.end && ai.end > part.start);
    if (overlaps) {
      setSaveError(`The AI cut for ${row.name} overlaps another segment. Reset the whole clip instead.`);
      return;
    }
    setSaveError(null);
    forget(keyOf(row.name, index, 'start'));
    forget(keyOf(row.name, index, 'end'));
    setPart(row, sortRanges(next));
  };

  // a new segment goes into the largest stretch of the clip that no segment covers, and its in point is shown in the preview
  const addSegment = (row: ClipRow) => {
    const next = gapRange(partsOf(row), row.length, NEW_SEGMENT);
    if (next === null) {
      setSaveError(`There is no room in ${row.name} for another segment.`);
      return;
    }
    setSaveError(null);
    setTyped({});
    setErrors({});
    setPart(row, next);
    const added = next.find((part) => !partsOf(row).some((old) => old.start === part.start && old.end === part.end));
    if (added) onPoint?.(row.name, added.start);
  };

  // a clip keeps at least one segment: remove the last one by resetting the clip instead
  const removeSegment = (row: ClipRow, index: number) => {
    if (partsOf(row).length <= 1) {
      setSaveError(`${row.name} needs at least one segment. Reset the clip instead.`);
      return;
    }
    setSaveError(null);
    setTyped({});
    setErrors({});
    setPart(row, removeRange(partsOf(row), index));
  };

  // returns whether the save went through; a failed save leaves the draft in place
  const save = async (): Promise<boolean> => {
    setBusy(true);
    setSaveError(null);
    try {
      for (const row of changed) {
        const parts = partsOf(row);
        // a cut the same as the AI's is not a trim of the card's own, so it is reset rather than saved
        if (sameRanges(parts, row.parts)) await api.resetTrims(passId, row.name);
        else await api.saveTrims(passId, row.name, parts);
      }
      setDrafts({});
      setTyped({});
      setErrors({});
      onSaved();
      return true;
    } catch (failure) {
      setSaveError(failure instanceof Error ? failure.message : 'The cuts could not be saved.');
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Clips and segments" className="flex w-full min-w-0 flex-col gap-4 rounded-[20px] bg-surface px-6 py-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className={LABEL}>Clips and segments</h2>
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={locked || changed.length === 0} onClick={() => void save()}>Save</Button>
          {onRender ? <Button disabled={locked} onClick={() => void save().then((ok) => { if (ok) onRender(); })}>Save and re-render this card</Button> : null}
        </div>
      </div>
      {!editable ? <p className="text-small text-text-3">This pipeline has no Apply my trims stage, so these cuts cannot change the output. Turn that stage on in the pipeline to edit them.</p> : null}
      {editable && running ? <p className="text-small text-text-3">The cuts can change when the card stops.</p> : null}
      {saveError ? <p role="alert" className="text-caption text-bad">{saveError}</p> : null}
      {rows.length === 0 ? <p className="text-small text-text-3">No clips have been scanned yet.</p> : null}
      {rows.map((row) => {
        const own = row.trims.length > 0;
        const parts = partsOf(row);
        return (
          <div key={row.name} className="flex min-w-0 flex-col gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2.5 rounded-xl bg-fill-2 px-3 py-2">
              <h3 className="min-w-0 truncate text-small font-semibold">{row.name}</h3>
              {own ? (
                <span className="rounded-full bg-fill-3 px-2.5 py-0.5 text-caption font-semibold text-text-2">Your cut</span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-accent-soft px-2.5 py-0.5 text-caption font-semibold text-primary"><Sparkles size={12} aria-hidden="true" />AI cut</span>
              )}
              <span className="ml-auto text-caption font-semibold tabular-nums text-text-2" title="Full length of the clip">{formatTime(row.length)}</span>
              <Button variant="ghost" disabled={locked} aria-label={`Add segment to ${row.name}`} onClick={() => addSegment(row)}>Add segment</Button>
              {own ? <Button variant="ghost" disabled={locked} aria-label={`Reset clip ${row.name}`} onClick={() => void resetClip(row)}>Reset</Button> : null}
            </div>
            {parts.length === 0 ? (
              <p className="text-small text-text-3">{row.found === 'waiting' ? 'Waiting for the AI to find segments' : 'No segments'}</p>
            ) : (
              <ul className="flex w-full flex-col gap-2">
                {parts.map((part, index) => {
                  const startKey = keyOf(row.name, index, 'start');
                  const endKey = keyOf(row.name, index, 'end');
                  return (
                    <li key={index} className={`grid w-full grid-cols-[8rem_minmax(0,1fr)_minmax(0,1fr)_auto_auto] items-start gap-x-5 gap-y-2 py-2.5 text-small ${index > 0 ? 'border-t border-fill-3' : ''}`}>
                      <span className="flex items-center gap-2 pt-1 text-text-2">
                        Segment {index + 1}
                        <span className="text-caption text-text-3">{row.parts.some((ai) => sameRanges([ai], [part])) ? 'AI' : 'Yours'}</span>
                      </span>
                      <Point clip={row.name} number={index + 1} edge="start" text={typed[startKey] ?? formatTime(part.start)} error={errors[startKey] ?? null} locked={locked}
                        onNudge={(direction) => nudge(row, index, 'start', direction)} onType={(text) => setTyped((current) => ({ ...current, [startKey]: text }))} onCommit={() => commit(row, index, 'start')} />
                      <Point clip={row.name} number={index + 1} edge="end" text={typed[endKey] ?? formatTime(part.end)} error={errors[endKey] ?? null} locked={locked}
                        onNudge={(direction) => nudge(row, index, 'end', direction)} onType={(text) => setTyped((current) => ({ ...current, [endKey]: text }))} onCommit={() => commit(row, index, 'end')} />
                      <Button variant="ghost" disabled={locked} aria-label={`Reset segment ${index + 1}, ${row.name}`} onClick={() => resetSegment(row, index)}>Reset</Button>
                      <Button variant="ghost" disabled={locked || parts.length <= 1} aria-label={`Remove segment ${index + 1}, ${row.name}`} onClick={() => removeSegment(row, index)}>Remove</Button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );
}
