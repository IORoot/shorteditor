export type PassStatus = 'queued' | 'held' | 'paused' | 'running' | 'review' | 'blocked' | 'failed' | 'stopped' | 'approved';

/** What can be done to a batch or a card. */
export type ActionName = 'pause' | 'resume' | 'stop' | 'rerun' | 'delete' | 'clear_output';

export interface ActionResult {
  id: number;
  ok: boolean;
  message: string;
}

export interface ActionResults {
  results: ActionResult[];
}

export interface StageStep {
  key: string;
  settings: Record<string, unknown>;
  enabled: boolean;
}

export interface VideoData {
  path: string;
  duration: number;
  sizeBytes: number;
}

/** One batch on the board: the state of its newest pass. */
export interface BatchCard {
  batchId: number;
  passId: number;
  /** The card's folder, absolute: one folder of work in the batch. */
  folder: string;
  name: string;
  inputFolder: string;
  pipelineId: number | null;
  pipelineName: string | null;
  pipeline: string[];
  /** The stage key of each title in `pipeline`, in the same order. */
  pipelineKeys: string[];
  /** Per stage, in `pipelineKeys` order: its settings or cut-point choice changed since its last run. */
  changed: boolean[];
  status: PassStatus;
  stageTitle: string;
  stagePosition: number;
  stageCount: number;
  passNumber: number;
  queuePosition: number | null;
  runOn: string;
  startedAt: string | null;
  blockedReason: string | null;
  blockedChoices: string[];
  blockedItems: string[];
  error: string | null;
  output: VideoData | null;
  /** Per stage of `pipeline`: whether it can run again on its own, using the video kept from the stage before. */
  canResumeFrom: boolean[];
  /** Per stage: why a run cannot start there, or null when it can. */
  startReasons: (string | null)[];
  /** The card's newest Postiz record, for the board's Posted badge. Absent or null when the card was never sent. */
  lastExport?: ExportRecord | null;
  /** The card keeps a previous cut, so Roll back to the previous cut has something to restore. */
  hasPreviousCut?: boolean;
  /** The SSH worker a queued card waits for, while that worker cannot be reached. Its name and last check come from the Workers API. */
  waitingWorker?: string | null;
  /** Why a queued card is not starting yet, while it waits for its worker, e.g. not enough space on worker. Null otherwise. */
  waitingReason?: string | null;
  /** A part card of a split video: the pass id of the card it was split from. Null otherwise. */
  splitOf?: number | null;
  /** A part card: the pass number of the card it was split from, shown as "from pass N". Null otherwise. */
  splitOfPassNumber?: number | null;
  /** Of a split video: this card's part, counting from 1. Null for a video that was not split. */
  partNumber?: number | null;
  /** Of a split video: how many parts there are. Null for a video that was not split. */
  partCount?: number | null;
}

export interface WorkerInfo {
  id: string;
  label: string;
}

export interface Defaults {
  outputRoot: string;
  workers: WorkerInfo[];
}

/** How a batch runs: on its worker or this computer (normal), or with its folders on the NAS and rendering on its worker. */
export const NORMAL_MODE = 'normal';
export const PROCESS_ON_WORKER_MODE = 'process_on_worker';
export type BatchMode = typeof NORMAL_MODE | typeof PROCESS_ON_WORKER_MODE;

export interface BatchCreate {
  name: string;
  inputFolder: string;
  pipelineId: number;
  runOn: string;
  mode?: BatchMode;
  outputRoot?: string;
  folderTemplate?: string;
  autoRun?: boolean;
}

export interface PipelineChoice {
  id: number;
  name: string;
  stageCount: number;
}

export interface Batch {
  id: number;
  name: string;
  inputFolder: string;
  /** The pipeline the batch runs. Null only for a batch made before pipelines. */
  pipelineId: number | null;
  steps: StageStep[];
  runOn: string;
  /** Absent on a batch made before the mode existed: those are normal. */
  mode?: BatchMode;
  outputRoot: string;
  /** The batch's folder under the output folder, with {{name}}, {{id}} and {{date}} tags. */
  folderTemplate: string;
  createdAt: string;
  /** On: new cards start by themselves. Off: they wait as held until started. */
  autoRun: boolean;
  /** Set for a batch made from subfolders: the pattern the subfolders match. Only such a batch can watch. */
  folderPattern?: string | null;
  /** On: the batch's one card is the input folder itself, not its subfolders. */
  ignoreSubfolders?: boolean;
  /** On: the batch keeps checking its input folder, and a new matching folder becomes a new card. */
  watching?: boolean;
  watchIntervalMinutes?: number;
  watchSettleMinutes?: number;
  watchMaxPerCheck?: number;
  watchLastCheckedAt?: string | null;
  watchLastError?: string | null;
  watchWaiting?: string[];
}

/** One row of the batch list: a batch with the status of its newest run. */
export interface BatchListItem {
  id: number;
  name: string;
  inputFolder: string;
  pipelineName: string | null;
  runNumber: number | null;
  runAt: string | null;
  folderCount: number;
  approvedCount: number;
  failedCount: number;
  status: 'empty' | 'queued' | 'held' | 'paused' | 'running' | 'review' | 'failed' | 'stopped' | 'approved';
  /** On: the batch watches its folder. `watchLine` says how that is going. */
  watching?: boolean;
  watchLine?: string | null;
}

/** What one check of a watching batch's folder did. */
export interface WatchCheckResult {
  created: number;
  waiting: string[];
  error: string | null;
}

export interface BatchUpdate {
  name?: string;
  /** A new input folder starts the batch again on it. Not while a card is waiting or running. */
  inputFolder?: string;
  outputRoot?: string;
  folderTemplate?: string;
  autoRun?: boolean;
  /** Takes effect on the next run, and not while a card is waiting or running. */
  pipelineId?: number;
  runOn?: string;
  watching?: boolean;
  watchIntervalMinutes?: number;
  watchSettleMinutes?: number;
  watchMaxPerCheck?: number;
}

/** A move of a batch. To a worker: run_on is the worker and outputRoot a NAS folder. Back to a normal batch: run_on is the worker, with its input and output folders. */
export interface BatchMove {
  runOn: string;
  inputFolder?: string;
  outputRoot?: string;
}

/** What a move would copy, read before it runs. Copies nothing. */
export interface MovePlan {
  count: number;
  totalBytes: number;
  spaceNeeded: number;
}

export type StageRunStatus = 'running' | 'done' | 'failed' | 'blocked';

/** One stage a pass has reached: when it started and, once it is over, when it ended. */
export interface ClipDetail {
  name: string;
  start: number;
  end: number;
  length: number;
  /** The clip's frame rate, or null when the scan could not read it. */
  fps?: number | null;
}

/** One stored answer of the model for a clip piece, with the cuts it would make now (seconds inside the piece). */
export interface CutVersion {
  number: number;
  createdAt: string;
  model: string;
  prompt: string;
  cuts: number[][];
  cutCount: number;
  keptSeconds: number;
}

/** A clip piece in Detect action: the version this card uses and every stored version. */
export interface CutClip {
  clipKey: string;
  name: string;
  start: number;
  end: number;
  status: 'stored' | 'new';
  version: number;
  versions: CutVersion[];
}

/** What a stage made: a list of clips, or the video it wrote. */
export type StageDetails =
  | { kind: 'clips'; clips: ClipDetail[]; total: number; before?: number | null; limit?: number; choice?: string | null; versions?: CutClip[]; parts?: number; dropped?: number }
  | { kind: 'video'; name: string; duration: number; sizeBytes: number; width: number | null; height: number | null; fps: number | null; attempts?: number; target?: { width: number; height: number; fps: number } };

export interface StageRun {
  key: string;
  title: string;
  status: StageRunStatus;
  startedAt: string;
  finishedAt: string | null;
  details?: StageDetails | null;
}

/** The logs of a pass: the pipeline's stage lines, the FFmpeg output, or one JSON entry per AI detect model call. */
export type LogKind = 'pipeline' | 'ffmpeg' | 'ai_detect';

export interface LogEntry {
  at: string;
  text: string;
}

export interface LogLines {
  lines: string[];
  entries: LogEntry[];
}

/** One visible setting of a stage on a card: the pipeline's value, the card's own (null when none) and the merged value a run uses. */
export interface StageFieldValues {
  pipeline: unknown;
  card: unknown;
  merged: unknown;
}

/** One stage of a card's settings: the stage's schema, its fields by name, and whether the pipeline has changed since the card ran. */
export interface StageSettingsView {
  stage: string;
  title: string;
  settingsSchema: Record<string, unknown>;
  fields: Record<string, StageFieldValues>;
  pipelineChanged: boolean;
}

/** One try at sending a card's video to Postiz: a post, a replace of an earlier record, or an upload only. */
export interface ExportRecord {
  id: number;
  cardId: number | null;
  batchId: number;
  sourceFolder: string;
  sha256: string;
  status: 'uploading' | 'uploaded' | 'queued' | 'unclear' | 'checked' | 'failed';
  mediaId: string | null;
  queueId: string | null;
  pipelineId: string | null;
  folder: string | null;
  postType: string | null;
  caption: string;
  message: string;
  createdAt: string;
  updatedAt: string;
  batchName: string;
  cardNumber: number;
  kind: 'post' | 'replace' | 'upload';
  postIds: { id: string; integration: string }[];
  replacesId: number | null;
  replacedMediaId: string | null;
  postStates: { id: string; replaced: boolean }[];
  /** The run's trims by clip, as the queued posts show them; null on records from before they were saved. */
  trims?: Record<string, { start: number; end: number }[]> | null;
  /** The run's source video, '' for every video; null on records from before it was saved. */
  source?: string | null;
}

export interface Pass {
  id: number;
  batchId: number;
  number: number;
  status: PassStatus;
  stageIndex: number;
  stageKey: string;
  blockedReason: string | null;
  blockedChoices: string[];
  blockedItems: string[];
  error: string | null;
  output: VideoData | null;
  /** Per-stage settings the user set: the trims of each clip sit under apply_trims. */
  overrides: Record<string, Record<string, unknown>>;
  stages: StageRun[];
  /** When a process-on-worker card copied its clips to the worker, and its video back. */
  copyTimes?: Partial<Record<'to' | 'back', { startedAt: string; finishedAt: string | null }>>;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
}

export type PreviewStatus = 'will_create' | 'already_batched' | 'no_videos' | 'unreadable';

export interface PreviewItem {
  name: string;
  path: string;
  clipCount: number;
  status: PreviewStatus;
}

export interface FolderPreview {
  matches: PreviewItem[];
  notMatching: number;
  truncated: boolean;
}

export interface BulkCreate {
  /** process_on_worker: the folders stay on the NAS and the run_on worker renders them. Left out, the batch is normal. */
  mode?: BatchMode;
  /** Keep checking the parent folder: a new matching folder becomes a new card of this batch. */
  watching?: boolean;
  /** When watching: the folders already there become cards (else they are skipped for good). */
  watchExisting?: boolean;
  watchIntervalMinutes?: number;
  watchSettleMinutes?: number;
  watchMaxPerCheck?: number;
  parentFolder: string;
  pattern: string;
  /** The batch's name. Left out, the server uses the parent folder's name. */
  name?: string;
  /** On: the parent folder is the one card. The pattern is not used. */
  ignoreSubfolders?: boolean;
  nameTemplate: string;
  pipelineId: number;
  runOn: string;
  outputRoot?: string;
  folderTemplate?: string;
  autoRun?: boolean;
}

export interface BulkResult {
  created: Batch[];
  skipped: PreviewItem[];
}

/** One cut a card keeps: the one it uses now, or an earlier one a rollback can restore. */
export interface CutEntry {
  /** null for the current cut when it was made before ids were kept. */
  id: number | null;
  /** The cut the card uses now. */
  current: boolean;
  /** Made with its trims saved, so it can be rolled back to. */
  restorable: boolean;
  /** Clips with their own trims in this cut. */
  trimmedClips: number;
  /** The card's source video; '' is every video. */
  source: string | null;
  madeAt: string | null;
}
