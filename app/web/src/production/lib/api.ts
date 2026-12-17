import { HttpClient } from '../../shared/lib/http';
import type { StageHandoff } from '../../shared/contracts/handoff';
import type { ActionName, ActionResults, Batch, BatchCard, BatchMove, CutEntry, BatchCreate, BatchListItem, BatchUpdate, MovePlan, BulkCreate, BulkResult, Defaults, ExportRecord, FolderPreview, LogLines, Pass, PipelineChoice, StageSettingsView, WatchCheckResult } from './types';

const BASE = '/api/production';

export interface SourceChoices {
  current: string;
  options: string[];
}

export class ProductionApi extends HttpClient {
  cards(): Promise<BatchCard[]> {
    return this.request<BatchCard[]>(`${BASE}/batches`);
  }

  /** Every batch with the status of its newest run, for the batch list. */
  batchList(): Promise<BatchListItem[]> {
    return this.request<BatchListItem[]>(`${BASE}/batch-list`);
  }

  /** Renames a batch or changes its output folder. */
  updateBatch(batchId: number, body: BatchUpdate): Promise<Batch> {
    return this.send<Batch>(`${BASE}/batches/${batchId}`, 'PATCH', body);
  }

  /** What moving the batch would copy: the count, the bytes and the room needed. Copies nothing; a refused move is refused here too. */
  planMove(batchId: number, body: BatchMove): Promise<MovePlan> {
    return this.send<MovePlan>(`${BASE}/batches/${batchId}/move/plan`, 'POST', body);
  }

  /** Moves a batch to a worker through the NAS, or back to a normal batch on the worker's folders. */
  moveBatch(batchId: number, body: BatchMove): Promise<Batch> {
    return this.send<Batch>(`${BASE}/batches/${batchId}/move`, 'POST', body);
  }

  defaults(): Promise<Defaults> {
    return this.request<Defaults>(`${BASE}/defaults`);
  }

  createBatch(body: BatchCreate): Promise<Batch> {
    return this.send<Batch>(`${BASE}/batches`, 'POST', body);
  }

  /** Approves a card in Review. confirm is needed when approving would replace the video on queued Postiz posts. */
  approve(passId: number, confirm = false): Promise<StageHandoff> {
    return this.send<StageHandoff>(`${BASE}/passes/${passId}/approve`, 'POST', { confirm });
  }

  /** The newest Postiz export record of a card, or null when it has none yet. */
  exportRecord(passId: number): Promise<ExportRecord | null> {
    return this.request<ExportRecord | null>(`${BASE}/passes/${passId}/export`);
  }

  /** The newest Postiz record of a card that queued posts, or null when it has none: the cut a repost compares against. */
  queuedExport(passId: number): Promise<ExportRecord | null> {
    return this.request<ExportRecord | null>(`${BASE}/passes/${passId}/queued-export`);
  }

  /** Runs a card again from one stage (counting enabled stages from 0), without making the video again. */
  /** confirm is needed when the run would replace the video on queued Postiz posts. source, when given, is the card's one source video. cutId reposts that earlier cut instead (a rollback). */
  rerunFrom(passId: number, stageIndex: number, confirm = false, source?: string, cutId?: number): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/rerun-from`, 'POST', { stageIndex, confirm, ...(source === undefined ? {} : { source }), ...(cutId === undefined ? {} : { cutId }) });
  }

  /** The cuts a card keeps: the one it uses now, then the earlier ones a rollback can restore, newest first. */
  cuts(passId: number): Promise<CutEntry[]> {
    return this.request<CutEntry[]>(`${BASE}/passes/${passId}/cuts`);
  }

  /** The videos in a card's folder that it can use as its source, and the one it uses now ('' for every video). */
  sourceChoices(passId: number): Promise<SourceChoices> {
    return this.request<SourceChoices>(`${BASE}/passes/${passId}/sources`);
  }

  /** Uses a stored version of a clip's cut points in this card and runs the card again. confirm is needed once the card is in Review or Approved. */
  chooseCutVersion(passId: number, clip: string, version: number, confirm: boolean): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/cut-versions`, 'POST', { clip, version, confirm });
  }

  /** Sends one clip (or every clip, with no clip) to the model again as a new version and runs the card again. */
  resendCuts(passId: number, clip: string | null, confirm: boolean): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/cut-versions/resend`, 'POST', { clip, confirm });
  }

  /** Answers a blocked pass. picks are the clips kept, when the stop was Review by hand. */
  resolve(passId: number, choice: string, picks?: number[], caption?: string): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/resolve`, 'POST', { choice, ...(picks === undefined ? {} : { picks }), ...(caption === undefined ? {} : { caption }) });
  }

  /** A new run of the batch: one card per folder, from the original folders. Replaces the previous run. */
  runAgain(batchId: number, pipelineId?: number): Promise<{ batch: Batch; passes: Pass[] }> {
    return this.send<{ batch: Batch; passes: Pass[] }>(`${BASE}/batches/${batchId}/runs`, 'POST', pipelineId === undefined ? {} : { pipelineId });
  }

  /** Pause, resume, stop, run again or delete the given batches. One result per batch; a refused one says why. */
  batchActions(ids: number[], action: ActionName): Promise<ActionResults> {
    return this.send<ActionResults>(`${BASE}/batches/actions`, 'POST', { ids, action });
  }

  /** The same actions for cards (folders). */
  /** Runs one card again from its first stage, on a pipeline chosen here or on the card's own. The batch and its other cards are not changed. */
  runCard(passId: number, pipelineId?: number): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/runs`, 'POST', pipelineId === undefined ? {} : { pipelineId });
  }

  cardActions(ids: number[], action: ActionName): Promise<ActionResults> {
    return this.send<ActionResults>(`${BASE}/passes/actions`, 'POST', { ids, action });
  }

  /** The switched-on pipelines a batch can use. */
  pipelines(): Promise<PipelineChoice[]> {
    return this.request<PipelineChoice[]>(`${BASE}/pipelines`);
  }

  /** `runOn` names the worker whose disk holds the folders; leave it out for this computer's disk. */
  previewFolders(parentFolder: string, pattern: string, outputRoot?: string, runOn?: string): Promise<FolderPreview> {
    return this.send<FolderPreview>(`${BASE}/folders/preview`, 'POST', { parentFolder, pattern, ...(outputRoot ? { outputRoot } : {}), ...(runOn ? { runOn } : {}) });
  }

  createBatches(body: BulkCreate): Promise<BulkResult> {
    return this.send<BulkResult>(`${BASE}/batches/bulk`, 'POST', body);
  }

  /** Removes the batches with their passes and logs. Refused, with nothing deleted, if one is waiting or running. */
  deleteBatches(batchIds: number[]): Promise<{ deleted: number }> {
    return this.send<{ deleted: number }>(`${BASE}/batches/delete`, 'POST', { batchIds });
  }

  /** The batch with the cards of its newest run. */
  /** Looks at a watching batch's folder now, instead of at its next interval. */
  checkWatch(batchId: number): Promise<WatchCheckResult> {
    return this.send<WatchCheckResult>(`${BASE}/batches/${batchId}/check`, 'POST', {});
  }

  /** Adds one folder the watch is still settling, now, as a card. */
  processWatchFolder(batchId: number, folder: string): Promise<WatchCheckResult> {
    return this.send<WatchCheckResult>(`${BASE}/batches/${batchId}/process?folder=${encodeURIComponent(folder)}`, 'POST', {});
  }

  batchDetail(batchId: number): Promise<{ batch: Batch; passes: Pass[] }> {
    return this.request<{ batch: Batch; passes: Pass[] }>(`${BASE}/batches/${batchId}`);
  }

  /** The log of a pass: the pipeline's stage lines, the ffmpeg output, or one JSON entry per AI detect model call. Each has its time. */
  passLog(passId: number, kind: 'pipeline' | 'ffmpeg' | 'ai_detect'): Promise<LogLines> {
    return this.request<LogLines>(`${BASE}/passes/${passId}/logs?kind=${kind}`);
  }

  outputUrl(passId: number): string {
    return `${BASE}/passes/${passId}/output`;
  }

  stillUrl(passId: number, clip: string, at: number): string {
    return stillUrl(passId, clip, at);
  }

  /** The file of one clip of the card, for playing it. */
  clipUrl(passId: number, clip: string): string {
    return `${BASE}/passes/${passId}/clip?clip=${encodeURIComponent(clip)}`;
  }

  /** Asks the card's worker to make the proxy and frame strip of every clip, so the timeline scrubs quickly. Answers the clips that are ready. */
  openTimeline(passId: number): Promise<{ clips: string[] }> {
    return this.send<{ clips: string[] }>(`${BASE}/passes/${passId}/timeline`, 'POST', {});
  }

  /** The strip of frames of one clip, one picture. */
  stripUrl(passId: number, clip: string): string {
    return `${BASE}/passes/${passId}/strip?clip=${encodeURIComponent(clip)}`;
  }

  /** Replaces this clip's own trims on the card. An empty list keeps none. Answers the updated pass. */
  saveTrims(passId: number, clip: string, trims: { start: number; end: number }[]): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/trims`, 'PUT', { clip, trims });
  }

  /** One stage's settings for this card: the pipeline's value, the card's and the merged value, per visible setting. */
  stageSettings(passId: number, stageKey: string): Promise<StageSettingsView> {
    return this.request<StageSettingsView>(`${BASE}/passes/${passId}/stages/${encodeURIComponent(stageKey)}/settings`);
  }

  /** Keeps changes to one stage's settings on this card, by the schema's names. Runs nothing. Answers the updated pass. */
  saveStageSettings(passId: number, stageKey: string, changes: Record<string, unknown>): Promise<Pass> {
    return this.send<Pass>(`${BASE}/passes/${passId}/stages/${encodeURIComponent(stageKey)}/settings`, 'PUT', { changes });
  }

  /** Drops one setting of a stage from this card (or every setting of the stage when no field is named), so the pipeline's value comes back. */
  resetStageSettings(passId: number, stageKey: string, field?: string): Promise<Pass> {
    const path = `${BASE}/passes/${passId}/stages/${encodeURIComponent(stageKey)}/settings${field === undefined ? '' : `/${encodeURIComponent(field)}`}`;
    return this.request<Pass>(path, { method: 'DELETE' });
  }

  /** Drops this clip's own trims, so the render uses the AI's parts for it again. Answers the updated pass. */
  resetTrims(passId: number, clip: string): Promise<Pass> {
    return this.request<Pass>(`${BASE}/passes/${passId}/trims/${encodeURIComponent(clip)}`, { method: 'DELETE' });
  }
}

/** The picture of one clip of a card at a time in it. The clip is its file name, as the card's scan lists it. */
export function stillUrl(passId: number, clip: string, at: number): string {
  return `${BASE}/passes/${passId}/still?clip=${encodeURIComponent(clip)}&at=${at}`;
}

export const productionApi = new ProductionApi();
