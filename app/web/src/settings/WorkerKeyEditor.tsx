import { useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { ConfirmDialog } from '../shared/components/ui/ConfirmDialog';
import { type SettingsApi, type WorkerKeyState } from './lib/api';

export interface WorkerKeyEditorProps {
  workerName: string;
  workerId: string;
  state: WorkerKeyState | undefined;
  keys: Pick<SettingsApi, 'pasteWorkerKey' | 'removeWorkerKey'>;
  onChange: (state: WorkerKeyState) => void;
}

/** One SSH worker's own key: whether it has one (type and fingerprint only) and a field to paste one. The text is sent once and cleared. */
export function WorkerKeyEditor({ workerName, workerId, state, keys, onChange }: WorkerKeyEditorProps) {
  const [pasted, setPasted] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);

  const run = async (action: () => Promise<WorkerKeyState>) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await action());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the key');
    } finally {
      setBusy(false);
    }
  };

  const save = () => {
    const key = pasted;
    setPasted('');  // cleared before the request, so the key is not left in the field
    void run(() => keys.pasteWorkerKey(workerId, key));
  };

  const described = state?.keySet ? [state.keyType, state.fingerprint].filter(Boolean).join(' · ') : '';

  return (
    <div className="flex flex-col gap-2">
      <p className="text-caption text-text-2">{state?.keySet ? `Has its own SSH key${described ? `: ${described}` : ''}` : 'Uses the shared SSH key'}</p>
      {state?.error ? <p className="text-small text-bad">{state.error}</p> : null}
      <textarea
        aria-label={`Paste SSH key for ${workerName}`}
        autoComplete="off"
        spellCheck={false}
        rows={3}
        value={pasted}
        disabled={busy}
        onChange={(event) => setPasted(event.target.value)}
        className="textarea w-full rounded-[10px] border-0 bg-fill-2 font-mono text-caption"
      />
      <div className="flex gap-2">
        <Button variant="primary" disabled={busy || pasted.trim() === ''} onClick={save} aria-label={`Save key for ${workerName}`}>{state?.keySet ? 'Replace key' : 'Save key'}</Button>
        {state?.keySet ? <Button variant="ghost" disabled={busy} onClick={() => setRemoving(true)} aria-label={`Remove key for ${workerName}`}>Remove key</Button> : null}
      </div>
      {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
      {removing ? (
        <ConfirmDialog
          title={`Remove the key for ${workerName}?`}
          body="The saved key is deleted. This worker cannot connect until a new key is saved."
          confirmLabel="Remove key"
          busy={busy}
          error={null}
          onConfirm={() => {
            setRemoving(false);
            void run(() => keys.removeWorkerKey(workerId));
          }}
          onClose={() => setRemoving(false)}
        />
      ) : null}
    </div>
  );
}
