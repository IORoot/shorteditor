import { FALLBACK_ID, FALLBACK_LABEL } from '../../../shared/lib/workersApi';
import { Button } from '../../../shared/components/ui/Button';
import { Toggle } from '../../../shared/components/ui/Toggle';
import type { BrowseResult } from '../../../shared/lib/types';
import { notAWorker, outputBeside, type SettingsForm } from '../../lib/presets';
import type { Defaults, PipelineChoice } from '../../lib/types';
import { FolderField } from './FolderField';
import { FolderNameField } from './FolderNameField';
import { Select } from './Select';

export interface BatchSettingsFieldsProps {
  value: SettingsForm;
  onChange: (patch: Partial<SettingsForm>) => void;
  defaults: Defaults;
  /** The switched-on pipelines. The steps themselves are edited on the Pipeline tab. */
  pipelines: PipelineChoice[];
  onManagePipelines?: () => void;
  browse: (path?: string) => Promise<BrowseResult>;
  /** Shows the auto run switch. Watches do not have one: the batches they make always run. */
  showAutoRun?: boolean;
  /** Shows the folder name field. Watches do not have one: the batches they make use the default name. */
  showFolderTemplate?: boolean;
  /** The batch's input folder: the default output folder sits beside it. */
  inputFolder?: string;
  /** The batch already has a worker and stays on it: shown, not chosen. */
  runOnLocked?: boolean;
  /** Hides the process-on-worker switch: the batch's mode changes only through a move. */
  modeLocked?: boolean;
  /** An existing process-on-worker batch: offers the SSH workers, Fallback order and Any worker. */
  switchable?: boolean;
  /** Names the output folder for a move, which the dialog explains. */
  outputLabel?: string;
  outputPlaceholder?: string;
  /** Replaces the output folder hint. */
  outputHint?: string;
}

/** What every batch in the form shares: its pipeline, where it runs and where the result goes. */
export function BatchSettingsFields({ value, onChange, defaults, pipelines, onManagePipelines, browse, showAutoRun = false, showFolderTemplate = false, inputFolder = '', runOnLocked = false, modeLocked = false, switchable = false, outputLabel, outputPlaceholder, outputHint }: BatchSettingsFieldsProps) {
  const otherWorker = defaults.workers.find((worker) => worker.id !== 'local')?.id;
  const workerChoices = switchable ? defaults.workers.filter((worker) => !notAWorker(worker.id)) : defaults.workers;
  return (
    <>
      {pipelines.length === 0 ? (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-surface-2 px-4 py-3">
          <p className="text-small text-text-2">No pipelines are switched on yet. Make or switch one on first.</p>
          {onManagePipelines ? <Button onClick={onManagePipelines}>Manage pipelines</Button> : null}
        </div>
      ) : (
        <Select label="Pipeline" value={value.pipelineId === null ? '' : String(value.pipelineId)} onChange={(id) => onChange({ pipelineId: id === '' ? null : Number(id) })}>
          <option value="">Choose a pipeline</option>
          {pipelines.map((pipeline) => <option key={pipeline.id} value={pipeline.id}>{pipeline.name}</option>)}
        </Select>
      )}
      {runOnLocked ? (
        <p className="text-small text-text-2">
          <span className="font-semibold text-text">Runs on</span> · {value.runOn === FALLBACK_ID ? FALLBACK_LABEL : value.runOn === 'any' ? 'Any worker, files on the NAS disk' : defaults.workers.find((worker) => worker.id === value.runOn)?.label ?? value.runOn}. A batch stays on the worker it was made on. Start a new batch to use another.
          {value.processOnWorker ? ' Its input and output folders stay on the NAS, and this worker renders the videos.' : ''}
        </p>
      ) : (
        <Select label="Run on" value={value.runOn} onChange={(runOn) => onChange(runOn === FALLBACK_ID ? { runOn, processOnWorker: true } : { runOn })}>
          {defaults.workers.length === 0 ? <option value="any">NAS disk</option> : null}
          {!switchable && value.processOnWorker && notAWorker(value.runOn) ? <option value={value.runOn}>Choose a worker</option> : null}
          {workerChoices.map((worker) => <option key={worker.id} value={worker.id}>{worker.label}</option>)}
          {(switchable || !modeLocked) && (otherWorker || value.runOn === FALLBACK_ID) ? <option value={FALLBACK_ID}>{FALLBACK_LABEL}</option> : null}
          {switchable ? <option value="any">Any worker</option> : null}
        </Select>
      )}
      {runOnLocked || modeLocked ? null : (
        <label className="flex items-center gap-3 text-small text-text-2">
          <Toggle
            label="Process on worker"
            checked={value.processOnWorker}
            disabled={!defaults.workers.some((worker) => worker.id !== 'local')}
            onChange={(processOnWorker) => onChange({ processOnWorker, runOn: (processOnWorker ? notAWorker(value.runOn) : value.runOn === FALLBACK_ID) ? (otherWorker ?? value.runOn) : value.runOn })}
          />
          <span>
            <span className="font-semibold text-text">Process on worker</span> · {value.processOnWorker ? 'the input and output folders stay on the NAS, and the worker chosen above renders the videos' : 'the batch runs as it does today'}
            {defaults.workers.some((worker) => worker.id !== 'local') ? '' : '. Add a worker in Settings first'}
          </span>
        </label>
      )}
      <FolderField label={outputLabel ?? 'Output folder'} value={value.outputRoot} onChange={(outputRoot) => onChange({ outputRoot })} browse={browse} placeholder={outputPlaceholder ?? (outputBeside(inputFolder) || defaults.outputRoot)} />
      <p className="text-small text-text-2">{outputHint ?? 'Leave the output folder empty to use an “output” folder beside the input folder. It must be new or empty, and separate from the input folder.'}</p>
      {showFolderTemplate ? <FolderNameField value={value.folderTemplate} onChange={(folderTemplate) => onChange({ folderTemplate })} outputRoot={value.outputRoot} /> : null}
      {showAutoRun ? (
        <label className="flex items-center gap-3 text-small text-text-2">
          <Toggle label="Auto run" checked={value.autoRun} onChange={(autoRun) => onChange({ autoRun })} />
          <span>
            <span className="font-semibold text-text">Auto run</span> · {value.autoRun ? 'the cards start as soon as the batch is made' : 'the cards wait until you start them'}
          </span>
        </label>
      ) : null}
    </>
  );
}
