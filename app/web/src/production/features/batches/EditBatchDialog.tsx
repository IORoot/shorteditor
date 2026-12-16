import { useState } from 'react';
import { Trash2 } from 'lucide-react';
import { Button } from '../../../shared/components/ui/Button';
import { FormField } from '../../../shared/components/ui/FormField';
import type { BrowseResult } from '../../../shared/lib/types';
import { Toggle } from '../../../shared/components/ui/Toggle';
import { defaultManyForm, notAWorker, wholeHint, type ManyForm, type SettingsForm } from '../../lib/presets';
import { PROCESS_ON_WORKER_MODE, type Batch, type BatchMove, type BatchUpdate, type Defaults, type MovePlan, type PipelineChoice } from '../../lib/types';
import { BatchSettingsFields } from '../new/BatchSettingsFields';
import { FolderField } from '../new/FolderField';
import { WatchOptions } from '../new/WatchOptions';

export interface EditBatchDialogProps {
  batch: Batch;
  defaults: Defaults;
  pipelines: PipelineChoice[];
  browse: (path?: string) => Promise<BrowseResult>;
  busy: boolean;
  error: string | null;
  /** Called with only the settings that changed. A move comes with its request, and the folders it moves are left out of the patch. */
  onSave: (patch: BatchUpdate, move?: BatchMove) => void;
  /** What a move would copy. Rejects with the server's message when the move is refused. */
  planMove: (move: BatchMove) => Promise<MovePlan>;
  /** Asks to delete the batch. The dialog only starts the delete; the caller confirms it. Omit to hide the button. */
  onDelete?: () => void;
  onClose: () => void;
}

const sameMove = (a: BatchMove, b: BatchMove): boolean => JSON.stringify(a) === JSON.stringify(b);

/** A byte count in the largest unit that keeps it under 1024. */
export function formatBytes(bytes: number): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return unit === 0 ? `${bytes} B` : `${value.toFixed(1)} ${units[unit]}`;
}

/** Everything a batch is set up with: its name, input folder, pipeline, output folder, folder name, auto run, and its worker. */
export function EditBatchDialog({ batch, defaults, pipelines, browse, busy, error, onSave, planMove, onDelete, onClose }: EditBatchDialogProps) {
  const wasOnWorker = batch.mode === PROCESS_ON_WORKER_MODE;
  const onWorker = !notAWorker(batch.runOn);
  const workerChoices = defaults.workers.filter((worker) => !notAWorker(worker.id));
  const [name, setName] = useState(batch.name);
  const [inputFolder, setInputFolder] = useState(batch.inputFolder);
  const [settings, setSettings] = useState<SettingsForm>({ outputRoot: batch.outputRoot, folderTemplate: batch.folderTemplate, runOn: batch.runOn, pipelineId: batch.pipelineId, autoRun: batch.autoRun, processOnWorker: wasOnWorker });
  const [movingBack, setMovingBack] = useState(false);
  // the output folder a move writes to: null until one is chosen, kept apart from the batch's own output folder in settings
  const [moveOutputRoot, setMoveOutputRoot] = useState<string | null>(null);
  const [planning, setPlanning] = useState<{ move: BatchMove; plan: MovePlan } | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [watching, setWatching] = useState(batch.watching ?? false);
  const [timing, setTiming] = useState({ intervalMinutes: String(batch.watchIntervalMinutes ?? 5), settleMinutes: String(batch.watchSettleMinutes ?? 10), maxPerCheck: String(batch.watchMaxPerCheck ?? 20) });
  const canWatch = batch.folderPattern !== undefined && batch.folderPattern !== null;
  const timingOk = wholeHint(timing.intervalMinutes, 1, 1440) === null && wholeHint(timing.settleMinutes, 0, 1440) === null && wholeHint(timing.maxPerCheck, 1, 100) === null;

  // A normal batch on a worker moves when its worker changes, and becomes a process-on-worker batch through the NAS.
  // A process-on-worker batch moves back to a normal batch on a worker's folders when its switch is turned off.
  const changingWorker = wasOnWorker ? movingBack : onWorker;
  const switchable = wasOnWorker && !movingBack; // its folders stay on the NAS, so the worker changes like any other setting
  const moveToWorker = onWorker && !wasOnWorker && settings.runOn !== batch.runOn;
  const moveBack = wasOnWorker && movingBack;
  const moveFieldShown = moveToWorker || moveBack; // the output folder field then names where the move writes, not the batch's own folder
  const move: BatchMove | null = moveToWorker
    ? { runOn: settings.runOn, outputRoot: (moveOutputRoot ?? '').trim() }
    : moveBack
      ? { runOn: settings.runOn, inputFolder: inputFolder.trim(), outputRoot: (moveOutputRoot ?? '').trim() }
      : null;
  const moveReady = move === null || (move.outputRoot !== '' && (move.inputFolder === undefined || move.inputFolder !== ''));
  const valid = name.trim() !== '' && (moveToWorker || inputFolder.trim() !== '') && moveReady && (!watching || timingOk);
  const planShown = planning !== null && move !== null && sameMove(planning.move, move);

  const change = (patch: Partial<SettingsForm>) => {
    const { outputRoot, ...rest } = patch;
    if (outputRoot !== undefined) {
      if (moveFieldShown) setMoveOutputRoot(outputRoot);
      else setSettings((current) => ({ ...current, outputRoot }));
    }
    // a normal batch's output folder is on the worker; a move to another worker needs one on the NAS instead
    if (rest.runOn !== undefined && !wasOnWorker) {
      setMoveOutputRoot(null);
      if (rest.runOn === batch.runOn) setSettings((current) => ({ ...current, ...rest, outputRoot: batch.outputRoot }));
      else setSettings((current) => ({ ...current, ...rest }));
      return;
    }
    setSettings((current) => ({ ...current, ...rest }));
  };

  const toggleMovingBack = (on: boolean) => {
    setMovingBack(on);
    setPlanError(null);
    setMoveOutputRoot(null);
    if (on) {
      setInputFolder('');
      // a move goes to one worker, so Fallback order and Any worker give way to the first of them
      setSettings((current) => (workerChoices.some((worker) => worker.id === current.runOn) ? current : { ...current, runOn: workerChoices[0]?.id ?? current.runOn }));
    } else {
      setInputFolder(batch.inputFolder);
      setSettings((current) => ({ ...current, outputRoot: batch.outputRoot, runOn: batch.runOn }));
    }
  };

  /** The batch's changed settings. With `movingFolders`, the input and output folders are left out: the move writes them. */
  const patchFor = ({ movingFolders }: { movingFolders: boolean }): BatchUpdate => {
    const patch: BatchUpdate = {};
    if (name.trim() !== batch.name) patch.name = name.trim();
    if (!movingFolders && inputFolder.trim() !== batch.inputFolder) patch.inputFolder = inputFolder.trim();
    if (settings.pipelineId !== null && settings.pipelineId !== batch.pipelineId) patch.pipelineId = settings.pipelineId;
    if (switchable && settings.runOn !== batch.runOn) patch.runOn = settings.runOn;
    if (!movingFolders && settings.outputRoot.trim() !== '' && settings.outputRoot.trim() !== batch.outputRoot) patch.outputRoot = settings.outputRoot.trim();
    if (settings.folderTemplate.trim() !== '' && settings.folderTemplate !== batch.folderTemplate) patch.folderTemplate = settings.folderTemplate;
    if (settings.autoRun !== batch.autoRun) patch.autoRun = settings.autoRun;
    if (canWatch) {
      if (watching !== (batch.watching ?? false)) patch.watching = watching;
      if (watching) {
        if (Number(timing.intervalMinutes) !== (batch.watchIntervalMinutes ?? 5)) patch.watchIntervalMinutes = Number(timing.intervalMinutes);
        if (Number(timing.settleMinutes) !== (batch.watchSettleMinutes ?? 10)) patch.watchSettleMinutes = Number(timing.settleMinutes);
        if (Number(timing.maxPerCheck) !== (batch.watchMaxPerCheck ?? 20)) patch.watchMaxPerCheck = Number(timing.maxPerCheck);
      }
    }
    return patch;
  };

  const save = () => {
    if (move !== null) {
      void checkMove(move);
      return;
    }
    onSave(patchFor({ movingFolders: false }));
  };

  const checkMove = async (request: BatchMove) => {
    setChecking(true);
    setPlanError(null);
    try {
      setPlanning({ move: request, plan: await planMove(request) });
    } catch (caught) {
      setPlanError(caught instanceof Error && caught.message ? caught.message : 'Something went wrong');
      setPlanning(null);
    } finally {
      setChecking(false);
    }
  };

  const confirmMove = () => {
    if (planning) onSave(patchFor({ movingFolders: true }), planning.move);
  };

  const destination = (request: BatchMove): string => {
    const label = defaults.workers.find((worker) => worker.id === request.runOn)?.label ?? request.runOn;
    if (moveToWorker) return `the NAS output folder ${request.outputRoot}. The batch then renders on ${label}`;
    return `${label}: input folder ${request.inputFolder}, output folder ${request.outputRoot}. The batch becomes a normal batch on ${label}`;
  };

  const shownError = planError ?? error;

  return (
    <dialog open aria-label="Edit batch" className="modal modal-open" onClick={(event) => { if (!busy && event.target === event.currentTarget) onClose(); }}>
      <form
        className="modal-box flex max-h-[90vh] w-[760px] max-w-full flex-col gap-5 overflow-y-auto rounded-3xl bg-surface p-7"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && !busy && !checking && !planShown) save();
        }}
      >
        <h2 className="text-h3 font-semibold">Edit batch</h2>
        <FormField label="Batch name" value={name} onChange={(event) => setName(event.target.value)} />
        {moveToWorker ? (
          <p className="text-small text-text-2">The clips are copied from this batch&apos;s folder on its worker to the NAS, so no input folder is chosen here.</p>
        ) : (
          <>
            <FolderField label={moveBack ? 'Input folder on the worker' : 'Input folder'} value={inputFolder} onChange={setInputFolder} browse={browse} />
            {moveBack ? null : <p className="text-small text-text-2">Changing the input folder starts the batch again on the new folder. The videos already made stay in the output folder.</p>}
          </>
        )}
        {wasOnWorker ? (
          <div className="flex items-center justify-between gap-4 rounded-[14px] bg-fill-2 px-3.5 py-3">
            <span className="text-body font-semibold">Move back to a normal batch</span>
            <Toggle label="Move back to a normal batch" checked={movingBack} onChange={toggleMovingBack} />
          </div>
        ) : null}
        <BatchSettingsFields
          value={{ ...settings, outputRoot: moveFieldShown ? (moveOutputRoot ?? '') : settings.outputRoot }}
          onChange={change}
          defaults={changingWorker ? { ...defaults, workers: workerChoices } : defaults}
          pipelines={pipelines}
          browse={browse}
          showAutoRun
          showFolderTemplate
          inputFolder={batch.inputFolder}
          runOnLocked={!changingWorker && !switchable}
          switchable={switchable}
          modeLocked
          outputLabel={moveToWorker ? 'Output folder on the NAS' : moveBack ? 'Output folder on the worker' : undefined}
          outputPlaceholder={moveToWorker || moveBack ? '' : undefined}
          outputHint={moveToWorker || moveBack ? 'The finished videos are copied here, in the same layout.' : undefined}
        />
        {canWatch ? (
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-4 rounded-[14px] bg-fill-2 px-3.5 py-3">
              <span className="text-body font-semibold">Keep watching this folder</span>
              <Toggle label="Keep watching this folder" checked={watching} onChange={setWatching} />
            </div>
            {watching ? <WatchOptions value={{ ...defaultManyForm(), watching: true, ...timing } as ManyForm} onChange={(patch) => setTiming((current) => ({ ...current, ...patch }))} mode="edit" folderCount={0} /> : null}
          </div>
        ) : (
          <p className="text-small text-text-3">Only a batch made from subfolders can watch its folder.</p>
        )}
        {planShown && planning ? (
          <div role="group" aria-label="Move" className="flex flex-col gap-2.5 rounded-xl bg-fill-2 px-4 py-3">
            <p className="text-body font-semibold">
              This copies {planning.plan.count} {planning.plan.count === 1 ? 'file' : 'files'}, {formatBytes(planning.plan.totalBytes)} in all, to {destination(planning.move)}. The destination needs {formatBytes(planning.plan.spaceNeeded)} free.
            </p>
            <div className="flex justify-end gap-2.5">
              <Button type="button" onClick={() => setPlanning(null)}>Back</Button>
              <Button type="button" variant="primary" disabled={busy} onClick={confirmMove}>{busy ? 'Moving…' : 'Confirm move'}</Button>
            </div>
          </div>
        ) : null}
        <p className="text-caption text-text-3">The input folder and pipeline can change only while no card is waiting or running. The pipeline applies from the next run. {wasOnWorker ? 'The worker can change at any time: cards that start after you save use it, and part or resumed cards finish on the worker they started on.' : 'The worker changes only by a move, which copies the batch\u2019s files and asks you to confirm first.'} The output folder and folder name can change only before any card has a finished video.</p>
        {shownError ? <p role="alert" className="break-words rounded-xl bg-bad-soft px-4 py-3 text-small text-bad">{shownError}</p> : null}
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          {onDelete && !planShown ? <Button type="button" variant="danger" icon={<Trash2 size={15} aria-hidden="true" />} disabled={busy} onClick={onDelete}>Delete batch</Button> : <span />}
          <div className="flex justify-end gap-2.5">
            <Button onClick={onClose}>Cancel</Button>
            {planShown ? null : <Button variant="primary" type="submit" disabled={busy || checking || !valid}>{busy ? 'Saving…' : checking ? 'Checking…' : 'Save'}</Button>}
          </div>
        </div>
      </form>
    </dialog>
  );
}
