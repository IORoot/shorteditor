import { useState } from 'react';
import { Button } from '../../../shared/components/ui/Button';
import { useLoad } from '../../../shared/hooks/useLoad';
import { fieldRows } from '../../../pipeline/features/edit/StageSettings';
import { fieldsOf, fromText, isShown, type Field } from '../../../pipeline/lib/schemaForm';
import type { ProductionApi } from '../../lib/api';
import type { StageSettingsView } from '../../lib/types';

export interface StageSettingsModalProps {
  api: Pick<ProductionApi, 'stageSettings' | 'saveStageSettings' | 'resetStageSettings'>;
  passId: number;
  stageKey: string;
  /** The stage's title, shown until its settings are read. */
  stageTitle: string;
  /** Called after a save or a reset, so the page reads the card again. */
  onChanged: () => void;
  onClose: () => void;
  /** Runs the card from this stage. Greyed out with its reason when the stage cannot be a start point. */
  runFrom?: { allowed: boolean; reason: string | null; onRun: () => void };
}

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

/** The server's field error is "<stage> setting <field>: <what is wrong>". This gives the field and the words after the colon. */
function fieldErrorOf(message: string, fields: Field[]): { field: Field; text: string } | null {
  const field = fields.find((item) => message.includes(`setting ${item.name}:`));
  if (!field) return null;
  return { field, text: message.slice(message.indexOf(': ') + 2) };
}

/** One stage's settings for one card, on top of the pipeline's. Save keeps the changes and runs nothing. */
export function StageSettingsModal({ api, passId, stageKey, stageTitle, onChanged, onClose, runFrom }: StageSettingsModalProps) {
  const view = useLoad<StageSettingsView>(() => api.stageSettings(passId, stageKey), [passId, stageKey]);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const data = view.state.status === 'ready' ? view.state.data : null;
  const title = data?.title ?? stageTitle;
  const fields = data ? fieldsOf(data.settingsSchema) : [];
  const changed = (field: Field): boolean => {
    const value = data?.fields[field.name];
    return value !== undefined && !same(value.merged, value.pipeline);
  };
  const changedCount = fields.filter(changed).length;
  // what the fields show: the card's merged values, with what has been typed since
  const shown: Record<string, unknown> = Object.fromEntries(fields.map((field) => [field.name, data?.fields[field.name]?.merged]));
  const step = { key: stageKey, enabled: true, settings: { ...shown, ...edits } };

  const forget = (names: string[]) => {
    const drop = <T,>(record: Record<string, T>): Record<string, T> => Object.fromEntries(Object.entries(record).filter(([name]) => !names.includes(name)));
    setEdits(drop);
    setDrafts(drop);
    setProblems(drop);
  };

  const onText = (field: Field, text: string) => {
    setDrafts((current) => ({ ...current, [field.name]: text }));
    const parsed = fromText(field, text);
    if ('error' in parsed) {
      setProblems((current) => ({ ...current, [field.name]: parsed.error }));
      return;
    }
    setProblems((current) => Object.fromEntries(Object.entries(current).filter(([name]) => name !== field.name)));
    setEdits((current) => ({ ...current, [field.name]: parsed.value }));
  };

  const onValue = (field: Field, value: unknown) => {
    setProblems((current) => Object.fromEntries(Object.entries(current).filter(([name]) => name !== field.name)));
    setEdits((current) => ({ ...current, [field.name]: value }));
  };

  // a reset or a save changes the card: the changes that were typed here are gone or saved
  const change = async (names: string[] | null, run: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await run();
      forget(names ?? Object.keys(edits));
      view.reload();
      onChanged();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not do that');
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    // a problem in a field another setting now hides does not block: the last good value is what saves
    const visible = (name: string) => { const field = fields.find((item) => item.name === name); return !field || isShown(field, fields, step.settings); };
    if (Object.keys(problems).some(visible)) return;
    if (Object.keys(edits).length === 0) {
      onClose();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.saveStageSettings(passId, stageKey, edits);
      onChanged();
      onClose();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : 'Could not save';
      const found = fieldErrorOf(message, fields);
      if (found) setProblems((current) => ({ ...current, [found.field.name]: found.text }));
      else setError(message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog open aria-label={`${title} settings`} className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <div className="modal-box flex w-[560px] max-w-full flex-col gap-5 rounded-3xl bg-surface p-7">
        <header className="flex flex-col gap-1">
          <h2 className="text-h3 font-semibold">{title}</h2>
          <p className="text-caption text-text-3">These settings are for this card only. The pipeline keeps its own.</p>
        </header>
        {data?.pipelineChanged ? <p className="rounded-xl bg-fill-2 px-4 py-3 text-small text-text-2">Pipeline changed since this card ran</p> : null}
        {stageKey === 'postiz_export' ? <p className="text-small text-text-2">A replace sends only the video.</p> : null}
        {view.state.status === 'loading' ? <p role="status" className="text-small text-text-3">Loading the settings…</p> : null}
        {view.state.status === 'error' ? <p role="alert" className="text-small text-bad">{view.state.message}</p> : null}
        {data && fields.length === 0 ? <p className="text-small text-text-3">This stage has no settings.</p> : null}
        {data && fields.length > 0 ? (
          <div className="flex flex-col gap-5">
            {fieldRows(fields, step, drafts, problems, onText, onValue, {
              changed,
              onReset: (field) => void change([field.name], () => api.resetStageSettings(passId, stageKey, field.name)),
            })}
          </div>
        ) : null}
        {error ? <p role="alert" className="break-words rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{error}</p> : null}
        {runFrom && !runFrom.allowed && runFrom.reason ? <p className="text-small text-text-3">{runFrom.reason}</p> : null}
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-fill-2 pt-4">
          <Button disabled={busy || changedCount === 0} onClick={() => void change(null, () => api.resetStageSettings(passId, stageKey))}>Reset all to pipeline</Button>
          <div className="flex gap-2.5">
            <Button onClick={onClose}>Cancel</Button>
            {runFrom ? <Button disabled={busy || !runFrom.allowed} onClick={runFrom.onRun}>Run from here</Button> : null}
            <Button variant="primary" disabled={busy || !data} onClick={() => void save()}>Save</Button>
          </div>
        </div>
      </div>
    </dialog>
  );
}
