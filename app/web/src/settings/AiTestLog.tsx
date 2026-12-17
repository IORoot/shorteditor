import type { AiTestAttempt, AiTestCall, AiTestMessage, AiTestResult, AiTestSettings } from './lib/api';

/** Everything one test run sends, as the form held it when the run started. The variables are kept as the text typed. */
export interface TestForm {
  model: string;
  prompt: string;
  variablesText: string;
  settings: Omit<AiTestSettings, 'variables'>;
}

export interface TestRun {
  id: number;
  video: string;
  form: TestForm;
  result: AiTestResult;
}

export function nameOf(path: string): string {
  return path.split('/').pop() ?? path;
}

/** The label of each cut points value, as the run log shows what the run used. */
const CUT_POINTS_LABELS: Record<AiTestResult['cutPoints'], string> = {
  use_stored: 'Use stored',
  always_send: 'Always send (test runs always send the clip)',
};

/** One model attempt in the log: a model call's attempt, or a call that failed before any send (response null). */
interface Attempt {
  number: number;
  call: AiTestCall;
  response: AiTestAttempt | null;
}

/** Every attempt of a run in order, numbered from 1. A call that made no send still gets a row, so its error is logged. */
function attemptsOf(calls: AiTestCall[]): Attempt[] {
  const attempts: Attempt[] = [];
  for (const call of calls) {
    if (call.responses.length === 0) attempts.push({ number: attempts.length + 1, call, response: null });
    for (const response of call.responses) attempts.push({ number: attempts.length + 1, call, response });
  }
  return attempts;
}

/** The attempt's error: its own failed send, or the call's when the call made no send. */
function errorOf({ call, response }: Attempt): string | null {
  return response ? response.error : call.error;
}

/** One line for the row: the attempt, its chunk, and what it found or the error. */
function summaryOf(attempt: Attempt): string {
  const { number, call, response } = attempt;
  const error = errorOf(attempt);
  const outcome = error ?? `${response?.intervals.length ?? 0} intervals`;
  const retry = call.attempt > 0 ? `, video retry ${call.attempt}` : '';
  return `Attempt ${number}: chunk ${call.chunkStart}s to ${call.chunkEnd}s${retry}: ${outcome}`;
}

/** A message as the model was sent it: the text as sent, and each piece of media described rather than shown. */
function MessageView({ message }: { message: AiTestMessage }) {
  const parts: { key: string; text?: string; media?: string }[] =
    typeof message.content === 'string'
      ? [{ key: 'text', text: message.content }]
      : message.content.map((part, index) => (part.type === 'text' ? { key: `${index}`, text: part.text } : { key: `${index}`, media: `[${part.type}: ${part.description}]` }));
  return (
    <div className="flex flex-col gap-1">
      <p className="text-caption font-semibold text-text-2">{message.role}</p>
      {parts.map((part) =>
        part.text !== undefined ? (
          <pre key={part.key} className="whitespace-pre-wrap break-words rounded-xl bg-fill-2 p-3 font-mono text-caption">{part.text}</pre>
        ) : (
          <p key={part.key} className="text-caption text-text-3">{part.media}</p>
        ),
      )}
    </div>
  );
}

/** One attempt, collapsed to its summary line until it is opened. */
function AttemptRow({ attempt }: { attempt: Attempt }) {
  const { response } = attempt;
  const error = errorOf(attempt);
  return (
    <details className="rounded-xl bg-fill-2 px-3 py-2">
      <summary className="cursor-pointer text-small font-semibold">{summaryOf(attempt)}</summary>
      <div className="mt-3 flex flex-col gap-3">
        <section className="flex flex-col gap-2">
          <p className="text-small text-text-2">Request as sent</p>
          {response?.request.map((message, index) => <MessageView key={index} message={message} />) ?? <p className="text-small text-text-3">Nothing was sent.</p>}
        </section>
        <section className="flex flex-col gap-1">
          <p className="text-small text-text-2">Raw response{response?.finish ? ` (${response.finish})` : ''}</p>
          {response?.text != null ? <pre className="whitespace-pre-wrap break-words rounded-xl bg-surface p-3 font-mono text-caption">{response.text}</pre> : <p className="text-small text-text-3">No response.</p>}
        </section>
        <section className="flex flex-col gap-1">
          <p className="text-small text-text-2">Parsed JSON</p>
          {response?.sections ? <pre className="whitespace-pre-wrap break-words rounded-xl bg-surface p-3 font-mono text-caption">{JSON.stringify(response.sections, null, 2)}</pre> : <p className="text-small text-text-3">No readable JSON.</p>}
        </section>
        <section className="flex flex-col gap-1">
          <p className="text-small text-text-2">Intervals in clip seconds</p>
          {response && response.intervals.length > 0 ? (
            <ul className="flex flex-col gap-0.5 text-small">
              {response.intervals.map(([start, end]) => (
                <li key={`${start}-${end}`}>{start}s to {end}s</li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-text-3">No intervals.</p>
          )}
        </section>
        {error ? <p className="text-small text-bad">{error}</p> : null}
      </div>
    </details>
  );
}

/** One run in the log: its settings snapshot collapsed at the top, then one row per attempt. */
function RunEntry({ run }: { run: TestRun }) {
  const { form, result } = run;
  const { settings } = form;
  const attempts = attemptsOf(result.calls);
  return (
    <section aria-label={`Run ${run.id}`} className="flex flex-col gap-3 rounded-2xl border border-line p-4">
      <h3 className="text-small font-semibold">Run {run.id}: {nameOf(run.video)}</h3>
      <details className="rounded-xl bg-fill-2 px-3 py-2">
        <summary className="cursor-pointer text-small font-semibold">Settings and prompt</summary>
        <div className="mt-3 flex flex-col gap-3">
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
            <pre className="whitespace-pre-wrap break-words rounded-xl bg-surface p-3 font-mono text-caption">{form.prompt}</pre>
          </div>
          <div className="flex flex-col gap-1">
            <p className="text-small text-text-2">Variables and retry prompts</p>
            <pre className="whitespace-pre-wrap break-words rounded-xl bg-surface p-3 font-mono text-caption">
              {[form.variablesText, settings.retryPrompt, settings.outputLimitRetryPrompt, settings.noSectionsRetryPrompt, settings.invalidTimestampPrompt].join('\n\n')}
            </pre>
          </div>
        </div>
      </details>
      {attempts.length > 0 ? (
        <div className="flex flex-col gap-2">
          {attempts.map((attempt) => <AttemptRow key={attempt.number} attempt={attempt} />)}
        </div>
      ) : (
        <p className="text-small text-text-3">No model calls.</p>
      )}
      {result.error ? <p className="text-small text-bad">{result.error}</p> : null}
    </section>
  );
}

/** The session log: one entry per run, newest last. Every attempt starts collapsed. Kept only while the modal is open. */
export function AiTestLog({ runs }: { runs: TestRun[] }) {
  if (runs.length === 0) return <p className="text-small text-text-3">No runs yet.</p>;
  return (
    <div className="flex flex-col gap-4">
      {runs.map((run) => <RunEntry key={run.id} run={run} />)}
    </div>
  );
}
