import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { FormField } from '../ui/FormField';
import { SegmentedControl } from '../ui/SegmentedControl';
import { Toggle } from '../ui/Toggle';
import { fieldsOf, isShown, toText, type Field } from '../../lib/schemaForm';
import { ColorField, FitRow, PresetRow } from './FitControls';
import { PairsEditor } from './PairsEditor';
import { PostizChannelsField, PostizFolderField, PostizPipelineField, type ChannelChoice } from './PostizPickers';
import { iconOf } from '../../lib/stageMeta';
import type { StageInfo, StageStep } from '../../lib/types';

export interface StageSettingsProps {
  step: StageStep;
  info: StageInfo | undefined;
  position: number;
  total: number;
  /** Text the user is typing, by field name, with its problem if any. */
  drafts: Record<string, string>;
  problems: Record<string, string>;
  onText: (field: Field, text: string) => void;
  onValue: (field: Field, value: unknown) => void;
  onToggle: (enabled: boolean) => void;
  onRemove: () => void;
}

/** The label above every control, the same for every kind of field. */
const LABEL = 'font-sans text-caption font-semibold text-text-2';
const HELP = 'text-caption text-text-3';

/** "drop_shortest" reads as "Drop shortest". */
const sentence = (choice: string): string => {
  const words = choice.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
};

/** The pipeline each channels field follows: the overflow section has its own pipeline and channels. */
const CHANNELS_PIPELINE: Record<string, string> = { channels: 'pipelineId', overflowChannels: 'overflowPipelineId' };

/** Short fields (numbers, one-line text, lists) share a row two across; everything else takes the full width. */
const isShort = (field: Field): boolean => field.kind === 'number' || field.kind === 'integer' || field.kind === 'list' || (field.kind === 'text' && !field.multiline);

export function StageSettings({ step, info, position, total, drafts, problems, onText, onValue, onToggle, onRemove }: StageSettingsProps) {
  const title = info?.title ?? 'Missing stage';
  const Icon = iconOf(step.key);
  const schemaFields = info ? fieldsOf(info.settingsSchema) : [];
  const isOverflow = (field: Field) => field.name.startsWith('overflow');
  const overflowFields = schemaFields.filter(isOverflow);
  return (
    <>
    <section aria-label="Settings" className="flex flex-col gap-5 rounded-[14px] bg-surface p-5">
      <header className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-accent-soft text-primary">
            <Icon size={18} aria-hidden="true" />
          </span>
          <div className="flex min-w-0 flex-col">
            <h2 className="truncate text-h3 font-semibold">{title}</h2>
            <span className={HELP}>Step {position} of {total}</span>
          </div>
        </div>
        <Toggle label={`Use ${title}`} checked={step.enabled} onChange={onToggle} />
      </header>
      {info ? null : (
        <>
          <p className="text-small text-text-2">There is no stage called {step.key} any more. Remove it, or restore its file.</p>
          <pre className="overflow-x-auto rounded-xl bg-fill-2 p-3 font-mono text-caption">{JSON.stringify(step.settings, null, 2)}</pre>
        </>
      )}
      {info ? (
        <div className="flex flex-col gap-5 border-t border-fill-2 pt-5">
          {fieldRows(schemaFields.filter((field) => !isOverflow(field)), step, drafts, problems, onText, onValue)}
        </div>
      ) : null}
      <div className="flex justify-end border-t border-fill-2 pt-4">
        <button type="button" aria-label={`Remove ${title}`} onClick={onRemove} className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-small font-medium text-bad hover:bg-bad-soft">
          <X size={14} aria-hidden="true" />
          Remove stage
        </button>
      </div>
    </section>
    {overflowFields.length > 0 ? (
      <section aria-label="Overflow parts" className="flex flex-col gap-5 rounded-[14px] bg-surface p-5">
        <header className="flex flex-col gap-1">
          <h2 className="text-h3 font-semibold">Overflow parts</h2>
          <span className={HELP}>Part 2 onward of a split video. Each part card uses these settings.</span>
        </header>
        <div className="flex flex-col gap-5 border-t border-fill-2 pt-5">
          {fieldRows(overflowFields, step, drafts, problems, onText, onValue)}
        </div>
      </section>
    ) : null}
    </>
  );
}

/** The named parts of a folder regex (Python (?P<name>...) or (?<name>...)), in the order written. */
export function regexGroupNames(pattern: string): string[] {
  const names: string[] = [];
  for (const match of pattern.matchAll(/\(\?P?<([A-Za-z_]\w*)>/g)) {
    if (!names.includes(match[1])) names.push(match[1]);
  }
  return names;
}

/** The caption tags available for this pattern: the built-in ones, then the regex's named parts. */
function CaptionTags({ pattern }: { pattern: string }) {
  const tags = ['name', 'id', 'date', ...regexGroupNames(pattern).filter((name) => !['name', 'id', 'date'].includes(name))];
  return (
    <div className="flex flex-col gap-1.5">
      <span className={HELP}>Caption tags</span>
      <div className="flex flex-wrap gap-1.5">
        {tags.map((tag) => (
          <code key={tag} className="rounded-lg bg-accent-soft px-2 py-1 font-mono text-caption font-medium text-primary">{`{{${tag}}}`}</code>
        ))}
      </div>
    </div>
  );
}

/** How a card's own settings show against the pipeline: a field that differs is marked, and can be reset alone. */
export interface FieldMarks {
  changed: (field: Field) => boolean;
  onReset: (field: Field) => void;
}

/** Lays the fields out top to bottom, pairing the short ones side by side. With marks, a changed field is marked and gets its reset. */
export function fieldRows(fields: Field[], step: StageStep, drafts: Record<string, string>, problems: Record<string, string>, onText: (field: Field, text: string) => void, onValue: (field: Field, value: unknown) => void, marks?: FieldMarks): ReactNode[] {
  const view = (field: Field): ReactNode => {
    const shown = renderField(field, step, drafts, problems, onText, onValue);
    if (!marks || !marks.changed(field)) return shown;
    return (
      <div key={field.name} className="flex flex-col gap-1.5 rounded-[14px] border border-accent/40 bg-accent-soft/40 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-caption font-semibold text-primary">Changed for this card</span>
          <button type="button" aria-label={`Reset ${field.label} to pipeline`} onClick={() => marks.onReset(field)} className="text-caption font-semibold text-accent hover:underline">Reset</button>
        </div>
        {shown}
      </div>
    );
  };
  const rows: ReactNode[] = [];
  let pair: Field[] = [];
  let presetsShown = false;
  const presetRow = (field: Field): ReactNode => {
    const names = Object.keys(field.presets?.[0]?.values ?? {});
    const current = Object.fromEntries(names.map((name) => [name, problems[name] ? undefined : (step.settings[name] ?? fields.find((item) => item.name === name)?.defaultValue)]));
    const pick = (values: Record<string, number>) => {
      for (const [name, value] of Object.entries(values)) {
        const target = fields.find((item) => item.name === name);
        if (target) onValue(target, value);
      }
    };
    return <PresetRow key={`presets-${field.name}`} label="Size presets" presets={field.presets ?? []} current={current} onPick={pick} />;
  };
  const flush = () => {
    if (pair.length === 0) return;
    if (pair.length === 1) {
      rows.push(view(pair[0]));  // alone in its row, so it takes the full width
    } else {
      rows.push(
        <div key={`pair-${pair[0].name}`} className="grid grid-cols-2 gap-4">
          {pair.map((field) => view(field))}
        </div>,
      );
    }
    pair = [];
  };
  for (const field of fields.filter((item) => isShown(item, fields, step.settings))) {
    if (field.presets && !presetsShown) {
      flush();
      presetsShown = true;
      rows.push(presetRow(field));
    }
    if (isShort(field)) {
      pair.push(field);
      if (pair.length === 2) flush();
    } else {
      flush();
      rows.push(view(field));
      if (field.name === 'caption') {
        // the tags under the caption follow the folder regex as it is typed, so they use the draft text
        const regex = fields.find((item) => item.name === 'sourcePattern');
        const pattern = regex ? (drafts[regex.name] ?? toText(regex, step.settings[regex.name])) : '';
        rows.push(<CaptionTags key="caption-tags" pattern={pattern} />);
      }
    }
  }
  flush();
  return rows;
}

/** A switch on the right, its label and description on the left. */
function switchRow(field: Field, checked: boolean, onChange: (on: boolean) => void): ReactNode {
  return (
    <div key={field.name} className="flex items-center justify-between gap-4">
      <div className="flex min-w-0 flex-col gap-1">
        <span className={LABEL}>{field.label}</span>
        {field.help ? <span className={HELP}>{field.help}</span> : null}
      </div>
      <Toggle label={field.label} checked={checked} onChange={onChange} />
    </div>
  );
}

function renderField(field: Field, step: StageStep, drafts: Record<string, string>, problems: Record<string, string>, onText: (field: Field, text: string) => void, onValue: (field: Field, value: unknown) => void): ReactNode {
  const value = step.settings[field.name];
  if (field.kind === 'widget' && field.widget === 'postiz_folder') {
    return <PostizFolderField key={field.name} label={field.label} help={field.help} value={(value as string | null | undefined) ?? null} onChange={(next) => onValue(field, next)} />;
  }
  if (field.kind === 'widget' && field.widget === 'postiz_pipeline') {
    return <PostizPipelineField key={field.name} label={field.label} help={field.help} value={(value as string | null | undefined) ?? null} onChange={(next) => onValue(field, next)} />;
  }
  if (field.kind === 'widget' && field.widget === 'postiz_channels') {
    return <PostizChannelsField key={field.name} label={field.label} help={field.help} value={(value ?? field.defaultValue ?? []) as ChannelChoice[]} pipelineId={(step.settings[CHANNELS_PIPELINE[field.name] ?? 'pipelineId'] as string | null | undefined) ?? null} onChange={(next) => onValue(field, next)} />;
  }
  if (field.kind === 'widget' && field.widget === 'color') {
    return <ColorField key={field.name} field={field} value={String(value ?? field.defaultValue ?? '#000000')} draft={drafts[field.name]} error={problems[field.name]} onText={(text) => onText(field, text)} />;
  }
  if (field.kind === 'pairs') {
    return <PairsEditor key={field.name} label={field.label} help={field.help} value={(value ?? field.defaultValue ?? {}) as Record<string, string>} onChange={(next) => onValue(field, next)} />;
  }
  if (field.kind === 'boolean') {
    return switchRow(field, value === undefined ? field.defaultValue === true : value === true, (on) => onValue(field, on));
  }
  if (field.kind === 'choice' && field.options) {
    return <FitRow key={field.name} field={field} options={field.options} value={String(value ?? field.defaultValue)} onChange={(next) => onValue(field, next)} />;
  }
  if (field.kind === 'choice') {
    const options = [...(field.nullable ? [{ value: '', label: 'Ask me' }] : []), ...field.choices.map((choice) => ({ value: choice, label: sentence(choice) }))];
    const current = (value as string | null | undefined) ?? (field.nullable ? '' : String(field.defaultValue));
    return (
      <div key={field.name} className="flex flex-col gap-1.5">
        <span className={LABEL}>{field.label}</span>
        <SegmentedControl label={field.label} options={options} value={current} onChange={(next) => onValue(field, next === '' ? null : next)} />
        {field.help ? <span className={HELP}>{field.help}</span> : null}
      </div>
    );
  }
  if (field.kind === 'text' && field.multiline) {
    return (
      <label key={field.name} className="flex flex-col gap-1.5">
        <span className={LABEL}>{field.label}</span>
        <textarea
          id={`f-${field.name}`}
          rows={6}
          value={drafts[field.name] ?? toText(field, value)}
          onChange={(event) => onText(field, event.target.value)}
          className="w-full rounded-[10px] bg-fill-2 px-3 py-2 font-mono text-caption focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        {problems[field.name] ? <span className="text-caption text-bad">{problems[field.name]}</span> : field.help ? <span className={HELP}>{field.help}</span> : null}
      </label>
    );
  }
  if (field.kind === 'readonly' || field.kind === 'widget') {
    return (
      <div key={field.name} className="flex flex-col gap-1.5">
        <span className={LABEL}>{field.label}</span>
        <code className="rounded-[10px] bg-fill-2 px-3 py-2 font-mono text-caption">{JSON.stringify(value ?? field.defaultValue ?? null)}</code>
        <span className={HELP}>This setting cannot be edited here yet.</span>
      </div>
    );
  }
  return (
    <FormField
      key={field.name}
      label={field.label}
      id={`f-${field.name}`}
      value={drafts[field.name] ?? toText(field, value)}
      placeholder={field.nullable ? 'No limit' : undefined}
      helper={field.help || undefined}
      error={problems[field.name]}
      onChange={(event) => onText(field, event.target.value)}
    />
  );
}
