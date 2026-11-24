import type { CutClip, CutVersion } from '../../lib/types';
import { span } from '../../lib/passDetail';

const LABEL = 'text-label font-semibold uppercase tracking-[0.8px] text-text-3';

/** A finished card runs again when its cuts change, so the editor is asked first. */
export const NEEDS_CONFIRM = ['review', 'approved'];
export const CONFIRM_ASK = 'This card is finished. Run it again with different cut points?';

const plural = (count: number) => `${count} ${count === 1 ? 'cut' : 'cuts'}`;
const option = (version: CutVersion) => `v${version.number} · ${plural(version.cutCount)} · ${span(version.keptSeconds * 1000)}`;

export interface CutVersionsProps {
  clips: CutClip[];
  cardStatus: string;
  busy: boolean;
  onChoose: (clip: string, version: number, confirm: boolean) => void;
  onResend: (clip: string, confirm: boolean) => void;
}

/** Detect action's details: for each clip, whether the card uses stored or new cut points, which version, and a way to change it. */
export function CutVersions({ clips, cardStatus, busy, onChoose, onResend }: CutVersionsProps) {
  const finished = NEEDS_CONFIRM.includes(cardStatus);
  const proceed = () => !finished || window.confirm(CONFIRM_ASK);
  return (
    <ul aria-label="Cut points" className="flex flex-col gap-3">
      {clips.map((clip) => {
        const used = clip.versions.find((version) => version.number === clip.version);
        const length = Math.max(clip.end - clip.start, 0.001);
        return (
          <li key={clip.clipKey} className="flex flex-col gap-2 rounded-lg bg-surface px-3 py-2.5 text-caption">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-2">
                <span className="truncate font-semibold">{clip.name}</span>
                <span className="rounded-full bg-accent-soft px-2 py-0.5 font-semibold text-accent">{clip.status === 'new' ? 'New' : 'Stored'} · v{clip.version} of {clip.versions.length}</span>
              </span>
              <span className="flex items-center gap-2">
                <select
                  aria-label={`Version of ${clip.name}`}
                  value={String(clip.version)}
                  disabled={busy}
                  onChange={(event) => { if (proceed()) onChoose(clip.clipKey, Number(event.target.value), finished); }}
                  className="rounded-md bg-fill-2 px-2 py-1"
                >
                  {clip.versions.map((version) => <option key={version.number} value={String(version.number)}>{option(version)}</option>)}
                </select>
                <button
                  type="button"
                  aria-label={`Send ${clip.name} again`}
                  disabled={busy}
                  onClick={() => { if (proceed()) onResend(clip.clipKey, finished); }}
                  className="rounded-md bg-accent px-2.5 py-1 font-semibold text-white disabled:bg-fill-2 disabled:text-text-3"
                >
                  Send again
                </button>
              </span>
            </div>
            {used ? <p className="text-text-3">Made {used.createdAt.slice(0, 16).replace('T', ' ')} by {used.model} · “{used.prompt}”</p> : null}
            <div className="flex flex-col gap-1">
              <p className={LABEL}>Versions on the clip</p>
              {clip.versions.map((version) => (
                <div
                  key={version.number}
                  data-testid="cut-row"
                  aria-current={version.number === clip.version ? 'true' : undefined}
                  className={`flex items-center gap-2 ${version.number === clip.version ? 'font-semibold' : 'text-text-2'}`}
                >
                  <span className="w-7 tabular-nums">v{version.number}</span>
                  <span aria-hidden="true" className="relative h-3 flex-1 rounded-sm bg-fill-2">
                    {version.cuts.map(([from, to], index) => (
                      <span
                        key={index}
                        className={`absolute top-0 h-3 rounded-sm ${version.number === clip.version ? 'bg-accent' : 'bg-text-3'}`}
                        style={{ left: `${(from / length) * 100}%`, width: `${Math.max(((to - from) / length) * 100, 0.5)}%` }}
                      />
                    ))}
                  </span>
                </div>
              ))}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
