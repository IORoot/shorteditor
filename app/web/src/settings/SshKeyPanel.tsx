import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { ConfirmDialog } from '../shared/components/ui/ConfirmDialog';
import { type SettingsApi, type SshKeyState } from './lib/api';

export interface SshKeyPanelProps {
  keys: Pick<SettingsApi, 'sshKey' | 'pasteSshKey' | 'removeSshKey'>;
}

const SOURCE_WORDS: Record<SshKeyState['source'], string> = {
  environment: 'From the SHORT_EDITOR_SSH_KEY environment variable',
  file: 'From the key file in the data folder',
  pasted: 'Pasted into this page and stored encrypted',
  none: 'No SSH key is set',
};

/** The SSH key the workers use: where it came from, its type and fingerprint. The pasted text is sent once and then cleared. */
export function SshKeyPanel({ keys }: SshKeyPanelProps) {
  const [state, setState] = useState<SshKeyState | null>(null);
  const [pasted, setPasted] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    keys
      .sshKey()
      .then(setState)
      .catch(() => setLoadError(true));
  }, [keys]);

  const run = async (action: () => Promise<SshKeyState>) => {
    setBusy(true);
    setError(null);
    try {
      setState(await action());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save the key');
    } finally {
      setBusy(false);
    }
  };

  const paste = () => {
    const key = pasted;
    setPasted('');  // cleared before the request, so the key is not left in the field
    void run(() => keys.pasteSshKey(key));
  };

  const pasteBlocked = state?.pasteBlocked ?? null;

  return (
    <div className="flex flex-col gap-3 rounded-[14px] bg-surface-2 p-4">
      <h3 className="text-body font-semibold">SSH key</h3>
      {loadError ? <p className="text-small text-text-3">Could not read the SSH key settings</p> : null}
      {state === null && !loadError ? <p className="text-small text-text-3">Checking…</p> : null}
      {state ? (
        <>
          <p className="text-small text-text-2">{SOURCE_WORDS[state.source]}</p>
          {state.keyType || state.fingerprint ? <p className="font-mono text-caption text-text-2">{[state.keyType, state.fingerprint].filter(Boolean).join(' · ')}</p> : null}
          {state.error ? <p className="text-small text-bad">{state.error}</p> : null}
          <label htmlFor="ssh-key-paste" className="text-caption font-semibold text-text-2">Paste SSH key</label>
          <textarea
            id="ssh-key-paste"
            aria-label="Paste SSH key"
            autoComplete="off"
            spellCheck={false}
            rows={4}
            value={pasted}
            disabled={pasteBlocked !== null || busy}
            onChange={(event) => setPasted(event.target.value)}
            className="textarea w-full rounded-[10px] border-0 bg-fill-2 font-mono text-caption"
          />
          {pasteBlocked ? <p className="text-small text-text-3">{pasteBlocked}</p> : <p className="text-small text-text-3">Paste the whole private key. It is encrypted before it is stored and never shown again.</p>}
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy || pasteBlocked !== null || pasted.trim() === ''} onClick={paste}>
              {state.source === 'pasted' ? 'Replace pasted key' : 'Save pasted key'}
            </Button>
            {state.source === 'pasted' ? <Button variant="ghost" disabled={busy} onClick={() => setRemoving(true)}>Remove pasted key</Button> : null}
          </div>
          {removing ? (
            <ConfirmDialog
              title="Remove the pasted SSH key?"
              body="The key is deleted. Workers that use it cannot connect until a new key is saved."
              confirmLabel="Remove key"
              busy={busy}
              error={null}
              onConfirm={() => {
                setRemoving(false);
                void run(() => keys.removeSshKey());
              }}
              onClose={() => setRemoving(false)}
            />
          ) : null}
        </>
      ) : null}
      {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
    </div>
  );
}
