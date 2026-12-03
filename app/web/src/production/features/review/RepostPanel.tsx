import { Button } from '../../../shared/components/ui/Button';

/** On a sent card: whether the saved trims or the source changed since the last run, and what Repost does. */
export interface RepostPick {
  changed: boolean;
  onRepost: () => void;
  onRollBack?: () => void;
}

/** Repost and roll back for a sent card: re-cut from the saved trims and replace the video on its queued posts. */
export function RepostPanel({ repost, running }: { repost: RepostPick; running: boolean }) {
  return (
    <div className="flex flex-col gap-2 border-t border-fill-2 pt-4">
      <p className="text-caption text-text-2">Repost re-cuts this card from its saved trims and replaces the video on its queued posts. Posts already out are not changed.</p>
      <Button variant="primary" disabled={running || !repost.changed} onClick={repost.onRepost}>Repost</Button>
      {repost.onRollBack ? <Button disabled={running} onClick={repost.onRollBack}>Roll back to the previous cut</Button> : null}
    </div>
  );
}
