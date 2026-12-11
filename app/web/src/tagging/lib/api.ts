import { HttpClient } from '../../shared/lib/http';

const BASE = '/api/tagging';

/** A folder on the Tagging tab's list. */
export interface TaggingFolder {
  id: number;
  path: string;
  /** Files registered from this folder that have not been tagged yet. */
  pendingCount: number;
  /** Tagged files of this folder whose stamp (engine, model, tag list or input settings) is out of date. Missing files are not counted. */
  staleCount: number;
  /** Files registered from this folder that can no longer be found. They are not counted in `pendingCount`. */
  missingCount: number;
}

/** What a scan of a folder found. */
export interface ScanResult {
  new: number;
  moved: number;
  alreadyKnown: number;
  /** Second paths with the same contents as a file already registered; only the first is kept. */
  duplicateCopies: number;
  unreadable: number;
  /** Files newly marked missing: registered in this folder and not found in it now. */
  missing: number;
  /** Files that were marked missing and are in this folder again. */
  foundAgain: number;
  /** False when the folder itself is not on disk (an unplugged drive, say): all its files are then marked missing. */
  folderFound: boolean;
  /** True when some part of the folder could not be read, so no file was marked missing. */
  incomplete: boolean;
  /** True when the folder has no media files at all but files are registered in it: nothing was marked missing, as its drive may not be connected. */
  emptyFolder: boolean;
}

/** A tag no file uses, as offered for deletion. */
export interface UnusedTag {
  id: number;
  name: string;
  aliases: string[];
  /** Always 0: a tag with a file is not unused. */
  fileCount: number;
  /** Offered to the AI model: deleting it changes the vocabulary version, so files the model tagged show as out of date. */
  offered: boolean;
}

export interface UnusedTagList {
  /** In name order, cut off at 500. */
  tags: UnusedTag[];
  /** How many tags are unused in all, not only those listed. */
  total: number;
  truncated: boolean;
}

export interface UnusedTagsRemoved {
  removed: number;
  /** The first 50 names deleted. */
  names: string[];
  /** Asked for by id but kept: a file has used the tag since the list was read. */
  skipped: number;
}

/** A tag on the controlled tag list. Names are in the stored form (lowercase, hyphens for spaces). */
export interface Tag {
  id: number;
  name: string;
  /** Other wordings that will rewrite to this tag. They are never put on files themselves. */
  aliases: string[];
  /** Whether the AI model is offered this tag when it tags a file. */
  offered: boolean;
}

export interface TagList {
  tags: Tag[];
  /** Goes up by one each time a change could alter what the model is asked or how its answers are rewritten. */
  vocabularyVersion: number;
}

export interface TagChange {
  name?: string;
  offered?: boolean;
}

/** Where a file is in tagging. */
export type FileStatus = 'pending' | 'tagged';

/** A tag put on a file, with how sure the model was (0 to 1). */
export interface FileTag {
  name: string;
  confidence: number;
}

/** How a file's tags were made. */
export interface TaggingStamp {
  engine: string;
  model: string;
  vocabularyVersion: number;
  inputSettings: Record<string, unknown>;
  taggedAt: string;
}

/** A registered file as the Files card shows it. */
export interface FileEntry {
  id: number;
  name: string;
  path: string;
  folderId: number;
  /** Null when the folder has since been removed from the list. */
  folderPath: string | null;
  kind: 'video' | 'image';
  status: FileStatus;
  /** The file can no longer be found. It keeps its status and its tags. */
  missing: boolean;
  /** The applied tags. */
  tags: FileTag[];
  /** Tags queued for review: below the threshold when the file was tagged, and not yet approved or rejected. */
  reviewTags: FileTag[];
  /** Whether any tag is queued for review. */
  waitingForReview: boolean;
  stamp: TaggingStamp | null;
  /** Tagged, not missing, and tagged with settings other than those it would get now. */
  stale: boolean;
  /** Why, in plain words ("tagged with another model"), when `stale`; otherwise null. */
  staleReason: string | null;
}

export interface MissingFilesCleared {
  removed: number;
}

export interface MissingFilesCount {
  /** Every missing file in every folder, including folders no longer on the list: what clearing removes. */
  count: number;
}

export interface FilePage {
  files: FileEntry[];
  hasMore: boolean;
  /** Give it back as `cursor` for the next page; null when there is no next page. */
  nextCursor: string | null;
}

export type FileKind = 'image' | 'video';

/** The field the file list is sorted by. Without one the list is newest first. */
export type FileSort = 'dateAdded' | 'name' | 'size' | 'status' | 'tagCount';

export type SortDirection = 'asc' | 'desc';

export interface FileQuery {
  folderId?: number;
  /** With a folder: also the files in its subfolders, by path. */
  subtree?: boolean;
  status?: FileStatus;
  kind?: FileKind;
  /** The id of a tag: only the files it is on. */
  tag?: number;
  /** True for only the missing files. */
  missing?: boolean;
  /** True for only the tagged files that are out of date. */
  stale?: boolean;
  sort?: FileSort;
  direction?: SortDirection;
  /** The `nextCursor` of the page before. */
  cursor?: string;
  limit?: number;
}

export type VideoFrameMode = 'spread' | 'single';

/** What a video is sent to the model as: sampled frames, or a low-resolution proxy of the whole video. */
export type VideoInput = 'frames' | 'proxy';

/** How small a proxy video is made. */
export type ProxyQuality = 'low' | 'medium' | 'high';

export interface TaggingOptions {
  /** The most tags kept on one file. */
  maxTags: number;
  /** The longest edge, in pixels, an image is resized to before it is sent. */
  imageMaxEdge: number;
  /** From 0 to 1. A tag with at least this confidence is applied; a lower one goes to the review queue. */
  threshold: number;
  /** How a video is tagged: `spread` samples `videoFrameCount` frames across it, `single` takes the one frame at `videoFramePosition`. */
  videoFrameMode: VideoFrameMode;
  /** Frames sampled across a video in `spread` mode, 2 to 16. */
  videoFrameCount: number;
  /** In `single` mode, how far through the video the frame is taken, in percent from 0 to 100. */
  videoFramePosition: number;
  /** What a video is sent as. `frames` uses the `videoFrame*` options; `proxy` sends a low-resolution copy of the whole video made at `proxyQuality`. */
  videoInput: VideoInput;
  /** How small the proxy is made: low is 240 px tall at 4 frames a second, medium 360 at 6, high 480 at 8. */
  proxyQuality: ProxyQuality;
  /** How many files a run tags at the same time, 1 to 8. A change applies to a run that is going. */
  concurrency: number;
  /** Whether a run that was going when the app stopped goes on by itself at the next start. When off it comes back paused. */
  autoResume: boolean;
  /** The OpenRouter model id chosen for tagging. Null means no choice: the pipeline's model (`defaultModel`) is used. */
  model: string | null;
  /** The model used while none is chosen: the one the pipeline uses. */
  defaultModel: string;
}

/** A model that can be sent an image. */
export interface VisionModel {
  id: string;
  name: string;
  /** Whether OpenRouter lists the model as taking video, which a proxy needs. */
  video: boolean;
}

/** The proxy videos kept for tagging. */
export interface ProxyCacheStats {
  count: number;
  bytes: number;
}

export interface ProxyCacheCleared {
  removed: number;
  bytes: number;
}

export interface ModelSuggestions {
  models: VisionModel[];
  /** Plain words about the list, such as that the live list could not be loaded. Null when there is nothing to say. */
  note: string | null;
}

/** A tag in the review queue, with the file it is on. */
export interface ReviewItem {
  fileId: number;
  fileName: string;
  filePath: string;
  /** Null when the folder has since been removed from the list. */
  folderPath: string | null;
  tagId: number;
  tagName: string;
  confidence: number;
}

export interface ReviewPage {
  items: ReviewItem[];
  /** How many tags are queued in all, not only on this page. */
  total: number;
  hasMore: boolean;
}

export interface ReviewQuery {
  /** Only items after this one: `reviewCursor` of the last item of the page before. */
  before?: string;
  limit?: number;
}

/** The place after this item in the queue, to pass as `before`. */
export function reviewCursor(item: ReviewItem): string {
  return `${item.fileId}:${item.tagId}`;
}

/** A new tag the model proposed, grouped across the files that produced it. */
export interface ProposedTag {
  name: string;
  /** The existing tag the model suggested rewriting it to (the one most files suggested), or null for a genuinely new idea. */
  suggestedPrimaryId: number | null;
  suggestedPrimaryName: string | null;
  fileCount: number;
  /** The highest confidence among its files (0 to 1). */
  confidence: number;
  /** Up to three of the files' names. */
  examples: string[];
}

export interface ProposalPage {
  items: ProposedTag[];
  /** How many proposed tags are waiting in all, not only on this page. */
  total: number;
  hasMore: boolean;
}

export interface ProposalQuery {
  /** Only proposals after this one: `proposalCursor` of the last proposal of the page before. */
  before?: string;
  limit?: number;
}

/** The place after this proposal in the list (the list is in name order), to pass as `before`. */
export function proposalCursor(item: ProposedTag): string {
  return item.name;
}

/** Where a run is: `running` and `paused` are the active ones, and at most one run is active. */
export type RunStatus = 'running' | 'paused' | 'stopped' | 'finished';

/** What starting a run would do now. There is no cost in money: prices change, so the app does not guess them. */
export interface RunPreview {
  files: number;
  images: number;
  videos: number;
  folders: number;
  /** Model requests: one per file. */
  requests: number;
  /** Images or videos sent to the model in all, given the video options. */
  imagesSent: number;
  /** Files not yet tagged, whichever mode the other numbers are for. */
  pending: number;
  /** Tagged files that are out of date, whichever mode the other numbers are for. */
  stale: number;
}

/** Which files a run takes: the pending ones, the tagged ones that are out of date, or both. */
export type RunMode = 'pending' | 'retag' | 'all';

export interface RunFailure {
  fileId: number;
  fileName: string;
  message: string;
}

export interface TaggingRun {
  id: number;
  status: RunStatus;
  /** Why the run paused itself (or came back paused after a restart). Null when there is nothing to say. */
  message: string | null;
  total: number;
  done: number;
  failed: number;
  skipped: number;
  queued: number;
  running: number;
  /** The files tagged at the same time now. */
  concurrency: number;
  startedAt: string;
  finishedAt: string | null;
  /** The latest failed files, at most 20. */
  failures: RunFailure[];
}

/** What can be changed: the model may be null to go back to the pipeline's model. defaultModel is read-only. */
export type TaggingOptionsChange = Partial<Omit<TaggingOptions, 'defaultModel'>>;

/** Where a file's thumbnail comes from. The image is made the first time it is asked for; a missing file answers 404. */
export function thumbnailUrl(fileId: number): string {
  return `${BASE}/files/${fileId}/thumbnail`;
}

export class TaggingApi extends HttpClient {
  folders(): Promise<TaggingFolder[]> {
    return this.request<TaggingFolder[]>(`${BASE}/folders`);
  }

  addFolder(path: string): Promise<TaggingFolder> {
    return this.send<TaggingFolder>(`${BASE}/folders`, 'POST', { path });
  }

  scanFolder(id: number): Promise<ScanResult> {
    return this.send<ScanResult>(`${BASE}/folders/${id}/scan`, 'POST', {});
  }

  removeFolder(id: number): Promise<void> {
    return this.remove(`${BASE}/folders/${id}`);
  }

  /** The tags, or with search text only those whose name or an alias contains it. */
  tags(search = ''): Promise<TagList> {
    return this.request<TagList>(search === '' ? `${BASE}/tags` : `${BASE}/tags?search=${encodeURIComponent(search)}`);
  }

  /** The tags no file uses, which {@link deleteUnusedTags} deletes. */
  unusedTags(): Promise<UnusedTagList> {
    return this.request<UnusedTagList>(`${BASE}/tags/unused`);
  }

  /** Deletes the tags no file uses, with their aliases; only those among `ids` when given. A tag used since is kept. Files are never changed. */
  deleteUnusedTags(ids?: number[]): Promise<UnusedTagsRemoved> {
    return this.send<UnusedTagsRemoved>(`${BASE}/tags/unused`, 'DELETE', ids === undefined ? {} : { ids });
  }

  addTag(name: string): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags`, 'POST', { name });
  }

  changeTag(id: number, change: TagChange): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags/${id}`, 'PATCH', change);
  }

  addAlias(id: number, alias: string): Promise<Tag> {
    return this.send<Tag>(`${BASE}/tags/${id}/aliases`, 'POST', { alias });
  }

  removeAlias(id: number, alias: string): Promise<Tag> {
    return this.request<Tag>(`${BASE}/tags/${id}/aliases/${encodeURIComponent(alias)}`, { method: 'DELETE' });
  }

  /** Registered files, newest first, a page at a time. */
  files(query: FileQuery = {}): Promise<FilePage> {
    const params = new URLSearchParams();
    for (const [name, value] of Object.entries(query)) if (value !== undefined) params.set(name, String(value));
    const text = params.toString();
    return this.request<FilePage>(text === '' ? `${BASE}/files` : `${BASE}/files?${text}`);
  }

  /** Removes the files marked missing (those of one folder when given) from the library, with their tags. Files on disk are never touched. */
  clearMissingFiles(folderId?: number): Promise<MissingFilesCleared> {
    return this.request<MissingFilesCleared>(folderId === undefined ? `${BASE}/files/missing` : `${BASE}/files/missing?folderId=${folderId}`, { method: 'DELETE' });
  }

  missingFilesCount(): Promise<MissingFilesCount> {
    return this.request<MissingFilesCount>(`${BASE}/files/missing/count`);
  }

  /** Sends the image to the model and stores the tags it chose. Takes several seconds. */
  tagFile(id: number): Promise<FileEntry> {
    return this.send<FileEntry>(`${BASE}/files/${id}/tag`, 'POST', {});
  }

  /** Tags waiting for review, newest file first, a page at a time. */
  reviewQueue(query: ReviewQuery = {}): Promise<ReviewPage> {
    const params = new URLSearchParams();
    for (const [name, value] of Object.entries(query)) if (value !== undefined) params.set(name, String(value));
    const text = params.toString();
    return this.request<ReviewPage>(text === '' ? `${BASE}/review` : `${BASE}/review?${text}`);
  }

  /** Applies the queued tag. Answers with how many are still queued. */
  approveReview(fileId: number, tagId: number): Promise<{ total: number }> {
    return this.send<{ total: number }>(`${BASE}/review/${fileId}/${tagId}/approve`, 'POST', {});
  }

  /** Removes the queued tag. Answers with how many are still queued. */
  rejectReview(fileId: number, tagId: number): Promise<{ total: number }> {
    return this.send<{ total: number }>(`${BASE}/review/${fileId}/${tagId}/reject`, 'POST', {});
  }

  /** Applies every queued tag, or only those of one file. */
  approveAllReview(fileId?: number): Promise<{ changed: number; total: number }> {
    return this.send<{ changed: number; total: number }>(`${BASE}/review/approve-all${fileId === undefined ? '' : `?fileId=${fileId}`}`, 'POST', {});
  }

  /** Removes every queued tag, or only those of one file. */
  rejectAllReview(fileId?: number): Promise<{ changed: number; total: number }> {
    return this.send<{ changed: number; total: number }>(`${BASE}/review/reject-all${fileId === undefined ? '' : `?fileId=${fileId}`}`, 'POST', {});
  }

  /** Proposed tags waiting for a decision, those on the most files first, a page at a time. */
  proposals(query: ProposalQuery = {}): Promise<ProposalPage> {
    const params = new URLSearchParams();
    for (const [name, value] of Object.entries(query)) if (value !== undefined) params.set(name, String(value));
    const text = params.toString();
    return this.request<ProposalPage>(text === '' ? `${BASE}/review/proposals` : `${BASE}/review/proposals?${text}`);
  }

  /** Adds the wording as another name of the tag `primaryTagId` (or, when null, as a tag of its own) and applies that tag to the files that proposed it. Answers with how many proposals are still waiting. */
  approveProposal(name: string, primaryTagId: number | null): Promise<{ total: number }> {
    return this.send<{ total: number }>(`${BASE}/review/proposals/${encodeURIComponent(name)}/approve`, 'POST', { primaryTagId });
  }

  /** Drops the proposal and stops the wording being proposed again. Answers with how many proposals are still waiting. */
  rejectProposal(name: string): Promise<{ total: number }> {
    return this.send<{ total: number }>(`${BASE}/review/proposals/${encodeURIComponent(name)}/reject`, 'POST', {});
  }

  options(): Promise<TaggingOptions> {
    return this.request<TaggingOptions>(`${BASE}/options`);
  }

  /** Vision models to suggest for tagging, from OpenRouter or a short built-in list. */
  models(): Promise<ModelSuggestions> {
    return this.request<ModelSuggestions>(`${BASE}/models`);
  }

  /** How many proxy videos are kept, and their size on disk. */
  proxyCache(): Promise<ProxyCacheStats> {
    return this.request<ProxyCacheStats>(`${BASE}/proxies`);
  }

  /** Removes every proxy video that is kept. The originals are never touched. */
  clearProxyCache(): Promise<ProxyCacheCleared> {
    return this.request<ProxyCacheCleared>(`${BASE}/proxies`, { method: 'DELETE' });
  }

  /** What starting a run of the mode would do now. */
  runPreview(mode: RunMode = 'pending'): Promise<RunPreview> {
    return this.request<RunPreview>(`${BASE}/runs/preview?mode=${mode}`);
  }
  /** Starts a run over the files of the listed folders that the mode covers. */
  startRun(mode: RunMode = 'pending'): Promise<TaggingRun> {
    return this.send<TaggingRun>(`${BASE}/runs`, 'POST', { mode });
  }
  /** The run that is going or paused, else the latest one that ended, else null. */
  currentRun(): Promise<TaggingRun | null> {
    return this.request<TaggingRun | null>(`${BASE}/runs/current`);
  }
  /** Starts no new files; the ones being tagged finish and are saved. */
  pauseRun(): Promise<TaggingRun> {
    return this.send<TaggingRun>(`${BASE}/runs/current/pause`, 'POST', {});
  }
  resumeRun(): Promise<TaggingRun> {
    return this.send<TaggingRun>(`${BASE}/runs/current/resume`, 'POST', {});
  }
  /** Ends the run: files not started are skipped, and the ones being tagged finish. */
  stopRun(): Promise<TaggingRun> {
    return this.send<TaggingRun>(`${BASE}/runs/current/stop`, 'POST', {});
  }
  changeOptions(change: TaggingOptionsChange): Promise<TaggingOptions> {
    return this.send<TaggingOptions>(`${BASE}/options`, 'PATCH', change);
  }
}

export const taggingApi = new TaggingApi();
