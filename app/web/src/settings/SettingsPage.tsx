import { useEffect, useState } from 'react';
import { Button } from '../shared/components/ui/Button';
import { ConfirmDialog } from '../shared/components/ui/ConfirmDialog';
import { FormField } from '../shared/components/ui/FormField';
import { SectionCard } from '../shared/components/ui/SectionCard';
import { type WorkersApi, workersApi } from '../shared/lib/workersApi';
import { type AiCheck, type AiConnection, type AiKeyState, type SettingsApi } from './lib/api';
import { AiTestModal } from './AiTestModal';
import { BackupSection } from './BackupSection';
import { PostizSection } from './PostizSection';
import { VersionSection } from './VersionSection';
import { WorkersSection } from './WorkersSection';

export interface SettingsPageProps {
  api: Pick<SettingsApi, 'aiKey' | 'saveAiKey' | 'saveAiModel' | 'testAi' | 'browseVideos' | 'allowVideoFolder' | 'aiTestRun' | 'detectDefaults' | 'postiz' | 'savePostiz' | 'testPostiz' | 'postedCount' | 'forgetPosted' | 'exportBackup' | 'importBackup' | 'sshKey' | 'pasteSshKey' | 'removeSshKey' | 'workerKeys' | 'pasteWorkerKey' | 'removeWorkerKey' | 'version'>;
  /** The Workers API. Defaults to the app's own. */
  workers?: Pick<WorkersApi, 'list' | 'add' | 'update' | 'reorder' | 'removeWorker' | 'check'>;
}

const DEFAULT_MODEL = 'nvidia/nemotron-3.5-super-vl';

/** One line of the AI test: the label when the check passed, the route's error text when it did not. */
function AiCheckLine({ label, check }: { label: string; check: AiCheck }) {
  return check.passed ? <p className="text-ok">{label}</p> : <p className="text-bad">{check.error ?? `${label} failed`}</p>;
}

export function SettingsPage({ api, workers = workersApi }: SettingsPageProps) {
  const [state, setState] = useState<AiKeyState | null>(null);
  const [draft, setDraft] = useState('');
  const [modelDraft, setModelDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [removingKey, setRemovingKey] = useState(false);
  const [aiTest, setAiTest] = useState<AiConnection | null>(null);
  const [testingModel, setTestingModel] = useState(false);

  useEffect(() => {
    api
      .aiKey()
      .then((loaded) => {
        setState(loaded);
        setModelDraft(loaded.model);
      })
      .catch(() => setError('Could not read the settings'));
  }, [api]);

  const save = async (action: () => Promise<AiKeyState>, onSaved: () => void) => {
    setBusy(true);
    setError(null);
    try {
      const next = await action();
      setState(next);
      setModelDraft(next.model);
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not save');
    } finally {
      setBusy(false);
    }
  };

  const runAiTest = async () => {
    setBusy(true);
    setError(null);
    try {
      setAiTest(await api.testAi());
    } catch (failure) {
      setAiTest(null);
      setError(failure instanceof Error ? failure.message : 'Could not test the connection');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex w-full max-w-[720px] flex-col gap-4">
      <h1 className="text-[30px] font-bold tracking-[-0.6px]">Settings</h1>
      <p className="flex items-center gap-2 text-small text-text-2"><span className="size-2 rounded-full bg-ok" />Backend online</p>
      <SectionCard title="AI" description="Used by the Detect action stage. The key is kept on this computer and is never shown in full.">
        <div className="flex flex-col gap-3">
          <p className="text-small text-text-2">{state === null ? 'Checking…' : state.keySet ? `A key is saved (${state.keyHint})` : 'No key saved yet'}</p>
          <FormField label="OpenRouter API key" type="password" autoComplete="off" value={draft} onChange={(event) => setDraft(event.target.value)} helper="Paste a new key to replace the saved one." />
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy || draft.trim() === ''} onClick={() => save(() => api.saveAiKey(draft), () => setDraft(''))}>Save key</Button>
            {state?.keySet ? <Button variant="ghost" disabled={busy} onClick={() => setRemovingKey(true)}>Remove key</Button> : null}
          </div>
          {removingKey ? (
            <ConfirmDialog
              title="Remove the OpenRouter key?"
              body="The saved key is deleted. The Detect action stage cannot run until a new key is saved."
              confirmLabel="Remove key"
              busy={busy}
              error={null}
              onConfirm={() => {
                setRemovingKey(false);
                void save(() => api.saveAiKey(''), () => setDraft(''));
              }}
              onClose={() => setRemovingKey(false)}
            />
          ) : null}
          <FormField label="Model" autoComplete="off" value={modelDraft} onChange={(event) => setModelDraft(event.target.value)} helper={`The OpenRouter model that looks at the frames. Leave it empty to use ${DEFAULT_MODEL}.`} />
          <div className="flex gap-2">
            <Button variant="primary" disabled={busy || state === null || modelDraft.trim() === state.model} onClick={() => save(() => api.saveAiModel(modelDraft.trim() === DEFAULT_MODEL ? '' : modelDraft), () => undefined)}>Save model</Button>
          </div>
          <div className="flex flex-col gap-2">
            <div className="flex gap-2">
              <Button disabled={busy} onClick={() => void runAiTest()}>Test AI connection</Button>
              <Button disabled={busy || state === null} onClick={() => setTestingModel(true)}>Test model</Button>
            </div>
            {aiTest ? (
              <div className="flex flex-col gap-1 text-small">
                <AiCheckLine label="Key accepted" check={aiTest.keyAccepted} />
                <AiCheckLine label="Model found" check={aiTest.modelExists} />
                <p className="text-text-2">{aiTest.inputTypes.length > 0 ? `Input types: ${aiTest.inputTypes.join(', ')}` : 'Input types: not reported'}</p>
              </div>
            ) : null}
          </div>
          {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}
        </div>
      </SectionCard>
      {testingModel && state ? <AiTestModal api={api} model={state.model} onClose={() => setTestingModel(false)} /> : null}
      <WorkersSection workers={workers} keys={api} />
      <PostizSection api={api} />
      <BackupSection api={api} />
      <VersionSection api={api} />
    </main>
  );
}
