import { Button } from '../../../shared/components/ui/Button';
import type { CutEntry } from '../../lib/types';

/** On a sent card: whether the saved trims or the source changed since the last run, the cuts it keeps, and what Repost does. */
export interface RepostPick {
  changed: boolean;
  onRepost: () => void;
  /** Every cut the card keeps: the one in use, then the earlier ones, newest first. */
  cuts: CutEntry[];
  onRollBack: (cutId: number) => void;
}

function cutLabel(cut: CutEntry): string {
  const name = cut.id === null ? 'Cut' : `Cut ${cut.id}`;
  const trimmed = cut.trimmedClips === 0 ? 'no trims of its own' : `${cut.trimmedClips} clip${cut.trimmedClips === 1 ? '' : 's'} trimmed`;
  const made = cut.madeAt ? new Date(cut.madeAt) : null;
  const when = made && !Number.isNaN(made.getTime()) ? made.toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : null;
  return [name, trimmed, when].filter(Boolean).join(' · ');
}

/** Repost and roll back for a sent card: re-cut from the saved trims and replace the video on its queued posts. */
export function RepostPanel({ repost, running }: { repost: RepostPick; running: boolean }) {
  return (
    <div className="flex flex-col gap-3 border-t border-fill-2 pt-4">
      <p className="text-caption text-text-2">Repost re-cuts this card from its saved trims and replaces the video on its queued posts. Posts already out are not changed.</p>
      <Button variant="primary" disabled={running || !repost.changed} onClick={repost.onRepost}>Repost</Button>
      {repost.cuts.length > 0 ? (
        <section aria-label="Cuts" className="flex flex-col gap-2">
          <h3 className="text-caption font-semibold uppercase tracking-[0.8px] text-text-3">Cuts</h3>
          <ul className="flex flex-col gap-1.5">
            {repost.cuts.map((cut, index) => (
              <li key={cut.id ?? `current-${index}`} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-fill-2 px-3 py-2 text-small">
                <span className="min-w-0">{cutLabel(cut)}</span>
                {cut.current ? (
                  <span className="text-caption font-semibold text-primary">In use</span>
                ) : cut.restorable && cut.id !== null ? (
                  <Button disabled={running} aria-label={`Roll back to cut ${cut.id}`} onClick={() => repost.onRollBack(cut.id as number)}>Roll back to this cut</Button>
                ) : (
                  <span className="text-caption text-text-3">Cannot be restored</span>
                )}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
