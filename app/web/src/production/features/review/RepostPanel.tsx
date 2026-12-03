import { Button } from '../../../shared/components/ui/Button';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';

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

/** Repost and roll back for a sent card: re-cut from the saved trims and replace the video on its queued posts. */
export function RepostPanel({ repost, running }: { repost: RepostPick; running: boolean }) {
  return (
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
  );
}
