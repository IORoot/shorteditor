import { useEffect, useState } from 'react';
import { Play, X } from 'lucide-react';
import { FolderPicker } from '../shared/components/FolderPicker';
import { Button } from '../shared/components/ui/Button';
import { FormField } from '../shared/components/ui/FormField';
import { SelectField } from '../shared/components/ui/SelectField';
import { AiTestPreview } from './AiTestPreview';
import { AiTestTimeline, type TimelineRow } from './AiTestTimeline';
import { type AiTestCall, type AiTestRequest, type AiTestResult, type AiTestSettings, aiTestVideoUrl, type SettingsApi } from './lib/api';

export interface AiTestModalProps {
  api: Pick<SettingsApi, 'browseVideos' | 'allowVideoFolder' | 'aiTestRun' | 'detectDefaults'>;
  /** The saved model; the test starts from it. */
  model: string;
  onClose: () => void;
}

type NumericSetting = 'proxyCrf' | 'proxyFps' | 'chunkSeconds' | 'chunkOverlap' | 'framesPerSecond' | 'paddingBefore' | 'paddingAfter' | 'mergeGap' | 'minAction';

/** The number settings, labelled as the Detect stage labels them. */
const NUMBER_FIELDS: { key: NumericSetting; label: string; step?: string }[] = [
  { key: 'proxyCrf', label: 'Proxy CRF', step: '1' },
  { key: 'proxyFps', label: 'Proxy frame rate' },
  { key: 'chunkSeconds', label: 'Chunk length (seconds)' },
  { key: 'chunkOverlap', label: 'Chunk overlap (seconds)' },
  { key: 'framesPerSecond', label: 'Frames per second' },
  { key: 'paddingBefore', label: 'Padding before (seconds)' },
  { key: 'paddingAfter', label: 'Padding after (seconds)' },
  { key: 'mergeGap', label: 'Join actions closer than (seconds)' },
  { key: 'minAction', label: 'Drop actions shorter than (seconds)' },
];

/** Everything one test run sends, as the form held it when the run started. The variables are kept as the text typed. */
interface TestForm {
  model: string;
  prompt: string;
  variablesText: string;
  settings: Omit<AiTestSettings, 'variables'>;
}

interface TestRun {
  id: number;
  video: string;
  form: TestForm;
  result: AiTestResult;
}

const PROXY_HEIGHTS = ['240', '360', '480', '720'];

/** Run colours, one per run in order. */
const RUN_COLOURS = ['#2563eb', '#f97316', '#16a34a', '#9333ea', '#dc2626', '#0891b2'];

/** The label of each cut points value, as the run log shows what the run used. */
const CUT_POINTS_LABELS: Record<AiTestResult['cutPoints'], string> = {
  use_stored: 'Use stored',
  always_send: 'Always send (test runs always send the clip)',
};

function formatVariables(variables: Record<string, string>): string {
  return Object.entries(variables).map(([name, value]) => `${name} = ${value}`).join('\n');
}

/** One NAME = value per line. Lines without a name are left out; the server checks the names. */
function parseVariables(text: string): Record<string, string> {
  const variables: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const at = line.indexOf('=');
    const name = at < 0 ? '' : line.slice(0, at).trim();
    if (name) variables[name] = line.slice(at + 1).trim();
  }
  return variables;
}

function fromDefaults(defaults: Record<string, unknown>, model: string): TestForm {
  const variables = defaults.variables && typeof defaults.variables === 'object' ? (defaults.variables as Record<string, string>) : {};
  return {
    model,
    prompt: String(defaults.prompt ?? ''),
    variablesText: formatVariables(variables),
    settings: {
      sendMode: defaults.sendMode === 'proxy' ? 'proxy' : 'frames',
      proxyHeight: Number(defaults.proxyHeight),
      proxyCrf: Number(defaults.proxyCrf),
      proxyFps: Number(defaults.proxyFps),
      chunkSeconds: Number(defaults.chunkSeconds),
      chunkOverlap: Number(defaults.chunkOverlap),
      framesPerSecond: Number(defaults.framesPerSecond),
      paddingBefore: Number(defaults.paddingBefore),
      paddingAfter: Number(defaults.paddingAfter),
      mergeGap: Number(defaults.mergeGap),
      minAction: Number(defaults.minAction),
      retryPrompt: String(defaults.retryPrompt ?? ''),
      outputLimitRetryPrompt: String(defaults.outputLimitRetryPrompt ?? ''),
      invalidTimestampPrompt: String(defaults.invalidTimestampPrompt ?? ''),
    },
  };
}

function nameOf(path: string): string {
  return path.split('/').pop() ?? path;
}

function colourFor(id: number): string {
  return RUN_COLOURS[(id - 1) % RUN_COLOURS.length];
}

/** The chunk boundaries of a run, from its model calls, in seconds. */
function boundariesOf(calls: AiTestCall[]): number[] {
  return [...new Set(calls.flatMap((call) => [call.chunkStart, call.chunkEnd]))].sort((a, b) => a - b);
}

/** The length the axis needs. The video's own length when every run has one; otherwise the furthest clip end, which is marked as estimated. */
function spanOf(runs: TestRun[]): { seconds: number; estimated: boolean } {
  const known = runs.map((run) => run.result.duration).filter((seconds): seconds is number => seconds != null && seconds > 0);
  if (runs.length > 0 && known.length === runs.length) return { seconds: Math.max(...known), estimated: false };
  const furthest = Math.max(0, ...runs.flatMap((run) => run.result.intervals.map(([, end]) => end)));
  return { seconds: Math.max(furthest, ...known, 0), estimated: true };
}

function rowOf(run: TestRun): TimelineRow {
  return { key: run.id, label: `Run ${run.id}: ${nameOf(run.video)}`, color: colourFor(run.id), intervals: run.result.intervals, chunks: boundariesOf(run.result.calls) };
}

/** One model call: its chunk, how many retries it took (none on the first call), what the model answered and what could be read from it. */
function CallLog({ call }: { call: AiTestCall }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl bg-fill-2 p-3">
      <p className="text-small font-semibold">Chunk {call.chunkStart}s to {call.chunkEnd}s</p>
      {call.attempt > 0 ? <p className="text-small text-text-2">Retry {call.attempt}</p> : null}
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
        <dt className="text-text-2">Padding before</dt><dd>{settings.paddingBefore}s</dd>
        <dt className="text-text-2">Padding after</dt><dd>{settings.paddingAfter}s</dd>
        <dt className="text-text-2">Join closer than</dt><dd>{settings.mergeGap}s</dd>
        <dt className="text-text-2">Drop shorter than</dt><dd>{settings.minAction}s</dd>
        <dt className="text-text-2">Cut points</dt><dd>{CUT_POINTS_LABELS[result.cutPoints]}</dd>
      </dl>
      <div className="flex flex-col gap-1">
        <p className="text-small text-text-2">Prompt</p>
        <pre className="whitespace-pre-wrap break-words rounded-xl bg-fill-2 p-3 font-mono text-caption">{form.prompt}</pre>
      </div>
      <div className="flex flex-col gap-1">
        <p className="text-small text-text-2">Variables and retry prompts</p>
        <pre className="whitespace-pre-wrap break-words rounded-xl bg-fill-2 p-3 font-mono text-caption">
          {[form.variablesText, settings.retryPrompt, settings.outputLimitRetryPrompt, settings.invalidTimestampPrompt].join('\n\n')}
        </pre>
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
  const [selected, setSelected] = useState<Set<number>>(() => new Set());
  const [seek, setSeek] = useState<{ at: number; nonce: number } | null>(null);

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

  const patchSettings = (changes: Partial<TestForm['settings']>) => setForm((current) => current && { ...current, settings: { ...current.settings, ...changes } });

  const numeric = (label: string, key: NumericSetting, step = 'any') => (
    <FormField label={label} type="number" step={step} value={form?.settings[key] ?? ''} onChange={(event) => patchSettings({ [key]: Number(event.target.value) })} />
  );

  /** Allows the folder the video is in, then sets the video. A folder the server refuses leaves no video chosen, so nothing stale is previewed or run. */
  const chooseVideo = async (path: string) => {
    setError(null);
    try {
      await api.allowVideoFolder(path.slice(0, path.lastIndexOf('/')) || '/');
      setVideo(path);
    } catch (failure) {
      setVideo(null);
      setError(failure instanceof Error ? failure.message : 'The video folder could not be allowed');
    }
  };

  const toggleSelected = (id: number) =>
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const seekTo = (at: number) => setSeek((previous) => ({ at, nonce: (previous?.nonce ?? 0) + 1 }));

  const run = async () => {
    if (!form || !video) return;
    const used: TestForm = { ...form, settings: { ...form.settings } };
    setRunning(true);
    setError(null);
    try {
      const body: AiTestRequest = { video, model: used.model, prompt: used.prompt, settings: { ...used.settings, variables: parseVariables(used.variablesText) } };
      const result = await api.aiTestRun(body);
      setRuns((previous) => [...previous, { id: previous.length + 1, video, form: used, result }]);
    } catch (failure) {
      // A refused run (a bad video or an unknown variable) is logged as a run with its error, as well as shown above the timeline.
      const message = failure instanceof Error ? failure.message : 'The test could not run';
      setError(message);
      const refused: AiTestResult = { video, duration: null, intervals: [], calls: [], cutPoints: 'always_send', error: message };
      setRuns((previous) => [...previous, { id: previous.length + 1, video, form: used, result: refused }]);
    } finally {
      setRunning(false);
    }
  };

  const selectedRuns = runs.filter((past) => selected.has(past.id));
  const comparison = spanOf(selectedRuns);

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
              {NUMBER_FIELDS.map((field) => numeric(field.label, field.key, field.step))}
              <p className="col-span-2 text-caption text-text-3">Test runs always send the clip to the model, so cut points have no effect here.</p>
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

            {[
              { id: 'ai-test-variables', label: 'Variables', helper: 'One NAME = value per line.', value: form.variablesText, onChange: (variablesText: string) => setForm({ ...form, variablesText }) },
              { id: 'ai-test-retry', label: 'Retry prompt', value: form.settings.retryPrompt, onChange: (retryPrompt: string) => patchSettings({ retryPrompt }) },
              { id: 'ai-test-output-limit', label: 'Output-limit retry prompt', value: form.settings.outputLimitRetryPrompt, onChange: (outputLimitRetryPrompt: string) => patchSettings({ outputLimitRetryPrompt }) },
              { id: 'ai-test-invalid', label: 'Invalid timestamp prompt', helper: '{{PROBLEMS}} lists the bad timestamps.', value: form.settings.invalidTimestampPrompt, onChange: (invalidTimestampPrompt: string) => patchSettings({ invalidTimestampPrompt }) },
            ].map((area) => (
              <div key={area.id} className="flex flex-col gap-1.5">
                <label htmlFor={area.id} className="font-sans text-caption font-semibold text-text-2">{area.label}</label>
                <textarea
                  id={area.id}
                  rows={area.id === 'ai-test-variables' ? 3 : 2}
                  value={area.value}
                  onChange={(event) => area.onChange(event.target.value)}
                  className="w-full rounded-[10px] border-0 bg-fill-2 px-3 py-2 font-mono text-caption focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/40"
                />
                {area.helper ? <p className="text-caption text-text-3">{area.helper}</p> : null}
              </div>
            ))}

            <div className="flex items-center gap-3">
              <Button variant="primary" icon={<Play size={15} aria-hidden="true" />} disabled={!video || running} onClick={() => void run()}>
                {running ? 'Running…' : 'Run'}
              </Button>
            </div>
            {error ? <p role="alert" className="text-small text-bad">{error}</p> : null}

            <div className="flex flex-col gap-4">
              <h2 className="text-small font-semibold">Timeline</h2>
              <AiTestPreview src={video ? aiTestVideoUrl(video) : null} seek={seek} />
              {runs.length === 0 ? <p className="text-small text-text-3">No runs yet.</p> : null}
              {selectedRuns.length > 0 ? (
                <section aria-label="Comparison" className="flex flex-col gap-2 rounded-2xl border border-line p-4">
                  <p className="text-small font-semibold">Comparing {selectedRuns.length} {selectedRuns.length === 1 ? 'run' : 'runs'}</p>
                  <AiTestTimeline rows={selectedRuns.map(rowOf)} seconds={comparison.seconds} estimated={comparison.estimated} onSeek={seekTo} />
                </section>
              ) : null}
              {runs.map((past) => {
                const span = spanOf([past]);
                return (
                  <div key={past.id} className="flex items-start gap-3">
                    <input
                      type="checkbox"
                      aria-label={`Compare run ${past.id}`}
                      checked={selected.has(past.id)}
                      onChange={() => toggleSelected(past.id)}
                      className="mt-2 h-4 w-4 accent-primary"
                    />
                    <div className="min-w-0 flex-1">
                      <AiTestTimeline rows={[rowOf(past)]} seconds={span.seconds} estimated={span.estimated} onSeek={seekTo} />
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="flex flex-col gap-4">
              <h2 className="text-small font-semibold">Session log</h2>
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
              setPicking(false);
              void chooseVideo(path);
            }}
            onClose={() => setPicking(false)}
          />
        ) : null}
      </div>
    </dialog>
  );
}
