import { useEffect, useState } from 'react';
import { Play, X } from 'lucide-react';
import { FolderPicker } from '../shared/components/FolderPicker';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SelectField } from '../shared/components/ui/SelectField';
import type { AiTestCall, AiTestRequest, AiTestResult, AiTestSettings, SettingsApi } from './lib/api';

export interface AiTestModalProps {
  api: Pick<SettingsApi, 'browseVideos' | 'aiTestRun' | 'detectDefaults'>;
  /** The saved model; the test starts from it. */
  model: string;
  onClose: () => void;
}

type NumericSetting = Exclude<keyof AiTestSettings, 'sendMode'>;

/** Everything one test run sends, as the form held it when the run started. */
interface TestForm {
  model: string;
  prompt: string;
  settings: AiTestSettings;
}

interface TestRun {
  id: number;
  video: string;
  form: TestForm;
  result: AiTestResult;
}

const PROXY_HEIGHTS = ['240', '360', '480', '720'];

function fromDefaults(defaults: Record<string, unknown>, model: string): TestForm {
  return {
    model,
    prompt: String(defaults.prompt ?? ''),
    settings: {
      sendMode: defaults.sendMode === 'proxy' ? 'proxy' : 'frames',
      proxyHeight: Number(defaults.proxyHeight),
      proxyCrf: Number(defaults.proxyCrf),
      proxyFps: Number(defaults.proxyFps),
      chunkSeconds: Number(defaults.chunkSeconds),
      chunkOverlap: Number(defaults.chunkOverlap),
      framesPerSecond: Number(defaults.framesPerSecond),
    },
  };
}

function nameOf(path: string): string {
  return path.split('/').pop() ?? path;
}

/** One model call: its chunk, which attempt it was, what the model answered and what could be read from it. */
function CallLog({ call }: { call: AiTestCall }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-fill-2 p-3">
      <p className="text-small font-semibold">Chunk {call.chunkStart}s to {call.chunkEnd}s</p>
      <p className="text-small text-text-2">Attempt {call.attempt}</p>
      {call.responses.map((response, index) => (
        <div key={index} className="flex flex-col gap-1">
          <p className="text-caption text-text-3">Raw response ({response.finish})</p>
          <pre className="whitespace-pre-wrap break-words font-mono text-caption">{response.text}</pre>
          <p className="text-caption text-text-3">Parsed JSON</p>
          <pre className="whitespace-pre-wrap break-words font-mono text-caption">{JSON.stringify(response.sections)}</pre>
        </div>
      ))}
      {call.error ? <p className="text-small text-bad">{call.error}</p> : null}
    </div>
  );
}

/** What one run used, what it found and what each model call said. Kept only while the modal is open. */
function RunLog({ run }: { run: TestRun }) {
  const { form, result } = run;
  const { settings } = form;
  return (
    <section aria-label={`Run ${run.id}`} className="flex flex-col gap-3 rounded-2xl border border-line p-4">
      <h3 className="text-small font-semibold">Run {run.id}: {nameOf(run.video)}</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-small">
        <dt className="text-text-2">Model</dt><dd>{form.model}</dd>
        <dt className="text-text-2">Send</dt><dd>{settings.sendMode}</dd>
        <dt className="text-text-2">Proxy height</dt><dd>{settings.proxyHeight}</dd>
        <dt className="text-text-2">Proxy CRF</dt><dd>{settings.proxyCrf}</dd>
        <dt className="text-text-2">Proxy frame rate</dt><dd>{settings.proxyFps}</dd>
        <dt className="text-text-2">Chunk length</dt><dd>{settings.chunkSeconds}s</dd>
        <dt className="text-text-2">Chunk overlap</dt><dd>{settings.chunkOverlap}s</dd>
        <dt className="text-text-2">Frames per second</dt><dd>{settings.framesPerSecond}</dd>
      </dl>
      <div className="flex flex-col gap-1">
        <p className="text-small text-text-2">Prompt</p>
        <pre className="whitespace-pre-wrap break-words rounded-xl bg-fill-2 p-3 font-mono text-caption">{form.prompt}</pre>
      </div>
      <div className="flex flex-col gap-1">
        <p className="text-small text-text-2">Clips proposed</p>
        {result.intervals.length > 0 ? (
          <ul className="flex flex-col gap-0.5 text-small">
            {result.intervals.map(([start, end]) => (
              <li key={`${start}-${end}`}>{start}s to {end}s</li>
            ))}
          </ul>
        ) : (
          <p className="text-small text-text-3">No clips proposed.</p>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <p className="text-small text-text-2">Model calls</p>
        {result.calls.length > 0 ? result.calls.map((call, index) => <CallLog key={index} call={call} />) : <p className="text-small text-text-3">No model calls.</p>}
      </div>
      {result.error ? <p className="text-small text-bad">{result.error}</p> : null}
    </section>
  );
}

/** Tries the Detect action on one video, with any settings and prompt, and logs each run. Nothing is saved to a pipeline. */
export function AiTestModal({ api, model, onClose }: AiTestModalProps) {
  const [form, setForm] = useState<TestForm | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [video, setVideo] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runs, setRuns] = useState<TestRun[]>([]);

  useEffect(() => {
    let live = true;
    api
      .detectDefaults()
      .then((defaults) => {
        if (live) setForm(fromDefaults(defaults, model));
      })
      .catch((failure: unknown) => {
        if (live) setLoadError(failure instanceof Error ? failure.message : 'Could not read the Detect settings');
      });
    return () => {
      live = false;
    };
  }, [api, model]);

  const patchSettings = (changes: Partial<AiTestSettings>) => setForm((current) => current && { ...current, settings: { ...current.settings, ...changes } });

  const numeric = (label: string, key: NumericSetting, step = 'any') => (
    <FormField label={label} type="number" step={step} value={form?.settings[key] ?? ''} onChange={(event) => patchSettings({ [key]: Number(event.target.value) })} />
  );

  const run = async () => {
    if (!form || !video) return;
    const used: TestForm = { ...form, settings: { ...form.settings } };
    setRunning(true);
    setError(null);
    try {
      const body: AiTestRequest = { video, model: used.model, prompt: used.prompt, settings: used.settings };
      const result = await api.aiTestRun(body);
      setRuns((previous) => [...previous, { id: previous.length + 1, video, form: used, result }]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'The test could not run');
    } finally {
      setRunning(false);
    }
  };

  return (
    <dialog open aria-label="Test model" className="modal modal-open" onClick={(event) => { if (!running && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex max-h-[90vh] w-[880px] max-w-full flex-col gap-5 overflow-y-auto rounded-3xl bg-surface p-7">
        <header className="flex items-center justify-between gap-4">
          <h2 className="text-h3 font-semibold">Test model</h2>
          <Button icon={<X size={15} aria-hidden="true" />} onClick={onClose}>Close</Button>
        </header>
        <p className="text-small text-text-2">Tries the Detect action on one video. Changes here affect test runs only; nothing is saved to a pipeline.</p>

        {loadError ? <p role="alert" className="text-small text-bad">{loadError}</p> : null}
        {form === null && loadError === null ? <p role="status" className="text-small text-text-3">Loading settings…</p> : null}

        {form ? (
          <div className="flex flex-col gap-5">
            <div className="flex items-center gap-3">
              <p className="text-small text-text-2">{video ? `Video: ${nameOf(video)}` : 'No video chosen'}</p>
              <Button onClick={() => setPicking(true)}>Choose video</Button>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <FormField label="Model" autoComplete="off" value={form.model} onChange={(event) => setForm({ ...form, model: event.target.value })} />
              <div className="flex flex-col gap-1.5">
                <span className="font-sans text-caption font-semibold text-text-2">Send</span>
                <SelectField
                  label="Send"
                  surface
                  value={form.settings.sendMode}
                  options={[{ value: 'frames', label: 'Frames' }, { value: 'proxy', label: 'Proxy' }]}
                  onChange={(sendMode) => patchSettings({ sendMode })}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <span className="font-sans text-caption font-semibold text-text-2">Proxy height</span>
                <SelectField
                  label="Proxy height"
                  surface
                  value={String(form.settings.proxyHeight)}
                  options={PROXY_HEIGHTS.map((height) => ({ value: height, label: `${height}p` }))}
                  onChange={(height) => patchSettings({ proxyHeight: Number(height) })}
                />
              </div>
              {numeric('Proxy CRF', 'proxyCrf', '1')}
              {numeric('Proxy frame rate', 'proxyFps')}
              {numeric('Chunk length (seconds)', 'chunkSeconds')}
              {numeric('Chunk overlap (seconds)', 'chunkOverlap')}
              {numeric('Frames per second', 'framesPerSecond')}
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="ai-test-prompt" className="font-sans text-caption font-semibold text-text-2">Prompt</label>
              <textarea
                id="ai-test-prompt"
                rows={8}
                value={form.prompt}
                onChange={(event) => setForm({ ...form, prompt: event.target.value })}
                className="w-full rounded-[10px] border-0 bg-fill-2 px-3 py-2 font-mono text-caption focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/40"
              />
            </div>

            <div className="flex items-center gap-3">
              <Button variant="primary" icon={<Play size={15} aria-hidden="true" />} disabled={!video || running} onClick={() => void run()}>
                {running ? 'Running…' : 'Run'}
              </Button>
            </div>
            {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}

            <div className="flex flex-col gap-4">
              <h2 className="text-small font-semibold">Session log</h2>
              {runs.length === 0 ? <p className="text-small text-text-3">No runs yet.</p> : null}
              {runs.map((past) => <RunLog key={past.id} run={past} />)}
            </div>
          </div>
        ) : null}

        {picking ? (
          <FolderPicker
            mode="videos"
            startPath=""
            location="Videos on the NAS"
            browse={(path) => api.browseVideos(path)}
            onChoose={(path) => {
              setVideo(path);
              setPicking(false);
            }}
            onClose={() => setPicking(false)}
          />
        ) : null}
      </div>
    </dialog>
  );
}
