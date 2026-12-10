import { Pause, Play, Square, Tags } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { useAction } from '../shared/hooks/useAction';
import type { RunMode, RunPreview, RunStatus, TaggingApi, TaggingRun } from './lib/api';

export interface RunCardProps {
  api: Pick<TaggingApi, 'runPreview' | 'startRun' | 'currentRun' | 'pauseRun' | 'resumeRun' | 'stopRun' | 'options'>;
  /** Called when files have been tagged (at most every few seconds) and when the run ends, so the other cards read again. */
  onProgress: () => void;
}

const POLL_MS = 2000;
const NOTIFY_EVERY_MS = 3000;

const count = (n: number) => n.toLocaleString('en-GB');
const plural = (n: number, one: string, many: string) => `${count(n)} ${n === 1 ? one : many}`;
const handled = (run: TaggingRun) => run.done + run.failed + run.skipped;
const isActive = (status: RunStatus) => status === 'running' || status === 'paused';
/** Whether the run is still moving: going, or paused or stopped with files still finishing, so the counts are not yet final. */
const isMoving = (run: TaggingRun) => run.status === 'running' || ((run.status === 'paused' || run.status === 'stopped') && run.running > 0);

/** What a run can take, with the count of each (from a preview, which gives the pending and out of date counts whatever its mode). */
const MODE_CHOICES: { mode: RunMode; label: (preview: RunPreview) => string }[] = [
  { mode: 'pending', label: (p) => `New files only (${count(p.pending)})` },
  { mode: 'retag', label: (p) => `Out of date files only (${count(p.stale)})` },
  { mode: 'all', label: (p) => `Both (${count(p.pending + p.stale)})` },
];

const NOTHING_TO_TAG: Record<RunMode, string> = {
  pending: 'Nothing to tag: there are no pending files. Scan a folder first.',
  retag: 'Nothing to tag: no files are out of date.',
  all: 'Nothing to tag: no files are pending or out of date.',
};

const STATUS_WORD: Record<RunStatus, string> = { running: 'Running', paused: 'Paused', stopped: 'Stopped', finished: 'Finished' };

/** The confirm text: what Tag now would do, in plain words. */
export function previewText(preview: RunPreview): { what: string; sent: string } {
  return {
    what: `Tag ${plural(preview.files, 'file', 'files')} (${plural(preview.images, 'image', 'images')}, ${plural(preview.videos, 'video', 'videos')}) from ${plural(preview.folders, 'folder', 'folders')}.`,
    sent: `About ${count(preview.imagesSent)} ${preview.imagesSent === 1 ? 'image or video' : 'images and videos'} will be sent to the model, one request per file.`,
  };
}

interface DialogProps {
  label: string;
  children: React.ReactNode;
  onClose: () => void;
}

function Dialog({ label, children, onClose }: DialogProps) {
  return (
    <dialog open aria-label={label} className="modal modal-open" onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[480px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <h2 className="text-h3 font-semibold">{label}</h2>
        {children}
      </div>
    </dialog>
  );
}

/** What chooses the tags in a run: the model named, or Apple Vision on this Mac. */
type RunEngine = { kind: 'ai'; model: string } | { kind: 'apple' };

type Confirming = { kind: 'start'; preview: RunPreview; engine: RunEngine; mode: RunMode } | { kind: 'stop' } | null;

export function RunCard({ api, onProgress }: RunCardProps) {
  const [run, setRun] = useState<TaggingRun | null | undefined>(undefined); // undefined until first read
  const [readError, setReadError] = useState(false);
  const [readAttempt, setReadAttempt] = useState(0);
  const [pollFailed, setPollFailed] = useState(false);
  const [confirming, setConfirming] = useState<Confirming>(null);
  const acting = useAction();
  const onProgressRef = useRef(onProgress);
  onProgressRef.current = onProgress;
  // What the page was last told about: the run, how many files it had handled, when, and its status and whether it was moving when last seen.
  const told = useRef<{ runId: number; handled: number; at: number; status: RunStatus; moving: boolean } | null>(null);
  const moving = run ? isMoving(run) : false;

  /** Shows the run, and tells the page when files have been tagged since it was last told (at most every few seconds), and at once when the run
   * pauses, stops or finishes, or its last file in flight is done, so the final counts always reach the page. */
  const observe = (next: TaggingRun | null) => {
    setRun(next);
    if (!next) { told.current = null; return; }
    const last = told.current;
    if (last === null || last.runId !== next.id) {
      told.current = { runId: next.id, handled: handled(next), at: -Infinity, status: next.status, moving: isMoving(next) };
      return;
    }
    const settled = last.moving && !isMoving(next);
    const left = last.status !== next.status && next.status !== 'running';
    const moved = handled(next) !== last.handled && Date.now() - last.at >= NOTIFY_EVERY_MS;
    if (settled || left || moved) {
      told.current = { runId: next.id, handled: handled(next), at: Date.now(), status: next.status, moving: isMoving(next) };
      onProgressRef.current();
    } else {
      told.current = { ...last, status: next.status, moving: isMoving(next) };
    }
  };
  const observeRef = useRef(observe);
  observeRef.current = observe;

  useEffect(() => {
    let active = true;
    setReadError(false);
    api.currentRun().then((current) => { if (active) observeRef.current(current); }).catch(() => { if (active) setReadError(true); });
    return () => { active = false; };
  }, [api, readAttempt]);

  useEffect(() => {
    if (!moving) return;
    let active = true;
    let reading = false;
    const timer = setInterval(() => {
      if (reading) return;
      reading = true;
      api.currentRun()
        .then((current) => { if (active) { setPollFailed(false); observeRef.current(current); } })
        .catch(() => { if (active) setPollFailed(true); }) // keeps the last counts and tries again at the next tick
        .finally(() => { reading = false; });
    }, POLL_MS);
    return () => { active = false; clearInterval(timer); };
  }, [api, moving]);

  const openStart = async () => {
    await acting.run(async () => {
      const [preview, options] = await Promise.all([api.runPreview(), api.options()]);
      setConfirming({ kind: 'start', preview, mode: 'pending', engine: options.engine === 'apple' ? { kind: 'apple' } : { kind: 'ai', model: options.model ?? options.defaultModel } });
    });
  };
  /** Reads the preview again for another choice of what to tag. */
  const chooseMode = async (mode: RunMode) => {
    if (confirming?.kind !== 'start') return;
    const shown = confirming;
    await acting.run(async () => { setConfirming({ ...shown, mode, preview: await api.runPreview(mode) }); });
  };
  const start = async (mode: RunMode) => {
    let started: TaggingRun | null = null;
    const ok = await acting.run(async () => { started = await api.startRun(mode); });
    setConfirming(null);
    if (ok && started) observe(started);
  };
  const change = async (action: () => Promise<TaggingRun>) => {
    let next: TaggingRun | null = null;
    const ok = await acting.run(async () => { next = await action(); });
    setConfirming(null);
    if (ok && next) observe(next);
  };

  const active = run ? isActive(run.status) : false;
  const text = run ? `${STATUS_WORD[run.status]}: ${count(handled(run))} of ${count(run.total)} files handled${run.status === 'running' ? `, ${run.concurrency} at a time` : ''}` : null;

  return (
    <SectionCard title="Run" description="Tags the pending files of the listed folders, a few at a time. Each file is saved as soon as its tags come back, so a run can be paused, and carries on where it stopped after the app restarts.">
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2">
          <Button variant="primary" icon={<Tags size={15} aria-hidden="true" />} disabled={acting.busy || active || (run === undefined && !readError)} onClick={() => void openStart()}>Tag now</Button>
          {run?.status === 'running' ? <Button icon={<Pause size={14} aria-hidden="true" />} disabled={acting.busy} onClick={() => void change(api.pauseRun)}>Pause</Button> : null}
          {run?.status === 'paused' ? <Button icon={<Play size={14} aria-hidden="true" />} disabled={acting.busy} onClick={() => void change(api.resumeRun)}>Resume</Button> : null}
          {active ? <Button variant="danger" icon={<Square size={14} aria-hidden="true" />} disabled={acting.busy} onClick={() => setConfirming({ kind: 'stop' })}>Stop</Button> : null}
        </div>
        {run === undefined && !readError ? <p className="text-small text-text-3">Loading…</p> : null}
        {readError ? (
          <div className="flex items-center gap-2">
            <p role="alert" className="text-small text-bad">Could not read the run</p>
            <Button onClick={() => setReadAttempt((n) => n + 1)}>Try again</Button>
          </div>
        ) : null}
        {pollFailed ? <p role="alert" className="text-small text-bad">Could not refresh the run. Trying again.</p> : null}
        {acting.error ? <p role="alert" className="text-small text-bad">{acting.error}</p> : null}
        {run ? (
          <div className="flex flex-col gap-2">
            <p role="status" className="text-small font-semibold">{text}</p>
            <progress aria-label="Tagging progress" role="progressbar" aria-valuenow={handled(run)} aria-valuemin={0} aria-valuemax={run.total} value={handled(run)} max={run.total} className="progress progress-primary w-full" />
            <ul aria-label="Run counts" className="flex flex-wrap gap-x-4 gap-y-1 text-small text-text-2">
              <li>{count(run.done)} tagged</li>
              <li>{count(run.failed)} failed</li>
              <li>{count(run.skipped)} skipped</li>
              <li>{count(run.queued)} waiting</li>
              <li>{count(run.running)} being tagged</li>
            </ul>
            {run.message ? <p role="alert" className="text-small text-bad">{run.message}</p> : null}
            {run.failed > 0 ? (
              <details className="text-small">
                <summary className="cursor-pointer font-semibold">Failed files ({count(run.failed)})</summary>
                {run.failed > run.failures.length ? <p className="mt-1 text-text-3">Showing the latest {run.failures.length}.</p> : null}
                <ul aria-label="Failed files" className="mt-1 flex flex-col gap-1">
                  {run.failures.map((failure) => (
                    <li key={failure.fileId} className="flex flex-col rounded-lg bg-fill-2 px-3 py-2">
                      <span className="truncate font-mono font-semibold">{failure.fileName}</span>
                      <span className="text-text-2">{failure.message}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </div>
        ) : null}
      </div>
      {confirming?.kind === 'start' ? (
        <Dialog label="Tag now" onClose={() => setConfirming(null)}>
          {confirming.preview.stale > 0 ? (
            <fieldset className="flex flex-col gap-1.5" aria-label="What to tag">
              {MODE_CHOICES.map((choice) => (
                <label key={choice.mode} className="flex items-center gap-2 text-small">
                  <input type="radio" name="tag-mode" className="radio radio-sm" checked={confirming.mode === choice.mode} disabled={acting.busy} onChange={() => void chooseMode(choice.mode)} />
                  {choice.label(confirming.preview)}
                </label>
              ))}
            </fieldset>
          ) : null}
          {confirming.preview.files === 0 ? (
            <p className="text-small text-text-2">{NOTHING_TO_TAG[confirming.mode]}</p>
          ) : (
            <>
              {confirming.engine.kind === 'apple' ? (
                <>
                  <p className="text-small text-text-2">{previewText(confirming.preview).what} Apple Vision classifies them on this Mac. Nothing is sent over the internet, and it costs nothing.</p>
                  <p className="text-small text-text-3">You can pause or stop it at any time.</p>
                </>
              ) : (
                <>
                  <p className="text-small text-text-2">{previewText(confirming.preview).what} {previewText(confirming.preview).sent} The model is {confirming.engine.model}.</p>
                  <p className="text-small text-text-3">The model charges for each request, so a big run can cost real money. You can pause or stop it at any time.</p>
                </>
              )}
            </>
          )}
          <div className="flex justify-end gap-2.5">
            <Button onClick={() => setConfirming(null)}>{confirming.preview.files === 0 ? 'Close' : 'Cancel'}</Button>
            {confirming.preview.files > 0 ? <Button variant="primary" disabled={acting.busy} onClick={() => void start(confirming.mode)}>Start</Button> : null}
          </div>
        </Dialog>
      ) : null}
      {confirming?.kind === 'stop' && run ? (
        <Dialog label="Stop the run?" onClose={() => setConfirming(null)}>
          <p className="text-small text-text-2">{plural(run.queued, 'file not yet started', 'files not yet started')} will be skipped. Files being tagged now will finish and be saved, and files already tagged keep their tags. The skipped files stay pending, and you can start a new run for them.</p>
          <div className="flex justify-end gap-2.5">
            <Button onClick={() => setConfirming(null)}>Cancel</Button>
            <Button variant="danger" disabled={acting.busy} onClick={() => void change(api.stopRun)}>Stop the run</Button>
          </div>
        </Dialog>
      ) : null}
    </SectionCard>
  );
}
