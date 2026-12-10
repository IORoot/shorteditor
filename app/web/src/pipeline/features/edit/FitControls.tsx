import type { ReactNode } from 'react';
import { FormField } from '../../../shared/components/ui/FormField';
import type { Field, FieldOption, Preset } from '../../lib/schemaForm';

const LABEL = 'font-sans text-caption font-semibold text-text-2';
const HELP = 'text-caption text-text-3';

/** One button of a row: a picture on top, text beneath. The chosen one has the primary border. */
function ChoiceButton({ name, selected, onClick, children }: { name: string; selected: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      aria-label={name}
      onClick={onClick}
      className={`flex min-w-0 flex-1 flex-col items-center gap-1.5 rounded-xl border-2 px-2 py-2.5 transition-colors hover:border-primary ${selected ? 'border-primary bg-accent-soft text-primary' : 'border-transparent bg-fill-2 text-text-2'}`}
    >
      {children}
    </button>
  );
}

const BOX = 36;

/** The frame outline at the preset's true shape, inside a square box so the buttons line up. */
function PresetFrame({ width, height }: { width: number; height: number }) {
  const scale = BOX / Math.max(width, height);
  return (
    <span className="grid place-items-center" style={{ width: BOX, height: BOX }} aria-hidden="true">
      <span data-testid="preset-frame" className="rounded-[3px] border-2 border-current" style={{ width: Math.round(width * scale * 10) / 10, height: Math.round(height * scale * 10) / 10 }} />
    </span>
  );
}

export interface PresetRowProps {
  label: string;
  presets: Preset[];
  /** What the fields hold now, by setting name. */
  current: Record<string, unknown>;
  onPick: (values: Record<string, number>) => void;
}

/** Size buttons above Width and Height. A click fills in the numbers; which one looks selected follows the numbers. */
export function PresetRow({ label, presets, current, onPick }: PresetRowProps) {
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-2">
      {presets.map((preset) => {
        const { width, height } = preset.values;
        const size = `${width}×${height}`;
        const selected = Object.entries(preset.values).every(([name, value]) => current[name] === value);
        return (
          <ChoiceButton key={preset.label} name={`${preset.label} ${size}`} selected={selected} onClick={() => onPick(preset.values)}>
            <PresetFrame width={width} height={height} />
            <span className="max-w-full truncate text-caption font-semibold">{preset.label}</span>
            <span className="text-caption font-normal text-text-3">{size}</span>
          </ChoiceButton>
        );
      })}
    </div>
  );
}

const FRAME = <rect x="1" y="1" width="26" height="38" rx="3" />;
const CLIP = <rect x="1" y="13" width="26" height="14" fill="currentColor" stroke="none" />;

/** What each fit does to a wide clip in a tall frame. The frame outline is drawn over every one. */
const FIT_SHAPES: Record<string, ReactNode> = {
  // the clip is scaled up past the frame: the dashed parts are cut off
  crop: (
    <>
      <rect x="-5" y="1" width="38" height="38" strokeDasharray="2 2" strokeWidth="1" opacity="0.5" />
      <rect x="1" y="1" width="26" height="38" rx="3" fill="currentColor" fillOpacity="0.8" stroke="none" />
    </>
  ),
  // the whole clip, over a blurred, enlarged copy of itself that fills the frame
  blur: (
    <>
      <defs>
        <filter id="fit-icon-blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.5" /></filter>
        <clipPath id="fit-icon-frame"><rect x="1" y="1" width="26" height="38" rx="3" /></clipPath>
      </defs>
      <g clipPath="url(#fit-icon-frame)">
        <rect x="-4" y="-4" width="36" height="48" fill="currentColor" fillOpacity="0.55" stroke="none" filter="url(#fit-icon-blur)" />
      </g>
      {CLIP}
    </>
  ),
  // the whole clip, with plain solid bars above and below
  contain: (
    <>
      <rect x="1" y="1" width="26" height="12" rx="3" fill="currentColor" fillOpacity="0.35" stroke="none" />
      <rect x="1" y="27" width="26" height="12" rx="3" fill="currentColor" fillOpacity="0.35" stroke="none" />
      {CLIP}
    </>
  ),
  // the clip is squashed to the frame: the dashed band is its true shape
  stretch: (
    <>
      <rect x="1" y="1" width="26" height="38" rx="3" fill="currentColor" fillOpacity="0.8" stroke="none" />
      <rect x="1" y="13" width="26" height="14" stroke="white" strokeWidth="1" strokeDasharray="2 2" />
      <path d="M14 5v8M14 5l-3 3M14 5l3 3M14 35v-8M14 35l-3-3M14 35l3-3" stroke="white" />
    </>
  ),
};

function FitIcon({ value }: { value: string }) {
  return (
    <svg width="38" height="40" viewBox="-5 0 38 40" fill="none" aria-hidden="true" stroke="currentColor" strokeWidth="1.5">
      {FIT_SHAPES[value]}
      {FRAME}
    </svg>
  );
}

export interface FitRowProps {
  field: Field;
  options: FieldOption[];
  value: string;
  onChange: (value: string) => void;
}

/** The labelled values of a field as icon buttons, with a line under them about the chosen one. */
export function FitRow({ field, options, value, onChange }: FitRowProps) {
  const chosen = options.find((option) => option.value === value);
  return (
    <div className="flex flex-col gap-1.5">
      <span className={LABEL}>{field.label}</span>
      <div role="radiogroup" aria-label={field.label} className="flex gap-2">
        {options.map((option) => (
          <ChoiceButton key={option.value} name={option.label} selected={option.value === value} onClick={() => onChange(option.value)}>
            <FitIcon value={option.value} />
            <span className="text-caption font-semibold">{option.label}</span>
          </ChoiceButton>
        ))}
      </div>
      {chosen?.caption ? <span className={HELP}>{chosen.caption}</span> : field.help ? <span className={HELP}>{field.help}</span> : null}
    </div>
  );
}

export interface ColorFieldProps {
  field: Field;
  /** The saved colour, always a valid hex. */
  value: string;
  /** What is typed in the box, which may not be a colour yet. */
  draft: string | undefined;
  error: string | undefined;
  onText: (text: string) => void;
}

/** A swatch that opens the colour picker, and a hex box. Both write through the same text. */
export function ColorField({ field, value, draft, error, onText }: ColorFieldProps) {
  return (
    <div className="flex items-end gap-3">
      <input
        type="color"
        aria-label={`${field.label} swatch`}
        value={value}
        onChange={(event) => onText(event.target.value)}
        className="h-9 w-12 shrink-0 cursor-pointer rounded-[10px] border-0 bg-fill-2 p-1"
      />
      <FormField className="flex-1" label={field.label} id={`f-${field.name}`} value={draft ?? value} error={error} helper={field.help || undefined} onChange={(event) => onText(event.target.value)} />
    </div>
  );
}
