/** A settings form drawn from a stage's JSON schema, so a new stage needs no web change. */
export type FieldKind = 'boolean' | 'number' | 'integer' | 'choice' | 'text' | 'list' | 'pairs' | 'widget' | 'readonly';

export interface Field {
  name: string;
  label: string;
  kind: FieldKind;
  choices: string[];
  /** Empty is allowed and stored as null: a choice reads "Ask each time", a number reads "No limit". */
  nullable: boolean;
  /** Long text (over 200 characters) is drawn as a textarea. */
  multiline: boolean;
  /** One line under the label, from the server's description. */
  help: string;
  min?: number;
  max?: number;
  defaultValue: unknown;
  /** For kind 'widget': the name of the custom control the server asked for, for example postiz_folder. */
  widget?: string;
  /** Size shortcuts: each names the settings it fills in (width, height) with a label. */
  presets?: Preset[];
  /** Labelled values, drawn as icon buttons with a caption for the chosen one. */
  options?: FieldOption[];
  /** The field is shown only while another field has this value. */
  showWhen?: { field: string; equals: unknown };
}

export interface Preset {
  label: string;
  /** The setting names and the numbers a click writes, for example width and height. */
  values: Record<string, number>;
}

export interface FieldOption {
  value: string;
  label: string;
  caption: string;
}

type Prop = Record<string, unknown>;

const labelOf = (name: string): string => {
  const words = name.replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const strings = (value: unknown): string[] | null => (Array.isArray(value) && value.every((v) => typeof v === 'string') ? (value as string[]) : null);

const presetsOf = (value: unknown): Preset[] | undefined => {
  if (!Array.isArray(value)) return undefined;
  const found = value.flatMap((item): Preset[] => {
    if (typeof item !== 'object' || item === null || typeof (item as Prop).label !== 'string') return [];
    const { label, ...rest } = item as Prop;
    const values = Object.fromEntries(Object.entries(rest).filter(([, number]) => typeof number === 'number')) as Record<string, number>;
    return Object.keys(values).length > 0 ? [{ label: label as string, values }] : [];
  });
  return found.length > 0 ? found : undefined;
};

const optionsOf = (value: unknown): FieldOption[] | undefined => {
  if (!Array.isArray(value)) return undefined;
  const found = value.flatMap((item): FieldOption[] => {
    const option = item as Prop;
    return typeof option === 'object' && option !== null && typeof option.value === 'string' && typeof option.label === 'string'
      ? [{ value: option.value, label: option.label, caption: typeof option.caption === 'string' ? option.caption : '' }]
      : [];
  });
  return found.length > 0 ? found : undefined;
};

const showWhenOf = (value: unknown): Field['showWhen'] => {
  const rule = value as Prop | null;
  return rule && typeof rule === 'object' && typeof rule.field === 'string' ? { field: rule.field, equals: rule.equals } : undefined;
};

function fieldOf(name: string, prop: Prop): Field {
  return { ...kindOf(name, prop), presets: presetsOf(prop.presets), options: optionsOf(prop.options), showWhen: showWhenOf(prop.showWhen) };
}

function kindOf(name: string, prop: Prop): Field {
  const base: Field = { name, label: typeof prop.title === 'string' ? prop.title : labelOf(name), kind: 'readonly', choices: [], nullable: false, multiline: false, help: typeof prop.description === 'string' ? prop.description : '', defaultValue: prop.default };
  if (typeof prop.widget === 'string') return { ...base, kind: 'widget', widget: prop.widget };
  let shape = prop;
  const options = Array.isArray(prop.anyOf) ? (prop.anyOf as Prop[]) : null;
  if (options) {
    const rest = options.filter((o) => o.type !== 'null');
    if (rest.length !== 1 || rest.length === options.length) return base;
    shape = rest[0];
    base.nullable = true;
  }
  const choices = strings(shape.enum);
  if (choices) return { ...base, kind: 'choice', choices };
  if (shape.type === 'boolean') return { ...base, kind: 'boolean' };
  if (shape.type === 'integer' || shape.type === 'number') {
    const min = typeof shape.minimum === 'number' ? shape.minimum : undefined;
    const max = typeof shape.maximum === 'number' ? shape.maximum : undefined;
    return { ...base, kind: shape.type, min, max };
  }
  if (shape.type === 'string' && !base.nullable) return { ...base, kind: 'text', multiline: typeof shape.maxLength === 'number' && shape.maxLength > 200 };
  if (shape.type === 'object' && !base.nullable && (shape.additionalProperties as Prop | undefined)?.type === 'string') return { ...base, kind: 'pairs' };
  if (shape.type === 'array' && strings([(shape.items as Prop | undefined)?.type === 'string' ? 'x' : 1]) && !base.nullable) return { ...base, kind: 'list' };
  return base;
}

/** Whether a field shows for these settings: always, unless it is tied to another field's value. */
export function isShown(field: Field, fields: Field[], settings: Record<string, unknown>): boolean {
  if (!field.showWhen) return true;
  const other = fields.find((item) => item.name === field.showWhen?.field);
  const value = settings[field.showWhen.field] ?? other?.defaultValue;
  return value === field.showWhen.equals;
}

export function fieldsOf(schema: Record<string, unknown>): Field[] {
  const props = (schema.properties ?? {}) as Record<string, Prop>;
  return Object.entries(props).filter(([, prop]) => prop.hidden !== true).map(([name, prop]) => fieldOf(name, prop));
}

/** The text a field shows for a stored value. */
/** Shows the saved value, or the field's default when the step was saved without one. A cleared (null) value stays empty. */
export function toText(field: Field, value: unknown): string {
  const shown = value === undefined ? field.defaultValue : value;
  if (shown === null || shown === undefined) return '';
  if (field.kind === 'list' && Array.isArray(shown)) return shown.join(', ');
  return String(shown);
}

export type Parsed = { value: unknown } | { error: string };

const HEX_COLOUR = /^#[0-9a-fA-F]{6}$/;
const PLAIN_NUMBER = /^-?\d+(\.\d+)?$/;

/** The stored value for what the user typed, or a plain message saying what is wrong. */
export function fromText(field: Field, text: string): Parsed {
  const trimmed = text.trim();
  if (field.kind === 'number' || field.kind === 'integer') {
    if (trimmed === '') return field.nullable ? { value: null } : { error: 'Enter a number' };
    if (!PLAIN_NUMBER.test(trimmed)) return { error: 'Use a number like 45 or 30.5' };
    const value = Number(trimmed);
    if (field.kind === 'integer' && !Number.isInteger(value)) return { error: 'Use a whole number' };
    if (field.min !== undefined && value < field.min) return { error: `At least ${field.min}` };
    if (field.max !== undefined && value > field.max) return { error: `At most ${field.max}` };
    return { value };
  }
  if (field.kind === 'list') {
    return { value: trimmed === '' ? [] : trimmed.split(',').map((part) => part.trim()).filter((part) => part !== '') };
  }
  if (field.kind === 'widget' && field.widget === 'color') return HEX_COLOUR.test(trimmed) ? { value: trimmed } : { error: 'Use a colour like #1a2b3c' };
  if (field.kind === 'choice') return { value: trimmed === '' ? null : trimmed };
  return { value: text };
}

/** Settings for a new step: each field's own default (null defaults are left out, as the server does). */
export function defaultsOf(schema: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const field of fieldsOf(schema)) if (field.defaultValue !== null && field.defaultValue !== undefined) out[field.name] = field.defaultValue;
  return out;
}

/** One line of what a step is set to, e.g. "Max length 900". Empty when nothing is set. */
export function summaryOf(info: { settingsSchema: Record<string, unknown> }, step: { settings: Record<string, unknown> }): string {
  return fieldsOf(info.settingsSchema).flatMap((field) => {
    const value = step.settings[field.name];
    if (value === undefined || value === null || field.kind === 'readonly' || field.kind === 'widget') return [];
    if (field.kind === 'boolean') return value === true ? [field.label] : [];
    return [`${field.label} ${toText(field, value).replace(/_/g, ' ')}`];
  }).join(' · ');
}
