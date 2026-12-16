import { FALLBACK_ID } from '../../shared/lib/workersApi';
import { DEFAULT_FOLDER_TEMPLATE } from './folderTemplate';
import { PROCESS_ON_WORKER_MODE, type Batch, type BulkCreate, type FolderPreview, type PipelineChoice, type WorkerInfo } from './types';

/** The settings every batch shares: the pipeline, where it runs and where the result goes. */
export interface SettingsForm {
  outputRoot: string;
  /** The batch's folder name under the output folder, with tags. */
  folderTemplate: string;
  runOn: string;
  pipelineId: number | null;
  /** On: the batch's cards start by themselves. Off: they wait until the batch is started. */
  autoRun: boolean;
  /** On: the folders stay on the NAS and the worker in runOn renders them. */
  processOnWorker: boolean;
}

export function defaultSettings(): SettingsForm {
  return { outputRoot: '', folderTemplate: DEFAULT_FOLDER_TEMPLATE, runOn: 'any', pipelineId: null, autoRun: false, processOnWorker: false };
}

export const PATTERN_PRESETS = [
  { id: 'date', label: 'Date first, like 2026-11-07_…', pattern: '^\\d{4}-\\d{2}-\\d{2}_.+$' },
  { id: 'any', label: 'Any folder', pattern: '^.+$' },
  { id: 'custom', label: 'Custom pattern', pattern: '' },
];

/** The "subfolders" form: one batch for the parent folder, with a card for each folder the pattern matches. */
export interface ManyForm extends SettingsForm {
  parentFolder: string;
  presetId: string;
  pattern: string;
  nameTemplate: string;
  /** The batch's name for a one-off batch. Empty means the parent folder's name. */
  batchName: string;
  /** On: the parent folder is the one card, and the pattern is not used. Off: each matching subfolder with videos is a card. */
  ignoreSubfolders: boolean;
  /** Keep watching the parent folder. The fields below are used only when this is on. */
  watching: boolean;
  /** When watching: batch the folders already there now (else they are skipped and only new ones get batches). */
  watchExisting: boolean;
  intervalMinutes: string;
  settleMinutes: string;
  maxPerCheck: string;
}

/** The "Run on" a new batch starts with. A new batch must name a worker once one is listed; "any" is kept only when there is none, or by an old batch the form does not touch. */
export const runOnFor = (runOn: string, workers: WorkerInfo[]): string =>
  workers.length === 0 || workers.some((worker) => worker.id === runOn) || (runOn === FALLBACK_ID && workers.some((worker) => worker.id !== 'local')) ? runOn : workers[0].id;

export function defaultManyForm(workers: WorkerInfo[] = []): ManyForm {
  return {
    parentFolder: '', presetId: PATTERN_PRESETS[0].id, pattern: PATTERN_PRESETS[0].pattern, nameTemplate: '{name}', batchName: '', ignoreSubfolders: false,
    ...defaultSettings(),
    runOn: runOnFor('any', workers),
    watching: false, watchExisting: false, intervalMinutes: '5', settleMinutes: '10', maxPerCheck: '20',
  };
}

/** The "Run on" values that name no worker: a batch that processes on a worker must have one of its own. */
export const notAWorker = (runOn: string): boolean => runOn === 'any' || runOn === 'local';

/** Whether the batch's settings plan to copy its clips to an SSH worker and the video back. Any worker and Fallback order need one to exist. */
export function plansWorkerCopies(batch: Pick<Batch, 'mode' | 'runOn'>, workers: ReadonlyArray<{ id: string }>): boolean {
  if (batch.mode !== PROCESS_ON_WORKER_MODE || batch.runOn === 'local') return false;
  if (batch.runOn !== 'any' && batch.runOn !== FALLBACK_ID) return true;
  return workers.some((worker) => !notAWorker(worker.id));
}

const settingsValid = (form: SettingsForm): boolean => form.pipelineId !== null && (!form.processOnWorker || !notAWorker(form.runOn));

/** A one-off batch that ignores subfolders needs no pattern: its one card is the parent folder. */
export const ignoresSubfolders = (form: ManyForm): boolean => !form.watching && form.ignoreSubfolders;

export function manyIsValid(form: ManyForm): boolean {
  const patternOk = ignoresSubfolders(form) || form.pattern.trim() !== '';
  return form.parentFolder.trim() !== '' && patternOk && settingsValid(form) && (!form.watching || watchValid(form));
}

const WHOLE_NUMBER = /^\d+$/;

/** A whole number inside the limits the server enforces, or the plain hint saying which numbers are allowed. */
export function wholeHint(text: string, min: number, max: number): string | null {
  const value = WHOLE_NUMBER.test(text.trim()) ? Number(text.trim()) : NaN;
  return value >= min && value <= max ? null : `Use a whole number from ${min} to ${max}`;
}

/** The last part of a folder path: the folder's own name. */
/** The default output folder: an "output" folder beside the input folder. Mirrors the server. Empty when the folder has no parent to sit beside. */
export const outputBeside = (inputFolder: string): string => {
  const trimmed = inputFolder.trim().replace(/[\\/]+$/, '');
  const cut = trimmed.lastIndexOf('/');
  return trimmed.startsWith('/') && cut > 0 ? `${trimmed.slice(0, cut)}/output` : '';
};

export const folderNameOf = (path: string): string => path.split(/[\\/]/).filter((part) => part !== '').pop() ?? '';

const watchValid = (form: ManyForm): boolean =>
  wholeHint(form.intervalMinutes, 1, 1440) === null &&
  wholeHint(form.settleMinutes, 0, 1440) === null &&
  wholeHint(form.maxPerCheck, 1, 100) === null;

/** How many batches Create will make: one for the parent folder, unless every folder with videos is already in a batch. A watching batch is made regardless. */
export function batchesNow(form: ManyForm, preview: FolderPreview): number {
  if (ignoresSubfolders(form)) return 1;
  return form.watching ? 1 : createCount(preview);  // a watching batch is made even when no folder is there yet
}

/** The folder name the user typed, when it is not the default: the default is left out of the request. */
const customTemplate = (text: string): boolean => text.trim() !== '' && text.trim() !== DEFAULT_FOLDER_TEMPLATE;

export function toBulkRequest(form: ManyForm): BulkCreate {
  const parentFolder = form.parentFolder.trim();
  const request: BulkCreate = {
    parentFolder, pattern: form.pattern, name: form.batchName.trim() || folderNameOf(parentFolder), nameTemplate: form.nameTemplate,
    pipelineId: form.pipelineId as number, runOn: form.runOn, autoRun: form.autoRun,
  };
  if (ignoresSubfolders(form)) request.ignoreSubfolders = true;
  if (form.watching) {
    request.watching = true;
    request.watchExisting = form.watchExisting;
    request.watchIntervalMinutes = Number(form.intervalMinutes.trim());
    request.watchSettleMinutes = Number(form.settleMinutes.trim());
    request.watchMaxPerCheck = Number(form.maxPerCheck.trim());
  }
  if (form.processOnWorker) request.mode = PROCESS_ON_WORKER_MODE;
  if (form.outputRoot.trim() !== '') request.outputRoot = form.outputRoot.trim();
  if (customTemplate(form.folderTemplate)) request.folderTemplate = form.folderTemplate.trim();
  return request;
}

/** A one-off run makes one batch for the parent folder, unless every folder with videos is already in a batch. */
export function createCount(preview: FolderPreview): number {
  return preview.matches.some((m) => m.status === 'will_create') ? 1 : 0;
}

/** The new-batch form filled in from a saved batch, to duplicate it. A pipeline that is no longer switched on is left to be chosen again. */
export function manyFormFrom(batch: Batch, pipelines: PipelineChoice[]): ManyForm {
  const pattern = batch.folderPattern ?? '^.+$';  // a batch with no pattern takes every subfolder
  return {
    ...defaultManyForm(),
    parentFolder: batch.inputFolder,
    batchName: `${batch.name} copy`,
    pattern,
    presetId: PATTERN_PRESETS.find((preset) => preset.pattern === pattern)?.id ?? 'custom',
    ignoreSubfolders: batch.ignoreSubfolders ?? false,
    pipelineId: pipelines.some((pipeline) => pipeline.id === batch.pipelineId) ? batch.pipelineId : null,
    runOn: batch.runOn,
    processOnWorker: batch.mode === PROCESS_ON_WORKER_MODE,
    outputRoot: batch.outputRoot,
    folderTemplate: batch.folderTemplate,
    autoRun: batch.autoRun,
    watching: batch.watching ?? false,
    intervalMinutes: String(batch.watchIntervalMinutes ?? 5),
    settleMinutes: String(batch.watchSettleMinutes ?? 10),
    maxPerCheck: String(batch.watchMaxPerCheck ?? 20),
  };
}
