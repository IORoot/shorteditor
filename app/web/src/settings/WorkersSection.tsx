import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { DEFAULT_CONCURRENCY, DEFAULT_WORK_FOLDER, MAX_CONCURRENCY, MIN_CONCURRENCY, type WorkerCheck, type WorkerRecord, type WorkerSettings, type WorkersApi } from '../shared/lib/workersApi';
import { type SettingsApi, type WorkerKeyState } from './lib/api';
import { ConfirmDialog } from '../shared/components/ui/ConfirmDialog';
import { WorkerKeyEditor } from './WorkerKeyEditor';
import { SshKeyPanel } from './SshKeyPanel';

export interface WorkersSectionProps {
  workers: Pick<WorkersApi, 'list' | 'add' | 'update' | 'reorder' | 'removeWorker' | 'check'>;
  keys: Pick<SettingsApi, 'sshKey' | 'pasteSshKey' | 'removeSshKey' | 'workerKeys' | 'pasteWorkerKey' | 'removeWorkerKey'>;
}

const DEFAULT_FFMPEG = '/opt/homebrew/bin/ffmpeg';
const DEFAULT_FFPROBE = '/opt/homebrew/bin/ffprobe';

interface Draft {
  name: string;
  addresses: string;
  sshUser: string;
  port: string;
  ffmpegPath: string;
  ffprobePath: string;
  concurrency: string;
  workFolder: string;
}

const CONCURRENCY_MESSAGE = `Cards at once must be a whole number from ${MIN_CONCURRENCY} to ${MAX_CONCURRENCY}`;
const blankDraft: Draft = { name: '', addresses: '', sshUser: '', port: '22', ffmpegPath: DEFAULT_FFMPEG, ffprobePath: DEFAULT_FFPROBE, concurrency: String(DEFAULT_CONCURRENCY), workFolder: DEFAULT_WORK_FOLDER };

function draftOf(worker: WorkerRecord): Draft {
  return { name: worker.name, addresses: worker.addresses.join(', '), sshUser: worker.sshUser, port: String(worker.port), ffmpegPath: worker.ffmpegPath, ffprobePath: worker.ffprobePath, concurrency: String(worker.concurrency), workFolder: worker.workFolder || DEFAULT_WORK_FOLDER };
}

/** The cards-at-once limit typed, or null when it is not a whole number from MIN_CONCURRENCY to MAX_CONCURRENCY. */
function concurrencyOf(draft: Draft): number | null {
  const value = Number(draft.concurrency);
  return Number.isInteger(value) && value >= MIN_CONCURRENCY && value <= MAX_CONCURRENCY ? value : null;
}

/** Addresses are typed separated by commas or spaces; the order typed is the order tried. */
function settingsOf(draft: Draft, concurrency: number): WorkerSettings {
  return {
    name: draft.name.trim(),
    addresses: draft.addresses.split(/[\s,]+/).map((address) => address.trim()).filter(Boolean),
    sshUser: draft.sshUser.trim(),
    port: Number(draft.port) || 22,
    ffmpegPath: draft.ffmpegPath.trim(),
    ffprobePath: draft.ffprobePath.trim(),
    concurrency,
    workFolder: draft.workFolder.trim(),
  };
}

export function WorkersSection({ workers, keys }: WorkersSectionProps) {
  const [list, setList] = useState<WorkerRecord[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [editing, setEditing] = useState<string | 'new' | null>(null);  // a worker id, or 'new' for a worker being added
  const [draft, setDraft] = useState<Draft>(blankDraft);
  const [checks, setChecks] = useState<Record<string, WorkerCheck>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<WorkerRecord | null>(null);
  const [ownKeys, setOwnKeys] = useState<Record<string, WorkerKeyState>>({});

  const reload = () =>
    workers
      .list()
      .then((loaded) => {
        setList(loaded);
        setLoadError(false);
      })
      .catch(() => setLoadError(true));

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workers]);

  useEffect(() => {
    keys
      .workerKeys()
      .then((loaded) => setOwnKeys(Object.fromEntries(loaded.map((state) => [state.workerId, state]))))
      .catch(() => setOwnKeys({}));  // without them, every worker reads as using the shared key
  }, [keys]);

  const run = async (action: () => Promise<unknown>, onDone?: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      onDone?.();
      await reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Something went wrong');
    } finally {
      setBusy(false);
    }
  };

  const sshWorkers = (list ?? []).filter((worker) => worker.kind === 'ssh');
  const fallbackOrder = [...sshWorkers, ...(list ?? []).filter((worker) => worker.kind === 'local')];  // This computer is always last
  const startEditing = (worker: WorkerRecord | null) => {
    setError(null);
    setEditing(worker ? worker.id : 'new');
    setDraft(worker ? draftOf(worker) : blankDraft);
  };
  const save = () => {
    const concurrency = concurrencyOf(draft);
    if (concurrency === null) {
      setError(CONCURRENCY_MESSAGE);
      return;
    }
    const settings = settingsOf(draft, concurrency);
    const done = () => setEditing(null);
    return editing === 'new' ? run(() => workers.add(settings), done) : run(() => workers.update(editing as string, settings), done);
  };
  const move = (worker: WorkerRecord, by: -1 | 1) => {
    const ids = sshWorkers.map((item) => item.id);
    const from = ids.indexOf(worker.id);
    const to = from + by;
    if (to < 0 || to >= ids.length) return;
    [ids[from], ids[to]] = [ids[to], ids[from]];
    void run(() => workers.reorder(ids));
  };
  const testConnection = async (worker: WorkerRecord) => {
    setBusy(true);
    try {
      const result = await workers.check(worker.id);
      setChecks((current) => ({ ...current, [worker.id]: result }));
    } catch (failure) {
      setChecks((current) => ({ ...current, [worker.id]: { result: 'error', message: failure instanceof Error ? failure.message : 'The check did not run', address: null, checkedAt: '' } }));
    } finally {
      setBusy(false);
      void reload();
    }
  };

  const form = (
    <div className="flex flex-col gap-3 rounded-[14px] bg-surface-2 p-4">
      <FormField label="Name" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
      <FormField label="Addresses" value={draft.addresses} onChange={(event) => setDraft({ ...draft, addresses: event.target.value })} helper="Tried in this order, separated by commas: the home LAN address first, then the Tailscale address." />
      <FormField label="SSH user" value={draft.sshUser} onChange={(event) => setDraft({ ...draft, sshUser: event.target.value })} />
      <FormField label="Port" inputMode="numeric" value={draft.port} onChange={(event) => setDraft({ ...draft, port: event.target.value })} />
      <FormField label="FFmpeg path" value={draft.ffmpegPath} onChange={(event) => setDraft({ ...draft, ffmpegPath: event.target.value })} />
      <FormField label="FFprobe path" value={draft.ffprobePath} onChange={(event) => setDraft({ ...draft, ffprobePath: event.target.value })} />
      <FormField label="Cards at once" inputMode="numeric" value={draft.concurrency} onChange={(event) => setDraft({ ...draft, concurrency: event.target.value })} helper={`How many process-on-worker cards run on this worker at the same time, from ${MIN_CONCURRENCY} to ${MAX_CONCURRENCY}.`} />
      <FormField label="Work folder" value={draft.workFolder} onChange={(event) => setDraft({ ...draft, workFolder: event.target.value })} helper={`The folder on this worker where process-on-worker cards copy their clips and render. Blank uses ${DEFAULT_WORK_FOLDER}. Test connection checks it.`} />
      <div className="flex gap-2">
        <Button variant="primary" disabled={busy} onClick={save}>Save worker</Button>
        <Button variant="ghost" disabled={busy} onClick={() => setEditing(null)}>Cancel</Button>
      </div>
    </div>
  );

  return (
    <SectionCard title="Workers" description="The computers that run the FFmpeg work. This is the fallback order. This computer is always here, and always last. SSH workers are also tried in this order when a batch runs on any worker.">
      <div className="flex flex-col gap-3">
        {list === null && !loadError ? <p className="text-small text-text-2">Checking…</p> : null}
        {loadError ? <p className="text-small text-text-3">Could not read the workers</p> : null}
        {list ? (
          <ul className="flex flex-col gap-2">
            {fallbackOrder.map((worker) => {
              const check = checks[worker.id];
              const position = sshWorkers.findIndex((item) => item.id === worker.id);
              return (
                <li key={worker.id} className="flex flex-col gap-2 rounded-[14px] bg-surface-2 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">{worker.name}</span>
                    {worker.kind === 'ssh' ? (
                      <span className="flex flex-wrap gap-2">
                        <Button disabled={busy || position <= 0} onClick={() => move(worker, -1)} aria-label={`Move ${worker.name} up`}>Up</Button>
                        <Button disabled={busy || position === sshWorkers.length - 1} onClick={() => move(worker, 1)} aria-label={`Move ${worker.name} down`}>Down</Button>
                        <Button disabled={busy} onClick={() => startEditing(worker)} aria-label={`Edit ${worker.name}`}>Edit</Button>
                        <Button disabled={busy} onClick={() => testConnection(worker)}>Test connection</Button>
                        <Button variant="danger" disabled={busy} onClick={() => setRemoving(worker)} aria-label={`Remove ${worker.name}`}>Remove</Button>
                      </span>
                    ) : (
                      <span className="text-caption text-text-3">Always last</span>
                    )}
                  </div>
                  {removing?.id === worker.id ? (
                    <ConfirmDialog
                      title={`Remove ${worker.name}?`}
                      body="The worker leaves Settings and its saved key is deleted. A batch that processes on it switches to Fallback order. A normal batch stays pointed at the worker's folders, and its watch is turned off."
                      confirmLabel="Remove worker"
                      busy={busy}
                      error={error}
                      onConfirm={() => {
                        setRemoving(null);
                        void run(() => workers.removeWorker(worker.id));
                      }}
                      onClose={() => setRemoving(null)}
                    />
                  ) : null}
                  {worker.kind === 'ssh' ? (
                    <>
                      <p className="text-caption text-text-2">Tried: {worker.addresses.join(' → ')}</p>
                      {worker.lastAddress ? <p className="text-caption text-text-2">Last worked at {worker.lastAddress}</p> : null}
                      <WorkerKeyEditor workerName={worker.name} workerId={worker.id} state={ownKeys[worker.id]} keys={keys} onChange={(state) => setOwnKeys((current) => ({ ...current, [state.workerId]: state }))} />
                    </>
                  ) : null}
                  {check ? (
                    check.result === 'ok' ? (
                      <p role="status" className="text-small text-ok">{check.message}</p>
                    ) : (
                      <p role="alert" className="text-small text-bad">{check.message}</p>
                    )
                  ) : null}
                  {editing === worker.id ? form : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        {editing === 'new' ? form : null}
        {editing === null ? <Button onClick={() => startEditing(null)}>Add a worker</Button> : null}
        {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
        <SshKeyPanel keys={keys} />
      </div>
    </SectionCard>
  );
}
