import { HttpClient } from '../../shared/lib/http';

const BASE = '/api/tagging';

/** A folder on the Tagging tab's list. */
export interface TaggingFolder {
  id: number;
  path: string;
  /** Files registered from this folder that have not been tagged yet. */
  pendingCount: number;
}

/** What a scan of a folder found. */
export interface ScanResult {
  new: number;
  moved: number;
  alreadyKnown: number;
  /** Second paths with the same contents as a file already registered; only the first is kept. */
  duplicateCopies: number;
  unreadable: number;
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
  tags: FileTag[];
  stamp: TaggingStamp | null;
}

export interface FilePage {
  files: FileEntry[];
  hasMore: boolean;
}

export interface FileQuery {
  folderId?: number;
  status?: FileStatus;
  /** Only files older than the file with this id: the id of the last file of the page before. */
  before?: number;
  limit?: number;
}

export interface TaggingOptions {
  /** The most tags kept on one file. */
  maxTags: number;
  /** The longest edge, in pixels, an image is resized to before it is sent. */
  imageMaxEdge: number;
  /** The OpenRouter model id chosen for tagging. Null means no choice: the pipeline's model (`defaultModel`) is used. */
  model: string | null;
  /** The model used while none is chosen: the one the pipeline uses. */
  defaultModel: string;
}

/** A model that can be sent an image. */
export interface VisionModel {
  id: string;
  name: string;
}

export interface ModelSuggestions {
  models: VisionModel[];
  /** Plain words about the list, such as that the live list could not be loaded. Null when there is nothing to say. */
  note: string | null;
}

/** What can be changed: the model may be null to go back to the pipeline's model. defaultModel is read-only. */
export type TaggingOptionsChange = Partial<Omit<TaggingOptions, 'defaultModel'>>;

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

  /** Sends the image to the model and stores the tags it chose. Takes several seconds. */
  tagFile(id: number): Promise<FileEntry> {
    return this.send<FileEntry>(`${BASE}/files/${id}/tag`, 'POST', {});
  }

  options(): Promise<TaggingOptions> {
    return this.request<TaggingOptions>(`${BASE}/options`);
  }

  /** Vision models to suggest for tagging, from OpenRouter or a short built-in list. */
  models(): Promise<ModelSuggestions> {
    return this.request<ModelSuggestions>(`${BASE}/models`);
  }

  changeOptions(change: TaggingOptionsChange): Promise<TaggingOptions> {
    return this.send<TaggingOptions>(`${BASE}/options`, 'PATCH', change);
  }
}

export const taggingApi = new TaggingApi();
